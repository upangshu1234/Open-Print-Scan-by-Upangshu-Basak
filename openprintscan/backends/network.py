"""Wi-Fi / LAN printer and scanner discovery, probing, and setup helpers."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from openprintscan.backends.settings import config_dir


ALLOWED_PRINTER_SCHEMES = ("ipp://", "ipps://", "socket://", "lpd://", "http://", "https://")
ALLOWED_SCANNER_PREFIXES = ("escl:", "airscan:", "brother4:net", "brother5:net", "brother3:net", "http://", "https://")


@dataclass
class WifiDevice:
    name: str
    kind: str  # "printer" | "scanner"
    service_type: str  # human label, e.g. "IPP Printer (Wi-Fi)"
    host: str = ""
    address: str = ""
    port: str = ""
    protocol: str = ""  # mDNS service or port tag
    uri: str = ""
    is_ipv6: bool = False
    model: str = ""


@dataclass
class SavedWifiScanner:
    name: str
    device_uri: str
    address: str = ""
    model: str = ""


def _run(cmd: list[str], timeout: int = 12) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={**os.environ, "LC_ALL": "C"},
    )


def _wifi_scanners_path() -> Path:
    return config_dir() / "wifi_scanners.json"


def load_saved_wifi_scanners() -> list[SavedWifiScanner]:
    try:
        path = _wifi_scanners_path()
    except OSError:
        return []
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        out: list[SavedWifiScanner] = []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and item.get("device_uri"):
                    out.append(
                        SavedWifiScanner(
                            name=str(item.get("name") or item["device_uri"]),
                            device_uri=str(item["device_uri"]),
                            address=str(item.get("address") or ""),
                            model=str(item.get("model") or ""),
                        )
                    )
        return out
    except (OSError, ValueError, TypeError):
        return []


def save_wifi_scanners(items: list[SavedWifiScanner]) -> None:
    path = _wifi_scanners_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(x) for x in items], indent=2), encoding="utf-8")


def add_saved_wifi_scanner(name: str, device_uri: str, address: str = "", model: str = "") -> tuple[bool, str]:
    uri = (device_uri or "").strip()
    if not uri or not uri.lower().startswith(ALLOWED_SCANNER_PREFIXES):
        return False, "Invalid scanner URI. Expected escl:, airscan:, http://, https://, or brother4:net..."
    if uri.lower().startswith(("http://", "https://")):
        uri = f"escl:{uri}"
    items = [x for x in load_saved_wifi_scanners() if x.device_uri != uri]
    clean_name = (name or "").strip() or (f"Wi-Fi Scanner ({address})" if address else uri)
    items.append(SavedWifiScanner(name=clean_name, device_uri=uri, address=address.strip(), model=model.strip()))
    save_wifi_scanners(items)
    return True, f"Saved Wi-Fi scanner '{clean_name}' ({uri})."


def remove_saved_wifi_scanner(device_uri: str) -> tuple[bool, str]:
    items = load_saved_wifi_scanners()
    kept = [x for x in items if x.device_uri != device_uri]
    if len(kept) == len(items):
        return False, "Wi-Fi scanner not found."
    save_wifi_scanners(kept)
    return True, "Removed saved Wi-Fi scanner."


def sanitize_printer_name(name: str) -> str:
    """Convert a display name into a valid CUPS queue name ([A-Za-z0-9_-])."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    if not cleaned:
        return "WiFi_Printer"
    return cleaned[:64]


def _unescape_avahi(text: str) -> str:
    """Decode Avahi decimal escapes like \\032 (space) and \\046 (.)."""
    return re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), text)


def _parse_txt_record(txt_field: str) -> dict[str, str]:
    """Parse Avahi's quoted TXT field list into a lowercase-key dict."""
    result: dict[str, str] = {}
    if not txt_field:
        return result
    try:
        tokens = shlex.split(txt_field)
    except ValueError:
        tokens = re.findall(r'"([^"]*)"', txt_field)
    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            result[k.strip().lower()] = _unescape_avahi(v.strip())
    return result


