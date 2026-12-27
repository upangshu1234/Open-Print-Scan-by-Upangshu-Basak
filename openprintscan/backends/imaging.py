"""Image processing, deskew, blank detection, watermarking, multi-page PDF/TIFF, and Ghostscript tools."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFont, ImageOps


@dataclass
class ImageAdjustments:
    grayscale: bool = False
    black_and_white: bool = False
    bw_threshold: int = 165
    auto_trim: bool = False
    deskew: bool = False
    invert: bool = False
    brightness: float = 1.0  # 0.5 .. 1.5
    contrast: float = 1.0    # 0.5 .. 1.8
    sharpen: float = 1.0     # 1.0 .. 2.0
    rotate_deg: int = 0      # 0, 90, 180, 270


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_ghostscript() -> str | None:
    """Locate Ghostscript binary (`gs` on POSIX, `gswin64c`/`gswin32c` on Windows)."""
    for name in ("gs", "gswin64c", "gswin32c"):
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        roots = [
            r"C:\Program Files\gs",
            r"C:\Program Files (x86)\gs",
            os.path.join(local, "Programs", "gs") if local else "",
        ]
        for root in roots:
            if root and os.path.isdir(root):
                matches = sorted(Path(root).glob("gs*/bin/gswin64c.exe"), reverse=True)
                if not matches:
                    matches = sorted(Path(root).glob("gs*/bin/gswin32c.exe"), reverse=True)
                if matches:
                    return str(matches[0])
        for choco_bin in (r"C:\ProgramData\chocolatey\bin\gswin64c.exe", r"C:\ProgramData\chocolatey\bin\gs.exe"):
            if os.path.isfile(choco_bin):
                return choco_bin
    return None


def missing_ghostscript_message() -> str:
    if os.name == "nt":
        return "Ghostscript (gswin64c.exe) is not installed. Run as Admin: choco install ghostscript -y  (or install from ghostscript.com)."
    return "Ghostscript (`gs`) is not installed. Run: sudo apt install ghostscript"


def has_ghostscript() -> bool:
    return find_ghostscript() is not None


def auto_trim_borders(img: Image.Image, fuzz: int = 18) -> Image.Image:
    """Trim uniform white/near-white margins around a scanned page."""
    rgb = img.convert("RGB")
    bg = Image.new("RGB", rgb.size, (255, 255, 255))
    diff = ImageChops.difference(rgb, bg)
    diff = diff.point(lambda p: 0 if p <= fuzz else 255)
    bbox = diff.getbbox()
    if not bbox:
        return img
    left = max(0, bbox[0] - 12)
    top = max(0, bbox[1] - 12)
    right = min(img.width, bbox[2] + 12)
    bottom = min(img.height, bbox[3] + 12)
    if right - left < 32 or bottom - top < 32:
        return img
    return img.crop((left, top, right, bottom))


def is_blank_page(img_or_path: Image.Image | str, ink_ratio_threshold: float = 0.004) -> bool:
    """Return True if a scanned page contains almost no dark/ink pixels."""
    if isinstance(img_or_path, str):
        with Image.open(img_or_path) as im:
            return is_blank_page(im, ink_ratio_threshold)
    small = img_or_path.convert("L").resize((200, 260))
    hist = small.histogram()
    dark_pixels = sum(hist[:220])
    total = small.width * small.height
    return (dark_pixels / total) < ink_ratio_threshold


def estimate_skew_angle(img: Image.Image, max_angle: float = 6.0, step: float = 0.5) -> float:
    """Estimate small skew angle via horizontal projection variance (pure Pillow)."""
    gray = img.convert("L")
    scale = min(1.0, 320.0 / max(gray.width, gray.height))
    small = gray.resize((max(32, int(gray.width * scale)), max(32, int(gray.height * scale))))
    # Binary: text = 1, white background = 0
    bw = small.point(lambda p: 1 if p < 200 else 0, mode="L")

    best_angle = 0.0
    best_score = -1.0
    steps = int((2.0 * max_angle) / step)
    for i in range(steps + 1):
        angle = -max_angle + i * step
        rot = bw.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)
        px = rot.tobytes()
        w, h = rot.size
        row_sums = [sum(px[y * w:(y + 1) * w]) for y in range(h)]
        # Sum of squared diffs between consecutive row densities peaks when text lines are horizontal.
        score = sum((row_sums[y + 1] - row_sums[y]) ** 2 for y in range(h - 1))
        if score > best_score:
            best_score = score
            best_angle = angle
    return best_angle


def deskew_image(img: Image.Image, max_angle: float = 6.0) -> Image.Image:
    angle = estimate_skew_angle(img, max_angle=max_angle)
    if abs(angle) < 0.25:
        return img
    fill = (255, 255, 255) if img.mode == "RGB" else 255
    return img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill)


def apply_adjustments(img: Image.Image, adj: ImageAdjustments) -> Image.Image:
    """Apply clean-up adjustments (rotate, deskew, trim, brightness, contrast, sharpen, invert, B&W)."""
    out = ImageOps.exif_transpose(img)
    deg = adj.rotate_deg % 360
    if deg:
        out = out.rotate(-deg, expand=True)
    if adj.deskew:
        out = deskew_image(out)
    if adj.auto_trim:
        out = auto_trim_borders(out)
    if abs(adj.brightness - 1.0) > 0.01:
        out = ImageEnhance.Brightness(out.convert("RGB")).enhance(adj.brightness)
    if abs(adj.contrast - 1.0) > 0.01:
        out = ImageEnhance.Contrast(out.convert("RGB")).enhance(adj.contrast)
    if adj.sharpen > 1.01:
        out = ImageEnhance.Sharpness(out.convert("RGB")).enhance(adj.sharpen)
    if adj.invert:
        out = ImageOps.invert(out.convert("RGB"))
    if adj.black_and_white:
        gray = out.convert("L")
        thr = max(1, min(254, int(adj.bw_threshold)))
        out = gray.point(lambda p: 255 if p >= thr else 0, mode="1")
    elif adj.grayscale:
        out = out.convert("L")
    return out


def process_image_file(src_path: str, dst_path: str, adj: ImageAdjustments) -> str:
    with Image.open(src_path) as im:
        processed = apply_adjustments(im, adj)
        processed.save(dst_path)
    return dst_path


def add_watermark_to_image(
    img: Image.Image,
    text: str,
    opacity: int = 80,
    angle: float = 32.0,
    color: tuple[int, int, int] = (192, 28, 40),
    font_scale: float = 1.0,
) -> Image.Image:
    """Stamp a diagonal translucent text watermark onto an image."""
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    font_size = max(18, int((min(base.width, base.height) // 9) * max(0.3, min(2.5, font_scale))))
    font = None
    for fpath in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ):
        if os.path.isfile(fpath):
            try:
                font = ImageFont.truetype(fpath, font_size)
                break
            except OSError:
                continue
    if font is None:
        font = ImageFont.load_default()
    txt_layer = Image.new("RGBA", (base.width * 2, base.height * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_layer)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (txt_layer.width - tw) // 2
    ty = (txt_layer.height - th) // 2
    draw.text((tx, ty), text, fill=(color[0], color[1], color[2], max(15, min(230, int(opacity)))), font=font)
    rotated = txt_layer.rotate(angle, resample=Image.Resampling.BICUBIC)
    cx = (rotated.width - base.width) // 2
    cy = (rotated.height - base.height) // 2
    overlay.alpha_composite(rotated.crop((cx, cy, cx + base.width, cy + base.height)))
    return Image.alpha_composite(base, overlay).convert("RGB")


def watermark_image_to_pdf(image_path: str, out_pdf: str, text: str, dpi: int = 150) -> tuple[bool, str]:
    try:
        with Image.open(image_path) as im:
            stamped = add_watermark_to_image(im, text)
            stamped.save(out_pdf, "PDF", resolution=float(dpi))
        return True, out_pdf
    except OSError as exc:
        return False, str(exc)


def watermark_pdf(
    input_pdf: str,
    out_pdf: str,
    text: str,
    dpi: int = 150,
    opacity: int = 80,
    angle: float = 32.0,
    color: tuple[int, int, int] = (192, 28, 40),
    font_scale: float = 1.0,
    target_pages: set[int] | None = None,
) -> tuple[bool, str]:
    """Rasterize pages via Poppler, stamp diagonal watermark, and save PDF."""
    from openprintscan.backends import printers as _prn

    pdftoppm = _prn.find_poppler()
    if not pdftoppm:
        return False, _prn._missing_poppler_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    tmp_dir = tempfile.mkdtemp(prefix="ops_wm_")
    try:
        prefix = os.path.join(tmp_dir, "pg")
        res = subprocess.run(
            [pdftoppm, "-png", "-r", str(dpi), input_pdf, prefix],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode != 0:
            return False, res.stderr.strip() or "Failed to render PDF for watermarking."
        pages = sorted(str(p) for p in Path(tmp_dir).glob("pg-*.png"))
        if not pages:
            return False, "No pages found in PDF."
        stamped_paths: list[str] = []
        for idx, p in enumerate(pages, start=1):
            sp = os.path.join(tmp_dir, f"wm_{idx:04d}.png")
            with Image.open(p) as im:
                if target_pages is None or idx in target_pages:
                    add_watermark_to_image(im, text, opacity=opacity, angle=angle, color=color, font_scale=font_scale).save(sp)
                else:
                    im.convert("RGB").save(sp)
            stamped_paths.append(sp)
        return images_to_pdf(stamped_paths, out_pdf, dpi=dpi)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def compose_id_card_sheet(
    front_path: str,
    back_path: str,
    out_pdf_path: str,
    dpi: int = 300,
    paper_size: str = "A4",
) -> tuple[bool, str]:
    """Place front and back ID card scans stacked neatly onto a single sheet PDF."""
    if paper_size == "Letter":
        sheet_w, sheet_h = int(8.5 * dpi), int(11.0 * dpi)
    else:
        sheet_w, sheet_h = int(8.27 * dpi), int(11.69 * dpi)
    # Standard ID-1 card ratio ~85.6mm x 54mm
    max_card_w = int(sheet_w * 0.56)
    max_card_h = int(sheet_h * 0.30)
    try:
        sheet = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
        y_positions = [int(sheet_h * 0.14), int(sheet_h * 0.54)]
        for src_path, top_y in zip((front_path, back_path), y_positions):
            with Image.open(src_path) as raw:
                card = ImageOps.exif_transpose(raw).convert("RGB")
                card.thumbnail((max_card_w, max_card_h), Image.Resampling.LANCZOS)
                x = (sheet_w - card.width) // 2
                sheet.paste(card, (x, top_y))
        sheet.save(out_pdf_path, "PDF", resolution=float(dpi))
        return True, out_pdf_path
    except OSError as exc:
        return False, str(exc)


def compress_pdf_raster(
    input_pdf: str,
    output_pdf: str,
    dpi: int = 150,
    jpeg_quality: int = 72,
    grayscale: bool = False,
) -> tuple[bool, str]:
    """Compress a PDF without Ghostscript using Poppler rasterization + Pillow JPEG re-encoding."""
    from openprintscan.backends import printers as _prn

    pdftoppm = _prn.find_poppler()
    if not pdftoppm:
        return False, _prn._missing_poppler_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    dpi = max(50, min(400, int(dpi)))
    q = max(15, min(95, int(jpeg_quality)))
    tmp_dir = tempfile.mkdtemp(prefix="ops_cmp_")
    try:
        prefix = os.path.join(tmp_dir, "pg")
        res = subprocess.run(
            [pdftoppm, "-jpeg", "-jpegopt", f"quality={q}", "-r", str(dpi), input_pdf, prefix],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode != 0:
            return False, (res.stderr or res.stdout).strip() or "Failed to render PDF for compression."
        pages = sorted(str(p) for p in Path(tmp_dir).glob("pg-*.jpg"))
        if not pages:
            return False, "No pages found in PDF."
        imgs: list[Image.Image] = []
        try:
            for p in pages:
                with Image.open(p) as raw:
                    im = raw.convert("L") if grayscale else raw.convert("RGB")
                    imgs.append(im.copy())
            imgs[0].save(
                output_pdf,
                "PDF",
                resolution=float(dpi),
                quality=q,
                save_all=True,
                append_images=imgs[1:],
            )
        finally:
            for im in imgs:
                im.close()
        src_sz = os.path.getsize(input_pdf)
        dst_sz = os.path.getsize(output_pdf)
        ratio = (1.0 - dst_sz / src_sz) * 100.0 if src_sz > 0 else 0.0
        return True, f"Saved {os.path.basename(output_pdf)}: {src_sz / 1024:.0f} KB → {dst_sz / 1024:.0f} KB ({ratio:+.1f}% saved)."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def merge_pdfs_raster(input_pdfs: list[str], output_pdf: str, dpi: int = 150) -> tuple[bool, str]:
    """Merge PDFs without Ghostscript using Poppler + Pillow."""
    from openprintscan.backends import printers as _prn

    pdftoppm = _prn.find_poppler()
    if not pdftoppm:
        return False, _prn._missing_poppler_message()
    valid = [p for p in input_pdfs if os.path.isfile(p)]
    if len(valid) < 2:
        return False, "Select at least two PDF files to merge."
    tmp_dir = tempfile.mkdtemp(prefix="ops_mrg_")
    try:
        all_pages: list[str] = []
        for idx, pdf in enumerate(valid):
            sub_dir = os.path.join(tmp_dir, f"src_{idx:03d}")
            pages, err = _prn.pdf_to_png_pages(pdf, sub_dir, dpi=dpi)
            if err:
                return False, f"Failed on {os.path.basename(pdf)}: {err}"
            all_pages.extend(pages)
        ok, msg = images_to_pdf(all_pages, output_pdf, dpi=dpi)
        if ok:
            return True, f"Merged {len(valid)} PDFs ({len(all_pages)} pages) → {os.path.basename(output_pdf)}"
        return False, msg
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def split_pdf_raster(input_pdf: str, output_pdf: str, first_page: int, last_page: int, dpi: int = 150) -> tuple[bool, str]:
    """Extract a page range [first_page, last_page] without Ghostscript using Poppler + Pillow."""
    from openprintscan.backends import printers as _prn

    pdftoppm = _prn.find_poppler()
    if not pdftoppm:
        return False, _prn._missing_poppler_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    fp = max(1, int(first_page))
    lp = max(fp, int(last_page))
    tmp_dir = tempfile.mkdtemp(prefix="ops_spl_")
    try:
        prefix = os.path.join(tmp_dir, "pg")
        res = subprocess.run(
            [pdftoppm, "-png", "-r", str(dpi), "-f", str(fp), "-l", str(lp), input_pdf, prefix],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode != 0:
            return False, (res.stderr or res.stdout).strip() or "Failed to render PDF pages."
        pages = sorted(str(p) for p in Path(tmp_dir).glob("pg-*.png"))
        if not pages:
            return False, "No pages found in the specified range."
        ok, msg = images_to_pdf(pages, output_pdf, dpi=dpi)
        if ok:
            return True, f"Extracted {len(pages)} page(s) ({fp}-{lp}) → {os.path.basename(output_pdf)}"
        return False, msg
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def images_to_pdf(image_paths: list[str], out_pdf_path: str, dpi: int = 300) -> tuple[bool, str]:
    """Combine one or more image files into a multi-page PDF using Pillow."""
    if not image_paths:
        return False, "No pages to save."
    opened: list[Image.Image] = []
    try:
        for path in image_paths:
            with Image.open(path) as im:
                if im.mode == "RGBA":
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    bg.paste(im, mask=im.split()[3])
                    opened.append(bg)
                elif im.mode in ("RGB", "L"):
                    opened.append(im.copy())
                else:
                    opened.append(im.convert("RGB"))
        first, rest = opened[0], opened[1:]
        first.save(out_pdf_path, "PDF", resolution=float(dpi), save_all=True, append_images=rest)
        return True, out_pdf_path
    except OSError as exc:
        return False, str(exc)
    finally:
        for im in opened:
            im.close()


def images_to_tiff(image_paths: list[str], out_tiff_path: str, dpi: int = 300) -> tuple[bool, str]:
    """Combine one or more image files into a multi-page compressed TIFF."""
    if not image_paths:
        return False, "No pages to save."
    opened: list[Image.Image] = []
    try:
        for path in image_paths:
            with Image.open(path) as im:
                opened.append(im.convert("RGB") if im.mode == "RGBA" else im.copy())
        first, rest = opened[0], opened[1:]
        first.save(
            out_tiff_path,
            "TIFF",
            compression="tiff_deflate",
            dpi=(float(dpi), float(dpi)),
            save_all=True,
            append_images=rest,
        )
        return True, out_tiff_path
    except OSError as exc:
        return False, str(exc)
    finally:
        for im in opened:
            im.close()


def compress_pdf(
    input_pdf: str,
    output_pdf: str,
    preset: str = "ebook",  # screen | ebook | printer | prepress
    timeout: int = 120,
) -> tuple[bool, str]:
    """Compress/optimize a PDF using Ghostscript."""
    gs_exe = find_ghostscript()
    if not gs_exe:
        return False, missing_ghostscript_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    if preset not in ("screen", "ebook", "printer", "prepress"):
        preset = "ebook"
    cmd = [
        gs_exe,
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.5",
        f"-dPDFSETTINGS=/{preset}",
        "-dNOPAUSE",
        "-dQUIET",
        "-dBATCH",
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
            src_sz = os.path.getsize(input_pdf)
            dst_sz = os.path.getsize(output_pdf)
            ratio = (1.0 - dst_sz / src_sz) * 100.0 if src_sz > 0 else 0.0
            return True, f"Saved {output_pdf} ({src_sz // 1024} KB -> {dst_sz // 1024} KB, {ratio:.1f}% reduction)."
        return False, (res.stderr or res.stdout).strip() or "Ghostscript failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def merge_pdfs(input_pdfs: list[str], output_pdf: str, timeout: int = 180) -> tuple[bool, str]:
    """Merge multiple PDF files into one using Ghostscript."""
    gs_exe = find_ghostscript()
    if not gs_exe:
        return False, missing_ghostscript_message()
    valid = [p for p in input_pdfs if os.path.isfile(p)]
    if len(valid) < 2:
        return False, "Select at least two PDF files to merge."
    cmd = [
        gs_exe,
        "-dBATCH",
        "-dNOPAUSE",
        "-dQUIET",
        "-sDEVICE=pdfwrite",
        f"-sOutputFile={output_pdf}",
        *valid,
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
            return True, f"Merged {len(valid)} PDFs into {output_pdf}"
        return False, (res.stderr or res.stdout).strip() or "Ghostscript merge failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def split_pdf(input_pdf: str, output_pdf: str, first_page: int, last_page: int, timeout: int = 120) -> tuple[bool, str]:
    """Extract a page range [first_page, last_page] from a PDF using Ghostscript."""
    gs_exe = find_ghostscript()
    if not gs_exe:
        return False, missing_ghostscript_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"
    fp = max(1, int(first_page))
    lp = max(fp, int(last_page))
    cmd = [
        gs_exe,
        "-sDEVICE=pdfwrite",
        "-dNOPAUSE",
        "-dBATCH",
        "-dQUIET",
        f"-dFirstPage={fp}",
        f"-dLastPage={lp}",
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
            return True, f"Extracted pages {fp}-{lp} to {output_pdf}"
        return False, (res.stderr or res.stdout).strip() or "Ghostscript split failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
