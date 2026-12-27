"""Cross-platform unit tests for OpenPrintScan Windows Edition backends."""

from __future__ import annotations

import json
import unittest

from windows import backends_win as wb


class TestWindowsBackends(unittest.TestCase):
    def test_ps_quote(self) -> None:
        self.assertEqual(wb.ps_quote("Brother DCP-T310"), "'Brother DCP-T310'")
        self.assertEqual(wb.ps_quote("O'Brien's Printer"), "'O''Brien''s Printer'")

    def test_parse_printers_json_and_default(self) -> None:
        sample = json.dumps([
            {"Name": "HP_WiFi", "PortName": "IP_192.168.1.40", "DriverName": "Microsoft IPP", "PrinterStatus": "Normal", "Shared": False, "Default": False},
            {"Name": "Brother DCP-T310", "PortName": "USB001", "DriverName": "Brother DCP-T310", "PrinterStatus": "Normal", "Shared": False, "Default": True},
        ])
        prns = wb.parse_printers_json(sample)
        self.assertEqual(len(prns), 2)
        self.assertEqual(prns[0].name, "Brother DCP-T310")
        self.assertTrue(prns[0].is_default)
        self.assertFalse(prns[0].is_network)
        self.assertEqual(prns[1].name, "HP_WiFi")
        self.assertTrue(prns[1].is_network)

    def test_parse_single_printer_dict(self) -> None:
        sample = json.dumps({"Name": "Office", "PortName": "WSD-123", "PrinterStatus": "Offline"})
        prns = wb.parse_printers_json(sample)
        self.assertEqual(len(prns), 1)
        self.assertEqual(prns[0].state, "disabled")
        self.assertTrue(prns[0].is_network)

    def test_parse_jobs_json(self) -> None:
        sample = json.dumps({"ID": 12, "PrinterName": "Brother DCP-T310", "DocumentName": "Invoice.pdf", "UserName": "alice", "JobStatus": "Printing", "TotalPages": 3})
        jobs = wb.parse_jobs_json(sample)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].job_id, "12")
        self.assertEqual(jobs[0].document, "Invoice.pdf")

    def test_parse_wia_scanners_prioritizes_real(self) -> None:
        sample = json.dumps([
            {"DeviceID": "cam-1", "Name": "Integrated Webcam", "Manufacturer": "Generic", "Type": 2},
            {"DeviceID": "wia-1", "Name": "Brother DCP-T310 LAN", "Manufacturer": "Brother", "Type": 1},
        ])
        scns = wb.parse_wia_scanners_json(sample)
        self.assertEqual(len(scns), 2)
        self.assertEqual(scns[0].name, "Brother DCP-T310 LAN")
        self.assertFalse(scns[0].is_virtual)
        self.assertTrue(scns[1].is_virtual)
        self.assertIn("Camera", scns[1].display_label())

    def test_parse_netsh_wifi(self) -> None:
        raw = "    Name                   : Wi-Fi\n    State                  : connected\n    SSID                   : HomeFiber_5G\n"
        self.assertEqual(wb.parse_netsh_wifi(raw), "Connected to Wi-Fi: HomeFiber_5G")
        self.assertEqual(wb.parse_netsh_wifi("    State : disconnected\n"), "Wi-Fi / LAN ready")

    def test_redact_windows_paths_and_report(self) -> None:
        out = wb.redact_windows_paths(r"Saved C:\Users\upangshu\Documents\secret.pdf")
        self.assertNotIn("upangshu", out.lower())
        self.assertIn("~", out)
        rep = wb.build_diagnostic_report([], [], 0)
        self.assertIn("Windows", rep)
        self.assertIn("Scanners (real): 0", rep)

    def test_wia_scan_script_clamps_properties_and_fallbacks(self) -> None:
        script = wb.build_wia_scan_script("wia-1", r"C:\Temp\out.bmp", dpi=600, mode="Black & White", paper_size="A4")
        self.assertIn("SubTypeMin", script)
        self.assertIn("SubTypeMax", script)
        self.assertIn("SetPropClamped $item 6146 4", script)
        self.assertIn("SetPropClamped $item 6147 $dpi", script)
        self.assertIn("catch { $img = $item.Transfer() }", script)

    def test_ocr_find_tesseract_windows_fallback(self) -> None:
        from unittest import mock
        from openprintscan.backends import ocr

        expected = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        with (
            mock.patch("openprintscan.backends.ocr.shutil.which", return_value=None),
            mock.patch("openprintscan.backends.ocr.os.name", "nt"),
            mock.patch("openprintscan.backends.ocr.os.path.isfile", side_effect=lambda p: p == expected),
        ):
            self.assertEqual(ocr.find_tesseract(), expected)
            self.assertTrue(ocr.has_tesseract())
            self.assertEqual(wb.find_tesseract_windows(), expected)

    def test_imaging_find_ghostscript_windows_fallback(self) -> None:
        from unittest import mock
        from openprintscan.backends import imaging

        with (
            mock.patch("openprintscan.backends.imaging.shutil.which", side_effect=lambda n: r"C:\Program Files\gs\bin\gswin64c.exe" if n == "gswin64c" else None),
        ):
            self.assertEqual(imaging.find_ghostscript(), r"C:\Program Files\gs\bin\gswin64c.exe")
            self.assertTrue(imaging.has_ghostscript())

    def test_windows_error_messages_have_no_apt(self) -> None:
        from unittest import mock
        from openprintscan.backends import imaging, ocr, printers

        with (
            mock.patch("openprintscan.backends.imaging.os.name", "nt"),
            mock.patch("openprintscan.backends.printers.os.name", "nt"),
            mock.patch("openprintscan.backends.ocr.os.name", "nt"),
        ):
            self.assertNotIn("sudo apt", imaging.missing_ghostscript_message().lower())
            self.assertNotIn("sudo apt", printers._missing_poppler_message().lower())
            self.assertNotIn("sudo apt", ocr._missing_tesseract_message().lower())

    def test_printers_find_poppler_detects_installed_binary(self) -> None:
        from openprintscan.backends import printers

        found = printers.find_poppler()
        if found:
            self.assertTrue(printers.has_poppler())
            self.assertTrue(found.lower().endswith("pdftoppm.exe") or found.lower().endswith("pdftoppm"))

    def test_raster_compress_merge_split_and_page_set(self) -> None:
        import os
        import tempfile
        from PIL import Image, ImageDraw
        from openprintscan.backends import imaging, printers
        from windows import tool_panels as tp

        self.assertEqual(tp._parse_page_set("1-3, 5"), {1, 2, 3, 5})
        self.assertIsNone(tp._parse_page_set("all"))
        self.assertIsNone(tp._parse_page_set(""))

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "p1.png")
            p2 = os.path.join(tmp, "p2.png")
            for path, col in ((p1, (20, 90, 180)), (p2, (180, 60, 40))):
                im = Image.new("RGB", (500, 650), (255, 255, 255))
                d = ImageDraw.Draw(im)
                d.rectangle([40, 40, 460, 610], fill=col)
                im.save(path)
            src = os.path.join(tmp, "src.pdf")
            ok, msg = imaging.images_to_pdf([p1, p2], src, dpi=150)
            self.assertTrue(ok, msg)

            with Image.open(p1) as im:
                wm = imaging.add_watermark_to_image(im, "DRAFT", opacity=90, angle=45.0, color=(15, 98, 254), font_scale=1.2)
                self.assertEqual(wm.size, im.size)

            if printers.has_poppler():
                self.assertEqual(printers.get_pdf_page_count(src), 2)
                cmp_out = os.path.join(tmp, "cmp.pdf")
                ok_c, msg_c = imaging.compress_pdf_raster(src, cmp_out, dpi=96, jpeg_quality=50, grayscale=True)
                self.assertTrue(ok_c, msg_c)
                self.assertTrue(os.path.isfile(cmp_out))

                spl_out = os.path.join(tmp, "spl.pdf")
                ok_s, msg_s = imaging.split_pdf_raster(src, spl_out, 1, 1, dpi=96)
                self.assertTrue(ok_s, msg_s)
                self.assertEqual(printers.get_pdf_page_count(spl_out), 1)

                mrg_out = os.path.join(tmp, "mrg.pdf")
                ok_m, msg_m = imaging.merge_pdfs_raster([src, spl_out], mrg_out, dpi=96)
                self.assertTrue(ok_m, msg_m)
                self.assertEqual(printers.get_pdf_page_count(mrg_out), 3)


if __name__ == "__main__":
    unittest.main()