def _is_ipv6(addr: str) -> bool:
    return ":" in (addr or "")


def _fmt_host_for_uri(addr: str) -> str:
    return f"[{addr}]" if _is_ipv6(addr) and not addr.startswith("[") else addr


def parse_avahi_output(raw_output: str, service_filter: str = "") -> list[WifiDevice]:
    """Parse ``avahi-browse -r -p -t`` output into ``WifiDevice`` entries."""
    service_meta = {
        "_ipp._tcp": ("printer", "IPP Printer (Wi-Fi/LAN)"),
        "_ipps._tcp": ("printer", "IPPS Printer (TLS)"),
        "_pdl-datastream._tcp": ("printer", "RAW / JetDirect Printer"),
        "_printer._tcp": ("printer", "LPD Printer"),
        "_uscan._tcp": ("scanner", "eSCL / AirScan Scanner"),
        "_uscans._tcp": ("scanner", "eSCL / AirScan Scanner (TLS)"),
    }
    raw_devices: list[WifiDevice] = []
    for line in (raw_output or "").splitlines():
        if not line.startswith("="):
            continue
        parts = line.split(";", 9)
        if len(parts) < 9:
            continue
        name = _unescape_avahi(parts[3].strip())
        svc = (parts[4].strip() or service_filter).lower()
        host = parts[6].strip()
        addr = parts[7].strip()
        port = parts[8].strip()
        txt_raw = parts[9] if len(parts) >= 10 else ""
        if svc not in service_meta:
            continue
        kind, label = service_meta[svc]
        txt = _parse_txt_record(txt_raw)
        model = txt.get("ty") or txt.get("note") or ""
        addr_uri = _fmt_host_for_uri(addr)

        if svc == "_ipp._tcp":
            rp = txt.get("rp", "ipp/print").lstrip("/")
            uri = f"ipp://{addr_uri}:{port}/{rp}"
        elif svc == "_ipps._tcp":
            rp = txt.get("rp", "ipp/print").lstrip("/")
            uri = f"ipps://{addr_uri}:{port}/{rp}"
        elif svc == "_pdl-datastream._tcp":
            uri = f"socket://{addr_uri}:{port}"
        elif svc == "_printer._tcp":
            rp = txt.get("rp", "binary_p1").lstrip("/")
            uri = f"lpd://{addr_uri}/{rp}"
        elif svc == "_uscan._tcp":
            rs = txt.get("rs", "eSCL").strip("/")
            uri = f"escl:http://{addr_uri}:{port}/{rs}"
        elif svc == "_uscans._tcp":
            rs = txt.get("rs", "eSCL").strip("/")
            uri = f"escl:https://{addr_uri}:{port}/{rs}"
        else:
            continue

        raw_devices.append(
            WifiDevice(
                name=name or model or addr,
                kind=kind,
                service_type=label,
                host=host,
                address=addr,
                port=port,
                protocol=svc,
                uri=uri,
                is_ipv6=_is_ipv6(addr),
                model=model,
            )
        )

    # Prefer IPv4 over IPv6 when the same (kind, name, protocol) advertises both.
    raw_devices.sort(key=lambda d: (d.kind != "printer", d.is_ipv6, d.name.lower(), d.service_type))
    deduped: list[WifiDevice] = []
    seen_logical: set[tuple[str, str, str]] = set()
    for d in raw_devices:
        key = (d.kind, d.name.lower(), d.protocol)
        if key in seen_logical:
            continue
        seen_logical.add(key)
        deduped.append(d)
    return deduped


def discover_wifi_devices(timeout: int = 6) -> list[WifiDevice]:
    """Discover Wi-Fi/LAN printers and AirScan scanners via Avahi mDNS."""
    if shutil.which("avahi-browse") is None:
        return []
    services = [
        "_ipp._tcp",
        "_ipps._tcp",
        "_pdl-datastream._tcp",
        "_uscan._tcp",
        "_uscans._tcp",
    ]
    combined: list[str] = []
    for svc in services:
        try:
            res = _run(["avahi-browse", "-r", "-p", "-t", svc], timeout=timeout)
            if res.stdout:
                combined.append(res.stdout)
        except (OSError, subprocess.SubprocessError):
            continue
    return parse_avahi_output("\n".join(combined))


