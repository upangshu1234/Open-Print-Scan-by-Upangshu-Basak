"""SANE scanning backend using `scanimage` (USB, network, and eSCL/AirScan)."""

from __future__ import annotations

try:
    import grp
except ImportError:  # Windows
    grp = None  # type: ignore[assignment]
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class ScannerInfo:
    device: str
    description: str
    vendor: str = ""
    model: str = ""
    is_virtual: bool = False
    virtual_kind: str = ""  # "" (real hardware) | "webcam" | "test"

    @property
    def is_webcam(self) -> bool:
        return self.virtual_kind == "webcam"

    def display_label(self) -> str:
        if self.virtual_kind == "webcam":
            name = self.description or self.device
            return f"{name} (Webcam — not a scanner)"
        if self.is_virtual:
            return f"{self.description} (Virtual test device)"
        return self.description


@dataclass
class ScannerDriverHint:
    driver: str
    summary: str
    detail: str
    severity: str = "info"  # "info" | "warn"


def classify_virtual_kind(device: str, description: str = "", vendor: str = "") -> str:
    """Classify a SANE device as ``""`` (real), ``"webcam"``, or ``"test"``."""
    dev_low = (device or "").lower().strip()
    desc_low = (description or "").lower()
    ven_low = (vendor or "").lower()
    if dev_low.startswith("v4l:"):
        return "webcam"
    if dev_low.startswith(("test:", "virtual:", "dummy:")):
        return "test"
    if "webcam" in desc_low and ("noname" in ven_low or "virtual" in desc_low):
        return "webcam"
    if "virtual device" in desc_low or ("noname" in ven_low and "virtual" in desc_low):
        return "test"
    if "sane test" in desc_low or "frontend-tester" in desc_low:
        return "test"
    return ""


def is_virtual_scanner(device: str, description: str = "", vendor: str = "") -> bool:
    """Detect virtual/test or webcam SANE devices (such as `test:0` or `v4l:/dev/video0`)."""
    return bool(classify_virtual_kind(device, description, vendor))


def split_real_and_virtual_scanners(scanners: list[ScannerInfo]) -> tuple[list[ScannerInfo], list[ScannerInfo]]:
    real = [s for s in scanners if not s.is_virtual]
    virt = [s for s in scanners if s.is_virtual]
    return real, virt


def selectable_scanners(scanners: list[ScannerInfo]) -> list[ScannerInfo]:
    """Return scanners suitable for Scan/Copy/Setup dropdowns.

    Always prefers real hardware; excludes ``v4l:`` webcams so a laptop camera
    never masquerades as a document scanner when real hardware is present or absent.
    Virtual ``test:`` devices are kept only as a fallback when no real scanners exist.
    """
    real, virt = split_real_and_virtual_scanners(scanners)
    if real:
        return real
    return [s for s in virt if s.virtual_kind != "webcam"]


def format_scanner_count(scanners: list[ScannerInfo]) -> str:
    real, virt = split_real_and_virtual_scanners(scanners)
    test_devs = [s for s in virt if s.virtual_kind != "webcam"]
    webcams = [s for s in virt if s.virtual_kind == "webcam"]
    if real:
        base = f"{len(real)} scanner{'s' if len(real) != 1 else ''}"
        if test_devs:
            return f"{base} (+{len(test_devs)} test device)"
        return base
    if test_devs:
        return "0 scanners (virtual test device available)"
    if webcams:
        return "0 scanners (webcam detected, not a scanner)"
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


@dataclass
class ScannerCapabilities:
    modes: list[str]
    resolutions: list[int]
    sources: list[str]


_CAPS_CACHE: dict[str, ScannerCapabilities] = {}


def _format_scanner_description(vendor: str, model: str, desc: str) -> str:
    """Ensure generic descriptions like 'USB scanner' include vendor & model."""
    v = (vendor or "").strip()
    m = (model or "").strip()
    d = (desc or "").strip()
    if not d:
        return f"{v} {m}".strip()
    # If description is generic (e.g. 'USB scanner') and omits model, prepend vendor + model.
    if m and _norm_model(m) not in _norm_model(d):
        prefix = f"{v} {m}".strip() if (v and v.lower() not in m.lower()) else m
        return f"{prefix} ({d})"
    return d


