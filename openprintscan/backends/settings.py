"""Persistent user settings and recent activity history for OpenPrintScan."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from openprintscan.backends.workflows import config_dir


def settings_path() -> Path:
    return config_dir() / "settings.json"


@dataclass
class ActivityItem:
    timestamp: str
    kind: str       # print | scan | copy | workflow | tool
    summary: str
    path: str = ""


@dataclass
class AppSettings:
    default_printer: str = ""
    default_scanner: str = ""
    scan_dpi: int = 300
    scan_mode: str = "Color"
    scan_paper_size: str = "A4"
    scan_source: str = "Flatbed"
    color_scheme: str = "default"  # default | light | dark
    recent_activity: list[dict[str, str]] = field(default_factory=list)


MAX_ACTIVITY_ITEMS = 12


def load_settings() -> AppSettings:
    path = settings_path()
    if not path.is_file():
        return AppSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppSettings()
        valid = {f.name for f in AppSettings.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid}
        return AppSettings(**filtered)
    except (OSError, ValueError, TypeError):
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    path = settings_path()
    path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")


def record_activity(settings: AppSettings, kind: str, summary: str, file_path: str = "") -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = {"timestamp": stamp, "kind": kind, "summary": summary, "path": file_path}
    settings.recent_activity.insert(0, entry)
    settings.recent_activity = settings.recent_activity[:MAX_ACTIVITY_ITEMS]
    save_settings(settings)


def find_asset(filename: str) -> str:
    """Locate an installed or repo-local asset SVG file."""
    candidates = [
        Path("/usr/share/openprintscan/assets") / filename,
        Path(__file__).resolve().parents[2] / "data" / filename,
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return ""


def connection_badge(uri: str) -> str:
    low = (uri or "").lower()
    if not low:
        return "Not connected"
    if low.startswith("usb:") or "usb" in low:
        return "USB"
    if low.startswith("ipps:"):
        return "Network (IPPS/TLS)"
    if low.startswith("ipp:"):
        return "Network (IPP)"
    if low.startswith("escl:") or low.startswith("airscan:"):
        return "AirScan / eSCL"
    if low.startswith("socket:") or low.startswith("lpd:") or low.startswith("dnssd:"):
        return "Network"
    return "Local / CUPS"