def build_lpadmin_command(name: str, uri: str, set_default: bool = False) -> tuple[Optional[list[str]], str]:
    """Validate inputs and construct a safe driverless ``lpadmin`` command."""
    clean_uri = (uri or "").strip()
    if not clean_uri or not clean_uri.lower().startswith(ALLOWED_PRINTER_SCHEMES):
        return None, "Invalid printer URI. Use ipp://, ipps://, socket://, or lpd://."
    if any(ch in clean_uri for ch in ("\n", "\r", "\x00")):
        return None, "Printer URI contains invalid characters."
    queue = sanitize_printer_name(name)
    cmd = ["lpadmin", "-p", queue, "-E", "-v", clean_uri]
    if clean_uri.lower().startswith(("ipp://", "ipps://")):
        cmd.extend(["-m", "everywhere"])
    return cmd, queue


def add_wifi_printer(name: str, uri: str, set_default: bool = False) -> tuple[bool, str]:
    """Register a Wi-Fi/network printer in CUPS (driverless IPP Everywhere when IPP/IPPS)."""
    if shutil.which("lpadmin") is None:
        return False, "`lpadmin` is not installed. Install `cups` to add Wi-Fi printers."
    cmd, queue_or_err = build_lpadmin_command(name, uri, set_default=set_default)
    if cmd is None:
        return False, queue_or_err
    queue = queue_or_err
    try:
        res = _run(cmd, timeout=30)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip() or "CUPS could not add the printer."
            if "forbidden" in err.lower() or "unauthorized" in err.lower() or "permission" in err.lower():
                err += " Ensure your user is in the `lpadmin` group (or run with sudo)."
            return False, err
        if set_default:
            _run(["lpadmin", "-d", queue], timeout=10)
        return True, f"Added Wi-Fi printer '{queue}' ({uri})."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def remove_printer(name: str) -> tuple[bool, str]:
    """Remove a CUPS printer queue."""
    if shutil.which("lpadmin") is None:
        return False, "`lpadmin` is not installed."
    if not name or name.startswith("-"):
        return False, "Invalid printer name."
    try:
        res = _run(["lpadmin", "-x", name], timeout=15)
        if res.returncode == 0:
            return True, f"Removed printer '{name}'."
        return False, (res.stderr or res.stdout).strip() or f"Failed to remove '{name}'."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def _tcp_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _probe_escl_endpoint(host: str, port: int, tls: bool = False, timeout: float = 2.0) -> bool:
    scheme = "https" if tls else "http"
    host_fmt = _fmt_host_for_uri(host)
    url = f"{scheme}://{host_fmt}:{port}/eSCL/ScannerCapabilities"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            return 200 <= getattr(resp, "status", 0) < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def probe_ip_device(host: str, timeout: float = 1.5) -> list[WifiDevice]:
    """Probe a single IP/hostname for Wi-Fi printing and scanning ports."""
    target = (host or "").strip()
    if not target or any(ch in target for ch in ("/", " ", "\n", "\r")):
        return []
    host_fmt = _fmt_host_for_uri(target)
    found: list[WifiDevice] = []

    if _tcp_open(target, 631, timeout=timeout):
        found.append(
            WifiDevice(
                name=f"Printer_{target}",
                kind="printer",
                service_type="IPP Printer (port 631)",
                host=target,
                address=target,
                port="631",
                protocol="ipp",
                uri=f"ipp://{host_fmt}:631/ipp/print",
                is_ipv6=_is_ipv6(target),
            )
        )
    if _tcp_open(target, 9100, timeout=timeout):
        found.append(
            WifiDevice(
                name=f"RAW_{target}",
                kind="printer",
                service_type="RAW / JetDirect Printer (port 9100)",
                host=target,
                address=target,
                port="9100",
                protocol="socket",
                uri=f"socket://{host_fmt}:9100",
                is_ipv6=_is_ipv6(target),
            )
        )
    if _tcp_open(target, 515, timeout=timeout):
        found.append(
            WifiDevice(
                name=f"LPD_{target}",
                kind="printer",
                service_type="LPD Printer (port 515)",
                host=target,
                address=target,
                port="515",
                protocol="lpd",
                uri=f"lpd://{host_fmt}/binary_p1",
                is_ipv6=_is_ipv6(target),
            )
        )

    for port, tls in ((80, False), (8080, False), (443, True)):
        if _tcp_open(target, port, timeout=timeout) and _probe_escl_endpoint(target, port, tls=tls, timeout=timeout):
            scheme = "https" if tls else "http"
            found.append(
                WifiDevice(
                    name=f"Scanner_{target}",
                    kind="scanner",
                    service_type=f"eSCL / AirScan Scanner ({scheme.upper()}:{port})",
                    host=target,
                    address=target,
                    port=str(port),
                    protocol="escl",
                    uri=f"escl:{scheme}://{host_fmt}:{port}/eSCL",
                    is_ipv6=_is_ipv6(target),
                )
            )
            break

    if _tcp_open(target, 54921, timeout=timeout):
        found.append(
            WifiDevice(
                name=f"Brother_{target}",
                kind="scanner",
                service_type="Brother Network Scanner (port 54921)",
                host=target,
                address=target,
                port="54921",
                protocol="brother-net",
                uri=f"brother4:net1;dev0",
                is_ipv6=_is_ipv6(target),
            )
        )

    return found


