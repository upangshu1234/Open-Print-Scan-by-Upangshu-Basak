"""OpenPrintScan Windows Edition GUI (CustomTkinter) — Made by Upangshu Basak."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Optional

import customtkinter as ctk
from PIL import Image, ImageDraw

from openprintscan import APP_CREDIT, APP_NAME, APP_VERSION
from openprintscan.backends import imaging, network, ocr, pdf_tools, settings, workflows
from windows import backends_win as wb


def _resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


class OpenPrintScanWinApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")

        self.title(f"{APP_NAME} — Windows Edition")
        self.geometry("1160x760")
        self.minsize(900, 620)
        ico = _resource_path(os.path.join("data", "openprintscan.ico"))
        if os.path.isfile(ico):
            try:
                self.iconbitmap(ico)
            except Exception:
                pass

        self.app_settings = settings.load_settings()
        self.printers_list: list[wb.WinPrinterInfo] = []
        self.scanners_list: list[wb.WinScannerInfo] = []
        self.jobs_list: list[wb.WinPrintJob] = []
        self.scan_pages: list[str] = []
        self.selected_scan_idx: int = -1
        self.scan_temp_dir = tempfile.mkdtemp(prefix="ops_win_scan_")
        self.selected_print_file: str = ""
        self.selected_tool_file: str = ""
        self.workflow_presets = workflows.load_workflows()
        self._preview_refs: dict[str, ctk.CTkImage] = {}

        # Root layout: Header | Body (Stacked Frames) | Footer
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()
        self.body_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.body_frame.grid(row=1, column=0, sticky="nsew", padx=18, pady=(8, 4))
        self.body_frame.grid_rowconfigure(0, weight=1)
        self.body_frame.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {}
        for key, builder in [
            ("home", self._build_home_page),
            ("print", self._build_print_page),
            ("scan", self._build_scan_page),
            ("copy", self._build_copy_page),
            ("workflows", self._build_workflows_page),
            ("tools", self._build_tools_page),
            ("devices", self._build_devices_page),
        ]:
            frame = builder()
            frame.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = frame

        self._build_footer()
        self._navigate("home")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self.refresh_all)

    # ---------- Helpers ----------
    def _run_async(self, fn: Callable[[], object], on_done: Callable[[object], None]) -> None:
        def _worker() -> None:
            res = fn()
            self.after(0, lambda: on_done(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _set_status(self, msg: str) -> None:
        self.status_lbl.configure(text=msg)

    def _navigate(self, key: str) -> None:
        titles = {
            "home": APP_NAME,
            "print": "Print",
            "scan": "Scan Studio",
            "copy": "Copy & ID Card",
            "workflows": "Workflows",
            "tools": "PDF & OCR Tools",
            "devices": "Status, Wi-Fi & Queue",
        }
        self.pages[key].tkraise()
        self.header_title.configure(text=titles.get(key, APP_NAME))
        if key == "home":
            self.back_btn.grid_remove()
        else:
            self.back_btn.grid()

    def _active_printer(self) -> Optional[wb.WinPrinterInfo]:
        if self.app_settings.default_printer:
            for p in self.printers_list:
                if p.name == self.app_settings.default_printer:
                    return p
        return next((p for p in self.printers_list if p.is_default), self.printers_list[0] if self.printers_list else None)

    def _real_scanners(self) -> list[wb.WinScannerInfo]:
        return [s for s in self.scanners_list if not s.is_virtual]

    def _active_scanner(self) -> Optional[wb.WinScannerInfo]:
        real = self._real_scanners()
        if self.app_settings.default_scanner:
            for s in real:
                if s.device_id == self.app_settings.default_scanner:
                    return s
        return real[0] if real else None

    def _on_close(self) -> None:
        shutil.rmtree(self.scan_temp_dir, ignore_errors=True)
        self.destroy()

    # ---------- Header & Footer ----------
    def _build_header(self) -> None:
        hdr = ctk.CTkFrame(self, height=52, corner_radius=0)
        hdr.grid(row=0, column=0, sticky="ew")
        hdr.grid_columnconfigure(2, weight=1)

        self.back_btn = ctk.CTkButton(hdr, text="← Home", width=82, fg_color="transparent", command=lambda: self._navigate("home"))
        self.back_btn.grid(row=0, column=0, padx=(12, 4), pady=10)
        self.back_btn.grid_remove()

        self.refresh_btn = ctk.CTkButton(hdr, text="⟳ Refresh", width=92, fg_color="transparent", command=self.refresh_all)
        self.refresh_btn.grid(row=0, column=1, padx=4, pady=10)

        self.header_title = ctk.CTkLabel(hdr, text=APP_NAME, font=ctk.CTkFont(size=18, weight="bold"))
        self.header_title.grid(row=0, column=2, pady=10)

        self.theme_btn = ctk.CTkButton(hdr, text="☀ / ☾", width=68, fg_color="transparent", command=self._toggle_theme)
        self.theme_btn.grid(row=0, column=3, padx=4, pady=10)

        about_btn = ctk.CTkButton(hdr, text="About", width=68, fg_color="transparent", command=self._show_about)
        about_btn.grid(row=0, column=4, padx=(4, 12), pady=10)

    def _build_footer(self) -> None:
        ftr = ctk.CTkFrame(self, height=30, corner_radius=0, fg_color="transparent")
        ftr.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 6))
        ftr.grid_columnconfigure(0, weight=1)
        self.status_lbl = ctk.CTkLabel(ftr, text="Ready", anchor="w", text_color="gray")
        self.status_lbl.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            ftr,
            text=f"{APP_CREDIT}  •  {APP_NAME} {APP_VERSION} (Windows)",
            anchor="e",
            text_color="gray",
        ).grid(row=0, column=1, sticky="e")

    def _toggle_theme(self) -> None:
        cur = ctk.get_appearance_mode()
        ctk.set_appearance_mode("Light" if cur == "Dark" else "Dark")

    def _show_about(self) -> None:
        messagebox.showinfo(
            f"About {APP_NAME}",
            f"{APP_NAME} {APP_VERSION} (Windows Edition)\n\n"
            "Open-source print, scan, copy, OCR, PDF, and Wi-Fi suite.\n"
            "All processing runs locally on your computer.\n\n"
            f"{APP_CREDIT}\n"
            "License: MIT\n"
            "https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak",
        )

    def _render_machine_icon(self, color: str) -> ctk.CTkImage:
        img = Image.new("RGBA", (220, 145), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([68, 12, 152, 42], radius=4, fill="#f3f4f6", outline="#cbd5e1", width=2)
        d.rounded_rectangle([24, 34, 196, 62], radius=8, fill="#3b4252")
        d.rounded_rectangle([18, 56, 202, 122], radius=10, fill="#e5e7eb", outline="#9ca3af", width=2)
        d.rounded_rectangle([32, 62, 188, 84], radius=5, fill="#1f2937")
        d.rounded_rectangle([42, 66, 98, 80], radius=3, fill="#2563eb" if color == "#22c55e" else "#64748b")
        d.ellipse([156, 67, 168, 79], fill=color)
        d.ellipse([172, 69, 180, 77], fill="#9ca3af")
        d.rounded_rectangle([54, 92, 166, 126], radius=4, fill="#ffffff", outline="#cbd5e1", width=2)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(200, 132))

    # ---------- HOME HUB ----------
    def _build_home_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)

        # Left Machine Card
        left = ctk.CTkFrame(page, width=280, corner_radius=14)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.grid_propagate(False)

        ctk.CTkLabel(left, text="YOUR MACHINE", font=ctk.CTkFont(size=11, weight="bold"), text_color="gray").pack(pady=(18, 4))
        self.home_icon_lbl = ctk.CTkLabel(left, text="", image=self._render_machine_icon("#9ca3af"))
        self.home_icon_lbl.pack(pady=6)

        self.home_prn_name = ctk.CTkLabel(left, text="No Printer Added", font=ctk.CTkFont(size=16, weight="bold"), wraplength=240)
        self.home_prn_name.pack(pady=(6, 2))
        self.home_status_pill = ctk.CTkLabel(left, text="○ Not configured", corner_radius=12, fg_color="#374151", padx=12, pady=3)
        self.home_status_pill.pack(pady=4)
        self.home_scanner_lbl = ctk.CTkLabel(left, text="Checking scanners…", text_color="gray", wraplength=240)
        self.home_scanner_lbl.pack(pady=(6, 14))

        self.home_setup_btn = ctk.CTkButton(left, text="Add a Printer", height=38, command=self._show_setup_assistant)
        self.home_setup_btn.pack(fill="x", padx=20, pady=4)

        row_b = ctk.CTkFrame(left, fg_color="transparent")
        row_b.pack(fill="x", padx=20, pady=(4, 14))
        row_b.grid_columnconfigure((0, 1), weight=1)
        self.home_test_btn = ctk.CTkButton(row_b, text="Test Page", fg_color="#374151", command=self._print_test_page)
        self.home_test_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(row_b, text="Diagnostics", fg_color="#374151", command=lambda: self._navigate("devices")).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self.home_wifi_lbl = ctk.CTkLabel(left, text=wb.wifi_connection_summary(), text_color="gray", wraplength=240, font=ctk.CTkFont(size=11))
        self.home_wifi_lbl.pack(side="bottom", pady=14)

        # Right Action Hub
        right = ctk.CTkFrame(page, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(right, text="What would you like to do?", font=ctk.CTkFont(size=24, weight="bold"), anchor="w").grid(row=0, column=0, sticky="w", pady=(2, 0))
        ctk.CTkLabel(right, text="Print, scan, copy, and manage documents privately on your computer.", text_color="gray", anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 12))

        kpi = ctk.CTkFrame(right, fg_color="transparent")
        kpi.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        kpi.grid_columnconfigure((0, 1, 2, 3), weight=1)
        self.kpi_prn = self._make_kpi(kpi, 0, "0", "Printers")
        self.kpi_scn = self._make_kpi(kpi, 1, "0", "Real Scanners")
        self.kpi_job = self._make_kpi(kpi, 2, "0", "Active Jobs")
        self.kpi_hlth = self._make_kpi(kpi, 3, "Checking", "System Status")

        tiles = ctk.CTkFrame(right, fg_color="transparent")
        tiles.grid(row=3, column=0, sticky="ew", pady=(0, 14))
        tiles.grid_columnconfigure((0, 1), weight=1)
        specs = [
            ("Print", "Documents, images, copies & watermarks", "#2563eb", "print"),
            ("Scan Studio", "Multi-page scans, straighten & searchable PDF", "#16a34a", "scan"),
            ("Copy & ID Card", "Regular copy & front/back ID card sheet", "#0d9488", "copy"),
            ("Workflows", "One-click saved presets for repeat jobs", "#ca8a04", "workflows"),
            ("PDF & OCR Tools", "Merge, split, shrink, encrypt, redact & OCR", "#9333ea", "tools"),
            ("Status & Wi-Fi", "Printers, Wi-Fi IP setup, queue & diagnostics", "#4b5563", "devices"),
        ]
        self.tile_subs: dict[str, ctk.CTkLabel] = {}
        for idx, (title, sub, accent, dest) in enumerate(specs):
            card = ctk.CTkFrame(tiles, corner_radius=12)
            card.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=5, pady=5)
            card.grid_columnconfigure(1, weight=1)
            badge = ctk.CTkLabel(card, text=title[0], width=42, height=42, corner_radius=10, fg_color=accent, text_color="white", font=ctk.CTkFont(size=18, weight="bold"))
            badge.grid(row=0, column=0, rowspan=2, padx=14, pady=14)
            t_lbl = ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=15, weight="bold"), anchor="w")
            t_lbl.grid(row=0, column=1, sticky="sw", pady=(12, 0))
            s_lbl = ctk.CTkLabel(card, text=sub, text_color="gray", anchor="w", font=ctk.CTkFont(size=12))
            s_lbl.grid(row=1, column=1, sticky="nw", pady=(0, 12))
            self.tile_subs[dest] = s_lbl
            btn = ctk.CTkButton(card, text="Open →", width=74, fg_color="transparent", command=lambda d=dest: self._navigate(d))
            btn.grid(row=0, column=2, rowspan=2, padx=10)

        # Recent Activity Card
        act = ctk.CTkFrame(right, corner_radius=12)
        act.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        act.grid_columnconfigure(0, weight=1)
        ah = ctk.CTkFrame(act, fg_color="transparent")
        ah.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        ctk.CTkLabel(ah, text="RECENT ACTIVITY", font=ctk.CTkFont(size=11, weight="bold"), text_color="gray").pack(side="left")
        ctk.CTkButton(ah, text="Clear", width=56, height=24, fg_color="transparent", command=self._clear_history).pack(side="right")
        self.activity_box = ctk.CTkFrame(act, fg_color="transparent")
        self.activity_box.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        self._rebuild_activity()
        return page

    def _make_kpi(self, parent: ctk.CTkFrame, col: int, val: str, label: str) -> ctk.CTkLabel:
        box = ctk.CTkFrame(parent, corner_radius=10)
        box.grid(row=0, column=col, sticky="ew", padx=4)
        vl = ctk.CTkLabel(box, text=val, font=ctk.CTkFont(size=18, weight="bold"), anchor="w")
        vl.pack(anchor="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(box, text=label, text_color="gray", font=ctk.CTkFont(size=11), anchor="w").pack(anchor="w", padx=12, pady=(0, 8))
        return vl

    def _log_activity(self, kind: str, summary: str, path: str = "") -> None:
        settings.record_activity(self.app_settings, kind, summary, path)
        self._rebuild_activity()

    def _clear_history(self) -> None:
        self.app_settings.recent_activity = []
        settings.save_settings(self.app_settings)
        self._rebuild_activity()

    def _rebuild_activity(self) -> None:
        for w in self.activity_box.winfo_children():
            w.destroy()
        items = self.app_settings.recent_activity[:5]
        if not items:
            row = ctk.CTkFrame(self.activity_box, fg_color="transparent")
            row.pack(fill="x")
            ctk.CTkLabel(row, text="No recent jobs yet. Add a printer or scan your first document.", text_color="gray").pack(side="left")
            ctk.CTkButton(row, text="Add a printer", width=110, command=self._show_setup_assistant).pack(side="right", padx=(6, 0))
            ctk.CTkButton(row, text="Scan first doc", width=110, fg_color="#374151", command=lambda: self._navigate("scan")).pack(side="right")
            return
        for it in items:
            ctk.CTkLabel(
                self.activity_box,
                text=f"• [{it.get('kind', '').upper()}] {it.get('summary', '')}",
                anchor="w",
            ).pack(fill="x", pady=1)

    # ---------- PRINT ----------
    def _build_print_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(page, corner_radius=12)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.print_file_lbl = ctk.CTkLabel(top, text="No file selected", anchor="w")
        self.print_file_lbl.pack(side="left", padx=14, pady=12, fill="x", expand=True)
        ctk.CTkButton(top, text="Choose File…", command=self._pick_print_file).pack(side="right", padx=14, pady=10)

        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.print_preview_lbl = ctk.CTkLabel(body, text="Select a PDF or image to print", corner_radius=12, fg_color="#1f2937")
        self.print_preview_lbl.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        opts = ctk.CTkFrame(body, width=320, corner_radius=12)
        opts.grid(row=0, column=1, sticky="nsew")
        opts.grid_propagate(False)
        ctk.CTkLabel(opts, text="Print Settings", font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="w", padx=14, pady=(14, 8))
        ctk.CTkLabel(opts, text="Printer", text_color="gray").pack(anchor="w", padx=14)
        self.prn_combo = ctk.CTkOptionMenu(opts, values=["(No printer)"])
        self.prn_combo.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(opts, text="Copies", text_color="gray").pack(anchor="w", padx=14)
        self.prn_copies = ctk.CTkEntry(opts)
        self.prn_copies.insert(0, "1")
        self.prn_copies.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(opts, text="Color Mode", text_color="gray").pack(anchor="w", padx=14)
        self.prn_color = ctk.CTkOptionMenu(opts, values=["Color", "Grayscale"])
        self.prn_color.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(opts, text="Orientation", text_color="gray").pack(anchor="w", padx=14)
        self.prn_orient = ctk.CTkOptionMenu(opts, values=["Portrait", "Landscape"])
        self.prn_orient.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(opts, text="Watermark (optional)", text_color="gray").pack(anchor="w", padx=14)
        self.prn_wm = ctk.CTkEntry(opts, placeholder_text="DRAFT / CONFIDENTIAL")
        self.prn_wm.pack(fill="x", padx=14, pady=(2, 16))
        self.print_go_btn = ctk.CTkButton(opts, text="Print Document", height=40, command=self._do_print)
        self.print_go_btn.pack(fill="x", padx=14, pady=4)
        ctk.CTkButton(opts, text="Print Test Page", fg_color="#374151", command=self._print_test_page).pack(fill="x", padx=14, pady=4)
        return page

    def _pick_print_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select File to Print",
            filetypes=[("Documents & Images", "*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.txt *.docx"), ("All files", "*.*")],
        )
        if not path:
            return
        self.selected_print_file = path
        self.print_file_lbl.configure(text=os.path.basename(path))
        if Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"):
            try:
                im = Image.open(path)
                im.thumbnail((520, 520))
                ctk_im = ctk.CTkImage(light_image=im, dark_image=im, size=im.size)
                self._preview_refs["print"] = ctk_im
                self.print_preview_lbl.configure(image=ctk_im, text="")
            except Exception:
                self.print_preview_lbl.configure(image=None, text=os.path.basename(path))
        else:
            self.print_preview_lbl.configure(image=None, text=f"Ready to print:\n{os.path.basename(path)}")

    def _do_print(self) -> None:
        if not self.selected_print_file:
            messagebox.showinfo(APP_NAME, "Select a file to print first.")
            return
        prn = self.prn_combo.get()
        if prn.startswith("("):
            self._show_setup_assistant()
            return
        try:
            copies = max(1, int(self.prn_copies.get().strip() or "1"))
        except ValueError:
            copies = 1
        gray = self.prn_color.get() == "Grayscale"
        orient = self.prn_orient.get().lower()
        wm = self.prn_wm.get().strip()
        self._set_status(f"Printing to {prn}…")

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._set_status(msg)
            if ok:
                self._log_activity("print", f"Printed {os.path.basename(self.selected_print_file)} → {prn}")
                self.refresh_all()
            else:
                messagebox.showerror("Print Failed", msg)

        self._run_async(lambda: wb.print_file(self.selected_print_file, prn, copies=copies, grayscale=gray, orientation=orient, watermark=wm), _done)

    def _print_test_page(self) -> None:
        ap = self._active_printer()
        if not ap:
            self._show_setup_assistant()
            return
        self._set_status(f"Sending test page to {ap.name}…")

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._set_status(msg)
            if not ok:
                messagebox.showerror("Test Page Failed", msg)
            else:
                self._log_activity("print", f"Test page → {ap.name}")

        self._run_async(lambda: wb.print_test_page(ap.name), _done)

    # ---------- SCAN STUDIO ----------
    def _build_scan_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)

        # Page list
        left = ctk.CTkFrame(page, width=165, corner_radius=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_propagate(False)
        ctk.CTkLabel(left, text="PAGES", font=ctk.CTkFont(size=11, weight="bold"), text_color="gray").pack(pady=(10, 4))
        self.scan_pages_box = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.scan_pages_box.pack(fill="both", expand=True, padx=6, pady=4)
        ctk.CTkButton(left, text="Remove Page", height=28, fg_color="#374151", command=self._remove_scan_page).pack(fill="x", padx=8, pady=(2, 8))

        # Center preview + quick edits
        center = ctk.CTkFrame(page, corner_radius=12)
        center.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        center.grid_rowconfigure(0, weight=1)
        center.grid_columnconfigure(0, weight=1)
        self.scan_preview_lbl = ctk.CTkLabel(center, text="Click Scan or Add Image…")
        self.scan_preview_lbl.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)

        edit_bar = ctk.CTkFrame(center, fg_color="transparent")
        edit_bar.grid(row=1, column=0, pady=(0, 10))
        for txt, cb in [
            ("Rotate 90°", lambda: self._edit_scan_page(rotate=90)),
            ("Straighten", lambda: self._edit_scan_page(deskew=True)),
            ("Trim", lambda: self._edit_scan_page(trim=True)),
            ("Gray", lambda: self._edit_scan_page(gray=True)),
            ("B&W", lambda: self._edit_scan_page(bw=True)),
            ("Clear", self._clear_scan_pages),
        ]:
            ctk.CTkButton(edit_bar, text=txt, width=78, height=28, fg_color="#374151", command=cb).pack(side="left", padx=3)

        # Right settings panel
        right = ctk.CTkFrame(page, width=300, corner_radius=12)
        right.grid(row=0, column=2, sticky="nsew")
        right.grid_propagate(False)
        ctk.CTkLabel(right, text="Quick Profile", font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=14, pady=(12, 4))
        pb = ctk.CTkFrame(right, fg_color="transparent")
        pb.pack(fill="x", padx=12)
        for key, prof in list(workflows.SCAN_PROFILES.items())[:4]:
            ctk.CTkButton(pb, text=str(prof["label"]), width=62, height=26, fg_color="#374151", command=lambda k=key: self._apply_scan_profile(k)).pack(side="left", padx=2)

        ctk.CTkLabel(right, text="Scanner", text_color="gray").pack(anchor="w", padx=14, pady=(10, 0))
        self.scn_combo = ctk.CTkOptionMenu(right, values=["(No real scanner)"])
        self.scn_combo.pack(fill="x", padx=14, pady=2)
        ctk.CTkLabel(right, text="Sharpness (DPI)", text_color="gray").pack(anchor="w", padx=14, pady=(6, 0))
        self.scn_dpi = ctk.CTkOptionMenu(right, values=["100", "150", "200", "300", "600", "1200"])
        self.scn_dpi.set("300")
        self.scn_dpi.pack(fill="x", padx=14, pady=2)
        ctk.CTkLabel(right, text="Color", text_color="gray").pack(anchor="w", padx=14, pady=(6, 0))
        self.scn_mode = ctk.CTkOptionMenu(right, values=["Color", "Gray", "Black & White"])
        self.scn_mode.pack(fill="x", padx=14, pady=2)
        ctk.CTkLabel(right, text="Page Size", text_color="gray").pack(anchor="w", padx=14, pady=(6, 0))
        self.scn_paper = ctk.CTkOptionMenu(right, values=["A4", "Letter", "Legal", "A5"])
        self.scn_paper.pack(fill="x", padx=14, pady=2)

        self.scn_trim_var = ctk.BooleanVar(value=False)
        self.scn_deskew_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(right, text="Trim white borders", variable=self.scn_trim_var).pack(anchor="w", padx=14, pady=(10, 3))
        ctk.CTkSwitch(right, text="Straighten tilted pages", variable=self.scn_deskew_var).pack(anchor="w", padx=14, pady=3)

        self.scan_go_btn = ctk.CTkButton(right, text="Scan Page", height=38, command=self._do_scan_page)
        self.scan_go_btn.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkButton(right, text="Add Image…", fg_color="#374151", command=self._import_scan_image).pack(fill="x", padx=14, pady=3)
        ctk.CTkButton(right, text="Save PDF", fg_color="#16a34a", command=lambda: self._export_scan("pdf")).pack(fill="x", padx=14, pady=3)
        ctk.CTkButton(right, text="Save Searchable PDF (OCR)", fg_color="#374151", command=lambda: self._export_scan("ocr-pdf")).pack(fill="x", padx=14, pady=3)
        return page

    def _apply_scan_profile(self, key: str) -> None:
        prof = workflows.SCAN_PROFILES.get(key)
        if not prof:
            return
        self.scn_dpi.set(str(prof["resolution"]))
        m = str(prof["mode"])
        self.scn_mode.set("Black & White" if m == "Lineart" else m)
        self.scn_trim_var.set(bool(prof["auto_trim"]))
        self.scn_deskew_var.set(bool(prof["deskew"]))
        self._set_status(f"Applied {prof['label']} profile.")

    def _import_scan_image(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Import Image(s)",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp")],
        )
        for p in paths:
            dst = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
            imaging.process_image_file(p, dst, imaging.ImageAdjustments(auto_trim=self.scn_trim_var.get(), deskew=self.scn_deskew_var.get()))
            self.scan_pages.append(dst)
        if self.scan_pages:
            self.selected_scan_idx = len(self.scan_pages) - 1
            self._rebuild_scan_pages()

    def _do_scan_page(self) -> None:
        sc = self._active_scanner()
        real = self._real_scanners()
        sel_lbl = self.scn_combo.get()
        chosen = next((s for s in real if s.display_label() == sel_lbl), sc)
        if not chosen:
            messagebox.showinfo(APP_NAME, "No real WIA scanner detected. Connect your scanner and click Refresh.")
            return
        out_path = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
        dpi = int(self.scn_dpi.get() or "300")
        mode = self.scn_mode.get()
        paper = self.scn_paper.get()
        self.scan_go_btn.configure(state="disabled")
        self._set_status(f"Scanning at {dpi} DPI ({mode})…")

        def _work() -> tuple[bool, str]:
            ok, msg = wb.scan_page(chosen.device_id, out_path, dpi=dpi, mode=mode, paper_size=paper)
            if ok and (self.scn_trim_var.get() or self.scn_deskew_var.get()):
                imaging.process_image_file(out_path, out_path, imaging.ImageAdjustments(auto_trim=self.scn_trim_var.get(), deskew=self.scn_deskew_var.get()))
            return ok, msg

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.scan_go_btn.configure(state="normal")
            if ok:
                self.scan_pages.append(out_path)
                self.selected_scan_idx = len(self.scan_pages) - 1
                self._rebuild_scan_pages()
                self._set_status(f"Scanned page {len(self.scan_pages)} ({dpi} DPI).")
            else:
                self._set_status(msg)
                messagebox.showerror("Scan Failed", msg)

        self._run_async(_work, _done)

    def _rebuild_scan_pages(self) -> None:
        for w in self.scan_pages_box.winfo_children():
            w.destroy()
        for idx, p in enumerate(self.scan_pages):
            ctk.CTkButton(
                self.scan_pages_box,
                text=f"Page {idx + 1}",
                fg_color="#2563eb" if idx == self.selected_scan_idx else "#374151",
                command=lambda i=idx: (setattr(self, "selected_scan_idx", i), self._rebuild_scan_pages()),
            ).pack(fill="x", pady=2)
        if 0 <= self.selected_scan_idx < len(self.scan_pages):
            im = Image.open(self.scan_pages[self.selected_scan_idx])
            im.thumbnail((520, 520))
            ctk_im = ctk.CTkImage(light_image=im, dark_image=im, size=im.size)
            self._preview_refs["scan"] = ctk_im
            self.scan_preview_lbl.configure(image=ctk_im, text="")
        else:
            self.scan_preview_lbl.configure(image=None, text="Click Scan or Add Image…")

    def _edit_scan_page(self, rotate: int = 0, trim: bool = False, deskew: bool = False, gray: bool = False, bw: bool = False) -> None:
        if 0 <= self.selected_scan_idx < len(self.scan_pages):
            p = self.scan_pages[self.selected_scan_idx]
            imaging.process_image_file(p, p, imaging.ImageAdjustments(rotate_deg=rotate, auto_trim=trim, deskew=deskew, grayscale=gray, black_and_white=bw))
            self._rebuild_scan_pages()

    def _remove_scan_page(self) -> None:
        if 0 <= self.selected_scan_idx < len(self.scan_pages):
            self.scan_pages.pop(self.selected_scan_idx)
            self.selected_scan_idx = min(self.selected_scan_idx, len(self.scan_pages) - 1)
            self._rebuild_scan_pages()

    def _clear_scan_pages(self) -> None:
        self.scan_pages.clear()
        self.selected_scan_idx = -1
        self._rebuild_scan_pages()

    def _export_scan(self, fmt: str) -> None:
        if not self.scan_pages:
            messagebox.showinfo(APP_NAME, "Scan or add at least one page first.")
            return
        dst = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF files", "*.pdf")])
        if not dst:
            return
        dpi = int(self.scn_dpi.get() or "300")
        self._set_status("Saving PDF…")

        def _work() -> tuple[bool, str]:
            if fmt == "ocr-pdf":
                return ocr.ocr_images_to_searchable_pdf(self.scan_pages, dst, lang="eng")
            return imaging.images_to_pdf(self.scan_pages, dst, dpi=dpi)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._set_status(msg)
            if ok:
                self._log_activity("scan", f"Saved {os.path.basename(dst)} ({len(self.scan_pages)} pg)", dst)
            else:
                messagebox.showerror("Export Failed", msg)

        self._run_async(_work, _done)

    # ---------- COPY & ID CARD ----------
    def _build_copy_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        card = ctk.CTkFrame(page, corner_radius=14)
        card.pack(pady=30, padx=80, fill="x")
        ctk.CTkLabel(card, text="Copy & ID Card Copy", font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(22, 6))
        ctk.CTkLabel(card, text="Scan straight to your printer, or place front and back of an ID card on one sheet.", text_color="gray").pack(pady=(0, 18))
        self.copy_go_btn = ctk.CTkButton(card, text="Start Copy (1 page)", height=42, width=260, command=self._do_copy)
        self.copy_go_btn.pack(pady=6)
        ctk.CTkButton(card, text="ID Card Copy (Front + Back on A4)", height=38, width=260, fg_color="#0d9488", command=self._do_id_card_copy).pack(pady=(4, 24))
        return page

    def _do_copy(self) -> None:
        sc, prn = self._active_scanner(), self._active_printer()
        if not sc or not prn:
            messagebox.showinfo(APP_NAME, "Connect both a real scanner and a printer first.")
            return
        tmp = os.path.join(self.scan_temp_dir, "copy.png")
        self._set_status("Scanning page for copy…")

        def _work() -> tuple[bool, str]:
            ok, msg = wb.scan_page(sc.device_id, tmp, dpi=300, mode="Color", paper_size="A4")
            return wb.print_file(tmp, prn.name) if ok else (False, msg)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._set_status(msg)
            if ok:
                self._log_activity("copy", f"Copied page → {prn.name}")
            else:
                messagebox.showerror("Copy Failed", msg)

        self._run_async(_work, _done)

    def _do_id_card_copy(self) -> None:
        sc = self._active_scanner()
        if not sc:
            messagebox.showinfo(APP_NAME, "Connect a real scanner first.")
            return
        f_png = os.path.join(self.scan_temp_dir, "id_front.png")
        b_png = os.path.join(self.scan_temp_dir, "id_back.png")
        out_pdf = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="id_card_sheet.pdf", filetypes=[("PDF", "*.pdf")])
        if not out_pdf:
            return
        ok1, msg1 = wb.scan_page(sc.device_id, f_png, dpi=300, mode="Color", paper_size="A4")
        if not ok1:
            messagebox.showerror("Front Side Failed", msg1)
            return
        if not messagebox.askokcancel("Flip ID Card", "Front side captured! Flip the ID card over, then click OK to scan the back side."):
            return
        ok2, msg2 = wb.scan_page(sc.device_id, b_png, dpi=300, mode="Color", paper_size="A4")
        if not ok2:
            messagebox.showerror("Back Side Failed", msg2)
            return
        ok, msg = imaging.compose_id_card_sheet(f_png, b_png, out_pdf, dpi=300, paper_size="A4")
        self._set_status(msg)
        if ok:
            self._log_activity("copy", f"Saved ID card sheet: {os.path.basename(out_pdf)}", out_pdf)

    # ---------- WORKFLOWS ----------
    def _build_workflows_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        scroll = ctk.CTkScrollableFrame(page)
        scroll.pack(fill="both", expand=True)
        ctk.CTkLabel(scroll, text="Saved Workflow Presets", font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=10, pady=(8, 6))
        for wf in self.workflow_presets:
            row = ctk.CTkFrame(scroll, corner_radius=10)
            row.pack(fill="x", padx=10, pady=4)
            ctk.CTkLabel(row, text=wf.name, font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=14, pady=12)
            ctk.CTkLabel(row, text=f"{wf.resolution} DPI · {wf.mode} · {wf.output_format}", text_color="gray").pack(side="left", padx=8)
            ctk.CTkButton(row, text="Run", width=72, command=lambda p=wf: self._run_workflow(p)).pack(side="right", padx=12, pady=8)
        return page

    def _run_workflow(self, wf: workflows.WorkflowPreset) -> None:
        sc = self._active_scanner()
        if not sc:
            messagebox.showinfo(APP_NAME, "Connect a real scanner to run this workflow.")
            return
        os.makedirs(wf.output_dir, exist_ok=True)
        ext = "pdf" if wf.output_format in ("pdf", "searchable-pdf") else wf.output_format
        dst = os.path.join(wf.output_dir, workflows.render_filename(wf.filename_template, ext, doc_type=wf.name))
        tmp = os.path.join(self.scan_temp_dir, "wf.png")
        self._set_status(f"Running {wf.name}…")

        def _work() -> tuple[bool, str]:
            ok, msg = wb.scan_page(sc.device_id, tmp, dpi=wf.resolution, mode=wf.mode, paper_size=wf.paper_size)
            if not ok:
                return False, msg
            if wf.output_format == "searchable-pdf":
                return ocr.ocr_images_to_searchable_pdf([tmp], dst, lang=wf.ocr_lang)
            if wf.output_format in ("png", "jpeg"):
                return imaging.process_image_file(tmp, dst, imaging.ImageAdjustments())
            return imaging.images_to_pdf([tmp], dst, dpi=wf.resolution)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._set_status(msg)
            if ok:
                self._log_activity("scan", f"Workflow '{wf.name}' → {os.path.basename(dst)}", dst)
            else:
                messagebox.showerror("Workflow Failed", msg)

        self._run_async(_work, _done)

    # ---------- PDF & OCR TOOLS ----------
    def _build_tools_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        top = ctk.CTkFrame(page, corner_radius=12)
        top.pack(fill="x", pady=(0, 12))
        self.tool_file_lbl = ctk.CTkLabel(top, text="Select an input PDF or image", anchor="w")
        self.tool_file_lbl.pack(side="left", padx=14, pady=12, fill="x", expand=True)
        ctk.CTkButton(top, text="Browse File…", command=self._pick_tool_file).pack(side="right", padx=14, pady=10)

        grid = ctk.CTkFrame(page, fg_color="transparent")
        grid.pack(fill="both", expand=True)
        grid.grid_columnconfigure((0, 1), weight=1)
        actions = [
            ("Shrink PDF Size", "compress", "#2563eb"),
            ("Make PDF Searchable (OCR)", "ocr", "#16a34a"),
            ("Export PDF/A-2b", "pdfa", "#0d9488"),
            ("Watermark PDF", "watermark", "#dc2626"),
            ("Encrypt PDF (Password)", "encrypt", "#9333ea"),
            ("Images → PDF", "img2pdf", "#4b5563"),
        ]
        for idx, (label, kind, color) in enumerate(actions):
            btn = ctk.CTkButton(grid, text=label, height=58, fg_color=color, font=ctk.CTkFont(size=15, weight="bold"), command=lambda k=kind: self._run_tool(k))
            btn.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=8, pady=8)
        return page

    def _pick_tool_file(self) -> None:
        p = filedialog.askopenfilename(title="Select PDF or Image")
        if p:
            self.selected_tool_file = p
            self.tool_file_lbl.configure(text=os.path.basename(p))

    def _run_tool(self, kind: str) -> None:
        if kind == "img2pdf":
            imgs = filedialog.askopenfilenames(title="Select Images", filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff")])
            if not imgs:
                return
            dst = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
            if not dst:
                return
            ok, msg = imaging.images_to_pdf(list(imgs), dst, dpi=150)
            self._set_status(msg)
            if not ok:
                messagebox.showerror("Error", msg)
            return
        if not self.selected_tool_file:
            messagebox.showinfo(APP_NAME, "Choose an input file first.")
            return
        src = self.selected_tool_file
        stem = str(Path(src).with_suffix(""))
        if kind == "compress":
            ok, msg = imaging.compress_pdf(src, f"{stem}_ebook.pdf", preset="ebook")
        elif kind == "ocr":
            ok, msg = ocr.ocr_pdf_to_searchable_pdf(src, f"{stem}_searchable.pdf")
        elif kind == "pdfa":
            ok, msg = pdf_tools.convert_to_pdfa(src, f"{stem}_pdfa.pdf")
        elif kind == "watermark":
            ok, msg = imaging.watermark_pdf(src, f"{stem}_watermarked.pdf", "CONFIDENTIAL")
        elif kind == "encrypt":
            ok, msg = pdf_tools.encrypt_pdf(src, f"{stem}_protected.pdf", "OpenPrintScan123")
        else:
            ok, msg = False, "Unknown tool."
        self._set_status(msg)
        if not ok:
            messagebox.showerror("Tool Failed", msg)

    # ---------- STATUS, WI-FI & QUEUE ----------
    def _build_devices_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color="transparent")
        scroll = ctk.CTkScrollableFrame(page)
        scroll.pack(fill="both", expand=True)

        self.dev_prn_box = ctk.CTkFrame(scroll, corner_radius=12)
        self.dev_prn_box.pack(fill="x", padx=8, pady=6)
        self.dev_scn_box = ctk.CTkFrame(scroll, corner_radius=12)
        self.dev_scn_box.pack(fill="x", padx=8, pady=6)
        self.dev_job_box = ctk.CTkFrame(scroll, corner_radius=12)
        self.dev_job_box.pack(fill="x", padx=8, pady=6)

        wifi_card = ctk.CTkFrame(scroll, corner_radius=12)
        wifi_card.pack(fill="x", padx=8, pady=6)
        ctk.CTkLabel(wifi_card, text="Wi-Fi Printer & Scanner Setup (Add by IP)", font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="w", padx=14, pady=(12, 2))
        self.wifi_status_lbl = ctk.CTkLabel(wifi_card, text=wb.wifi_connection_summary(), text_color="gray")
        self.wifi_status_lbl.pack(anchor="w", padx=14, pady=(0, 8))
        wrow = ctk.CTkFrame(wifi_card, fg_color="transparent")
        wrow.pack(fill="x", padx=14, pady=(0, 10))
        self.wifi_ip_entry = ctk.CTkEntry(wrow, placeholder_text="192.168.1.50")
        self.wifi_ip_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(wrow, text="Check IP", width=110, command=self._probe_wifi_ip).pack(side="left")
        self.wifi_results_box = ctk.CTkFrame(wifi_card, fg_color="transparent")
        self.wifi_results_box.pack(fill="x", padx=14, pady=(0, 12))

        diag_card = ctk.CTkFrame(scroll, corner_radius=12)
        diag_card.pack(fill="x", padx=8, pady=6)
        dh = ctk.CTkFrame(diag_card, fg_color="transparent")
        dh.pack(fill="x", padx=14, pady=12)
        ctk.CTkLabel(dh, text="System Diagnostics & Privacy", font=ctk.CTkFont(size=15, weight="bold")).pack(side="left")
        ctk.CTkButton(dh, text="Copy Diagnostic Report", command=self._copy_diag).pack(side="right")
        return page

    def _probe_wifi_ip(self) -> None:
        host = self.wifi_ip_entry.get().strip()
        if not host:
            return
        for w in self.wifi_results_box.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.wifi_results_box, text=f"Checking {host}…", text_color="gray").pack(anchor="w")

        def _done(res: object) -> None:
            for w in self.wifi_results_box.winfo_children():
                w.destroy()
            devs = res  # type: ignore[assignment]
            if not devs:
                ctk.CTkLabel(self.wifi_results_box, text=f"No printer/scanner services detected on {host}.", text_color="gray").pack(anchor="w")
                return
            for d in devs:
                r = ctk.CTkFrame(self.wifi_results_box, fg_color="transparent")
                r.pack(fill="x", pady=2)
                ctk.CTkLabel(r, text=f"{d.service_type} — {d.uri}").pack(side="left")
                if d.kind == "printer":
                    ctk.CTkButton(
                        r, text="Add Printer", width=100,
                        command=lambda dev=d: self._set_status(wb.add_wifi_printer(dev.name, dev.uri, host_ip=dev.address)[1]),
                    ).pack(side="right")
                else:
                    ctk.CTkButton(
                        r, text="Save Scanner", width=110,
                        command=lambda dev=d: (self._set_status(network.add_saved_wifi_scanner(dev.name, dev.uri, address=dev.address)[1]), self.refresh_all()),
                    ).pack(side="right")

        self._run_async(lambda: network.probe_ip_device(host), _done)

    def _copy_diag(self) -> None:
        rep = wb.build_diagnostic_report(self.printers_list, self.scanners_list, len(self.jobs_list))
        self.clipboard_clear()
        self.clipboard_append(rep)
        self._set_status("Diagnostic report copied (personal paths removed).")

    def _show_setup_assistant(self) -> None:
        self.refresh_all()
        messagebox.showinfo(
            "Printer & Scanner Setup",
            "OpenPrintScan uses built-in Windows printing and WIA scanning.\n\n"
            "• USB Printers/Scanners (like Brother DCP-T310): Install the vendor driver, plug in USB, power on, and click Refresh.\n"
            "• Wi-Fi Printers/Scanners: Open Status & Wi-Fi → Enter IP → Check IP → Add Printer / Save Scanner.",
        )

    def refresh_all(self) -> None:
        self._set_status("Refreshing printers, scanners, and queue…")

        def _fetch() -> tuple[list[wb.WinPrinterInfo], list[wb.WinScannerInfo], list[wb.WinPrintJob], str]:
            return wb.list_printers(), wb.list_scanners(), wb.list_jobs(), wb.wifi_connection_summary()

        def _apply(res: object) -> None:
            ps, ss, js, wifi_txt = res  # type: ignore[misc]
            self.printers_list = ps
            self.scanners_list = ss
            self.jobs_list = js
            real_s = self._real_scanners()
            cams = [s for s in ss if s.is_virtual]

            ap = self._active_printer()
            if not ap:
                color = "#9ca3af"
                self.home_prn_name.configure(text="No Printer Added")
                self.home_status_pill.configure(text="○ Not configured", fg_color="#374151")
                self.home_setup_btn.configure(text="Add a Printer")
                self.kpi_hlth.configure(text="No device")
            elif ap.state == "idle":
                color = "#22c55e"
                self.home_prn_name.configure(text=ap.name)
                self.home_status_pill.configure(text="● Ready", fg_color="#14532d")
                self.home_setup_btn.configure(text="Setup Info")
                self.kpi_hlth.configure(text="Healthy")
            elif ap.state == "printing":
                color = "#eab308"
                self.home_prn_name.configure(text=ap.name)
                self.home_status_pill.configure(text="◐ Printing", fg_color="#713f12")
                self.kpi_hlth.configure(text="Printing")
            else:
                color = "#ef4444"
                self.home_prn_name.configure(text=ap.name)
                self.home_status_pill.configure(text=f"▲ {ap.status_message or 'Attention'}", fg_color="#7f1d1d")
                self.kpi_hlth.configure(text="Attention")

            self.home_icon_lbl.configure(image=self._render_machine_icon(color))
            self.kpi_prn.configure(text=str(len(ps)))
            self.kpi_scn.configure(text=str(len(real_s)))
            self.kpi_job.configure(text=str(len(js)))
            if real_s:
                self.home_scanner_lbl.configure(text=f"{len(real_s)} scanner{'s' if len(real_s) != 1 else ''}")
            elif cams:
                self.home_scanner_lbl.configure(text="0 scanners (camera ignored)")
            else:
                self.home_scanner_lbl.configure(text="0 scanners")

            self.home_wifi_lbl.configure(text=wifi_txt)
            self.wifi_status_lbl.configure(text=wifi_txt)
            self.home_test_btn.configure(state="normal" if ap else "disabled")
            self.print_go_btn.configure(state="normal" if ap else "disabled")
            self.copy_go_btn.configure(state="normal" if (ap and real_s) else "disabled")

            p_vals = [p.name for p in ps] or ["(No printer)"]
            self.prn_combo.configure(values=p_vals)
            self.prn_combo.set(ap.name if ap else p_vals[0])

            s_vals = [s.display_label() for s in real_s] or ["(No real scanner)"]
            asc = self._active_scanner()
            self.scn_combo.configure(values=s_vals)
            self.scn_combo.set(asc.display_label() if asc else s_vals[0])

            # Refresh device lists
            for box, title, items in [
                (self.dev_prn_box, "Printers", ps),
                (self.dev_scn_box, "Scanners", ss),
                (self.dev_job_box, "Active Print Queue", js),
            ]:
                for w in box.winfo_children():
                    w.destroy()
                ctk.CTkLabel(box, text=title, font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="w", padx=14, pady=(12, 4))
                if not items:
                    ctk.CTkLabel(box, text=f"No {title.lower()} found.", text_color="gray").pack(anchor="w", padx=14, pady=(0, 12))
                    continue
                if title == "Printers":
                    for p in ps:
                        ctk.CTkLabel(box, text=f"• {p.name}{' [Default]' if p.is_default else ''} — {p.state} ({p.port})").pack(anchor="w", padx=14, pady=2)
                elif title == "Scanners":
                    for s in ss:
                        ctk.CTkLabel(box, text=f"• {s.display_label()} [{s.device_id}]").pack(anchor="w", padx=14, pady=2)
                else:
                    for j in js:
                        r = ctk.CTkFrame(box, fg_color="transparent")
                        r.pack(fill="x", padx=14, pady=2)
                        ctk.CTkLabel(r, text=f"{j.document} on {j.printer} ({j.status})").pack(side="left")
                        ctk.CTkButton(r, text="Cancel", width=70, fg_color="#7f1d1d", command=lambda jj=j: (wb.cancel_job(jj.printer, jj.job_id), self.refresh_all())).pack(side="right")
                ctk.CTkLabel(box, text="", height=6).pack()

            self._set_status(f"{len(ps)} printer(s) · {len(real_s)} scanner(s) · {len(js)} queued job(s)")

        self._run_async(_fetch, _apply)


def run() -> int:
    app = OpenPrintScanWinApp()
    app.mainloop()
    return 0
