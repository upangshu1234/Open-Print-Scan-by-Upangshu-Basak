"""SANE scanning backend using `scanimage` (USB, network, and eSCL/AirScan)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional


@dataclass
class ScannerInfo:
    device: str
    description: str
    vendor: str = ""
    model: str = ""
    is_virtual: bool = False


def is_virtual_scanner(device: str, description: str = "", vendor: str = "") -> bool:
    """Detect virtual/test SANE devices (such as `test:0` or dummy backends)."""
    dev_low = (device or "").lower().strip()
    desc_low = (description or "").lower()
    ven_low = (vendor or "").lower()
    if dev_low.startswith(("test:", "v4l:", "virtual:", "dummy:")):
        return True
    if "virtual device" in desc_low or "noname" in ven_low and "virtual" in desc_low:
        return True
    if "sane test" in desc_low or "frontend-tester" in desc_low:
        return True
    return False


def split_real_and_virtual_scanners(scanners: list[ScannerInfo]) -> tuple[list[ScannerInfo], list[ScannerInfo]]:
    real = [s for s in scanners if not s.is_virtual]
    virt = [s for s in scanners if s.is_virtual]
    return real, virt


def format_scanner_count(scanners: list[ScannerInfo]) -> str:
    real, virt = split_real_and_virtual_scanners(scanners)
    if real:
        base = f"{len(real)} scanner{'s' if len(real) != 1 else ''}"
        if virt:
            return f"{base} (+{len(virt)} test device)"
        return base
    if virt:
        return "0 scanners (virtual test device available)"
    return "0 scanners"


@dataclass
class ScanOptions:
    device: str
    resolution: int = 300
    mode: str = "Color"  # Color | Gray | Lineart
    source: str = "Flatbed"  # Flatbed | ADF | Automatic Document Feeder
    paper_size: str = "A4"  # A4 | Letter | Legal | Max
    brightness: int = 0
    contrast: int = 0


PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "Letter": (215.9, 279.4),
    "Legal": (215.9, 355.6),
}


def has_sane() -> bool:
    return shutil.which("scanimage") is not None


def _run(cmd: list[str], timeout: int = 90) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        check=False,
        env={**os.environ, "LC_ALL": "C"},
    )


def parse_scanimage_list(output: str) -> list[ScannerInfo]:
    """Parse `scanimage -f '%d\t%v\t%m\t%t%n'` or default `-L` output."""
    scanners: list[ScannerInfo] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "\t" in line:
            parts = line.split("\t")
            if len(parts) >= 4:
                device, vendor, model, desc = parts[0], parts[1], parts[2], parts[3]
                desc_s = desc.strip() or f"{vendor} {model}".strip()
                scanners.append(
                    ScannerInfo(
                        device=device.strip(),
                        description=desc_s,
                        vendor=vendor.strip(),
                        model=model.strip(),
                        is_virtual=is_virtual_scanner(device, desc_s, vendor),
                    )
                )
                continue
        m = re.match(r"device\s+`([^']+)'\s+is\s+a\s+(.+)", line)
        if m:
            dev_s, desc_s = m.group(1), m.group(2).strip()
            scanners.append(
                ScannerInfo(
                    device=dev_s,
                    description=desc_s,
                    is_virtual=is_virtual_scanner(dev_s, desc_s),
                )
            )
    return scanners


def list_scanners(timeout: int = 20) -> tuple[list[ScannerInfo], str]:
    """Return discovered SANE scanners and an optional error message."""
    if not has_sane():
        return [], "SANE (`scanimage`) is not installed. Install `sane-utils` (and `sane-airscan` for driverless Wi-Fi/eSCL scanners)."
    try:
        res = _run(["scanimage", "-f", "%d\t%v\t%m\t%t%n"], timeout=timeout)
        out = res.stdout.decode("utf-8", errors="replace")
        err = res.stderr.decode("utf-8", errors="replace").strip()
        scanners = parse_scanimage_list(out)
        if not scanners and res.returncode != 0:
            return [], err or "Failed to query SANE scanners."
        return scanners, ""
    except subprocess.TimeoutExpired:
        return [], "Scanner discovery timed out."
    except OSError as exc:
        return [], str(exc)


def build_scan_command(opts: ScanOptions, output_path: str) -> list[str]:
    cmd = [
        "scanimage",
        "--device-name", opts.device,
        "--format", "png",
        "--resolution", str(int(opts.resolution)),
        "--mode", opts.mode,
    ]
    if opts.source and opts.source.lower() != "default":
        cmd.extend(["--source", opts.source])
    if opts.paper_size in PAPER_SIZES_MM:
        w, h = PAPER_SIZES_MM[opts.paper_size]
        cmd.extend(["-x", f"{w:.1f}", "-y", f"{h:.1f}"])
    cmd.extend(["-o", output_path])
    return cmd


def scan_page(opts: ScanOptions, output_path: str, timeout: int = 120) -> tuple[bool, str]:
    """Scan a single page to PNG at `output_path`."""
    if not has_sane():
        return False, "SANE (`scanimage`) is not installed. Install `sane-utils`."
    if not opts.device:
        return False, "No scanner selected."
    cmd = build_scan_command(opts, output_path)
    try:
        res = _run(cmd, timeout=timeout)
        if res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            return True, output_path
        stderr = res.stderr.decode("utf-8", errors="replace").strip()
        # Some backends reject --source or -x/-y; retry with minimal safe arguments.
        if "unrecognized option" in stderr.lower() or "invalid argument" in stderr.lower():
            fallback = [
                "scanimage",
                "--device-name", opts.device,
                "--format", "png",
                "--resolution", str(int(opts.resolution)),
                "--mode", opts.mode,
                "-o", output_path,
            ]
            res2 = _run(fallback, timeout=timeout)
            if res2.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                return True, output_path
            stderr = res2.stderr.decode("utf-8", errors="replace").strip()
        return False, stderr or "Scan failed."
    except subprocess.TimeoutExpired:
        return False, "Scan timed out."
    except OSError as exc:
        return False, str(exc)


def scan_adf_batch(opts: ScanOptions, out_dir: str, prefix: str = "adf_page", timeout: int = 240) -> tuple[list[str], str]:
    """Scan all pages currently loaded in an Automatic Document Feeder using `scanimage --batch`."""
    if not has_sane():
        return [], "SANE (`scanimage`) is not installed. Install `sane-utils`."
    if not opts.device:
        return [], "No scanner selected."
    os.makedirs(out_dir, exist_ok=True)
    pattern = os.path.join(out_dir, f"{prefix}_%03d.png")
    cmd = [
        "scanimage",
        "--device-name", opts.device,
        "--format", "png",
        "--resolution", str(int(opts.resolution)),
        "--mode", opts.mode,
        "--source", opts.source if opts.source and opts.source.lower() != "default" else "ADF",
        f"--batch={pattern}",
    ]
    if opts.paper_size in PAPER_SIZES_MM:
        w, h = PAPER_SIZES_MM[opts.paper_size]
        cmd.extend(["-x", f"{w:.1f}", "-y", f"{h:.1f}"])
    try:
        res = _run(cmd, timeout=timeout)
        pages = sorted(
            os.path.join(out_dir, fn)
            for fn in os.listdir(out_dir)
            if fn.startswith(f"{prefix}_") and fn.endswith(".png")
        )
        if pages:
            return pages, ""
        stderr = res.stderr.decode("utf-8", errors="replace").strip()
        return [], stderr or "No pages were scanned from ADF."
    except subprocess.TimeoutExpired:
        return [], "ADF batch scan timed out."
    except OSError as exc:
        return [], str(exc)


def list_scanner_sources(device: str) -> list[str]:
    """Probe available `--source` options (Flatbed/ADF) for a SANE device."""
    defaults = ["Flatbed", "ADF", "Automatic Document Feeder", "Default"]
    if not has_sane() or not device:
        return defaults
    try:
        res = _run(["scanimage", "--device-name", device, "--help"], timeout=15)
        text = res.stdout.decode("utf-8", errors="replace")
        m = re.search(r"--source\s+([^\n\[]+)", text)
        if m:
            choices = [c.strip() for c in m.group(1).split("|") if c.strip()]
            if choices:
                return choices
    except (OSError, subprocess.SubprocessError):
        pass
    return defaults
