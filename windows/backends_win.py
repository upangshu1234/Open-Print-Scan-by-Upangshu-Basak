"""Windows printing, WIA scanning, Wi-Fi setup, and diagnostics backend.

Uses built-in Windows 10/11 APIs (PowerShell PrintManagement, WIA COM, netsh)
plus optional pywin32/Pillow/Tesseract/Ghostscript when available.
Pure-Python parsing helpers are cross-platform so tests run on Linux and Windows.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from openprintscan import APP_NAME
from openprintscan.backends import imaging, network, ocr, pdf_tools, printers, settings
from windows import WIN_APP_VERSION

try:
    import win32api  # type: ignore[import-not-found]
    import win32con  # type: ignore[import-not-found]
    import win32print  # type: ignore[import-not-found]
    import win32ui  # type: ignore[import-not-found]
    from PIL import Image, ImageWin

    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


IS_WINDOWS = os.name == "nt" or sys.platform.startswith("win")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class WinPrinterInfo:
    name: str
    state: str = "idle"  # idle | printing | disabled | unknown
    status_message: str = ""
    port: str = ""
    driver: str = ""
    is_default: bool = False
    is_shared: bool = False
    is_network: bool = False


@dataclass
class WinPrintJob:
    job_id: str
    printer: str
    document: str
    owner: str
    status: str
    pages: str


@dataclass
class WinScannerInfo:
    device_id: str
    name: str
    manufacturer: str = ""
    kind: str = "scanner"  # scanner | wifi | camera
    is_virtual: bool = False

    def display_label(self) -> str:
        if self.kind == "camera" or self.is_virtual:
            return f"{self.name} (Camera — not a scanner)"
        if self.kind == "wifi":
            return f"{self.name} (Wi-Fi)"
        return self.name


def ps_quote(value: str) -> str:
    """Safely single-quote a string literal for PowerShell."""
    return "'" + (value or "").replace("'", "''") + "'"


def _run_ps(script: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    if not IS_WINDOWS:
        return subprocess.CompletedProcess(["powershell"], 1, "", "Not running on Windows.")
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )


def _as_list(parsed: object) -> list[dict]:
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    return []


def map_printer_status(raw_status: object) -> tuple[str, str]:
    """Map Windows PrinterStatus string/int to OpenPrintScan ('idle'|'printing'|'disabled')."""
    txt = str(raw_status or "").strip()
    low = txt.lower()
    if low in ("", "0", "normal", "ready", "idle"):
        return "idle", ""
    if any(k in low for k in ("printing", "busy", "processing", "warming", "1", "2")):
        return "printing", txt
    if any(k in low for k in ("offline", "error", "jam", "out of paper", "paused", "door", "toner", "stopped")):
        return "disabled", txt
    return "idle", txt


def parse_printers_json(raw_json: str, default_name: str = "") -> list[WinPrinterInfo]:
    text = (raw_json or "").strip()
    if not text:
        return []
    try:
        items = _as_list(json.loads(text))
    except ValueError:
        return []
    out: list[WinPrinterInfo] = []
    def_low = (default_name or "").strip().lower()
    for it in items:
        name = str(it.get("Name") or "").strip()
        if not name:
            continue
        port = str(it.get("PortName") or "").strip()
        driver = str(it.get("DriverName") or "").strip()
        state, msg = map_printer_status(it.get("PrinterStatus"))
        is_net = any(tok in port.lower() for tok in ("ipp", "http", "wsd", "tcp", "socket")) or bool(
            re.match(r"^(?:IP_)?\d{1,3}(?:\.\d{1,3}){3}", port)
        )
        is_def = bool(it.get("Default")) or (def_low != "" and name.lower() == def_low)
        out.append(
            WinPrinterInfo(
                name=name,
                state=state,
                status_message=msg,
                port=port,
                driver=driver,
                is_default=is_def,
                is_shared=bool(it.get("Shared")),
                is_network=is_net,
            )
        )
    out.sort(key=lambda p: (not p.is_default, p.name.lower()))
    return out


def list_printers() -> list[WinPrinterInfo]:
    if not IS_WINDOWS:
        return []
    default_name = ""
    if HAS_WIN32:
        try:
            default_name = win32print.GetDefaultPrinter()
        except Exception:
            default_name = ""
    script = (
        "$def = (Get-CimInstance Win32_Printer -ErrorAction SilentlyContinue | Where-Object { $_.Default -eq $true } | Select-Object -First 1 -ExpandProperty Name); "
        "Get-Printer -ErrorAction SilentlyContinue | Select-Object Name,PortName,DriverName,PrinterStatus,Shared,"
        "@{Name='Default';Expression={ $_.Name -eq $def }} | ConvertTo-Json -Compress"
    )
    res = _run_ps(script, timeout=15)
    parsed = parse_printers_json(res.stdout, default_name=default_name)
    if parsed:
        return parsed
    if HAS_WIN32:
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
            out: list[WinPrinterInfo] = []
            for p in win32print.EnumPrinters(flags, None, 2):
                name = str(p.get("pPrinterName") or "")
                port = str(p.get("pPortName") or "")
                driver = str(p.get("pDriverName") or "")
                is_def = bool(default_name and name.lower() == default_name.lower())
                out.append(
                    WinPrinterInfo(
                        name=name,
                        state="idle",
                        port=port,
                        driver=driver,
                        is_default=is_def,
                        is_network="wsd" in port.lower() or "ipp" in port.lower(),
                    )
                )
            out.sort(key=lambda x: (not x.is_default, x.name.lower()))
            return out
        except Exception:
            pass
    return []


def parse_jobs_json(raw_json: str) -> list[WinPrintJob]:
    text = (raw_json or "").strip()
    if not text:
        return []
    try:
        items = _as_list(json.loads(text))
    except ValueError:
        return []
    out: list[WinPrintJob] = []
    for it in items:
        jid = str(it.get("ID") or it.get("Id") or "").strip()
        if not jid:
            continue
        out.append(
            WinPrintJob(
                job_id=jid,
                printer=str(it.get("PrinterName") or ""),
                document=str(it.get("DocumentName") or "Document"),
                owner=str(it.get("UserName") or ""),
                status=str(it.get("JobStatus") or "Queued"),
                pages=str(it.get("TotalPages") or ""),
            )
        )
    return out


def list_jobs(printer_name: str = "") -> list[WinPrintJob]:
    if not IS_WINDOWS:
        return []
    target = (
        f"Get-PrintJob -PrinterName {ps_quote(printer_name)} -ErrorAction SilentlyContinue"
        if printer_name
        else "Get-Printer -ErrorAction SilentlyContinue | ForEach-Object { Get-PrintJob -PrinterName $_.Name -ErrorAction SilentlyContinue }"
    )
    script = f"{target} | Select-Object ID,PrinterName,DocumentName,UserName,JobStatus,TotalPages | ConvertTo-Json -Compress"
    res = _run_ps(script, timeout=15)
    return parse_jobs_json(res.stdout)


def cancel_job(printer_name: str, job_id: str) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "Print queue cancellation requires Windows."
    try:
        jid_int = int(job_id)
    except ValueError:
        return False, "Invalid job ID."
    script = f"Remove-PrintJob -PrinterName {ps_quote(printer_name)} -ID {jid_int} -ErrorAction Stop"
    res = _run_ps(script, timeout=15)
    if res.returncode == 0:
        return True, f"Cancelled job {jid_int} on {printer_name}."
    return False, (res.stderr or res.stdout).strip() or "Failed to cancel print job."


def _print_image_gdi(image_path: str, printer_name: str, copies: int = 1, grayscale: bool = False, landscape: bool = False) -> tuple[bool, str]:
    if not HAS_WIN32:
        return False, "Direct image printing requires pywin32."
    try:
        img = Image.open(image_path)
        if grayscale:
            img = img.convert("L").convert("RGB")
        else:
            img = img.convert("RGB")
        if landscape and img.width < img.height:
            img = img.rotate(90, expand=True)

        for _ in range(max(1, min(99, int(copies)))):
            hdc = win32ui.CreateDC()
            hdc.CreatePrinterDC(printer_name)
            try:
                pw = hdc.GetDeviceCaps(win32con.HORZRES)
                ph = hdc.GetDeviceCaps(win32con.VERTRES)
                scale = min(pw / img.width, ph / img.height)
                dw = max(1, int(img.width * scale))
                dh = max(1, int(img.height * scale))
                x0 = (pw - dw) // 2
                y0 = (ph - dh) // 2
                hdc.StartDoc(os.path.basename(image_path))
                hdc.StartPage()
                dib = ImageWin.Dib(img)
                dib.draw(hdc.GetHandleOutput(), (x0, y0, x0 + dw, y0 + dh))
                hdc.EndPage()
                hdc.EndDoc()
            finally:
                hdc.DeleteDC()
        return True, f"Sent '{os.path.basename(image_path)}' ({copies} copy) to {printer_name}."
    except Exception as exc:
        return False, str(exc)


def print_file(
    file_path: str,
    printer_name: str,
    copies: int = 1,
    grayscale: bool = False,
    orientation: str = "portrait",
    watermark: str = "",
) -> tuple[bool, str]:
    """Print an image, PDF, or document on Windows."""
    if not IS_WINDOWS:
        return False, "Windows printing is only available on Windows."
    if not os.path.isfile(file_path):
        return False, f"File not found: {file_path}"
    if not printer_name:
        return False, "Select a printer first."

    tmp_dir: Optional[str] = None
    target = file_path
    ext = Path(file_path).suffix.lower()
    image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

    try:
        if ext in image_exts:
            if watermark.strip():
                tmp_dir = tempfile.mkdtemp(prefix="ops_win_prn_")
                wm_img = os.path.join(tmp_dir, "wm.png")
                with Image.open(file_path) as im:
                    imaging.add_watermark_to_image(im, watermark.strip()).save(wm_img)
                target = wm_img
            if HAS_WIN32:
                return _print_image_gdi(target, printer_name, copies=copies, grayscale=grayscale, landscape=(orientation == "landscape"))

        # PDFs / documents: render PDF pages via Poppler if present for reliable printer targeting & grayscale,
        # otherwise fall back to Windows ShellExecute PrintTo handler.
        if ext == ".pdf" and printers.has_poppler() and HAS_WIN32:
            tmp_dir = tempfile.mkdtemp(prefix="ops_win_pdf_")
            pages, _err = printers.pdf_to_png_pages(target, tmp_dir, dpi=200)
            if pages:
                for p_idx, page_png in enumerate(pages):
                    if watermark.strip():
                        with Image.open(page_png) as im:
                            imaging.add_watermark_to_image(im, watermark.strip()).save(page_png)
                    ok, msg = _print_image_gdi(page_png, printer_name, copies=copies, grayscale=grayscale, landscape=(orientation == "landscape"))
                    if not ok:
                        return False, f"Failed on page {p_idx + 1}: {msg}"
                return True, f"Sent {len(pages)} page(s) of '{os.path.basename(file_path)}' to {printer_name}."

        if HAS_WIN32:
            for _ in range(max(1, min(99, int(copies)))):
                win32api.ShellExecute(0, "printto", target, f'"{printer_name}"', ".", 0)
            return True, f"Sent '{os.path.basename(file_path)}' to {printer_name}."

        script = f"Start-Process -FilePath {ps_quote(target)} -Verb PrintTo -ArgumentList {ps_quote(printer_name)}"
        res = _run_ps(script, timeout=30)
        if res.returncode == 0:
            return True, f"Sent '{os.path.basename(file_path)}' to {printer_name}."
        return False, (res.stderr or res.stdout).strip() or "Windows could not print this file."
    except Exception as exc:
        return False, str(exc)
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def print_test_page(printer_name: str) -> tuple[bool, str]:
    tmp_dir = tempfile.mkdtemp(prefix="ops_win_test_")
    try:
        out_png = os.path.join(tmp_dir, "test_page.png")
        out_pdf = os.path.join(tmp_dir, "test_page.pdf")
        ok, msg = printers.generate_test_page(out_pdf, printer_name=printer_name or "Windows Printer")
        if not ok:
            return False, msg
        if HAS_WIN32:
            # Render directly to PNG so GDI prints reliably without needing an external PDF viewer.
            from datetime import datetime
            from PIL import Image, ImageDraw

            img = Image.new("RGB", (1240, 1754), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.rectangle([40, 40, 1200, 1714], outline="#1c71d8", width=6)
            draw.text((100, 110), "OpenPrintScan Test Page (Windows)", fill="#1c71d8")
            draw.text((100, 160), f"Printer: {printer_name}", fill="#241f31")
            draw.text((100, 200), f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", fill="#5e5c64")
            draw.text((100, 240), "Made by Upangshu Basak  •  Open-source Print & Scan Suite", fill="#5e5c64")
            swatches = [("#00a8e8", "C"), ("#d81b60", "M"), ("#f5c211", "Y"), ("#241f31", "K"), ("#e01b24", "R"), ("#26a269", "G"), ("#1c71d8", "B")]
            for i, (col, _lbl) in enumerate(swatches):
                x0 = 100 + i * 145
                draw.rectangle([x0, 320, x0 + 125, 440], fill=col)
            draw.rectangle([100, 520, 1140, 1200], outline="#241f31", width=3)
            draw.line([(100, 520), (1140, 1200)], fill="#1c71d8", width=3)
            draw.line([(1140, 520), (100, 1200)], fill="#26a269", width=3)
            img.save(out_png)
            return _print_image_gdi(out_png, printer_name, copies=1)
        return print_file(out_pdf, printer_name, copies=1)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def parse_wia_scanners_json(raw_json: str) -> list[WinScannerInfo]:
    text = (raw_json or "").strip()
    if not text:
        return []
    try:
        items = _as_list(json.loads(text))
    except ValueError:
        return []
    out: list[WinScannerInfo] = []
    for it in items:
        dev_id = str(it.get("DeviceID") or "").strip()
        if not dev_id:
            continue
        name = str(it.get("Name") or "Scanner").strip()
        mfg = str(it.get("Manufacturer") or "").strip()
        dtype = int(it.get("Type") or 1)
        # WIA DeviceType: 1 = Scanner, 2 = Camera, 3 = Video
        is_cam = dtype in (2, 3) or "webcam" in name.lower()
        out.append(
            WinScannerInfo(
                device_id=dev_id,
                name=name,
                manufacturer=mfg,
                kind="camera" if is_cam else "scanner",
                is_virtual=is_cam,
            )
        )
    out.sort(key=lambda s: (s.is_virtual, s.name.lower()))
    return out


def list_scanners() -> list[WinScannerInfo]:
    """List Windows WIA scanners (USB, Brother, HP, Epson, Canon, WSD/AirScan) plus saved Wi-Fi scanners."""
    scanners: list[WinScannerInfo] = []
    if IS_WINDOWS:
        script = (
            "$dm = New-Object -ComObject WIA.DeviceManager; "
            "$out = @(); "
            "foreach ($info in $dm.DeviceInfos) { "
            "  $name = ''; try { $name = $info.Properties('Name').Value } catch {}; "
            "  $mfg = ''; try { $mfg = $info.Properties('Manufacturer').Value } catch {}; "
            "  $out += [PSCustomObject]@{ DeviceID = [string]$info.DeviceID; Name = [string]$name; Manufacturer = [string]$mfg; Type = [int]$info.Type } "
            "}; "
            "$out | ConvertTo-Json -Compress"
        )
        res = _run_ps(script, timeout=15)
        scanners = parse_wia_scanners_json(res.stdout)

    existing = {s.device_id for s in scanners}
    for saved in network.load_saved_wifi_scanners():
        if saved.device_uri not in existing:
            scanners.append(
                WinScannerInfo(
                    device_id=saved.device_uri,
                    name=saved.name,
                    manufacturer="Wi-Fi",
                    kind="wifi",
                    is_virtual=False,
                )
            )
            existing.add(saved.device_uri)
    scanners.sort(key=lambda s: (s.is_virtual, s.kind == "wifi", s.name.lower()))
    return scanners


def build_wia_scan_script(device_id: str, tmp_out: str, dpi: int = 300, mode: str = "Color", paper_size: str = "A4") -> str:
    """Build PowerShell WIA scan script with SubType range clamping and format GUID fallback."""
    # WIA Current Intent: 1 = Color, 2 = Grayscale, 4 = Text (B&W)
    mode_low = (mode or "Color").lower()
    intent = 1 if "color" in mode_low else (2 if "gray" in mode_low else 4)
    paper_mm = {
        "A4": (210.0, 297.0),
        "A5": (148.0, 210.0),
        "Letter": (215.9, 279.4),
        "Legal": (215.9, 355.6),
    }
    w_mm, h_mm = paper_mm.get(paper_size, (210.0, 297.0))
    # WIA PNG format GUID = {B96B3CAF-0728-11D3-9D7B-0000F81EF32E}
    # Property IDs: 6146=Intent, 6147=XRes, 6148=YRes, 6151=XExtent, 6152=YExtent
    return (
        f"$ErrorActionPreference = 'Stop'; "
        f"$dm = New-Object -ComObject WIA.DeviceManager; "
        f"$target = $null; "
        f"foreach ($i in $dm.DeviceInfos) {{ if ([string]$i.DeviceID -eq {ps_quote(device_id)}) {{ $target = $i; break }} }}; "
        f"if (-not $target) {{ throw 'Scanner is disconnected or unavailable.' }}; "
        f"$dev = $target.Connect(); "
        f"$item = $dev.Items.Item(1); "
        f"function SetPropClamped($obj, $id, $val) {{ "
        f"  try {{ foreach ($p in $obj.Properties) {{ if ($p.PropertyID -eq $id) {{ "
        f"    $v = [int]$val; "
        f"    try {{ if ($p.SubType -eq 1) {{ $min = [int]$p.SubTypeMin; $max = [int]$p.SubTypeMax; if ($v -lt $min) {{ $v = $min }}; if ($v -gt $max) {{ $v = $max }} }} }} catch {{}}; "
        f"    $p.Value = $v; break }} }} }} catch {{}} "
        f"}}; "
        f"$dpi = {int(dpi)}; "
        f"SetPropClamped $item 6146 {intent}; "
        f"SetPropClamped $item 6147 $dpi; "
        f"SetPropClamped $item 6148 $dpi; "
        f"SetPropClamped $item 6151 ([int]([math]::Round(({w_mm} / 25.4) * $dpi))); "
        f"SetPropClamped $item 6152 ([int]([math]::Round(({h_mm} / 25.4) * $dpi))); "
        f"try {{ $img = $item.Transfer('{{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}}') }} catch {{ $img = $item.Transfer() }}; "
        f"if (Test-Path {ps_quote(tmp_out)}) {{ Remove-Item -Force {ps_quote(tmp_out)} }}; "
        f"$img.SaveFile({ps_quote(tmp_out)});"
    )


def scan_page(
    device_id: str,
    output_png: str,
    dpi: int = 300,
    mode: str = "Color",
    paper_size: str = "A4",
) -> tuple[bool, str]:
    """Capture a single page from a Windows WIA scanner directly to PNG."""
    if not IS_WINDOWS:
        return False, "WIA scanning is only available on Windows."
    if not device_id:
        return False, "No scanner selected."
    if device_id.lower().startswith(("escl:", "airscan:")):
        return False, "Direct eSCL scanning from Windows requires adding the scanner via Windows Settings → Printers & scanners (WSD/AirScan) so it appears as a WIA device."

    tmp_bmp = output_png + ".tmp.bmp"
    script = build_wia_scan_script(device_id, tmp_bmp, dpi=dpi, mode=mode, paper_size=paper_size)
    res = _run_ps(script, timeout=180)
    if res.returncode != 0 or not os.path.isfile(tmp_bmp):
        return False, (res.stderr or res.stdout).strip() or "WIA scan failed. Check that the scanner is powered on and not busy."
    try:
        from PIL import Image

        with Image.open(tmp_bmp) as im:
            im.save(output_png, "PNG")
        return True, output_png
    except Exception as exc:
        return False, str(exc)
    finally:
        if os.path.exists(tmp_bmp):
            try:
                os.unlink(tmp_bmp)
            except OSError:
                pass


def parse_netsh_wifi(output: str) -> str:
    """Parse ``netsh wlan show interfaces`` output for active SSID."""
    state = ""
    ssid = ""
    for line in (output or "").splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "state":
            state = v.lower()
        elif k == "ssid" and v:
            ssid = v
    if state == "connected" and ssid:
        return f"Connected to Wi-Fi: {ssid}"
    return "Wi-Fi / LAN ready"


def wifi_connection_summary() -> str:
    if not IS_WINDOWS:
        return network.wifi_connection_summary()
    try:
        res = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_netsh_wifi(res.stdout)
    except (OSError, subprocess.SubprocessError):
        return "Wi-Fi / LAN ready"


def add_wifi_printer(name: str, uri: str, host_ip: str = "") -> tuple[bool, str]:
    """Add a Wi-Fi IPP or RAW TCP/IP printer on Windows 10/11."""
    if not IS_WINDOWS:
        return False, "Adding a Windows printer requires Windows."
    safe_name = network.sanitize_printer_name(name)
    if uri.lower().startswith(("ipp://", "ipps://")):
        script = f"Add-Printer -Name {ps_quote(safe_name)} -IppURL {ps_quote(uri)} -ErrorAction Stop"
    elif host_ip:
        port_name = f"OPS_{host_ip}"
        script = (
            f"if (-not (Get-PrinterPort -Name {ps_quote(port_name)} -ErrorAction SilentlyContinue)) {{ "
            f"  Add-PrinterPort -Name {ps_quote(port_name)} -PrinterHostAddress {ps_quote(host_ip)} -ErrorAction Stop "
            f"}}; "
            f"Add-Printer -Name {ps_quote(safe_name)} -PortName {ps_quote(port_name)} -DriverName 'Microsoft IPP Class Driver' -ErrorAction Stop"
        )
    else:
        return False, "Provide an IPP URL or IP address."
    res = _run_ps(script, timeout=30)
    if res.returncode == 0:
        return True, f"Added Wi-Fi printer '{safe_name}'."
    return False, (res.stderr or res.stdout).strip() or "Could not add Wi-Fi printer."


def find_tesseract_windows() -> Optional[str]:
    found = ocr.find_tesseract()
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def redact_windows_paths(text: str) -> str:
    """Strip personal Windows and Linux home paths for safe diagnostic sharing."""
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\s'\"]+", r"~", text)
    text = re.sub(r"/home/[^/\s'\"]+", "~", text)
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if user and len(user) >= 3:
        text = re.sub(rf"\b{re.escape(user)}\b", "<user>", text)
    return text


def build_diagnostic_report(
    printer_list: list[WinPrinterInfo],
    scanner_list: list[WinScannerInfo],
    job_count: int = 0,
) -> str:
    real_s = [s for s in scanner_list if not s.is_virtual]
    cams = [s for s in scanner_list if s.is_virtual]
    lines = [
        f"{APP_NAME} {WIN_APP_VERSION} (Windows) Diagnostic Report",
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {platform.python_version()}",
        f"Network: {wifi_connection_summary()}",
        "",
        "Capabilities:",
        f"  - Windows Printing (Spooler/pywin32): {'available' if (IS_WINDOWS and HAS_WIN32) else ('powershell' if IS_WINDOWS else 'non-windows')}",
        f"  - WIA Scanning: {'available' if IS_WINDOWS else 'non-windows'}",
        f"  - Tesseract OCR: {'available' if (find_tesseract_windows() or ocr.has_tesseract()) else 'missing'}",
        f"  - Ghostscript (PDF compress/encrypt/PDF-A): {'available' if imaging.has_ghostscript() else 'missing'}",
        f"  - Poppler (PDF render/preview): {'available' if printers.has_poppler() else 'missing'}",
        "",
        f"Printers: {len(printer_list)}",
    ]
    for p in printer_list:
        tag = " [default]" if p.is_default else ""
        lines.append(f"  - {p.name}{tag}: state={p.state}, port={p.port}")
    lines.append(f"Scanners (real): {len(real_s)} (cameras ignored: {len(cams)})")
    for s in real_s:
        lines.append(f"  - {s.display_label()}")
    lines.append(f"Active print jobs: {job_count}")
    return redact_windows_paths("\n".join(lines))
