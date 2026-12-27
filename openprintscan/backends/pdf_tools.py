"""Advanced PDF security, archival PDF/A, booklet, poster, perspective, and barcode-batch tools.

Made by Upangshu Basak.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

from openprintscan.backends import imaging, printers


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def has_zbar() -> bool:
    return shutil.which("zbarimg") is not None


def _render_all_pages(pdf_path: str, out_dir: str, dpi: int = 150) -> tuple[list[str], str]:
    pdftoppm = printers.find_poppler()
    if not pdftoppm:
        return [], printers._missing_poppler_message()
    if not os.path.isfile(pdf_path):
        return [], f"File not found: {pdf_path}"
    prefix = os.path.join(out_dir, "pg")
    res = subprocess.run(
        [pdftoppm, "-png", "-r", str(dpi), pdf_path, prefix],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if res.returncode != 0:
        return [], (res.stderr or res.stdout).strip() or "Failed to render PDF pages."
    pages = sorted(str(p) for p in Path(out_dir).glob("pg-*.png"))
    return (pages, "") if pages else ([], "PDF contains no renderable pages.")


def make_booklet_pdf(input_pdf: str, output_pdf: str, dpi: int = 150) -> tuple[bool, str]:
    """Arrange pages into saddle-stitch 2-up landscape booklet spreads."""
    with tempfile.TemporaryDirectory(prefix="ops_booklet_") as tmp:
        pages, err = _render_all_pages(input_pdf, tmp, dpi=dpi)
        if err:
            return False, err
        pairs = printers.booklet_page_order(len(pages))
        with Image.open(pages[0]) as sample:
            pw, ph = sample.size
        margin = 24
        spread_w = pw * 2 + margin * 3
        spread_h = ph + margin * 2
        spreads: list[Image.Image] = []
        for left_i, right_i in pairs:
            canvas = Image.new("RGB", (spread_w, spread_h), (255, 255, 255))
            if left_i is not None and 1 <= left_i <= len(pages):
                with Image.open(pages[left_i - 1]) as im:
                    canvas.paste(im.convert("RGB"), (margin, margin))
            if right_i is not None and 1 <= right_i <= len(pages):
                with Image.open(pages[right_i - 1]) as im:
                    canvas.paste(im.convert("RGB"), (pw + margin * 2, margin))
            # Subtle center fold guideline
            draw = ImageDraw.Draw(canvas)
            cx = spread_w // 2
            for y in range(10, spread_h - 10, 20):
                draw.line([(cx, y), (cx, y + 10)], fill="#d0d5dd", width=1)
            spreads.append(canvas)
        if not spreads:
            return False, "No spreads generated."
        try:
            spreads[0].save(output_pdf, "PDF", resolution=float(dpi), save_all=True, append_images=spreads[1:])
            return True, f"Created booklet ({len(spreads)} spread(s)) at {output_pdf}"
        finally:
            for s in spreads:
                s.close()


def make_poster_pdf(input_pdf: str, output_pdf: str, grid: str = "2x2", page: int = 1, dpi: int = 150) -> tuple[bool, str]:
    """Tile a single PDF page or image across a `cols x rows` poster (e.g. 2x2 or 3x3)."""
    try:
        cols_s, rows_s = grid.lower().split("x", 1)
        cols = max(1, min(6, int(cols_s)))
        rows = max(1, min(6, int(rows_s)))
    except ValueError:
        return False, "Invalid poster grid. Use format like 2x2 or 3x3."

    with tempfile.TemporaryDirectory(prefix="ops_poster_") as tmp:
        src_img_path = input_pdf
        if input_pdf.lower().endswith(".pdf"):
            png = printers.render_pdf_page_preview(input_pdf, page=page, dpi=dpi)
            if not png:
                return False, "Failed to render PDF page for poster tiling."
            src_img_path = png
        if not os.path.isfile(src_img_path):
            return False, f"File not found: {input_pdf}"

        with Image.open(src_img_path) as raw:
            base = ImageOps.exif_transpose(raw).convert("RGB")
            tw = base.width // cols
            th = base.height // rows
            tiles: list[Image.Image] = []
            margin = 36
            for r in range(rows):
                for c in range(cols):
                    crop = base.crop((c * tw, r * th, (c + 1) * tw if c < cols - 1 else base.width, (r + 1) * th if r < rows - 1 else base.height))
                    sheet = Image.new("RGB", (tw + margin * 2, th + margin * 2), (255, 255, 255))
                    sheet.paste(crop, (margin, margin))
                    draw = ImageDraw.Draw(sheet)
                    draw.rectangle([margin - 2, margin - 2, margin + crop.width + 2, margin + crop.height + 2], outline="#b0b7c3", width=2)
                    draw.text((margin, 10), f"Poster Tile R{r + 1} C{c + 1} ({cols}x{rows})", fill="#5e5c64")
                    tiles.append(sheet)
        try:
            tiles[0].save(output_pdf, "PDF", resolution=float(dpi), save_all=True, append_images=tiles[1:])
            return True, f"Created {cols}x{rows} poster ({len(tiles)} sheets) at {output_pdf}"
        finally:
            for t in tiles:
                t.close()


def convert_to_pdfa(input_pdf: str, output_pdf: str, timeout: int = 180) -> tuple[bool, str]:
    """Convert a PDF to archival PDF/A-2b format using Ghostscript."""
    gs_exe = imaging.find_ghostscript()
    if not gs_exe:
        return False, imaging.missing_ghostscript_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    cmd = [
        gs_exe,
        "-dPDFA=2",
        "-dBATCH",
        "-dNOPAUSE",
        "-dQUIET",
        "-sColorConversionStrategy=RGB",
        "-sDEVICE=pdfwrite",
        "-dPDFACompatibilityPolicy=1",
        f"-sOutputFile={output_pdf}",
        input_pdf,
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode == 0 and os.path.isfile(output_pdf):
            return True, f"Exported archival PDF/A-2b: {output_pdf}"
        return False, (res.stderr or res.stdout).strip() or "PDF/A conversion failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def encrypt_pdf(
    input_pdf: str,
    output_pdf: str,
    user_password: str,
    owner_password: str = "",
    allow_print: bool = True,
    timeout: int = 120,
) -> tuple[bool, str]:
    """Password-protect a PDF using Ghostscript 128-bit RC4 encryption."""
    gs_exe = imaging.find_ghostscript()
    if not gs_exe:
        return False, imaging.missing_ghostscript_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    if not user_password:
        return False, "Please enter a password to protect the PDF."
    owner = owner_password or user_password
    # Ghostscript Permissions bitmask (-dPermissions=-4 allows print+copy, -3904 restricts)
    perms = "-4" if allow_print else "-3904"
    cmd = [
        gs_exe,
        "-q",
        "-dNOPAUSE",
        "-dBATCH",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.4",
        "-dEncryptionR=3",
        "-dKeyLength=128",
        f"-dPermissions={perms}",
        f"-sOwnerPassword={owner}",
        f"-sUserPassword={user_password}",
        f"-sOutputFile={output_pdf}",
        input_pdf,
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode == 0 and os.path.isfile(output_pdf):
            return True, f"Encrypted PDF saved to {output_pdf}"
        return False, (res.stderr or res.stdout).strip() or "PDF encryption failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def redact_pdf_regions(
    input_pdf: str,
    output_pdf: str,
    regions: list[tuple[float, float, float, float]],
    target_page: int = 0,  # 0 = all pages, else 1-indexed
    dpi: int = 180,
) -> tuple[bool, str]:
    """TRUE redaction: rasterizes pages and permanently blacks out normalized (x0,y0,x1,y1) boxes.

    Destroys both visible pixels and any underlying hidden text layer.
    """
    if not regions:
        return False, "Specify at least one redaction box (x0,y0,x1,y1 in 0..1)."
    with tempfile.TemporaryDirectory(prefix="ops_redact_") as tmp:
        pages, err = _render_all_pages(input_pdf, tmp, dpi=dpi)
        if err:
            return False, err
        out_paths: list[str] = []
        for idx, p in enumerate(pages, start=1):
            with Image.open(p) as raw:
                im = raw.convert("RGB")
                if target_page == 0 or target_page == idx:
                    draw = ImageDraw.Draw(im)
                    for x0, y0, x1, y1 in regions:
                        rx0 = int(max(0.0, min(1.0, x0)) * im.width)
                        ry0 = int(max(0.0, min(1.0, y0)) * im.height)
                        rx1 = int(max(0.0, min(1.0, x1)) * im.width)
                        ry1 = int(max(0.0, min(1.0, y1)) * im.height)
                        draw.rectangle([min(rx0, rx1), min(ry0, ry1), max(rx0, rx1), max(ry0, ry1)], fill=(0, 0, 0))
                dst = os.path.join(tmp, f"red_{idx:04d}.png")
                im.save(dst)
                out_paths.append(dst)
        ok, msg = imaging.images_to_pdf(out_paths, output_pdf, dpi=dpi)
        if ok:
            return True, f"Permanently redacted {len(out_paths)} page(s) (hidden text removed) → {output_pdf}"
        return False, msg


def _solve_perspective_coeffs(
    src_pts: list[tuple[float, float]],
    dst_pts: list[tuple[float, float]],
) -> list[float]:
    """Solve 8-parameter perspective transform via Gaussian elimination (no numpy needed)."""
    matrix: list[list[float]] = []
    for (x, y), (u, v) in zip(dst_pts, src_pts):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    n = 8
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(matrix[r][i]))
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        div = matrix[i][i] or 1e-12
        matrix[i] = [val / div for val in matrix[i]]
        for r in range(n):
            if r != i:
                factor = matrix[r][i]
                matrix[r] = [matrix[r][c] - factor * matrix[i][c] for c in range(n + 1)]
    return [matrix[i][n] for i in range(n)]


def perspective_correct_image(
    img: Image.Image,
    corners: list[tuple[float, float]] | None = None,
) -> Image.Image:
    """Correct perspective using explicit 4 corners (TL, TR, BR, BL) or auto border crop."""
    rgb = ImageOps.exif_transpose(img).convert("RGB")
    if not corners or len(corners) != 4:
        # Automatic fallback: trim background borders then straighten small tilt.
        trimmed = imaging.auto_trim_borders(rgb, fuzz=24)
        return imaging.deskew_image(trimmed)
    tl, tr, br, bl = corners
    out_w = int(max(((tr[0] - tl[0]) ** 2 + (tr[1] - tl[1]) ** 2) ** 0.5, ((br[0] - bl[0]) ** 2 + (br[1] - bl[1]) ** 2) ** 0.5))
    out_h = int(max(((bl[0] - tl[0]) ** 2 + (bl[1] - tl[1]) ** 2) ** 0.5, ((br[0] - tr[0]) ** 2 + (br[1] - tr[1]) ** 2) ** 0.5))
    out_w = max(64, out_w)
    out_h = max(64, out_h)
    dst_pts = [(0.0, 0.0), (float(out_w), 0.0), (float(out_w), float(out_h)), (0.0, float(out_h))]
    coeffs = _solve_perspective_coeffs(corners, dst_pts)
    return rgb.transform((out_w, out_h), Image.Transform.PERSPECTIVE, coeffs, resample=Image.Resampling.BICUBIC)


def detect_barcode_separator(image_path: str) -> str:
    """Return barcode/QR text via `zbarimg` if installed, or empty string."""
    if not has_zbar() or not os.path.isfile(image_path):
        return ""
    try:
        res = subprocess.run(
            ["zbarimg", "--quiet", "--raw", image_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return res.stdout.strip().splitlines()[0] if res.returncode == 0 and res.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def split_batch_by_separators(
    image_paths: list[str],
    out_dir: str,
    prefix: str = "batch",
    dpi: int = 300,
) -> tuple[list[str], str]:
    """Split a scanned page batch into multiple PDFs using QR/barcode separator sheets (or blank pages)."""
    if not image_paths:
        return [], "No pages supplied."
    os.makedirs(out_dir, exist_ok=True)
    groups: list[tuple[str, list[str]]] = []
    cur_label = "part"
    cur_pages: list[str] = []
    use_zbar = has_zbar()
    for p in image_paths:
        code = detect_barcode_separator(p) if use_zbar else ""
        is_sep = bool(code) or (not use_zbar and imaging.is_blank_page(p))
        if is_sep:
            if cur_pages:
                groups.append((cur_label, cur_pages))
                cur_pages = []
            cur_label = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in code)[:24] or "part"
            continue
        cur_pages.append(p)
    if cur_pages:
        groups.append((cur_label, cur_pages))
    if not groups:
        return [], "No content pages remained after removing separator sheets."
    outputs: list[str] = []
    for idx, (label, pages) in enumerate(groups, start=1):
        out_pdf = os.path.join(out_dir, f"{prefix}_{idx:03d}_{label}.pdf")
        ok, _ = imaging.images_to_pdf(pages, out_pdf, dpi=dpi)
        if ok:
            outputs.append(out_pdf)
    method = "barcode/QR separators" if use_zbar else "blank separator pages (install zbar-tools for barcodes)"
    return outputs, f"Split into {len(outputs)} PDF(s) using {method}."


def render_live_print_preview(
    file_path: str,
    out_png: str,
    page: int = 1,
    grayscale: bool = False,
    toner_saver: bool = False,
    watermark_text: str = "",
    dpi: int = 110,
) -> str | None:
    """Render a WYSIWYG print preview with live grayscale, toner-saver, and watermark overlay."""
    src_img_path = file_path
    if file_path.lower().endswith(".pdf"):
        rendered = printers.render_pdf_page_preview(file_path, page=page, dpi=dpi)
        if not rendered:
            return None
        src_img_path = rendered
    if not os.path.isfile(src_img_path):
        return None
    try:
        with Image.open(src_img_path) as raw:
            im = ImageOps.exif_transpose(raw).convert("RGB")
            if watermark_text.strip():
                im = imaging.add_watermark_to_image(im, watermark_text.strip())
            if grayscale or toner_saver:
                im = im.convert("L").convert("RGB")
            if toner_saver:
                # Lighter toner-saver preview simulation
                bg = Image.new("RGB", im.size, (255, 255, 255))
                im = Image.blend(im, bg, alpha=0.35)
            im.save(out_png)
        return out_png
    except OSError:
        return None
