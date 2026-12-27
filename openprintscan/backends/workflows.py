"""Workflow presets, settings persistence, notifications, and email handoff."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.parse
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = Path(base) / "openprintscan"
    path.mkdir(parents=True, exist_ok=True)
    return path


def workflows_path() -> Path:
    return config_dir() / "workflows.json"


def default_output_dir() -> str:
    docs = Path.home() / "Documents" / "OpenPrintScan"
    return str(docs)


@dataclass
class WorkflowPreset:
    name: str
    description: str = ""
    mode: str = "Color"          # Color | Gray | Lineart
    resolution: int = 300
    source: str = "Flatbed"
    paper_size: str = "A4"
    output_format: str = "pdf"   # pdf | searchable-pdf | png | jpeg | txt
    ocr_lang: str = "eng"
    auto_trim: bool = False
    compress_pdf: bool = False
    output_dir: str = field(default_factory=default_output_dir)
    filename_template: str = "scan_{date}"
    open_after: bool = True
    email_after: bool = False


DEFAULT_WORKFLOWS: list[WorkflowPreset] = [
    WorkflowPreset(
        name="Document → Searchable PDF",
        description="300 DPI grayscale scan with Tesseract OCR text layer.",
        mode="Gray",
        resolution=300,
        output_format="searchable-pdf",
        auto_trim=True,
        compress_pdf=True,
        filename_template="doc_{date}",
    ),
    WorkflowPreset(
        name="Receipt → B&W PDF",
        description="High-contrast compact PDF ideal for receipts and invoices.",
        mode="Lineart",
        resolution=300,
        output_format="pdf",
        auto_trim=True,
        compress_pdf=True,
        filename_template="receipt_{date}",
    ),
    WorkflowPreset(
        name="Color Photo → PNG",
        description="600 DPI lossless color scan saved as PNG.",
        mode="Color",
        resolution=600,
        output_format="png",
        auto_trim=False,
        filename_template="photo_{date}",
    ),
    WorkflowPreset(
        name="Quick Email Scan",
        description="150 DPI compact PDF opened in your default mail client.",
        mode="Color",
        resolution=150,
        output_format="pdf",
        compress_pdf=True,
        email_after=True,
        open_after=False,
        filename_template="email_scan_{date}",
    ),
    WorkflowPreset(
        name="Extract Text (OCR)",
        description="300 DPI scan exported straight to plain UTF-8 text.",
        mode="Gray",
        resolution=300,
        output_format="txt",
        filename_template="ocr_{date}",
    ),
]


def load_workflows() -> list[WorkflowPreset]:
    path = workflows_path()
    if not path.is_file():
        return list(DEFAULT_WORKFLOWS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return list(DEFAULT_WORKFLOWS)
        presets: list[WorkflowPreset] = []
        valid_fields = {f.name for f in WorkflowPreset.__dataclass_fields__.values()}
        for item in raw:
            if isinstance(item, dict) and item.get("name"):
                filtered = {k: v for k, v in item.items() if k in valid_fields}
                presets.append(WorkflowPreset(**filtered))
        return presets or list(DEFAULT_WORKFLOWS)
    except (OSError, ValueError, TypeError):
        return list(DEFAULT_WORKFLOWS)


def save_workflows(presets: list[WorkflowPreset]) -> None:
    path = workflows_path()
    data = [asdict(p) for p in presets]
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def render_filename(template: str, ext: str, doc_type: str = "doc", number: int = 1) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = (
        (template or "scan_{date}")
        .replace("{date}", stamp)
        .replace("{type}", (doc_type or "doc").replace(" ", "_").lower())
        .replace("{number}", f"{max(1, int(number)):03d}")
    )
    # Strip path separators so filenames stay inside the chosen directory.
    stem = stem.replace("/", "_").replace("\\", "_").strip() or f"scan_{stamp}"
    ext_clean = ext.lstrip(".")
    return f"{stem}.{ext_clean}"


SCAN_PROFILES: dict[str, dict[str, object]] = {
    "document": {"label": "Document", "mode": "Gray", "resolution": 300, "auto_trim": True, "deskew": True, "compress": True},
    "receipt": {"label": "Receipt", "mode": "Lineart", "resolution": 300, "auto_trim": True, "deskew": True, "compress": True},
    "photo": {"label": "Photo", "mode": "Color", "resolution": 600, "auto_trim": False, "deskew": False, "compress": False},
    "book": {"label": "Book", "mode": "Gray", "resolution": 300, "auto_trim": False, "deskew": True, "compress": True},
}


def notify(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "--app-name=OpenPrintScan", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def open_path(path: str) -> None:
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(
                ["xdg-open", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def compose_email_with_file(file_path: str, subject: str = "Scanned Document") -> tuple[bool, str]:
    """Open the user's default email client with a mailto URI referencing the file."""
    if shutil.which("xdg-open") is None:
        return False, "`xdg-open` is not installed."
    uri = f"mailto:?subject={urllib.parse.quote(subject)}&attach={urllib.parse.quote(file_path)}"
    try:
        subprocess.Popen(
            ["xdg-open", uri],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True, f"Opened mail client for {os.path.basename(file_path)}."
    except OSError as exc:
        return False, str(exc)
