#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="openprintscan"
VERSION="2.1.0"
ARCH="all"
BUILD_ROOT="${ROOT_DIR}/build/${PKG_NAME}_${VERSION}_${ARCH}"
DIST_DIR="${ROOT_DIR}/dist"
DEB_PATH="${DIST_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "${BUILD_ROOT}"
mkdir -p \
  "${BUILD_ROOT}/DEBIAN" \
  "${BUILD_ROOT}/usr/bin" \
  "${BUILD_ROOT}/usr/lib/openprintscan" \
  "${BUILD_ROOT}/usr/share/applications" \
  "${BUILD_ROOT}/usr/share/icons/hicolor/scalable/apps" \
  "${BUILD_ROOT}/usr/share/openprintscan/assets" \
  "${BUILD_ROOT}/usr/share/openprintscan/nautilus" \
  "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}" \
  "${DIST_DIR}"

# Copy Python package (exclude __pycache__ / *.pyc)
cp -r "${ROOT_DIR}/openprintscan" "${BUILD_ROOT}/usr/lib/openprintscan/"
find "${BUILD_ROOT}/usr/lib/openprintscan" -type d -name "__pycache__" -exec rm -rf {} +
find "${BUILD_ROOT}/usr/lib/openprintscan" -type f -name "*.pyc" -delete

# Launcher script
cat > "${BUILD_ROOT}/usr/bin/openprintscan" <<'EOF'
#!/usr/bin/env python3
import sys
sys.path.insert(0, "/usr/lib/openprintscan")
from openprintscan.main import main
sys.exit(main())
EOF
chmod 0755 "${BUILD_ROOT}/usr/bin/openprintscan"

# Desktop entry & icons/assets
install -m 0644 "${ROOT_DIR}/data/openprintscan.desktop" "${BUILD_ROOT}/usr/share/applications/openprintscan.desktop"
install -m 0644 "${ROOT_DIR}/data/openprintscan.svg" "${BUILD_ROOT}/usr/share/icons/hicolor/scalable/apps/openprintscan.svg"
install -m 0644 "${ROOT_DIR}/data/machine.svg" "${BUILD_ROOT}/usr/share/openprintscan/assets/machine.svg"
install -m 0644 "${ROOT_DIR}/data/openprintscan.svg" "${BUILD_ROOT}/usr/share/openprintscan/assets/openprintscan.svg"
install -m 0755 "${ROOT_DIR}/data/nautilus/Print with OpenPrintScan" "${BUILD_ROOT}/usr/share/openprintscan/nautilus/Print with OpenPrintScan"

# Docs & license
install -m 0644 "${ROOT_DIR}/README.md" "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}/README.md"
install -m 0644 "${ROOT_DIR}/LICENSE" "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}/copyright"

# Compute Installed-Size in KiB
INSTALLED_KB="$(du -sk "${BUILD_ROOT}/usr" | awk '{print $1}')"

# DEBIAN/control
cat > "${BUILD_ROOT}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_KB}
Maintainer: Upangshu Basak <noreply@example.org>
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, python3-pil, cups-client, sane-utils
Recommends: tesseract-ocr, tesseract-ocr-eng, sane-airscan, poppler-utils, ghostscript, avahi-utils, libnotify-bin, xdg-utils, cups-ipp-utils
Suggests: libreoffice-core-nogui | libreoffice, zbar-tools
Homepage: https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak
Description: Advanced open-source print, scan, copy, OCR, and workflow suite
 OpenPrintScan provides a modern GTK4/libadwaita hub interface for printing
 (CUPS with N-up, duplex, watermarks, test page, ink/toner monitoring),
 scanning (SANE / eSCL AirScan, ADF batch, deskew, blank detection), copying,
 multi-page image editing (Pillow), OCR and searchable PDF (Tesseract), PDF
 merge/split/watermark/compress (Ghostscript & Poppler), Office conversion
 (LibreOffice), LAN discovery (Avahi), and customizable workflows.
 .
 Made by Upangshu Basak. Clean-room open-source Linux application containing
 no proprietary vendor binaries or trademarks.
EOF

# postinst & postrm for icon/desktop cache refresh
cat > "${BUILD_ROOT}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF
chmod 0755 "${BUILD_ROOT}/DEBIAN/postinst"

cat > "${BUILD_ROOT}/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF
chmod 0755 "${BUILD_ROOT}/DEBIAN/postrm"

# Build .deb with root ownership metadata and strict Debian permissions
find "${BUILD_ROOT}" -type d -exec chmod 0755 {} +
find "${BUILD_ROOT}/usr/lib/openprintscan" -type f -exec chmod 0644 {} +
chmod 0644 "${BUILD_ROOT}/DEBIAN/control"
chmod 0755 "${BUILD_ROOT}/DEBIAN/postinst" "${BUILD_ROOT}/DEBIAN/postrm" "${BUILD_ROOT}/usr/bin/openprintscan"
dpkg-deb --root-owner-group --build "${BUILD_ROOT}" "${DEB_PATH}"
echo "Built: ${DEB_PATH}"
