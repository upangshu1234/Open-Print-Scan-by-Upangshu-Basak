"""Unit and integration tests for OpenPrintScan backends and CLI."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from openprintscan import APP_AUTHOR, APP_CREDIT, main as ops_main
from openprintscan.backends import diagnostics, imaging, ocr, pdf_tools, printers, scanners, settings, watcher, workflows


class TestPrintersBackend(unittest.TestCase):
    def test_parse_lpstat_output(self) -> None:
        p_out = (
            "printer Office_MFC is idle.  enabled since Mon 01 Dec 2026\n"
            "printer Lab_Laser now printing Lab_Laser-42.  enabled since Mon 01 Dec 2026\n"
            "printer Old_Ink disabled since Tue 02 Dec 2026 - paused\n"
        )
        v_out = (
            "device for Office_MFC: ipp://192.168.1.50/ipp/print\n"
            "device for Lab_Laser: socket://192.168.1.60:9100\n"
        )
        d_out = "system default destination: Office_MFC\n"
        parsed = printers.parse_lpstat_output(p_out, v_out, d_out)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0].name, "Office_MFC")
        self.assertTrue(parsed[0].is_default)
        self.assertEqual(parsed[0].state, "idle")
        self.assertEqual(parsed[0].uri, "ipp://192.168.1.50/ipp/print")
        by_name = {p.name: p for p in parsed}
        self.assertEqual(by_name["Lab_Laser"].state, "printing")
        self.assertEqual(by_name["Old_Ink"].state, "disabled")
        self.assertFalse(by_name["Old_Ink"].accepting)

    def test_parse_lpstat_jobs(self) -> None:
        out = "Office_MFC-101  alice  2048  Mon 01 Dec 2026 10:00:00 AM UTC\n"
        jobs = printers.parse_lpstat_jobs(out)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].job_id, "Office_MFC-101")
        self.assertEqual(jobs[0].printer, "Office_MFC")
        self.assertEqual(jobs[0].owner, "alice")

    def test_build_lp_command(self) -> None:
        opts = printers.PrintOptions(
            printer="Office_MFC",
            copies=3,
            media="A4",
            sides="two-sided-long-edge",
            color_mode="gray",
            page_ranges="1-2,5",
            fit_to_page=True,
            orientation="landscape",
            number_up=4,
            collate=False,
            reverse_order=True,
            quality="high",
            page_set="odd",
            title="Report",
        )
        cmd = printers.build_lp_command("/tmp/doc.pdf", opts)
        self.assertEqual(cmd[0], "lp")
        self.assertIn("-d", cmd)
        self.assertIn("Office_MFC", cmd)
        self.assertIn("sides=two-sided-long-edge", cmd)
        self.assertIn("print-color-mode=monochrome", cmd)
        self.assertIn("orientation-requested=4", cmd)
        self.assertIn("number-up=4", cmd)
        self.assertIn("Collate=false", cmd)
        self.assertIn("outputorder=reverse", cmd)
        self.assertIn("print-quality=5", cmd)
        self.assertIn("page-set=odd", cmd)
        self.assertEqual(cmd[-2:], ["--", "/tmp/doc.pdf"])

    def test_parse_ipp_supplies(self) -> None:
        sample = (
            'marker-names (1setOf nameWithoutLanguage) = "Cyan Ink","Magenta Ink","Yellow Ink","Black Ink"\n'
            'marker-levels (1setOf integer) = 72,45,12,88\n'
            'marker-colors (1setOf nameWithoutLanguage) = "#00FFFF","#FF00FF","#FFFF00","#000000"\n'
            'marker-types (1setOf keyword) = ink,ink,ink,ink\n'
        )
        sups = printers.parse_ipp_supplies(sample)
        self.assertEqual(len(sups), 4)
        self.assertEqual(sups[0].name, "Cyan Ink")
        self.assertEqual(sups[0].level, 72)
        self.assertEqual(sups[2].level, 12)
        self.assertEqual(sups[3].level, 88)

    def test_generate_test_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "test_page.pdf")
            ok, msg = printers.generate_test_page(out, printer_name="DemoPrinter")
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.isfile(out))
            self.assertGreater(os.path.getsize(out), 5000)


class TestScannersBackend(unittest.TestCase):
    def test_parse_scanimage_tab_format(self) -> None:
        out = "airscan:e0:Brother MFC\tBrother\tMFC-L2750DW\tBrother MFC-L2750DW flatbed\n"
        res = scanners.parse_scanimage_list(out)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].vendor, "Brother")
        self.assertEqual(res[0].device, "airscan:e0:Brother MFC")

    def test_parse_scanimage_default_format(self) -> None:
        out = "device `escl:http://192.168.1.50:80' is a Brother MFC scanner\n"
        res = scanners.parse_scanimage_list(out)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].device, "escl:http://192.168.1.50:80")

    def test_build_scan_command(self) -> None:
        opts = scanners.ScanOptions(
            device="escl:test", resolution=300, mode="Gray", source="ADF", paper_size="A4"
        )
        cmd = scanners.build_scan_command(opts, "/tmp/out.png")
        self.assertIn("--resolution", cmd)
        self.assertIn("300", cmd)
        self.assertIn("--source", cmd)
        self.assertIn("ADF", cmd)
        self.assertIn("-x", cmd)
        self.assertEqual(cmd[-2:], ["-o", "/tmp/out.png"])


class TestImagingAndPdf(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.p1 = os.path.join(self.tmp.name, "p1.png")
        self.p2 = os.path.join(self.tmp.name, "p2.png")
        for path, color in ((self.p1, (30, 90, 180)), (self.p2, (180, 60, 40))):
            img = Image.new("RGB", (400, 500), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.rectangle([60, 80, 340, 420], fill=color)
            img.save(path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_auto_trim_and_rotate(self) -> None:
        with Image.open(self.p1) as im:
            trimmed = imaging.auto_trim_borders(im)
            self.assertLess(trimmed.width, im.width)
            self.assertLess(trimmed.height, im.height)
            rotated = imaging.apply_adjustments(trimmed, imaging.ImageAdjustments(rotate_deg=90))
            self.assertEqual(rotated.width, trimmed.height)

    def test_grayscale_and_bw(self) -> None:
        with Image.open(self.p1) as im:
            gray = imaging.apply_adjustments(im, imaging.ImageAdjustments(grayscale=True))
            self.assertEqual(gray.mode, "L")
            bw = imaging.apply_adjustments(im, imaging.ImageAdjustments(black_and_white=True))
            self.assertEqual(bw.mode, "1")

    def test_multipage_pdf_roundtrip_and_compress(self) -> None:
        pdf_path = os.path.join(self.tmp.name, "multi.pdf")
        ok, msg = imaging.images_to_pdf([self.p1, self.p2], pdf_path, dpi=150)
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.isfile(pdf_path))
        self.assertGreater(os.path.getsize(pdf_path), 1000)

        if printers.has_poppler():
            pages_dir = os.path.join(self.tmp.name, "pages")
            pages, err = printers.pdf_to_png_pages(pdf_path, pages_dir, dpi=72)
            self.assertEqual(err, "")
            self.assertEqual(len(pages), 2)
            preview = printers.render_pdf_page_preview(pdf_path, page=1, dpi=72)
            self.assertIsNotNone(preview)
            self.assertTrue(os.path.isfile(preview))

        if imaging.has_ghostscript():
            comp_pdf = os.path.join(self.tmp.name, "compressed.pdf")
            ok_c, msg_c = imaging.compress_pdf(pdf_path, comp_pdf, preset="ebook")
            self.assertTrue(ok_c, msg_c)
            self.assertTrue(os.path.isfile(comp_pdf))

            merged_pdf = os.path.join(self.tmp.name, "merged.pdf")
            ok_m, msg_m = imaging.merge_pdfs([pdf_path, comp_pdf], merged_pdf)
            self.assertTrue(ok_m, msg_m)
            self.assertTrue(os.path.isfile(merged_pdf))

            split_pdf = os.path.join(self.tmp.name, "split.pdf")
            ok_s, msg_s = imaging.split_pdf(merged_pdf, split_pdf, 1, 2)
            self.assertTrue(ok_s, msg_s)
            self.assertTrue(os.path.isfile(split_pdf))

    def test_blank_detection_deskew_tiff_and_watermark(self) -> None:
        blank_path = os.path.join(self.tmp.name, "blank.png")
        Image.new("RGB", (300, 400), (255, 255, 255)).save(blank_path)
        self.assertTrue(imaging.is_blank_page(blank_path))
        self.assertFalse(imaging.is_blank_page(self.p1))

        with Image.open(self.p1) as im:
            wm = imaging.add_watermark_to_image(im, "DRAFT")
            self.assertEqual(wm.size, im.size)
            inv = imaging.apply_adjustments(im, imaging.ImageAdjustments(invert=True))
            self.assertEqual(inv.mode, "RGB")
            deskewed = imaging.deskew_image(im)
            self.assertGreater(deskewed.width, 0)

        tiff_path = os.path.join(self.tmp.name, "multi.tiff")
        ok_t, msg_t = imaging.images_to_tiff([self.p1, self.p2], tiff_path, dpi=150)
        self.assertTrue(ok_t, msg_t)
        self.assertTrue(os.path.isfile(tiff_path))
        with Image.open(tiff_path) as tif:
            self.assertEqual(getattr(tif, "n_frames", 1), 2)

        wm_pdf = os.path.join(self.tmp.name, "wm.pdf")
        ok_w, msg_w = imaging.watermark_image_to_pdf(self.p1, wm_pdf, "COPY")
        self.assertTrue(ok_w, msg_w)
        self.assertTrue(os.path.isfile(wm_pdf))


class TestOcrWorkflowsAndCli(unittest.TestCase):
    def test_ocr_missing_tesseract_message(self) -> None:
        with mock.patch("openprintscan.backends.ocr.has_tesseract", return_value=False):
            ok, msg = ocr.ocr_image_to_text("/tmp/nonexistent.png")
            self.assertFalse(ok)
            self.assertIn("tesseract", msg.lower())

    def test_workflow_persistence_and_filename_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
                defaults = workflows.load_workflows()
                self.assertGreaterEqual(len(defaults), 3)
                defaults.append(workflows.WorkflowPreset(name="Test Preset", mode="Gray", resolution=200))
                workflows.save_workflows(defaults)
                reloaded = workflows.load_workflows()
                self.assertEqual(reloaded[-1].name, "Test Preset")
        fn = workflows.render_filename("../evil/name_{date}", ".pdf")
        self.assertNotIn("/", fn)
        self.assertTrue(fn.endswith(".pdf"))

    def test_cli_check_capabilities(self) -> None:
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ops_main.main(["--check-capabilities"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["app"], "OpenPrintScan")
        for key in ("cups", "sane", "tesseract", "poppler", "ghostscript", "libreoffice", "avahi"):
            self.assertIn(key, data)

    def test_settings_and_activity_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
                s = settings.load_settings()
                s.default_printer = "Office_MFC"
                s.default_scanner = "airscan:e0:Office"
                for i in range(15):
                    settings.record_activity(s, "scan", f"Job {i}", f"/tmp/j{i}.pdf")
                reloaded = settings.load_settings()
                self.assertEqual(reloaded.default_printer, "Office_MFC")
                self.assertEqual(reloaded.default_scanner, "airscan:e0:Office")
                self.assertEqual(len(reloaded.recent_activity), settings.MAX_ACTIVITY_ITEMS)
                self.assertEqual(reloaded.recent_activity[0]["summary"], "Job 14")
        self.assertEqual(settings.connection_badge("ipp://192.168.1.5/ipp/print"), "Network (IPP)")
        self.assertEqual(settings.connection_badge("ipps://printer.local/ipp/print"), "Network (IPPS/TLS)")
        self.assertEqual(settings.connection_badge("usb://Vendor/Model"), "USB")
        self.assertTrue(os.path.isfile(settings.find_asset("machine.svg")))

    def test_virtual_scanner_detection_and_wording(self) -> None:
        out = "test:0\tNoname\tfrontend-tester\tNoname frontend-tester virtual device\n"
        res = scanners.parse_scanimage_list(out)
        self.assertEqual(len(res), 1)
        self.assertTrue(res[0].is_virtual)
        self.assertEqual(scanners.format_scanner_count(res), "0 scanners (virtual test device available)")

        real_out = "airscan:e0:Office\tBrother\tMFC-L2750DW\tBrother MFC-L2750DW\n"
        both = res + scanners.parse_scanimage_list(real_out)
        self.assertIn("1 scanner", scanners.format_scanner_count(both))

    def test_diagnostics_svg_errors_and_redaction(self) -> None:
        self.assertIn("#9a9996", diagnostics.render_machine_svg("off"))
        self.assertIn("#33d17a", diagnostics.render_machine_svg("ok"))
        self.assertIn("#f5c211", diagnostics.render_machine_svg("warn"))
        self.assertIn("#f66151", diagnostics.render_machine_svg("error"))

        title, fix = diagnostics.explain_printer_error("media-jam error in tray 1")
        self.assertEqual(title, "Paper jam")
        self.assertTrue(len(fix) > 10)

        rep = diagnostics.redact_paths("Saved /home/alice/Documents/secret.pdf")
        self.assertNotIn("/home/alice", rep)
        self.assertIn("~", rep)

        full_rep = diagnostics.build_diagnostic_report([], scanners.parse_scanimage_list("test:0\tNoname\tVT\tvirtual device\n"), 0)
        self.assertIn("Scanners (real): 0", full_rep)
        self.assertIn("virtual test devices: 1", full_rep)

        health, kind = diagnostics.system_health_summary(0, [])
        self.assertEqual(kind, "off")
        self.assertEqual(health, "No device added")

    def test_id_card_sheet_and_toner_saver_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, "front.png")
            b = os.path.join(tmp, "back.png")
            out = os.path.join(tmp, "sheet.pdf")
            Image.new("RGB", (500, 320), (30, 80, 160)).save(f)
            Image.new("RGB", (500, 320), (20, 140, 90)).save(b)
            ok, msg = imaging.compose_id_card_sheet(f, b, out, dpi=150, paper_size="A4")
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.isfile(out))

        cmd = printers.build_lp_command("/tmp/x.pdf", printers.PrintOptions(printer="P", toner_saver=True))
        self.assertIn("print-quality=3", cmd)
        self.assertIn("print-color-mode=monochrome", cmd)

        fn = workflows.render_filename("{date}_{type}_{number}", "pdf", doc_type="receipt", number=7)
        self.assertIn("_receipt_007.pdf", fn)

        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ops_main.main(["diagnostics"])
        self.assertEqual(rc, 0)
        self.assertIn("Diagnostic Report", buf.getvalue())

    def test_v2_booklet_poster_pdfa_encrypt_redact_perspective_and_batch(self) -> None:
        self.assertEqual(printers.booklet_page_order(4), [(4, 1), (2, 3)])
        self.assertEqual(printers.booklet_page_order(3), [(None, 1), (2, 3)])

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "p1.png")
            p2 = os.path.join(tmp, "p2.png")
            blank = os.path.join(tmp, "blank.png")
            Image.new("RGB", (400, 520), (20, 90, 170)).save(p1)
            Image.new("RGB", (400, 520), (40, 150, 80)).save(p2)
            Image.new("RGB", (400, 520), (255, 255, 255)).save(blank)

            src_pdf = os.path.join(tmp, "src.pdf")
            ok, msg = imaging.images_to_pdf([p1, p2], src_pdf, dpi=100)
            self.assertTrue(ok, msg)

            if printers.has_poppler():
                bk_pdf = os.path.join(tmp, "booklet.pdf")
                ok_bk, msg_bk = pdf_tools.make_booklet_pdf(src_pdf, bk_pdf, dpi=72)
                self.assertTrue(ok_bk, msg_bk)
                self.assertTrue(os.path.isfile(bk_pdf))

                po_pdf = os.path.join(tmp, "poster.pdf")
                ok_po, msg_po = pdf_tools.make_poster_pdf(src_pdf, po_pdf, grid="2x2", dpi=72)
                self.assertTrue(ok_po, msg_po)
                self.assertTrue(os.path.isfile(po_pdf))

                red_pdf = os.path.join(tmp, "redacted.pdf")
                ok_r, msg_r = pdf_tools.redact_pdf_regions(src_pdf, red_pdf, [(0.1, 0.1, 0.9, 0.3)], dpi=72)
                self.assertTrue(ok_r, msg_r)
                self.assertTrue(os.path.isfile(red_pdf))

                prev = os.path.join(tmp, "prev.png")
                self.assertEqual(
                    pdf_tools.render_live_print_preview(src_pdf, prev, page=1, grayscale=True, toner_saver=True, watermark_text="DRAFT", dpi=72),
                    prev,
                )
                self.assertTrue(os.path.isfile(prev))

            if imaging.has_ghostscript():
                pdfa = os.path.join(tmp, "arch.pdf")
                ok_a, msg_a = pdf_tools.convert_to_pdfa(src_pdf, pdfa)
                self.assertTrue(ok_a, msg_a)
                self.assertTrue(os.path.isfile(pdfa))

                enc = os.path.join(tmp, "enc.pdf")
                ok_e, msg_e = pdf_tools.encrypt_pdf(src_pdf, enc, "s3cret!")
                self.assertTrue(ok_e, msg_e)
                self.assertTrue(os.path.isfile(enc))

            # Perspective correction
            with Image.open(p1) as im:
                persp = pdf_tools.perspective_correct_image(im, [(10, 10), (390, 20), (380, 500), (20, 490)])
                self.assertGreater(persp.width, 200)

            # Batch split by blank separator (or barcode when zbar installed)
            with mock.patch("openprintscan.backends.pdf_tools.has_zbar", return_value=False):
                outs, bmsg = pdf_tools.split_batch_by_separators([p1, blank, p2], os.path.join(tmp, "batches"), dpi=100)
                self.assertEqual(len(outs), 2, bmsg)

            # Watched folder single-pass test
            in_dir = os.path.join(tmp, "in")
            out_dir = os.path.join(tmp, "out")
            os.makedirs(in_dir, exist_ok=True)
            Image.new("RGB", (300, 400), (10, 60, 140)).save(os.path.join(in_dir, "doc.png"))
            wcfg = watcher.WatchConfig(watch_dir=in_dir, output_dir=out_dir, run_ocr=False, compress_pdf=True)
            res = watcher.scan_once(wcfg, set())
            self.assertEqual(len(res), 1)
            self.assertTrue(res[0][1], res[0][2])

            # Nautilus right-click installer (isolated via XDG_DATA_HOME)
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}):
                ok_i, _ = watcher.install_nautilus_script()
                self.assertTrue(ok_i)
                self.assertTrue(watcher.nautilus_script_path().is_file())
                ok_rm, _ = watcher.remove_nautilus_script()
                self.assertTrue(ok_rm)
                self.assertFalse(watcher.nautilus_script_path().exists())

    def test_author_attribution(self) -> None:
        self.assertEqual(APP_AUTHOR, "Upangshu Basak")
        self.assertIn("Upangshu Basak", APP_CREDIT)

    def test_ui_module_imports_cleanly(self) -> None:
        from openprintscan.ui import app as ui_app

        self.assertTrue(hasattr(ui_app, "OpenPrintScanApp"))
        self.assertTrue(hasattr(ui_app, "OpenPrintScanWindow"))


if __name__ == "__main__":
    unittest.main()
