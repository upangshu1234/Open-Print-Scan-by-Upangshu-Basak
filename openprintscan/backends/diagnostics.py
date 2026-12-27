"""Diagnostics, backend explanations, human-readable errors, and status-aware SVG."""

from __future__ import annotations

import os
import platform
import re
from dataclasses import dataclass
from pathlib import Path

from openprintscan import APP_NAME, APP_VERSION
from openprintscan.backends import imaging, ocr, pdf_tools, printers, scanners


@dataclass(frozen=True)
class BackendInfo:
    key: str
    label: str
    summary: str
    install_cmd: str
    required: bool = False


BACKEND_CATALOG: list[BackendInfo] = [
    BackendInfo(
        key="cups",
        label="CUPS Printing",
        summary="Required for discovering printers, sending print jobs, and managing the print queue.",
        install_cmd="sudo apt install cups cups-client",
        required=True,
    ),
    BackendInfo(
        key="sane",
        label="SANE Scanning",
        summary="Required for capturing pages from USB, network, and feeder scanners.",
        install_cmd="sudo apt install sane-utils sane-airscan",
        required=True,
    ),
    BackendInfo(
        key="tesseract",
        label="Tesseract OCR",
        summary="Enables text extraction and searchable PDF creation from scanned pages.",
        install_cmd="sudo apt install tesseract-ocr tesseract-ocr-eng",
    ),
    BackendInfo(
        key="poppler",
        label="Poppler PDF",
        summary="Enables live multi-page PDF previews, page counts, watermarking, and PDF-to-image export.",
        install_cmd="sudo apt install poppler-utils",
    ),
    BackendInfo(
        key="ghostscript",
        label="Ghostscript",
        summary="Enables PDF compression, merging multiple PDFs, and extracting page ranges.",
        install_cmd="sudo apt install ghostscript",
    ),
    BackendInfo(
        key="ipptool",
        label="IPP Tools",
        summary="Reads live ink/toner supply levels and detailed status from network IPP printers.",
        install_cmd="sudo apt install cups-ipp-utils",
    ),
    BackendInfo(
        key="avahi",
        label="Avahi Discovery",
        summary="Automatically finds Wi-Fi/LAN printers and AirScan scanners on your local network.",
        install_cmd="sudo apt install avahi-utils",
    ),
    BackendInfo(
        key="libreoffice",
        label="LibreOffice",
        summary="Enables printing and converting Word, Excel, PowerPoint, and OpenDocument files to PDF.",
        install_cmd="sudo apt install libreoffice-core-nogui",
    ),
    BackendInfo(
        key="zbar",
        label="Barcode Split",
        summary="Reads QR/barcode separator sheets to split multi-document scan batches automatically.",
        install_cmd="sudo apt install zbar-tools",
    ),
]


def get_backend_statuses() -> list[tuple[BackendInfo, bool]]:
    checks = {
        "cups": printers.has_cups(),
        "sane": scanners.has_sane(),
        "tesseract": ocr.has_tesseract(),
        "poppler": printers.has_poppler(),
        "ghostscript": imaging.has_ghostscript(),
        "ipptool": printers.has_ipptool(),
        "avahi": printers.has_avahi(),
        "libreoffice": printers.has_libreoffice(),
        "zbar": pdf_tools.has_zbar(),
    }
    return [(info, checks.get(info.key, False)) for info in BACKEND_CATALOG]


def system_health_summary(printer_count: int, scanner_list: list[scanners.ScannerInfo]) -> tuple[str, str]:
    """Return a plain-language (label, status_kind) health summary for the Home hub."""
    real_scanners, _virt = scanners.split_real_and_virtual_scanners(scanner_list)
    if not printers.has_cups() and not scanners.has_sane():
        return "Needs setup", "warn"
    if printer_count == 0 and not real_scanners:
        return "No device added", "off"
    if printer_count == 0:
        return "Add a printer", "warn"
    return "System healthy", "ok"


def explain_printer_error(raw_message: str) -> tuple[str, str]:
    """Translate raw CUPS/IPP status text into (short_title, suggested_fix)."""
    low = (raw_message or "").lower()
    if not low:
        return "Ready", "No action needed."
    if "jam" in low:
        return "Paper jam", "Open the rear/front access cover, gently remove jammed paper, then close the cover and retry."
    if "media-empty" in low or "out of paper" in low or "no paper" in low:
        return "Out of paper", "Load paper into the input tray and make sure the paper guides fit snugly."
    if "toner" in low and ("empty" in low or "low" in low):
        return "Low or empty toner", "Shake the toner cartridge gently or replace it soon."
    if "marker-supply-empty" in low or "out of ink" in low:
        return "Out of ink", "Replace the empty ink cartridge before continuing."
    if "door-open" in low or "cover-open" in low:
        return "Cover open", "Firmly close the printer cover or scanner lid."
    if "offline" in low or "unreachable" in low or "could not resolve" in low:
        return "Printer unreachable", "Check that the printer is powered on, on the same Wi-Fi/LAN, or check the USB cable."
    if "paused" in low or "disabled" in low:
        return "Printer paused", "Resume the printer in System Settings or CUPS (http://localhost:631)."
    if "permission" in low or "forbidden" in low:
        return "Permission issue", "Check that your user is in the `lp` and `scanner` groups, then log out and back in."
    return raw_message.strip(), "Check the printer screen, cable or Wi-Fi connection, and CUPS queue."


