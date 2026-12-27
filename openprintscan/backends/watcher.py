"""Watched folder automation and file-manager right-click integration.

Made by Upangshu Basak.
"""

from __future__ import annotations

import os
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from openprintscan.backends import imaging, ocr, pdf_tools

SUPPORTED_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


@dataclass
class WatchConfig:
    watch_dir: str
    output_dir: str
    run_ocr: bool = True
    ocr_lang: str = "eng"
    compress_pdf: bool = True
    pdfa: bool = False
    auto_clean: bool = True


def process_single_file(src_path: str, cfg: WatchConfig) -> tuple[bool, str]:
    """Process one incoming file according to WatchConfig without altering the original."""
    os.makedirs(cfg.output_dir, exist_ok=True)
    p = Path(src_path)
    out_pdf = os.path.join(cfg.output_dir, f"{p.stem}_processed.pdf")
    ext = p.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        return False, f"Unsupported extension: {ext}"

    working = out_pdf
    if ext == ".pdf":
        if cfg.run_ocr and ocr.has_tesseract():
            ok, msg = ocr.ocr_pdf_to_searchable_pdf(src_path, working, lang=cfg.ocr_lang)
            if not ok:
                return False, msg
        else:
            shutil.copy2(src_path, working)
    else:
        tmp_img = out_pdf + ".clean.png"
        try:
            adj = imaging.ImageAdjustments(auto_trim=cfg.auto_clean, deskew=cfg.auto_clean)
            imaging.process_image_file(src_path, tmp_img, adj)
            if cfg.run_ocr and ocr.has_tesseract():
                ok, msg = ocr.ocr_images_to_searchable_pdf([tmp_img], working, lang=cfg.ocr_lang)
                if not ok:
                    return False, msg
            else:
                ok, msg = imaging.images_to_pdf([tmp_img], working, dpi=300)
                if not ok:
                    return False, msg
        finally:
            if os.path.exists(tmp_img):
                try:
                    os.unlink(tmp_img)
                except OSError:
                    pass

    if cfg.pdfa and imaging.has_ghostscript():
        tmp_a = working + ".pdfa.pdf"
        if pdf_tools.convert_to_pdfa(working, tmp_a)[0]:
            os.replace(tmp_a, working)
    elif cfg.compress_pdf and imaging.has_ghostscript():
        tmp_c = working + ".cmp.pdf"
        if imaging.compress_pdf(working, tmp_c, preset="ebook")[0]:
            os.replace(tmp_c, working)
    return True, f"Processed {p.name} -> {working}"


def scan_once(cfg: WatchConfig, seen: set[str]) -> list[tuple[str, bool, str]]:
    """Scan watch_dir once for unseen files and process them."""
    results: list[tuple[str, bool, str]] = []
    if not os.path.isdir(cfg.watch_dir):
        return results
    for entry in sorted(os.listdir(cfg.watch_dir)):
        full = os.path.join(cfg.watch_dir, entry)
        if not os.path.isfile(full) or full in seen:
            continue
        if Path(full).suffix.lower() not in SUPPORTED_EXTS:
            continue
        if os.path.abspath(os.path.dirname(full)) == os.path.abspath(cfg.output_dir) and "_processed.pdf" in entry:
            continue
        ok, msg = process_single_file(full, cfg)
        seen.add(full)
        results.append((full, ok, msg))
    return results


def watch_loop(
    cfg: WatchConfig,
    interval_sec: float = 2.5,
    stop_flag: Callable[[], bool] | None = None,
    on_event: Callable[[str, bool, str], None] | None = None,
) -> None:
    """Poll watch_dir until stop_flag() returns True (or KeyboardInterrupt)."""
    seen: set[str] = set()
    os.makedirs(cfg.watch_dir, exist_ok=True)
    os.makedirs(cfg.output_dir, exist_ok=True)
    while not (stop_flag and stop_flag()):
        for full, ok, msg in scan_once(cfg, seen):
            if on_event:
                on_event(full, ok, msg)
        time.sleep(max(0.5, interval_sec))


def nautilus_script_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "nautilus" / "scripts" / "Print with OpenPrintScan"


def install_nautilus_script() -> tuple[bool, str]:
    dst = nautilus_script_path()
    dst.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "#!/usr/bin/env bash\n"
        "# Installed by OpenPrintScan (Made by Upangshu Basak)\n"
        "IFS=$'\\n'\n"
        "for f in $NAUTILUS_SCRIPT_SELECTED_FILE_PATHS; do\n"
        "    if [ -f \"$f\" ]; then\n"
        "        openprintscan print \"$f\" >/dev/null 2>&1 &\n"
        "    fi\n"
        "done\n"
    )
    dst.write_text(content, encoding="utf-8")
    dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return True, f"Installed right-click menu entry at {dst}"


def remove_nautilus_script() -> tuple[bool, str]:
    dst = nautilus_script_path()
    if dst.is_file():
        dst.unlink()
        return True, "Removed Nautilus right-click menu entry."
    return True, "Nautilus right-click menu entry was not installed."