def parse_scanimage_list(output: str) -> list[ScannerInfo]:
    """Parse `scanimage -f '%d\\t%v\\t%m\\t%t%n'` or default `-L` output."""
    scanners: list[ScannerInfo] = []
    seen: set[str] = set()
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "\t" in line:
            parts = line.split("\t")
            if len(parts) >= 4:
                device, vendor, model, desc = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
                if not device or device in seen:
                    continue
                seen.add(device)
                vkind = classify_virtual_kind(device, desc, vendor)
                desc_s = desc or f"{vendor} {model}".strip()
                if not vkind:
                    desc_s = _format_scanner_description(vendor, model, desc)
                scanners.append(
                    ScannerInfo(
                        device=device,
                        description=desc_s,
                        vendor=vendor,
                        model=model,
                        is_virtual=bool(vkind),
                        virtual_kind=vkind,
                    )
                )
                continue
        m = re.match(r"device\s+`([^']+)'\s+is\s+a\s+(.+)", line)
        if m:
            dev_s, desc_s = m.group(1).strip(), m.group(2).strip()
            if not dev_s or dev_s in seen:
                continue
            seen.add(dev_s)
            vkind = classify_virtual_kind(dev_s, desc_s)
            scanners.append(
                ScannerInfo(
                    device=dev_s,
                    description=desc_s,
                    is_virtual=bool(vkind),
                    virtual_kind=vkind,
                )
            )
    # Real hardware first, then virtual test devices, then webcams.
    scanners.sort(key=lambda s: (0 if not s.is_virtual else (1 if s.virtual_kind == "test" else 2), s.description.lower()))
    return scanners


