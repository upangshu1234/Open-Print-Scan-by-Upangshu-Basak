"""CUPS printing, job queue, discovery, and document preview/conversion backend."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class PrinterInfo:
    name: str
    state: str = "unknown"
    status_message: str = ""
    uri: str = ""
    is_default: bool = False
    accepting: bool = True


@dataclass
class PrintJob:
    job_id: str
    printer: str
    owner: str
    size_bytes: str
    submitted: str


@dataclass
class SupplyLevel:
    name: str
    level: int        # 0..100, or -1 if unknown
    color_hex: str = "#5e5c64"
    marker_type: str = "ink"


@dataclass
class PrintOptions:
    printer: str
    copies: int = 1
    media: str = "A4"
    sides: str = "one-sided"  # one-sided | two-sided-long-edge | two-sided-short-edge
    color_mode: str = "color"  # color | gray
    page_ranges: str = ""
    fit_to_page: bool = True
    scale_mode: str = "fit"   # fit | actual | fill
    orientation: str = "auto"  # auto | portrait | landscape
    number_up: int = 1        # 1 | 2 | 4 | 6 | 9 | 16
    collate: bool = True
    reverse_order: bool = False
    quality: str = "normal"   # draft | normal | high
    page_set: str = "all"     # all | odd | even
    toner_saver: bool = False
    booklet: bool = False
    poster_grid: str = ""      # "" | "2x2" | "3x3"
    watermark_text: str = ""
    title: str = ""


@dataclass
class NetworkDevice:
    name: str
    service_type: str
    host: str = ""
    address: str = ""
    port: str = ""
    protocol: str = ""
    details: dict[str, str] = field(default_factory=dict)


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env={**os.environ, "LC_ALL": "C"},
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def _find_poppler_tool(tool_name: str) -> Optional[str]:
    """Locate a Poppler binary (`pdftoppm` / `pdfinfo`), preferring real Poppler over MiKTeX shims."""
    if os.name == "nt":
        exe = f"{tool_name}.exe"
        local = os.environ.get("LOCALAPPDATA", "")
        roots = [
            Path(local) / "Microsoft" / "WinGet" / "Packages" if local else None,
            Path(r"C:\Program Files"),
            Path(r"C:\Program Files (x86)"),
            Path(r"C:\poppler"),
            Path(r"C:\ProgramData\chocolatey\bin"),
        ]
        for root in roots:
            if not root or not root.is_dir():
                continue
            direct = root / exe
            if direct.is_file():
                return str(direct)
            pattern = "*Poppler*/**/bin/" + exe if "WinGet" in str(root) else "poppler*/**/bin/" + exe
            matches = sorted(root.glob(pattern), reverse=True)
            if matches:
                return str(matches[0])
    found = shutil.which(tool_name)
    if found and os.name == "nt" and "miktex" in found.lower():
        # MiKTeX wraps pdftoppm/pdfinfo with a database shim that can fail with permission errors.
        return found
    return found


def find_poppler() -> Optional[str]:
    return _find_poppler_tool("pdftoppm")


def find_pdfinfo() -> Optional[str]:
    return _find_poppler_tool("pdfinfo")


def get_pdf_page_count(pdf_path: str) -> Optional[int]:
    """Return page count using Poppler `pdfinfo`, or None if unavailable."""
    exe = find_pdfinfo()
    if not exe or not os.path.isfile(pdf_path):
        return None
    try:
        res = _run([exe, pdf_path], timeout=15)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if line.lower().startswith("pages:"):
                    val = line.split(":", 1)[1].strip()
                    if val.isdigit():
                        return int(val)
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _missing_poppler_message() -> str:
    if os.name == "nt":
        return "Poppler (pdftoppm.exe) is not installed. Run: winget install oschwartz10612.Poppler"
    return "Poppler (`pdftoppm`) is not installed. Run: sudo apt install poppler-utils"


def has_cups() -> bool:
    return shutil.which("lpstat") is not None and shutil.which("lp") is not None


def has_poppler() -> bool:
    return find_poppler() is not None


def has_libreoffice() -> bool:
    return shutil.which("libreoffice") is not None or shutil.which("soffice") is not None


def has_avahi() -> bool:
    return shutil.which("avahi-browse") is not None


def parse_lpstat_output(
    printers_out: str,
    devices_out: str = "",
    default_out: str = "",
) -> list[PrinterInfo]:
    """Parse outputs of `lpstat -p`, `lpstat -v`, and `lpstat -d`."""
    default_name = ""
    m_def = re.search(r"system default destination:\s*(.+)", default_out)
    if m_def:
        default_name = m_def.group(1).strip()

    uris: dict[str, str] = {}
    for line in devices_out.splitlines():
        m_uri = re.match(r"device for\s+(.+?):\s*(.+)", line.strip())
        if m_uri:
            uris[m_uri.group(1).strip()] = m_uri.group(2).strip()

    printers: dict[str, PrinterInfo] = {}
    for line in printers_out.splitlines():
        stripped = line.strip()
        m_p = re.match(r"printer\s+(\S+)\s+(is\s+idle|now\s+printing|disabled)(.*)", stripped)
        if m_p:
            name = m_p.group(1)
            raw_state = m_p.group(2)
            state = (
                "idle"
                if "idle" in raw_state
                else "printing"
                if "printing" in raw_state
                else "disabled"
            )
            rest = m_p.group(3).strip(" .")
            printers[name] = PrinterInfo(
                name=name,
                state=state,
                status_message=rest,
                uri=uris.get(name, ""),
                is_default=(name == default_name),
                accepting=(state != "disabled"),
            )

    for name, uri in uris.items():
        if name not in printers:
            printers[name] = PrinterInfo(
                name=name,
                state="unknown",
                uri=uri,
                is_default=(name == default_name),
            )

    result = list(printers.values())
    result.sort(key=lambda p: (not p.is_default, p.name.lower()))
    return result


def list_printers() -> list[PrinterInfo]:
    if not has_cups():
        return []
    try:
        p_out = _run(["lpstat", "-p"]).stdout
        v_out = _run(["lpstat", "-v"]).stdout
        d_out = _run(["lpstat", "-d"]).stdout
        return parse_lpstat_output(p_out, v_out, d_out)
    except (OSError, subprocess.SubprocessError):
        return []


def parse_lpstat_jobs(jobs_out: str) -> list[PrintJob]:
    """Parse output of `lpstat -o`."""
    jobs: list[PrintJob] = []
    for line in jobs_out.splitlines():
        line = line.strip()
        if not line:
            continue
        # Format: Printer-123  user  1024  Mon 01 Jan 2026 12:00:00 PM UTC
        parts = line.split(None, 3)
        if len(parts) < 3:
            continue
        job_id = parts[0]
        printer = job_id.rsplit("-", 1)[0] if "-" in job_id else job_id
        owner = parts[1]
        size = parts[2]
        submitted = parts[3] if len(parts) > 3 else ""
        jobs.append(PrintJob(job_id=job_id, printer=printer, owner=owner, size_bytes=size, submitted=submitted))
    return jobs


def list_jobs(printer: Optional[str] = None) -> list[PrintJob]:
    if not has_cups():
        return []
    cmd = ["lpstat", "-o"]
    if printer:
        cmd.append(printer)
    try:
        return parse_lpstat_jobs(_run(cmd).stdout)
    except (OSError, subprocess.SubprocessError):
        return []


def cancel_job(job_id: str) -> tuple[bool, str]:
    if shutil.which("cancel") is None:
        return False, "CUPS `cancel` command is not installed."
    if not job_id or job_id.startswith("-"):
        return False, "Invalid job ID."
    try:
        res = _run(["cancel", job_id])
        if res.returncode == 0:
            return True, f"Cancelled job {job_id}."
        return False, (res.stderr or res.stdout).strip() or f"Failed to cancel {job_id}."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def hold_job(job_id: str) -> tuple[bool, str]:
    if not has_cups() or not job_id or job_id.startswith("-"):
        return False, "Invalid job ID or CUPS unavailable."
    try:
        res = _run(["lp", "-i", job_id, "-H", "hold"])
        return (res.returncode == 0, f"Paused job {job_id}." if res.returncode == 0 else (res.stderr or res.stdout).strip() or "Failed to pause job.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def resume_job(job_id: str) -> tuple[bool, str]:
    if not has_cups() or not job_id or job_id.startswith("-"):
        return False, "Invalid job ID or CUPS unavailable."
    try:
        res = _run(["lp", "-i", job_id, "-H", "resume"])
        return (res.returncode == 0, f"Resumed job {job_id}." if res.returncode == 0 else (res.stderr or res.stdout).strip() or "Failed to resume job.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def restart_job(job_id: str) -> tuple[bool, str]:
    if not has_cups() or not job_id or job_id.startswith("-"):
        return False, "Invalid job ID or CUPS unavailable."
    try:
        res = _run(["lp", "-i", job_id, "-H", "restart"])
        return (res.returncode == 0, f"Restarted job {job_id}." if res.returncode == 0 else (res.stderr or res.stdout).strip() or "Failed to restart job.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def move_job(job_id: str, target_printer: str) -> tuple[bool, str]:
    if shutil.which("lpmove") is None:
        return False, "`lpmove` is not installed."
    if not job_id or not target_printer or job_id.startswith("-") or target_printer.startswith("-"):
        return False, "Invalid job ID or destination printer."
    try:
        res = _run(["lpmove", job_id, target_printer])
        return (res.returncode == 0, f"Moved {job_id} to {target_printer}." if res.returncode == 0 else (res.stderr or res.stdout).strip() or "Failed to move job.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def set_printer_enabled(printer_name: str, enabled: bool) -> tuple[bool, str]:
    cmd_name = "cupsenable" if enabled else "cupsdisable"
    if shutil.which(cmd_name) is None:
        return False, f"`{cmd_name}` is not installed."
    if not printer_name or printer_name.startswith("-"):
        return False, "Invalid printer name."
    try:
        res = _run([cmd_name, printer_name])
        action = "Resumed" if enabled else "Paused"
        return (res.returncode == 0, f"{action} printer {printer_name}." if res.returncode == 0 else (res.stderr or res.stdout).strip() or f"Failed to run {cmd_name}.")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def booklet_page_order(num_pages: int) -> list[tuple[int | None, int | None]]:
    """Compute saddle-stitch booklet 2-up spread pairs (1-indexed; None = blank)."""
    if num_pages <= 0:
        return []
    padded = ((num_pages + 3) // 4) * 4
    pairs: list[tuple[int | None, int | None]] = []
    left = padded
    right = 1
    while left > right:
        # Front side: (left, right); back side: (right+1, left-1)
        pairs.append((left if left <= num_pages else None, right if right <= num_pages else None))
        r2, l2 = right + 1, left - 1
        pairs.append((r2 if r2 <= num_pages else None, l2 if l2 <= num_pages else None))
        left -= 2
        right += 2
    return pairs


def has_ipptool() -> bool:
    return shutil.which("ipptool") is not None


def has_pdfinfo() -> bool:
    return find_pdfinfo() is not None


def build_lp_command(file_path: str, opts: PrintOptions) -> list[str]:
    cmd = ["lp"]
    if opts.printer:
        cmd.extend(["-d", opts.printer])
    cmd.extend(["-n", str(max(1, min(999, int(opts.copies))))])
    if opts.title:
        cmd.extend(["-t", opts.title])
    if opts.page_ranges.strip():
        cmd.extend(["-P", opts.page_ranges.strip()])
    if opts.media:
        cmd.extend(["-o", f"media={opts.media}"])
    if opts.sides in ("one-sided", "two-sided-long-edge", "two-sided-short-edge"):
        cmd.extend(["-o", f"sides={opts.sides}"])
    if opts.color_mode == "gray":
        cmd.extend(["-o", "print-color-mode=monochrome"])
    elif opts.color_mode == "color":
        cmd.extend(["-o", "print-color-mode=color"])
    if opts.scale_mode == "fit" or (opts.fit_to_page and opts.scale_mode != "actual"):
        cmd.extend(["-o", "fit-to-page"])
    elif opts.scale_mode == "fill":
        cmd.extend(["-o", "scaling=100"])
    if opts.orientation == "portrait":
        cmd.extend(["-o", "orientation-requested=3"])
    elif opts.orientation == "landscape":
        cmd.extend(["-o", "orientation-requested=4"])
    if opts.number_up in (2, 4, 6, 9, 16):
        cmd.extend(["-o", f"number-up={opts.number_up}"])
    cmd.extend(["-o", "Collate=true" if opts.collate else "Collate=false"])
    if opts.reverse_order:
        cmd.extend(["-o", "outputorder=reverse"])
    quality_map = {"draft": "3", "normal": "4", "high": "5"}
    eff_quality = "draft" if opts.toner_saver else opts.quality
    if eff_quality in quality_map:
        cmd.extend(["-o", f"print-quality={quality_map[eff_quality]}"])
    if opts.toner_saver:
        cmd.extend(["-o", "print-color-mode=monochrome"])
    if opts.page_set in ("odd", "even"):
        cmd.extend(["-o", f"page-set={opts.page_set}"])
    cmd.append("--")
    cmd.append(file_path)
    return cmd


def parse_ipp_supplies(text: str) -> list[SupplyLevel]:
    """Parse IPP marker-names / marker-levels / marker-colors / marker-types output."""
    def _extract_list(key: str) -> list[str]:
        m = re.search(rf"{key}\s*\([^)]+\)\s*=\s*(.+)", text)
        if not m:
            return []
        return [item.strip().strip('"') for item in m.group(1).split(",") if item.strip()]

    names = _extract_list("marker-names")
    levels = _extract_list("marker-levels")
    colors = _extract_list("marker-colors")
    types = _extract_list("marker-types")
    supplies: list[SupplyLevel] = []
    for i, name in enumerate(names):
        lvl = -1
        if i < len(levels):
            try:
                val = int(levels[i])
                lvl = max(-1, min(100, val))
            except ValueError:
                lvl = -1
        col = colors[i] if i < len(colors) and re.match(r"^#[0-9a-fA-F]{6}$", colors[i]) else ""
        if not col:
            low = name.lower()
            if "cyan" in low:
                col = "#00a8e8"
            elif "magenta" in low:
                col = "#d81b60"
            elif "yellow" in low:
                col = "#e5a50a"
            elif "black" in low or "toner" in low:
                col = "#241f31"
            else:
                col = "#1c71d8"
        mtype = types[i] if i < len(types) else "ink"
        supplies.append(SupplyLevel(name=name, level=lvl, color_hex=col, marker_type=mtype))
    return supplies


def get_printer_supplies(printer: PrinterInfo) -> list[SupplyLevel]:
    """Query live ink/toner supply levels via `ipptool` for IPP/IPPS printers."""
    if not has_ipptool() or not printer.uri:
        return []
    if not (printer.uri.startswith("ipp://") or printer.uri.startswith("ipps://")):
        return []
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".test", delete=False) as tf:
            tf.write(
                "{\n"
                "  OPERATION Get-Printer-Attributes\n"
                "  GROUP operation-attributes-tag\n"
                "  ATTR charset attributes-charset utf-8\n"
                "  ATTR language attributes-natural-language en\n"
                "  ATTR uri printer-uri $uri\n"
                "  ATTR keyword requested-attributes marker-names,marker-levels,marker-colors,marker-types\n"
                "}\n"
            )
            tmp_path = tf.name
        res = _run(["ipptool", "-tv", printer.uri, tmp_path], timeout=10)
        return parse_ipp_supplies(res.stdout)
    except (OSError, subprocess.SubprocessError):
        return []
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def generate_test_page(output_pdf: str, printer_name: str = "Default Printer") -> tuple[bool, str]:
    """Generate a crisp diagnostic printer alignment & color test page PDF."""
    from datetime import datetime
    from PIL import Image, ImageDraw, ImageFont

    w, h = 1240, 1754  # A4 @ 150 DPI
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 44)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = font_lg
        font_sm = font_lg

    # Border & alignment corners
    draw.rectangle([40, 40, w - 40, h - 40], outline="#1c71d8", width=4)
    draw.rectangle([60, 60, w - 60, h - 60], outline="#c0bfbc", width=2)
    draw.text((100, 100), "OpenPrintScan Test Page", fill="#1c71d8", font=font_lg)
    draw.text((100, 165), f"Printer: {printer_name}", fill="#241f31", font=font_md)
    draw.text((100, 200), f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", fill="#5e5c64", font=font_md)
    draw.text((100, 235), "Made by Upangshu Basak  •  Open-source Linux Print & Scan Suite", fill="#5e5c64", font=font_sm)

    # Color test bars (CMYK-inspired + RGB)
    draw.text((100, 310), "Color Calibration Bars", fill="#241f31", font=font_md)
    swatches = [
        ("#00a8e8", "Cyan"),
        ("#d81b60", "Magenta"),
        ("#f5c211", "Yellow"),
        ("#241f31", "Black"),
        ("#e01b24", "Red"),
        ("#26a269", "Green"),
        ("#1c71d8", "Blue"),
    ]
    bw = (w - 200) // len(swatches)
    for i, (col, label) in enumerate(swatches):
        x0 = 100 + i * bw
        draw.rectangle([x0, 355, x0 + bw - 12, 470], fill=col, outline="#deddda", width=1)
        draw.text((x0 + 8, 480), label, fill="#241f31", font=font_sm)

    # Grayscale ramp
    draw.text((100, 540), "Grayscale Gradient Steps", fill="#241f31", font=font_md)
    steps = 11
    sw = (w - 200) // steps
    for i in range(steps):
        v = int(255 * i / (steps - 1))
        x0 = 100 + i * sw
        draw.rectangle([x0, 585, x0 + sw - 4, 675], fill=(v, v, v), outline="#c0bfbc")
        draw.text((x0 + 8, 684), f"{int(100 * (steps - 1 - i) / (steps - 1))}%", fill="#5e5c64", font=font_sm)

    # Fine line / alignment grid
    draw.text((100, 745), "Alignment & Fine Line Grid", fill="#241f31", font=font_md)
    gx0, gy0, gx1, gy1 = 100, 790, w - 100, 1290
    draw.rectangle([gx0, gy0, gx1, gy1], outline="#241f31", width=2)
    for x in range(gx0 + 50, gx1, 50):
        draw.line([(x, gy0), (x, gy1)], fill="#deddda", width=1)
    for y in range(gy0 + 50, gy1, 50):
        draw.line([(gx0, y), (gx1, y)], fill="#deddda", width=1)
    draw.line([(gx0, gy0), (gx1, gy1)], fill="#1c71d8", width=2)
    draw.line([(gx1, gy0), (gx0, gy1)], fill="#26a269", width=2)
    draw.ellipse([w // 2 - 140, 900, w // 2 + 140, 1180], outline="#241f31", width=3)

    # Sharpness text block
    draw.text((100, 1340), "Text Sharpness Check", fill="#241f31", font=font_md)
    draw.text((100, 1385), "The quick brown fox jumps over the lazy dog. 0123456789 !@#$%^&*()", fill="#000000", font=font_md)
    draw.text((100, 1425), "Small text: The quick brown fox jumps over the lazy dog. 0123456789", fill="#000000", font=font_sm)

    # Bottom footer
    draw.line([(100, 1600), (w - 100, 1600)], fill="#deddda", width=2)
    draw.text((100, 1620), "Margins OK if the outer blue border is visible on all 4 sides.", fill="#5e5c64", font=font_sm)

    img.save(output_pdf, "PDF", resolution=150.0)
    return True, output_pdf


OFFICE_EXTENSIONS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf"}


def convert_office_to_pdf(input_path: str, out_dir: str) -> tuple[Optional[str], str]:
    """Convert an Office document to PDF via headless LibreOffice when available."""
    soffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not soffice:
        return None, "LibreOffice is not installed. Install `libreoffice` to print/convert Office documents."
    try:
        res = _run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", out_dir, input_path],
            timeout=90,
        )
        if res.returncode != 0:
            return None, (res.stderr or res.stdout).strip() or "LibreOffice conversion failed."
        pdf_path = os.path.join(out_dir, f"{Path(input_path).stem}.pdf")
        if os.path.isfile(pdf_path):
            return pdf_path, ""
        return None, "LibreOffice did not produce a PDF file."
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def print_file(file_path: str, opts: PrintOptions) -> tuple[bool, str]:
    """Print a file via CUPS, converting Office documents through LibreOffice if needed."""
    if not has_cups():
        return False, "CUPS printing (`lp`) is not installed. Install `cups-client`."
    if not os.path.isfile(file_path):
        return False, f"File not found: {file_path}"

    tmp_dir: Optional[str] = None
    target_path = file_path
    try:
        ext = Path(file_path).suffix.lower()
        if ext in OFFICE_EXTENSIONS:
            tmp_dir = tempfile.mkdtemp(prefix="ops_print_")
            converted, err = convert_office_to_pdf(file_path, tmp_dir)
            if not converted:
                return False, err
            target_path = converted

        if opts.booklet and target_path.lower().endswith(".pdf"):
            from openprintscan.backends import pdf_tools
            if tmp_dir is None:
                tmp_dir = tempfile.mkdtemp(prefix="ops_print_")
            bk_out = os.path.join(tmp_dir, "booklet.pdf")
            ok_bk, err_bk = pdf_tools.make_booklet_pdf(target_path, bk_out)
            if not ok_bk:
                return False, err_bk
            target_path = bk_out
        elif opts.poster_grid:
            from openprintscan.backends import pdf_tools
            if tmp_dir is None:
                tmp_dir = tempfile.mkdtemp(prefix="ops_print_")
            po_out = os.path.join(tmp_dir, "poster.pdf")
            ok_po, err_po = pdf_tools.make_poster_pdf(target_path, po_out, grid=opts.poster_grid)
            if not ok_po:
                return False, err_po
            target_path = po_out

        if opts.watermark_text.strip():
            from openprintscan.backends import imaging
            if tmp_dir is None:
                tmp_dir = tempfile.mkdtemp(prefix="ops_print_")
            wm_out = os.path.join(tmp_dir, "watermarked.pdf")
            if ext == ".pdf" or target_path.lower().endswith(".pdf"):
                ok_wm, _ = imaging.watermark_pdf(target_path, wm_out, opts.watermark_text.strip())
                if ok_wm:
                    target_path = wm_out
            else:
                ok_wm, _ = imaging.watermark_image_to_pdf(target_path, wm_out, opts.watermark_text.strip())
                if ok_wm:
                    target_path = wm_out

        cmd = build_lp_command(target_path, opts)
        res = _run(cmd, timeout=60)
        if res.returncode == 0:
            msg = res.stdout.strip() or f"Submitted '{os.path.basename(file_path)}' to {opts.printer or 'default printer'}."
            return True, msg
        return False, (res.stderr or res.stdout).strip() or "CUPS rejected the print job."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def render_pdf_page_preview(pdf_path: str, page: int = 1, dpi: int = 120) -> Optional[str]:
    """Render a single PDF page to a temporary PNG using Poppler `pdftoppm`."""
    exe = find_poppler()
    if not exe or not os.path.isfile(pdf_path):
        return None
    tmp_dir = tempfile.mkdtemp(prefix="ops_preview_")
    prefix = os.path.join(tmp_dir, "page")
    try:
        res = _run(
            [exe, "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile", pdf_path, prefix],
            timeout=30,
        )
        out_png = f"{prefix}.png"
        if res.returncode == 0 and os.path.isfile(out_png):
            return out_png
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return None
    except (OSError, subprocess.SubprocessError):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return None


def pdf_to_png_pages(pdf_path: str, out_dir: str, dpi: int = 150) -> tuple[list[str], str]:
    """Render all PDF pages to PNG files in out_dir via `pdftoppm`."""
    exe = find_poppler()
    if not exe:
        return [], _missing_poppler_message()
    if not os.path.isfile(pdf_path):
        return [], f"File not found: {pdf_path}"
    os.makedirs(out_dir, exist_ok=True)
    prefix = os.path.join(out_dir, Path(pdf_path).stem)
    try:
        res = _run([exe, "-png", "-r", str(dpi), pdf_path, prefix], timeout=120)
        if res.returncode != 0:
            return [], (res.stderr or res.stdout).strip() or "Failed to render PDF pages."
        pages = sorted(
            str(p) for p in Path(out_dir).glob(f"{Path(pdf_path).stem}-*.png")
        )
        return pages, ""
    except (OSError, subprocess.SubprocessError) as exc:
        return [], str(exc)


def discover_network_devices(timeout: int = 6) -> list[NetworkDevice]:
    """Discover IPP/IPPS printers and eSCL/AirScan scanners via Avahi mDNS."""
    if not has_avahi():
        return []
    services = [
        ("_ipp._tcp", "IPP Printer"),
        ("_ipps._tcp", "IPPS Printer (TLS)"),
        ("_uscan._tcp", "eSCL / AirScan Scanner"),
        ("_uscans._tcp", "eSCL / AirScan Scanner (TLS)"),
    ]
    found: list[NetworkDevice] = []
    seen: set[tuple[str, str, str]] = set()
    for svc, label in services:
        try:
            res = _run(["avahi-browse", "-r", "-p", "-t", svc], timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in res.stdout.splitlines():
            if not line.startswith("="):
                continue
            parts = line.split(";")
            if len(parts) < 9:
                continue
            name = parts[3].replace("\\032", " ")
            host = parts[6]
            addr = parts[7]
            port = parts[8]
            key = (name, svc, addr)
            if key in seen:
                continue
            seen.add(key)
            found.append(
                NetworkDevice(
                    name=name,
                    service_type=label,
                    host=host,
                    address=addr,
                    port=port,
                    protocol=svc,
                )
            )
    found.sort(key=lambda d: (d.service_type, d.name.lower()))
    return found
