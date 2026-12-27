"""CLI / desktop entry point for OpenPrintScan 2.0 (Made by Upangshu Basak)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from openprintscan import APP_CREDIT, APP_DESCRIPTION, APP_NAME, APP_VERSION
from openprintscan.backends import (
    diagnostics,
    imaging,
    ocr,
    pdf_tools,
    printers,
    scanners,
    watcher,
    workflows,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openprintscan",
        description=APP_DESCRIPTION,
        epilog=APP_CREDIT,
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION} ({APP_CREDIT})")
    parser.add_argument(
        "--check-capabilities",
        action="store_true",
        help="Print detected Linux backend capabilities as JSON and exit.",
    )
    sub = parser.add_subparsers(dest="command")

    # devices
    p_dev = sub.add_parser("devices", help="List detected CUPS printers and SANE scanners.")
    p_dev.add_argument("--json", action="store_true", dest="as_json")

    # diagnostics
    sub.add_parser("diagnostics", help="Print a privacy-safe diagnostic report (paths stripped).")

    # print
    p_prn = sub.add_parser("print", help="Print a document via CUPS.")
    p_prn.add_argument("file", help="Path to PDF, image, text, or Office document.")
    p_prn.add_argument("-d", "--printer", default="", help="Target CUPS printer name.")
    p_prn.add_argument("-n", "--copies", type=int, default=1)
    p_prn.add_argument("--pages-per-sheet", type=int, default=1, choices=[1, 2, 4, 6, 9, 16])
    p_prn.add_argument("--duplex", default="one-sided", choices=["one-sided", "two-sided-long-edge", "two-sided-short-edge"])
    p_prn.add_argument("--gray", action="store_true")
    p_prn.add_argument("--toner-saver", action="store_true")
    p_prn.add_argument("--booklet", action="store_true", help="Arrange pages as a saddle-stitch booklet.")
    p_prn.add_argument("--poster", default="", help="Tile page across a grid such as 2x2 or 3x3.")
    p_prn.add_argument("--watermark", default="")

    # scan
    p_scn = sub.add_parser("scan", help="Scan a page using a profile (document, receipt, photo, book).")
    p_scn.add_argument("--profile", default="document", choices=sorted(workflows.SCAN_PROFILES.keys()))
    p_scn.add_argument("--device", default="", help="SANE device URI (defaults to first real scanner).")
    p_scn.add_argument("-o", "--output", required=True, help="Destination PDF or PNG path.")
    p_scn.add_argument("--ocr", action="store_true", help="Make PDF searchable with Tesseract OCR.")
    p_scn.add_argument("--pdfa", action="store_true", help="Export archival PDF/A-2b.")
    p_scn.add_argument("--lang", default="eng", help="OCR language(s), e.g. eng or eng+deu.")

    # pdf tools
    p_pdf = sub.add_parser("pdf", help="PDF operations: compress, merge, split, pdfa, encrypt, watermark, redact.")
    pdf_sub = p_pdf.add_subparsers(dest="pdf_cmd", required=True)

    pc = pdf_sub.add_parser("compress")
    pc.add_argument("input")
    pc.add_argument("-o", "--output", required=True)
    pc.add_argument("--preset", default="ebook", choices=["screen", "ebook", "printer", "prepress"])

    pm = pdf_sub.add_parser("merge")
    pm.add_argument("inputs", nargs="+")
    pm.add_argument("-o", "--output", required=True)

    ps = pdf_sub.add_parser("split")
    ps.add_argument("input")
    ps.add_argument("--pages", required=True, help="Range like 1-3")
    ps.add_argument("-o", "--output", required=True)

    pa = pdf_sub.add_parser("pdfa")
    pa.add_argument("input")
    pa.add_argument("-o", "--output", required=True)

    pe = pdf_sub.add_parser("encrypt")
    pe.add_argument("input")
    pe.add_argument("-o", "--output", required=True)
    pe.add_argument("--password", required=True)

    pw = pdf_sub.add_parser("watermark")
    pw.add_argument("input")
    pw.add_argument("-o", "--output", required=True)
    pw.add_argument("--text", required=True)

    pr = pdf_sub.add_parser("redact")
    pr.add_argument("input")
    pr.add_argument("-o", "--output", required=True)
    pr.add_argument("--box", action="append", required=True, help="Normalized x0,y0,x1,y1 (0..1)")
    pr.add_argument("--page", type=int, default=0, help="0 = all pages, else 1-indexed page number")

    # watch
    p_wt = sub.add_parser("watch", help="Watch a folder and auto-process incoming PDFs/images.")
    p_wt.add_argument("folder")
    p_wt.add_argument("--out", required=True, help="Output folder for processed PDFs.")
    p_wt.add_argument("--ocr", action="store_true")
    p_wt.add_argument("--pdfa", action="store_true")
    p_wt.add_argument("--lang", default="eng")
    p_wt.add_argument("--once", action="store_true", help="Process current files once and exit.")

    # install-context-menu
    p_ctx = sub.add_parser("install-context-menu", help="Install Nautilus right-click 'Print with OpenPrintScan'.")
    p_ctx.add_argument("--remove", action="store_true")

    args = parser.parse_args(argv)

    if args.check_capabilities:
        caps = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "author": APP_CREDIT,
            "cups": printers.has_cups(),
            "sane": scanners.has_sane(),
            "tesseract": ocr.has_tesseract(),
            "poppler": printers.has_poppler(),
            "ghostscript": imaging.has_ghostscript(),
            "ipptool": printers.has_ipptool(),
            "libreoffice": printers.has_libreoffice(),
            "avahi": printers.has_avahi(),
            "zbar": pdf_tools.has_zbar(),
        }
        print(json.dumps(caps, indent=2))
        return 0

    if args.command == "devices":
        ps_list = printers.list_printers()
        ss_list, _ = scanners.list_scanners()
        if args.as_json:
            print(json.dumps({
                "printers": [p.__dict__ for p in ps_list],
                "scanners": [s.__dict__ for s in ss_list],
                "scanner_summary": scanners.format_scanner_count(ss_list),
            }, indent=2))
        else:
            print(f"Printers ({len(ps_list)}):")
            for p in ps_list:
                print(f"  - {p.name} ({p.state}){' [default]' if p.is_default else ''} {p.uri}")
            print(f"Scanners: {scanners.format_scanner_count(ss_list)}")
            for s in ss_list:
                tag = " [virtual test device]" if s.is_virtual else ""
                print(f"  - {s.description}{tag} ({s.device})")
        return 0

    if args.command == "diagnostics":
        print(diagnostics.build_diagnostic_report(printers.list_printers(), scanners.list_scanners()[0], len(printers.list_jobs())))
        return 0

    if args.command == "print":
        opts = printers.PrintOptions(
            printer=args.printer,
            copies=args.copies,
            number_up=args.pages_per_sheet,
            sides=args.duplex,
            color_mode="gray" if args.gray else "color",
            toner_saver=args.toner_saver,
            booklet=args.booklet,
            poster_grid=args.poster,
            watermark_text=args.watermark,
            title=os.path.basename(args.file),
        )
        ok, msg = printers.print_file(args.file, opts)
        print(msg)
        return 0 if ok else 1

    if args.command == "scan":
        prof = workflows.SCAN_PROFILES[args.profile]
        dev = args.device
        if not dev:
            ss, err = scanners.list_scanners()
            real_s, _ = scanners.split_real_and_virtual_scanners(ss)
            if not real_s:
                print(err or "No real scanner found. Pass --device explicitly to use a virtual test device.", file=sys.stderr)
                return 1
            dev = real_s[0].device
        with tempfile.TemporaryDirectory(prefix="ops_cli_scan_") as tmp:
            png = os.path.join(tmp, "page.png")
            s_opts = scanners.ScanOptions(
                device=dev,
                resolution=int(prof["resolution"]),  # type: ignore[arg-type]
                mode=str(prof["mode"]),
            )
            ok, msg = scanners.scan_page(s_opts, png)
            if not ok:
                print(msg, file=sys.stderr)
                return 1
            if prof["auto_trim"] or prof["deskew"]:
                imaging.process_image_file(
                    png, png, imaging.ImageAdjustments(auto_trim=bool(prof["auto_trim"]), deskew=bool(prof["deskew"]))
                )
            if args.output.lower().endswith(".png"):
                imaging.process_image_file(png, args.output, imaging.ImageAdjustments())
                print(f"Saved {args.output}")
                return 0
            if args.ocr:
                ok_o, msg_o = ocr.ocr_images_to_searchable_pdf([png], args.output, lang=args.lang)
                if not ok_o:
                    print(msg_o, file=sys.stderr)
                    return 1
            else:
                ok_p, msg_p = imaging.images_to_pdf([png], args.output, dpi=s_opts.resolution)
                if not ok_p:
                    print(msg_p, file=sys.stderr)
                    return 1
            if args.pdfa:
                tmp_a = args.output + ".pdfa.pdf"
                if pdf_tools.convert_to_pdfa(args.output, tmp_a)[0]:
                    os.replace(tmp_a, args.output)
            elif prof["compress"] and imaging.has_ghostscript():
                comp = args.output + ".tmp.pdf"
                if imaging.compress_pdf(args.output, comp, preset="ebook")[0]:
                    os.replace(comp, args.output)
            print(f"Saved {args.output}")
            return 0

    if args.command == "pdf":
        c = args.pdf_cmd
        if c == "compress":
            ok, msg = imaging.compress_pdf(args.input, args.output, preset=args.preset)
        elif c == "merge":
            ok, msg = imaging.merge_pdfs(args.inputs, args.output)
        elif c == "split":
            parts = args.pages.split("-", 1)
            fp, lp = int(parts[0]), int(parts[1] if len(parts) > 1 else parts[0])
            ok, msg = imaging.split_pdf(args.input, args.output, fp, lp)
        elif c == "pdfa":
            ok, msg = pdf_tools.convert_to_pdfa(args.input, args.output)
        elif c == "encrypt":
            ok, msg = pdf_tools.encrypt_pdf(args.input, args.output, args.password)
        elif c == "watermark":
            ok, msg = imaging.watermark_pdf(args.input, args.output, args.text)
        elif c == "redact":
            boxes = [tuple(float(v) for v in b.split(",")) for b in args.box]
            ok, msg = pdf_tools.redact_pdf_regions(args.input, args.output, boxes, target_page=args.page)  # type: ignore[arg-type]
        else:
            ok, msg = False, "Unknown PDF subcommand."
        print(msg)
        return 0 if ok else 1

    if args.command == "watch":
        cfg = watcher.WatchConfig(
            watch_dir=args.folder,
            output_dir=args.out,
            run_ocr=args.ocr,
            ocr_lang=args.lang,
            pdfa=args.pdfa,
        )
        if args.once:
            res = watcher.scan_once(cfg, set())
            for _, ok, msg in res:
                print(msg)
            return 0 if all(ok for _, ok, _ in res) else 1
        print(f"Watching {cfg.watch_dir} → {cfg.output_dir} (Ctrl+C to stop)")
        try:
            watcher.watch_loop(cfg, on_event=lambda _f, _ok, m: print(m, flush=True))
        except KeyboardInterrupt:
            pass
        return 0

    if args.command == "install-context-menu":
        ok, msg = watcher.remove_nautilus_script() if args.remove else watcher.install_nautilus_script()
        print(msg)
        return 0 if ok else 1

    from openprintscan.ui.app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())