def redact_paths(text: str) -> str:
    """Strip personal home directory paths and usernames for safe sharing."""
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~")
    text = re.sub(r"/home/[^/\s'\"]+", "~", text)
    user = os.environ.get("USER") or ""
    if user and len(user) >= 3:
        text = re.sub(rf"\b{re.escape(user)}\b", "<user>", text)
    return text


def build_diagnostic_report(
    printer_list: list[printers.PrinterInfo],
    scanner_list: list[scanners.ScannerInfo],
    job_count: int = 0,
) -> str:
    """Generate a concise, privacy-safe plain-text diagnostic report."""
    lines = [
        f"{APP_NAME} {APP_VERSION} Diagnostic Report",
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {platform.python_version()}",
        "",
        "Backends:",
    ]
    for info, ok in get_backend_statuses():
        state = "available" if ok else "missing"
        lines.append(f"  - {info.label}: {state}")

    real_s, virt_s = scanners.split_real_and_virtual_scanners(scanner_list)
    test_s = [s for s in virt_s if s.virtual_kind != "webcam"]
    cam_s = [s for s in virt_s if s.virtual_kind == "webcam"]
    lines.extend([
        "",
        f"Printers (CUPS): {len(printer_list)}",
    ])
    for p in printer_list:
        default_tag = " [default]" if p.is_default else ""
        lines.append(f"  - {p.name}{default_tag}: state={p.state}, accepting={p.accepting}")
    lines.append(
        f"Scanners (real): {len(real_s)} (virtual test devices: {len(test_s)}, webcams ignored: {len(cam_s)})"
    )
    for s in real_s:
        lines.append(f"  - {s.description} ({s.device})")
    hints = scanners.detect_installed_scanner_hints([p.name for p in printer_list], scanner_list)
    if hints:
        lines.append("Scanner driver notes:")
        for h in hints:
            lines.append(f"  - {h.driver}: {h.summary}")
    lines.append(f"Active print jobs: {job_count}")
    return redact_paths("\n".join(lines))


def render_machine_svg(status_kind: str = "off") -> str:
    """Return an original multifunction printer SVG whose LED & screen match live status.

    status_kind: 'ok' (green) | 'warn' (amber) | 'error' (red) | 'off' (grey)
    """
    palette = {
        "ok": ("#33d17a", "#26a269", "#1c71d8", "#3584e4"),
        "warn": ("#f5c211", "#e5a50a", "#c88700", "#e5a50a"),
        "error": ("#f66151", "#e01b24", "#a51d2d", "#e01b24"),
        "off": ("#9a9996", "#77767b", "#5e5c64", "#77767b"),
    }
    led, led_glow, scr_a, scr_b = palette.get(status_kind, palette["off"])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 150" width="220" height="150">
  <defs>
    <linearGradient id="bodyGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#f6f7f9"/>
      <stop offset="100%" stop-color="#dcdfe4"/>
    </linearGradient>
    <linearGradient id="topGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#4b515b"/>
      <stop offset="100%" stop-color="#32363e"/>
    </linearGradient>
    <linearGradient id="screenGrad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{scr_a}"/>
      <stop offset="100%" stop-color="{scr_b}"/>
    </linearGradient>
  </defs>
  <ellipse cx="110" cy="134" rx="82" ry="8" fill="#000000" opacity="0.10"/>
  <path d="M58 24 L154 24 L162 42 L50 42 Z" fill="#e5e8ec" stroke="#c3c8d0" stroke-width="1.5"/>
  <rect x="74" y="14" width="64" height="22" rx="3" fill="#ffffff" stroke="#cfd4dc" stroke-width="1.2"/>
  <rect x="84" y="20" width="32" height="3" rx="1.5" fill="#c0c6d0"/>
  <rect x="84" y="26" width="42" height="3" rx="1.5" fill="#dde1e7"/>
  <rect x="28" y="38" width="164" height="22" rx="6" fill="url(#topGrad)"/>
  <rect x="36" y="45" width="90" height="4" rx="2" fill="#68707d" opacity="0.7"/>
  <rect x="24" y="58" width="172" height="66" rx="8" fill="url(#bodyGrad)" stroke="#bcc2cb" stroke-width="1.5"/>
  <rect x="36" y="64" width="148" height="20" rx="5" fill="#2e3239"/>
  <rect x="46" y="68" width="48" height="12" rx="2.5" fill="url(#screenGrad)"/>
  <rect x="52" y="72" width="22" height="2" rx="1" fill="#ffffff" opacity="0.88"/>
  <rect x="52" y="76" width="32" height="1.8" rx="0.9" fill="#eef4ff" opacity="0.75"/>
  <circle cx="152" cy="74" r="5" fill="{led_glow}" opacity="0.32"/>
  <circle cx="152" cy="74" r="3" fill="{led}"/>
  <circle cx="164" cy="74" r="2.5" fill="#9ea6b2"/>
  <circle cx="174" cy="74" r="2.5" fill="#9ea6b2"/>
  <rect x="48" y="90" width="124" height="14" rx="3" fill="#3f444e"/>
  <rect x="64" y="94" width="92" height="20" rx="2" fill="#ffffff" stroke="#d0d5dd" stroke-width="1.2"/>
  <rect x="74" y="100" width="42" height="2.8" rx="1.4" fill="{scr_b}" opacity="0.65"/>
  <rect x="74" y="106" width="60" height="2.5" rx="1.2" fill="#d6dbe3"/>
  <rect x="38" y="114" width="144" height="6" rx="3" fill="#c7ccd4"/>
  <rect x="34" y="124" width="18" height="5" rx="2" fill="#4b515b"/>
  <rect x="168" y="124" width="18" height="5" rx="2" fill="#4b515b"/>
</svg>
"""
