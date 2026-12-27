# Open Print Scan by Upangshu Basak

An open-source printer, scanner, OCR, Wi-Fi, and PDF utility app for **Linux (`.deb`)** and **Windows (`.exe`)**, built because users deserve a clean, privacy-first, all-in-one printing and scanning suite.

**Made by Upangshu Basak**

## Contents

- [Why we built this](#why-we-built-this)
- [Screenshots](#screenshots)
- [What makes it different](#what-makes-it-different)
- [Features](#features)
- [Platform support](#platform-support)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Development](#development)
- [Roadmap](#roadmap)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)
- [Contact](#contact)

## Why we built this

Many printer apps and vendor tools are not available on Linux.
Linux users often have to combine several tools or use the command line for everyday printing, scanning, OCR, and PDF tasks.
We want one app that brings these features together.
We want it to be open source, so anyone can inspect, improve, and adapt it.

## Screenshots

Real screenshots captured on Linux running **Open Print Scan**:

### Home Hub (`v2.0.0`)
![Open Print Scan v2.0.0 Home Hub](docs/screenshots/01-home-v2.0.png)

### Printer & Scanner Setup Assistant
![Printer and Scanner Setup Assistant](docs/screenshots/02-setup-assistant.png)

### Scan Studio
![Scan Studio workspace](docs/screenshots/03-scan-studio.png)

### Workflows, Visual Pipeline Builder & Watched Folders
![Workflows, Visual Pipeline Builder, and Watched Folder Automation](docs/screenshots/04-workflows-automation.png)

### PDF & OCR Tools
![PDF and OCR Tool Options](docs/screenshots/05-pdf-ocr-options.png)
![PDF and OCR Tools Grid](docs/screenshots/06-pdf-ocr-tools.png)

### Status, Queue & System Diagnostics
![Status, Queue, and Diagnostics page](docs/screenshots/07-status-queue-diagnostics.png)

### Earlier `v1.2.0` Home (Before `v1.3` / `v2.0` Contrast & UX Redesign)
![Earlier v1.2.0 Home screen](docs/screenshots/08-home-v1.2-comparison.png)

### Windows Edition (`v2.3.0-windows` — Fluent UI & Bundled Inter Font)
![Open Print Scan Windows v2.3.0 Home Hub Dark](docs/screenshots/09-win-home-dark.png)
![Open Print Scan Windows v2.3.0 Home Hub Light](docs/screenshots/10-win-home-light.png)
![Open Print Scan Windows v2.3.0 Shrink PDF Settings](docs/screenshots/11-win-compress-pdf.png)
![Open Print Scan Windows v2.3.0 Scan Studio](docs/screenshots/12-win-scan-studio.png)

## What makes it different

- **Linux first:** designed and built on Linux from the start using native GTK 4, libadwaita, CUPS, SANE, Poppler, Ghostscript, and Tesseract.
- **All in one:** print documents with live previews, scan multi-page batches from flatbed or feeder, copy (including front-and-back ID card copy), run OCR to make searchable PDFs, merge/split/compress/watermark/encrypt/redact PDFs, monitor ink/toner levels, manage the print queue, and automate repeatable jobs with workflows and watched folders—all without switching apps.
- **Honest, privacy-first diagnostics:** runs 100% locally on your computer, labels virtual test scanners clearly instead of pretending they are real hardware, matches the printer illustration status light to real device state (grey, green, amber, red), translates raw CUPS errors into plain-English fixes, and generates a one-click diagnostic report with personal paths stripped.
- **Clean-room open source:** contains zero proprietary vendor binaries, SDKs, or trademarks, and works with any CUPS/IPP printer and SANE/AirScan scanner.

## Features

### Printer management

- [x] Detect USB and Wi-Fi/LAN printers (CUPS + Avahi mDNS TXT parsing on Linux; Windows Spooler/IPP on Windows)
- [x] One-click Wi-Fi printer setup (driverless IPP Everywhere, JetDirect/RAW 9100, LPD 515) and direct IP probing
- [x] Setup Assistant for pairing your default printer and scanner with troubleshooting steps
- [x] Remove printers inside the app (with confirmation dialog)
- [x] Set a default machine (printer + scanner pair remembered across restarts)
- [x] View printer status with status-matched indicator light (Ready / Printing / Error / Not configured)
- [x] Live ink and toner supply bars for IPP/IPPS printers (`ipptool`)
- [x] Print a built-in diagnostic calibration test page
- [x] Pause and resume printers (`cupsdisable` / `cupsenable`)

### Printing

- [x] Print PDFs, images, text files, and Office documents (via optional LibreOffice)
- [x] Choose paper size, orientation, copies, page range, page subset (odd/even), and print quality
- [x] Color, grayscale, and Save ink/toner draft mode
- [x] Double-sided printing plus guided manual 2-sided printing for single-sided printers
- [x] Print several pages per sheet (1, 2, 4, 6, 9, or 16)
- [x] Booklet (saddle-stitch) and tiled poster printing (2×2 or 3×3)
- [x] Diagonal watermark stamps (for example `DRAFT` or `CONFIDENTIAL`)
- [x] Live print preview reflecting multi-page PDF navigation, grayscale, toner saver, and watermarks
- [x] Estimated sheet count before printing
- [x] Drag-and-drop files onto the Print window

### Job management

- [x] View the print queue
- [x] Pause, resume, retry, or cancel jobs
- [x] View and clear recent print/scan/tool history

### Scanning, OCR & Copy

- [x] Multi-page scanning from flatbed or Automatic Document Feeder (ADF batch)
- [x] Dynamic scanner capability probing (`scanimage --help`) — automatically maps standard modes/sources/DPIs to vendor-specific backend names (verified on **Brother DCP-T310 / `brscan4`** across `150`, `200`, `300`, `600`, and `1200` DPI)
- [x] Honest webcam filtering (`v4l:` webcams on Linux and cameras on Windows are never mistaken for document scanners)
- [x] Vendor driver diagnostics (detects installed Brother `brscan3`/`brscan4`/`brscan5` drivers and USB connection state)
- [x] Direct-IP Wi-Fi scanner support (eSCL / AirScan / WIA)
- [x] Quick profiles (`Document`, `Receipt`, `Photo`, `Book`)
- [x] Page thumbnails with drag-to-reorder, Up/Down keyboard reorder, rotate, and delete
- [x] Automatic white-border trimming, straightening (deskew), perspective correction, blank-page detection/skipping, and brightness/contrast/sharpen controls
- [x] Copy and ID card copy (front and back arranged neatly on one sheet)
- [x] Tesseract OCR text inspector, searchable PDF export, and multi-language OCR codes (for example `eng+deu`)
- [x] Archival PDF/A-2b and multi-page compressed TIFF export
- [x] QR/barcode separator batch splitting (via optional `zbar-tools`; falls back to blank separator sheets)
- [x] Filename templates with `{date}`, `{type}`, and `{number}` placeholders

### PDF Tools, Automation & Extras

- [x] Shrink (compress), merge, extract/split pages, watermark, PDF-to-PNG, Images-to-PDF, and Office-to-PDF
- [x] 128-bit password-protected PDF encryption
- [x] True PDF redaction (rasterizes pages and blacks out regions, permanently removing hidden text)
- [x] Visual Workflow Pipeline Builder (`Scan → Clean → OCR → Shrink PDF → Rename → Save / Email`)
- [x] Watched folders daemon & UI toggle to auto-process new PDFs and images
- [x] GNOME Files (Nautilus) right-click menu entry: `Print with OpenPrintScan`
- [x] Full command-line interface (`devices`, `diagnostics`, `wifi`, `print`, `scan`, `pdf`, `watch`, `install-context-menu`)
- [x] High-contrast light and dark themes, keyboard shortcuts, and screen-reader labels
- [x] Privacy-safe one-click Diagnostic Report (strips personal paths and usernames)

## Platform support

| Platform | Package | Status |
| --- | --- | --- |
| Linux | `.deb` ([`v2.1.0-linux`](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/releases/tag/v2.1.0-linux)) | ✅ Supported |
| Windows (x64) | `.exe` & Setup Installer ([`v2.3.0-windows`](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/releases/tag/v2.3.0-windows)) | ✅ Supported |
| macOS | — | 🚧 Planned |

## Requirements

- **Linux distribution:** Debian/Ubuntu-based distributions with GTK 4 and libadwaita (developed and verified on Linux kernel `7.3.0`, Python `3.14.8`, GTK `4.24.1`, libadwaita `1.10.0`; requires Python `>= 3.10`)
- **Printing & scanning system:** CUPS (`cups-client`) and SANE (`sane-utils`, plus `sane-airscan` recommended for driverless Wi-Fi/eSCL scanners)
- **Runtime & libraries:** Python `3.10+`, PyGObject (`python3-gi`), `gir1.2-gtk-4.0`, `gir1.2-adw-1`, Pillow (`python3-pil`)
- **Recommended tools:** `tesseract-ocr`, `tesseract-ocr-eng`, `poppler-utils`, `ghostscript`, `avahi-utils`, `cups-ipp-utils`, `libnotify-bin`, `xdg-utils`
- **Optional tools:** `libreoffice-core-nogui` (for Word/Excel/PowerPoint conversion) and `zbar-tools` (for QR/barcode batch splitting)
- **Hardware:** A printer or scanner connected by USB or local network (virtual SANE test devices are also supported and clearly labeled)

## Installation

Releases are published separately for **Linux (`.deb`)** and **Windows (`.exe`)** on the [Releases page](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/releases).

### Linux (`.deb`)

1. Open the latest Linux release: [`v2.1.0-linux`](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/releases/tag/v2.1.0-linux).
2. Download `openprintscan_2.1.0_all.deb` (and optionally `SHA256SUMS-linux.txt`).
3. Install it:

   ```bash
   sudo apt install ./openprintscan_2.1.0_all.deb
   ```

4. Launch **OpenPrintScan** from your app menu, or run:

   ```bash
   openprintscan
   ```

### Windows (`.exe`)

1. Open the latest Windows release: [`v2.3.0-windows`](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/releases/tag/v2.3.0-windows).
2. Download either:
   - **`OpenPrintScan-2.3.0-Setup.exe`** (installer with Start Menu & optional desktop shortcut), or
   - **`OpenPrintScan-2.3.0-win64.exe`** (portable single-file executable, no install required).
3. If Windows SmartScreen shows *"Windows protected your PC"* (the open-source build is unsigned), click **More info → Run anyway** (you can verify checksums against `SHA256SUMS-windows.txt`).

**What's new in Windows `v2.3.0-windows` (since `v2.1.0-windows`):**
- Complete **Fluent-inspired UI/UX overhaul** with persistent left sidebar, 4×-supersampled icons, hero printer illustration, paired Light/Dark palettes, and non-blocking inline toasts.
- **SF Pro-style clean Regular typography:** bundles open-source **Inter** (`Regular`, `Medium`, `SemiBold`, `Bold`, SIL OFL) loaded privately at runtime (automatically uses local `SF Pro Text` if installed).
- **Dedicated per-tool settings studio** for all 10 PDF & OCR tools — including **Shrink PDF Size** with Ghostscript / Poppler+Pillow engines, DPI, JPEG quality slider, grayscale toggle, live estimated output size, and before → after % saved summary.
- **Auto-detection fixes** for standalone Poppler (avoiding MiKTeX shims), Tesseract OCR default paths, Ghostscript (`gswin64c.exe`), UTF-8 subprocess handling, and `CREATE_NO_WINDOW` (no console flashes).

### From source (Linux)

1. Clone the repository:

   ```bash
   git clone https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak.git
   ```

2. Enter the folder:

   ```bash
   cd Open-Print-Scan-by-Upangshu-Basak
   ```

3. Install dependencies (Debian/Ubuntu):

   ```bash
   sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-pil cups-client sane-utils sane-airscan tesseract-ocr tesseract-ocr-eng poppler-utils ghostscript avahi-utils cups-ipp-utils libnotify-bin xdg-utils
   ```

4. Build the `.deb` package:

   ```bash
   ./build_deb.sh
   ```

5. Run from source or install the built package:

   ```bash
   python3 -m openprintscan.main
   # or
   sudo apt install ./dist/openprintscan_2.1.0_all.deb
   ```

## Usage

### Desktop app

1. Connect your printer or scanner and turn it on.
2. Open **OpenPrintScan**.
3. Click **Add a Printer** to run the Setup Assistant and select your printer and scanner.
4. Click **Print**, **Scan Studio**, **Copy**, **Workflows**, or **PDF & OCR Tools**.
5. Add or drag-and-drop your file, adjust settings, and check the live preview.
6. Click **Print**, **Scan**, or **Save**.

### Command-line interface

```bash
openprintscan                                            # Launch GUI
openprintscan --check-capabilities                       # Backend status as JSON
openprintscan devices [--json]                           # List printers & scanners
openprintscan diagnostics                                # Privacy-safe report
openprintscan wifi status                                # Wi-Fi/LAN & Avahi status
openprintscan wifi scan [--json]                         # Discover Wi-Fi printers/scanners
openprintscan wifi probe 192.168.1.50 [--json]           # Check IPP/9100/eSCL/Brother ports
openprintscan wifi add-printer Office ipp://192.168.1.50:631/ipp/print --default
openprintscan wifi add-scanner Office http://192.168.1.50:80/eSCL --ip 192.168.1.50
openprintscan print doc.pdf --booklet --watermark DRAFT  # Booklet + watermark
openprintscan print photo.pdf --poster 2x2               # 2x2 tiled poster
openprintscan scan --profile receipt -o out.pdf --ocr --pdfa
openprintscan pdf encrypt in.pdf -o sec.pdf --password SECRET
openprintscan pdf redact in.pdf -o red.pdf --box 0.1,0.1,0.9,0.2
openprintscan pdf pdfa in.pdf -o arch.pdf
openprintscan watch ~/Scans/In --out ~/Scans/Out --ocr
openprintscan install-context-menu [--remove]            # Nautilus right-click
```

## Development

### Setting up

1. Follow the **From source** steps above.
2. Run in development mode:

   ```bash
   python3 -m openprintscan.main
   ```

3. Run the automated test suite (38 tests):

   ```bash
   python3 -m unittest discover -s tests -v
   ```

4. Build the Debian package:

   ```bash
   ./build_deb.sh
   ```

### Project structure

```text
openprintscan/            # Cross-platform backends & Linux GTK 4 / libadwaita app
  __init__.py             # App name, version, author metadata
  main.py                 # Linux GUI & CLI entry point
  backends/               # CUPS, SANE, Wi-Fi/network, Pillow, OCR, PDF, watcher, diagnostics
  ui/app.py               # GTK 4 / libadwaita hub interface
windows/                  # Windows x64 edition (CustomTkinter + Spooler/GDI + WIA)
  __init__.py             # Windows edition version metadata (WIN_APP_VERSION)
  theme.py                # Fluent Light/Dark design tokens + bundled Inter font loader
  icons.py                # 4x-supersampled vector icons & hero printer illustration
  tool_panels.py          # Individual settings studios for all 10 PDF & OCR tools
  app_win.py              # Windows desktop hub GUI
  backends_win.py         # Windows printing, WIA scanning, Wi-Fi & diagnostics
  launcher.py             # PyInstaller entry point
  openprintscan.spec      # PyInstaller spec (bundles data/fonts)
  installer.iss           # Inno Setup installer script
  build_windows.bat       # Local Windows build script
.github/workflows/        # Automated Linux (.deb) & Windows (.exe) release pipelines
data/                     # Desktop entry, SVG & ICO icons, Nautilus script, fonts/ (Inter OFL)
tests/                    # Automated unit & integration tests (Linux + Windows)
build_deb.sh              # Reproducible .deb package builder
pyproject.toml            # Python project metadata
LICENSE                   # MIT License
```

### Workflow

1. Create a branch: `git checkout -b feature/your-feature`
2. Make your changes.
3. Run the tests: `python3 -m unittest discover -s tests -v`
4. Commit with a clear message.
5. Open a pull request.

## Roadmap

### Now: Linux & Windows

- [x] Release OpenPrintScan `1.0.0` through `2.1.0-linux` as `.deb` packages
- [x] Release OpenPrintScan `2.1.0-windows` through `2.3.0-windows` as portable `.exe` and Inno Setup installer
- [x] Automated separate GitHub Actions release pipelines (`v*-linux` and `v*-windows`)
- [ ] Test Windows `.exe` with more physical USB and Wi-Fi printers/scanners on Windows 10/11
- [ ] Publish more Linux package formats (AppImage, Flatpak, `.rpm`)

### Next: macOS

- [ ] Support printing on macOS
- [ ] Release a macOS app

### Later

- [ ] More interface languages and translations
- [ ] Visual interactive drag-box redaction editor
- [ ] Direct cloud/SMB share credential helpers

## Troubleshooting

### Printer not detected

- Check the power, USB cable, or Wi-Fi/LAN connection.
- Check that CUPS is running: `systemctl status cups`
- For driverless Wi-Fi printers and scanners, install: `sudo apt install avahi-utils sane-airscan`
- If a firewall is active, allow IPP (`631/TCP`) and mDNS (`5353/UDP`).
- Confirm your user belongs to the `lp` and `scanner` groups, then log out and back in.

### Print job stuck

- Open **Status, Queue & Diagnostics** and cancel or retry the job.
- Restart CUPS: `sudo systemctl restart cups`

### Still not working?

[Open an issue](https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak/issues) with your distribution, app version, printer model, error message, and output of `openprintscan diagnostics` (personal paths are stripped automatically).

## Contributing

- Report bugs and share device compatibility reports.
- Suggest features.
- Test on your printer, scanner, and Linux distribution.
- Improve documentation or translations.
- Submit pull requests.

## License

Released under the **MIT License**. Copyright © 2026 Upangshu Basak. See the [LICENSE](LICENSE) file for details.

## Contact

- **Creator & Maintainer:** Upangshu Basak
- **Project page:** https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak
- **GitHub profile:** https://github.com/upangshu1234