def has_brsaneconfig() -> Optional[str]:
    """Return path to Brother ``brsaneconfig4`` / ``5`` / ``3`` if installed."""
    for name in ("brsaneconfig5", "brsaneconfig4", "brsaneconfig3"):
        path = shutil.which(name)
        if path:
            return path
        opt_path = Path(f"/opt/brother/scanner/{name.replace('config', '')}/{name}")
        if opt_path.is_file():
            return str(opt_path)
    return None


def add_brother_wifi_scanner(name: str, model: str, ip: str) -> tuple[bool, str]:
    """Register a Brother Wi-Fi scanner using installed ``brsaneconfig*``."""
    tool = has_brsaneconfig()
    if not tool:
        return False, "Brother brsaneconfig4/5 is not installed."
    safe_name = sanitize_printer_name(name)
    clean_model = (model or "").strip()
    clean_ip = (ip or "").strip()
    if not clean_model or not clean_ip:
        return False, "Model name and IP address are required."
    try:
        res = _run([tool, "-a", f"name={safe_name}", f"model={clean_model}", f"ip={clean_ip}"], timeout=15)
        if res.returncode == 0:
            return True, f"Registered Brother Wi-Fi scanner '{safe_name}' ({clean_model} @ {clean_ip})."
        return False, (res.stderr or res.stdout).strip() or "Failed to register Brother Wi-Fi scanner."
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def wifi_connection_summary() -> str:
    """Return a concise read-only network summary via ``nmcli`` if available."""
    if shutil.which("nmcli") is None:
        return "Wi-Fi / LAN discovery ready"
    try:
        res = _run(["nmcli", "-t", "-f", "ACTIVE,TYPE,NAME", "con", "show", "--active"], timeout=5)
        if res.returncode != 0:
            return "Wi-Fi / LAN discovery ready"
        wifi_name = ""
        eth_name = ""
        for line in res.stdout.splitlines():
            parts = line.split(":", 2)
            if len(parts) < 3 or parts[0] != "yes":
                continue
            ctype, cname = parts[1].lower(), parts[2].strip()
            if "wireless" in ctype or "wifi" in ctype:
                wifi_name = cname
            elif "ethernet" in ctype:
                eth_name = cname
        if wifi_name:
            return f"Connected to Wi-Fi: {wifi_name}"
        if eth_name:
            return f"Connected via Ethernet: {eth_name}"
        return "No active Wi-Fi or Ethernet connection"
    except (OSError, subprocess.SubprocessError):
        return "Wi-Fi / LAN discovery ready"
