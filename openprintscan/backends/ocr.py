"""Tesseract OCR backend for text extraction and searchable PDF creation."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_tesseract() -> Optional[str]:
    """Locate Tesseract binary on PATH or standard Windows install locations."""
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name == "nt":
        for candidate in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if os.path.isfile(candidate):
                return candidate
    return None


def _missing_tesseract_message() -> str:
    if os.name == "nt":
        return "Tesseract OCR is not installed. Install it to C:\\Program Files\\Tesseract-OCR\\tesseract.exe or add it to PATH."
    return "Tesseract OCR is not installed. Run: sudo apt install tesseract-ocr tesseract-ocr-eng"


def has_tesseract() -> bool:
    return find_tesseract() is not None


def list_languages() -> list[str]:
    if not has_tesseract():
        return []
    exe = find_tesseract()
    if not exe:
        return []
    try:
        res = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        langs = []
        for line in res.stdout.splitlines():
            s = line.strip()
            if s and not s.lower().startswith("list of available languages"):
                langs.append(s)
        return langs or ["eng"]
    except (OSError, subprocess.SubprocessError):
        return ["eng"]


def ocr_image_to_text(image_path: str, lang: str = "eng", timeout: int = 120) -> tuple[bool, str]:
    """Run Tesseract OCR on a single image and return extracted UTF-8 text."""
    if not has_tesseract():
        return False, _missing_tesseract_message()
    exe = find_tesseract()
    if not exe:
        return False, _missing_tesseract_message()
    if not os.path.isfile(image_path):
        return False, f"Image not found: {image_path}"
    try:
        res = subprocess.run(
            [exe, image_path, "stdout", "-l", lang],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if res.returncode == 0:
            return True, res.stdout
        return False, res.stderr.strip() or "Tesseract OCR failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def ocr_images_to_searchable_pdf(
    image_paths: list[str],
    out_pdf_path: str,
    lang: str = "eng",
    timeout: int = 300,
) -> tuple[bool, str]:
    """Run Tesseract OCR across one or more images to generate a single searchable PDF."""
    if not has_tesseract():
        return False, _missing_tesseract_message()
    exe = find_tesseract()
    if not exe:
        return False, _missing_tesseract_message()
    if not image_paths:
        return False, "No pages supplied for OCR."

    tmp_dir = tempfile.mkdtemp(prefix="ops_ocr_")
    try:
        list_file = os.path.join(tmp_dir, "pages.txt")
        with open(list_file, "w", encoding="utf-8") as fh:
            for p in image_paths:
                fh.write(f"{p}\n")
        base_out = str(Path(out_pdf_path).with_suffix(""))
        res = subprocess.run(
            [exe, list_file, base_out, "-l", lang, "pdf"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        produced = f"{base_out}.pdf"
        if res.returncode == 0 and os.path.isfile(produced):
            if os.path.abspath(produced) != os.path.abspath(out_pdf_path):
                shutil.move(produced, out_pdf_path)
            return True, out_pdf_path
        return False, (res.stderr or res.stdout).strip() or "Tesseract PDF generation failed."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def ocr_pdf_to_searchable_pdf(
    input_pdf: str,
    out_pdf_path: str,
    lang: str = "eng",
    dpi: int = 250,
) -> tuple[bool, str]:
    """Convert a scanned/image PDF into a searchable PDF via Poppler + Tesseract."""
    if not has_tesseract():
        return False, _missing_tesseract_message()
    from openprintscan.backends import printers as _prn

    pdftoppm = _prn.find_poppler()
    if not pdftoppm:
        return False, _prn._missing_poppler_message()
    if not os.path.isfile(input_pdf):
        return False, f"File not found: {input_pdf}"

    tmp_dir = tempfile.mkdtemp(prefix="ops_pdf_ocr_")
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
            return False, res.stderr.strip() or "Failed to render PDF pages for OCR."
        pages = sorted(str(p) for p in Path(tmp_dir).glob("pg-*.png"))
        if not pages:
            return False, "No pages found in input PDF."
        return ocr_images_to_searchable_pdf(pages, out_pdf_path, lang=lang)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