def _norm_model(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _user_in_scanner_group() -> bool:
    if grp is None or not hasattr(os, "getgroups"):
        return True
    try:
        scanner_gid = grp.getgrnam("scanner").gr_gid
    except KeyError:
        return True
    try:
        return scanner_gid in os.getgroups() or (hasattr(os, "geteuid") and os.geteuid() == 0)
    except OSError:
        return True


def _brother_usb_devices_present() -> list[str]:
    """Return lsusb lines for Brother USB hardware (vendor ID 04f9)."""
    if shutil.which("lsusb") is None:
        return []
    try:
        res = _run(["lsusb"], timeout=5)
        out = res.stdout.decode("utf-8", errors="replace")
        return [ln.strip() for ln in out.splitlines() if "04f9:" in ln.lower()]
    except (OSError, subprocess.SubprocessError):
        return []


def _brother_supported_models() -> list[str]:
    """Read supported model names from installed Brother brscan* ini files."""
    models: list[str] = []
    seen: set[str] = set()
    for base in (
        Path("/opt/brother/scanner/brscan4"),
        Path("/opt/brother/scanner/brscan5"),
        Path("/opt/brother/scanner/brscan3"),
    ):
        if not base.is_dir():
            continue
        ini_files = list(base.glob("*.ini")) + list(base.glob("models*/*.ini"))
        for ini in ini_files:
            try:
                text = ini.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for m in re.finditer(r'"([^"]+)"', text):
                model = m.group(1).strip()
                if model and model not in seen and ("DCP-" in model or "MFC-" in model or "ADS-" in model or "HL-" in model):
                    seen.add(model)
                    models.append(model)
    return models


def _brother_driver_installed() -> Optional[str]:
    """Return installed Brother SANE driver name (e.g. ``brscan4``) if present."""
    for name in ("brscan5", "brscan4", "brscan3"):
        if Path(f"/opt/brother/scanner/{name}").is_dir():
            return name
    for sane_dir in (Path("/usr/lib/x86_64-linux-gnu/sane"), Path("/usr/lib64/sane"), Path("/usr/lib/sane")):
        for name in ("brother5", "brother4", "brother3"):
            if list(sane_dir.glob(f"libsane-{name}.so*")):
                return name.replace("brother", "brscan")
    return None


def _brother_backend_enabled_in_dll(driver: str) -> bool:
    backend = driver.replace("brscan", "brother")
    dll_conf = Path("/etc/sane.d/dll.conf")
    try:
        for line in dll_conf.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s == backend:
                return True
    except OSError:
        pass
    return False


def detect_installed_scanner_hints(
    printer_names: Optional[list[str]] = None,
    detected_scanners: Optional[list[ScannerInfo]] = None,
) -> list[ScannerDriverHint]:
    """Inspect vendor scanner drivers & USB presence to explain missing real scanners."""
    real_s, _ = split_real_and_virtual_scanners(detected_scanners or [])
    if real_s:
        return []

    hints: list[ScannerDriverHint] = []
    brother_drv = _brother_driver_installed()
    brother_usb = _brother_usb_devices_present()
    norm_printers = {_norm_model(p): p for p in (printer_names or []) if p}

    if brother_drv:
        matched_models: list[str] = []
        if norm_printers:
            for model in _brother_supported_models():
                if _norm_model(model) in norm_printers:
                    matched_models.append(model)
        model_label = ", ".join(matched_models) if matched_models else "Brother scanner"

        if not _brother_backend_enabled_in_dll(brother_drv):
            backend = brother_drv.replace("brscan", "brother")
            hints.append(
                ScannerDriverHint(
                    driver=brother_drv,
                    summary=f"Enable {backend} in SANE",
                    detail=f"Brother driver {brother_drv} is installed, but '{backend}' is missing from /etc/sane.d/dll.conf.",
                    severity="warn",
                )
            )
        elif brother_usb:
            perm_tip = (
                " Add your user to the 'scanner' group (sudo usermod -aG scanner $USER) and replug the USB cable."
                if not _user_in_scanner_group()
                else " Try replugging the USB cable or checking udev rules in /etc/udev/rules.d/."
            )
            hints.append(
                ScannerDriverHint(
                    driver=brother_drv,
                    summary=f"{model_label} USB detected, SANE blocked",
                    detail=f"USB hardware is connected ({brother_usb[0]}), but SANE did not list it.{perm_tip}",
                    severity="warn",
                )
            )
        else:
            hints.append(
                ScannerDriverHint(
                    driver=brother_drv,
                    summary=f"{brother_drv} ready for {model_label}",
                    detail=(
                        f"Brother scanner driver ({brother_drv}) is installed, but no {model_label} "
                        "is currently connected over USB. Power it on, plug in the USB cable, and click Refresh."
                    ),
                    severity="info",
                )
            )
    elif brother_usb:
        hints.append(
            ScannerDriverHint(
                driver="brother-usb",
                summary="Brother USB device needs brscan4 driver",
                detail=f"Detected {brother_usb[0]}, but no Brother SANE driver (brscan4/brscan5) was found.",
                severity="warn",
            )
        )

    return hints


def list_scanners(timeout: int = 20) -> tuple[list[ScannerInfo], str]:
    """Return discovered SANE scanners and an optional error message."""
    if not has_sane():
        return [], "SANE (`scanimage`) is not installed. Install `sane-utils` (and `sane-airscan` for driverless Wi-Fi/eSCL scanners)."
    try:
        res = _run(["scanimage", "-f", "%d\t%v\t%m\t%t%n"], timeout=timeout)
        out = res.stdout.decode("utf-8", errors="replace")
        err = res.stderr.decode("utf-8", errors="replace").strip()
        scanners = parse_scanimage_list(out)

        # Fallback to plain `scanimage -L` if `-f` returned no parseable devices.
        if not scanners:
            res_l = _run(["scanimage", "-L"], timeout=timeout)
            out_l = res_l.stdout.decode("utf-8", errors="replace")
            err_l = res_l.stderr.decode("utf-8", errors="replace").strip()
            scanners = parse_scanimage_list(out_l)
            if not err:
                err = err_l
            if not scanners and (res.returncode < 0 or res_l.returncode < 0):
                detail = f" ({err})" if err else ""
                return [], f"A SANE scanner backend crashed while probing devices{detail}."
            if not scanners and res.returncode != 0 and res_l.returncode != 0:
                return [], err or "Failed to query SANE scanners."
        # Merge any user-saved direct-IP Wi-Fi/eSCL scanners (for subnets where mDNS is blocked).
        try:
            from openprintscan.backends import network

            existing = {s.device for s in scanners}
            for saved in network.load_saved_wifi_scanners():
                if saved.device_uri not in existing:
                    scanners.append(
                        ScannerInfo(
                            device=saved.device_uri,
                            description=f"{saved.name} (Wi-Fi)",
                            model=saved.model,
                            is_virtual=False,
                            virtual_kind="",
                        )
                    )
                    existing.add(saved.device_uri)
            scanners.sort(
                key=lambda s: (0 if not s.is_virtual else (1 if s.virtual_kind == "test" else 2), s.description.lower())
            )
        except Exception:
            pass
        return scanners, ""
    except subprocess.TimeoutExpired:
        return [], "Scanner discovery timed out."
    except OSError as exc:
        return [], str(exc)


def parse_scanner_capabilities(help_text: str) -> ScannerCapabilities:
    """Parse ``--mode``, ``--resolution``, and ``--source`` from ``scanimage --help``."""
    modes: list[str] = []
    m_mode = re.search(r"^\s*--mode\s+(.+?)(?:\s+\[[^\n]*\]\s*)?$", help_text, re.MULTILINE)
    if m_mode:
        raw_modes = m_mode.group(1).strip()
        # Strip trailing default bracket like `[24bit Color[Fast]]` while keeping brackets inside values like `Color[Fast]`.
        if raw_modes.endswith("]"):
            idx = raw_modes.rfind(" [")
            if idx != -1:
                raw_modes = raw_modes[:idx].strip()
        modes = [c.strip() for c in raw_modes.split("|") if c.strip()]

    resolutions: list[int] = []
    m_res = re.search(r"^\s*--resolution\s+([^\n]+)", help_text, re.MULTILINE)
    if m_res:
        raw_res = m_res.group(1).strip()
        raw_res = re.sub(r"\s+\[[^\]]+\]\s*$", "", raw_res)
        if "|" in raw_res:
            for tok in raw_res.split("|"):
                m_num = re.search(r"(\d+)", tok)
                if m_num:
                    resolutions.append(int(m_num.group(1)))
        else:
            m_rng = re.search(r"(\d+)\.\.(\d+)", raw_res)
            if m_rng:
                lo, hi = int(m_rng.group(1)), int(m_rng.group(2))
                resolutions = [d for d in (75, 100, 150, 200, 300, 400, 600, 1200, 2400) if lo <= d <= hi]
        resolutions = sorted(set(resolutions))

    sources: list[str] = []
    m_src = re.search(r"^\s*--source\s+(.+?)(?:\s+\[[^\n]*\]\s*)?$", help_text, re.MULTILINE)
    if m_src:
        raw_src = m_src.group(1).strip()
        if raw_src.endswith("]"):
            idx = raw_src.rfind(" [")
            if idx != -1:
                raw_src = raw_src[:idx].strip()
        sources = [c.strip() for c in raw_src.split("|") if c.strip()]

    return ScannerCapabilities(modes=modes, resolutions=resolutions, sources=sources)


def probe_scanner_capabilities(device: str, use_cache: bool = True) -> ScannerCapabilities:
    """Query supported modes, resolutions, and sources from a live SANE device."""
    if not device:
        return ScannerCapabilities(modes=[], resolutions=[], sources=[])
    if use_cache and device in _CAPS_CACHE:
        return _CAPS_CACHE[device]
    if not has_sane():
        return ScannerCapabilities(modes=[], resolutions=[], sources=[])
    try:
        res = _run(["scanimage", "--device-name", device, "--help"], timeout=20)
        text = res.stdout.decode("utf-8", errors="replace")
        caps = parse_scanner_capabilities(text)
        if caps.modes or caps.resolutions or caps.sources:
            _CAPS_CACHE[device] = caps
        return caps
    except (OSError, subprocess.SubprocessError):
        return ScannerCapabilities(modes=[], resolutions=[], sources=[])


def resolve_scan_mode(requested: str, available: list[str]) -> str:
    """Map standard UI mode names ('Color', 'Gray', 'Lineart') to backend-specific names.

    Brother brscan4, for instance, rejects 'Color'/'Gray'/'Lineart' and requires
    '24bit Color[Fast]', 'True Gray', or 'Black & White'.
    """
    req = (requested or "").strip()
    if not available:
        return req or "Color"
    req_low = req.lower()
    for m in available:
        if m.lower() == req_low:
            return m

    if req_low in ("color", "colour", "rgb", "24bit color"):
        for pat in ("24bit color", "color", "colour", "rgb"):
            for m in available:
                if pat in m.lower():
                    return m
    elif req_low in ("gray", "grey", "grayscale", "greyscale"):
        # Prefer True Gray / plain Gray over Error Diffusion halftone.
        for pat in ("true gray", "true grey"):
            for m in available:
                if pat in m.lower():
                    return m
        for m in available:
            ml = m.lower()
            if ("gray" in ml or "grey" in ml) and "diffusion" not in ml:
                return m
        for m in available:
            if "gray" in m.lower() or "grey" in m.lower():
                return m
    elif req_low in ("lineart", "bw", "b&w", "black & white", "black and white", "monochrome", "text"):
        for pat in ("black & white", "black and white", "lineart", "b&w", "monochrome", "halftone", "diffusion"):
            for m in available:
                if pat in m.lower():
                    return m

    return available[0]


def resolve_scan_source(requested: str, available: list[str]) -> str:
    """Match a requested scan source ('Flatbed', 'ADF', 'Default') to backend names."""
    req = (requested or "").strip()
    if not available:
        return "" if req.lower() == "default" else req
    req_low = req.lower()
    for s in available:
        if s.lower() == req_low:
            return s
    if req_low == "default":
        for s in available:
            if "flat" in s.lower():
                return s
        return available[0]
    if "flat" in req_low:
        for s in available:
            if "flat" in s.lower():
                return s
        return ""
    if "adf" in req_low or "feeder" in req_low or "automatic" in req_low:
        for s in available:
            sl = s.lower()
            if "adf" in sl or "feeder" in sl or "automatic" in sl:
                return s
        return ""
    return ""


def resolve_scan_resolution(requested: int, available: list[int]) -> int:
    """Keep requested DPI when supported, otherwise snap to the nearest valid DPI."""
    dpi = int(requested)
    if not available or dpi in available:
        return dpi
    return min(available, key=lambda v: abs(v - dpi))


def build_scan_command(
    opts: ScanOptions,
    output_path: str,
    caps: Optional[ScannerCapabilities] = None,
) -> list[str]:
    mode = resolve_scan_mode(opts.mode, caps.modes if caps else [])
    source = resolve_scan_source(opts.source, caps.sources if caps else [])
    dpi = resolve_scan_resolution(opts.resolution, caps.resolutions if caps else [])
    cmd = [
        "scanimage",
        "--device-name", opts.device,
        "--format", "png",
        "--resolution", str(dpi),
        "--mode", mode,
    ]
    if source and source.lower() != "default":
        cmd.extend(["--source", source])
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
    caps = probe_scanner_capabilities(opts.device)
    resolved_mode = resolve_scan_mode(opts.mode, caps.modes)
    resolved_dpi = resolve_scan_resolution(opts.resolution, caps.resolutions)
    cmd = build_scan_command(opts, output_path, caps=caps)
    try:
        res = _run(cmd, timeout=timeout)
        if res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            return True, output_path
        stderr = res.stderr.decode("utf-8", errors="replace").strip()
        err_low = stderr.lower()
        # Retry with minimal safe arguments (still using resolved mode & DPI).
        if any(tok in err_low for tok in ("unrecognized option", "unknown option", "invalid argument", "invalid value", "setting of option")):
            fallback = [
                "scanimage",
                "--device-name", opts.device,
                "--format", "png",
                "--resolution", str(resolved_dpi),
                "--mode", resolved_mode,
                "-o", output_path,
            ]
            res2 = _run(fallback, timeout=timeout)
            if res2.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                return True, output_path
            stderr2 = res2.stderr.decode("utf-8", errors="replace").strip()
            # Last resort: if --mode itself was rejected, let the backend use its native default mode.
            if "--mode" in stderr2.lower():
                fallback_nomode = [
                    "scanimage",
                    "--device-name", opts.device,
                    "--format", "png",
                    "--resolution", str(resolved_dpi),
                    "-o", output_path,
                ]
                res3 = _run(fallback_nomode, timeout=timeout)
                if res3.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                    return True, output_path
                stderr = res3.stderr.decode("utf-8", errors="replace").strip() or stderr2
            else:
                stderr = stderr2 or stderr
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
    caps = probe_scanner_capabilities(opts.device)
    req_src = opts.source if opts.source and opts.source.lower() != "default" else "ADF"
    resolved_src = resolve_scan_source(req_src, caps.sources)
    if caps.sources and not resolved_src:
        return [], "This scanner does not have an Automatic Document Feeder (ADF). Use Scan instead."
    resolved_mode = resolve_scan_mode(opts.mode, caps.modes)
    resolved_dpi = resolve_scan_resolution(opts.resolution, caps.resolutions)
    os.makedirs(out_dir, exist_ok=True)
    pattern = os.path.join(out_dir, f"{prefix}_%03d.png")
    cmd = [
        "scanimage",
        "--device-name", opts.device,
        "--format", "png",
        "--resolution", str(resolved_dpi),
        "--mode", resolved_mode,
        "--source", resolved_src or req_src,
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
    caps = probe_scanner_capabilities(device)
    return caps.sources if caps.sources else defaults
