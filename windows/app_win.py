"""OpenPrintScan Windows Edition GUI — Fluent-inspired CustomTkinter Desktop Hub.

Made by Upangshu Basak.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog
from typing import Callable, Optional

import customtkinter as ctk
from PIL import Image, ImageOps

from openprintscan import APP_CREDIT, APP_NAME
from openprintscan.backends import imaging, network, ocr, pdf_tools, printers, settings, workflows
from windows import WIN_APP_VERSION
from windows import backends_win as wb
from windows import icons as ic
from windows import theme as t
from windows import tool_panels as tp

REPO_URL = "https://github.com/upangshu1234/Open-Print-Scan-by-Upangshu-Basak"


def _resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


def _human_size(path: str) -> str:
    try:
        sz = os.path.getsize(path)
    except OSError:
        return ""
    if sz < 1024:
        return f"{sz} B"
    if sz < 1024 * 1024:
        return f"{sz / 1024:.1f} KB"
    return f"{sz / (1024 * 1024):.1f} MB"


def _reveal_path(path: str) -> None:
    if not path:
        return
    try:
        if os.name == "nt":
            if os.path.isfile(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif os.path.isdir(path):
                os.startfile(path)  # type: ignore[attr-defined]
        else:
            workflows.open_path(path)
    except OSError:
        pass


def _open_file(path: str) -> None:
    if not path or not os.path.exists(path):
        return
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            workflows.open_path(path)
    except OSError:
        pass


def _bind_click_recursive(widget: ctk.CTkBaseClass, callback: Callable[[], None]) -> None:
    """Make an entire card frame + its non-button children clickable with a hand cursor."""
    if isinstance(widget, ctk.CTkButton):
        return
    try:
        widget.configure(cursor="hand2")
    except Exception:
        pass
    widget.bind("<Button-1>", lambda _e: callback(), add="+")
    for child in widget.winfo_children():
        if isinstance(child, ctk.CTkButton):
            continue
        _bind_click_recursive(child, callback)


class Card(ctk.CTkFrame):
    """Consistent Fluent surface card with 1px hairline border."""

    def __init__(self, master: ctk.CTkBaseClass, alt: bool = False, radius: int = t.RADIUS_LG, **kwargs: object) -> None:
        super().__init__(
            master,
            fg_color=t.BG_CARD_ALT if alt else t.BG_CARD,
            border_width=1,
            border_color=t.BORDER,
            corner_radius=radius,
            **kwargs,
        )


class OpenPrintScanWinApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        t.init_fonts()
        ctk.set_appearance_mode("Light")
        ctk.set_default_color_theme("blue")

        self.title(f"{APP_NAME} — Windows Edition")
        self.geometry("1240x800")
        self.minsize(980, 660)
        self.configure(fg_color=t.BG_CANVAS)

        ico = _resource_path(os.path.join("data", "openprintscan.ico"))
        if os.path.isfile(ico):
            try:
                self.iconbitmap(ico)
            except Exception:
                pass

        self.icons = ic.IconStore()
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
        self._current_page: str = "home"
        self._busy_count: int = 0
        self._toast_after_id: Optional[str] = None
        self._image_refs: dict[str, ctk.CTkImage] = {}
        self._thumb_refs: list[ctk.CTkImage] = []
        self._nav_items: dict[str, tuple[ctk.CTkFrame, ctk.CTkButton, str]] = {}

        # Root 2-column app shell: Persistent Sidebar | Main Content Column
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._build_sidebar()

        self.main_col = ctk.CTkFrame(self, fg_color=t.BG_CANVAS, corner_radius=0)
        self.main_col.grid(row=0, column=1, sticky="nsew")
        self.main_col.grid_rowconfigure(1, weight=1)
        self.main_col.grid_columnconfigure(0, weight=1)

        self._build_topbar()

        self.body_frame = ctk.CTkFrame(self.main_col, fg_color="transparent")
        self.body_frame.grid(row=1, column=0, sticky="nsew", padx=22, pady=(16, 8))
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

        self._build_toast_bar()
        self._bind_shortcuts()
        self._navigate("home")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(120, self.refresh_all)

    # ---------- Async, Status & Toast ----------
    def _run_async(self, fn: Callable[[], object], on_done: Callable[[object], None], busy_text: str = "") -> None:
        self._busy_count += 1
        if busy_text:
            self._show_toast(busy_text, kind="info", auto_hide=False)
        self._update_busy_ui()

        def _worker() -> None:
            try:
                res = fn()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                res = (False, str(exc))

            def _finish() -> None:
                self._busy_count = max(0, self._busy_count - 1)
                self._update_busy_ui()
                on_done(res)

            self.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _update_busy_ui(self) -> None:
        if self._busy_count > 0:
            self.progress_bar.grid()
            self.progress_bar.start()
        else:
            self.progress_bar.stop()
            self.progress_bar.grid_remove()

    def _show_toast(
        self,
        message: str,
        kind: str = "info",
        action_label: str = "",
        action_cb: Optional[Callable[[], None]] = None,
        auto_hide: bool = True,
    ) -> None:
        if self._toast_after_id is not None:
            try:
                self.after_cancel(self._toast_after_id)
            except Exception:
                pass
            self._toast_after_id = None

        styles = {
            "success": (t.SUCCESS_BG, t.SUCCESS_FG, "check"),
            "warn": (t.WARN_BG, t.WARN_FG, "warning"),
            "error": (t.DANGER_BG, t.DANGER_FG, "warning"),
            "info": (t.BG_CARD, t.TEXT_SECONDARY, "info"),
        }
        bg, fg, ico = styles.get(kind, styles["info"])
        self.toast_frame.configure(fg_color=bg, border_color=t.BORDER)
        self.toast_icon.configure(image=self.icons.get(ico, fg, 15))
        self.toast_lbl.configure(text=message, text_color=fg)
        if action_label and action_cb is not None:
            self.toast_action_btn.configure(text=action_label, command=action_cb)
            self.toast_action_btn.pack(side="right", padx=(8, 4), pady=5)
        else:
            self.toast_action_btn.pack_forget()
        if auto_hide:
            self._toast_after_id = self.after(6500, self._reset_toast)

    def _reset_toast(self) -> None:
        self._toast_after_id = None
        self.toast_frame.configure(fg_color=t.BG_CARD, border_color=t.BORDER)
        self.toast_icon.configure(image=self.icons.get("info", t.TEXT_MUTED, 15))
        self.toast_lbl.configure(text="Ready", text_color=t.TEXT_MUTED)
        self.toast_action_btn.pack_forget()

    def _set_status(self, msg: str, kind: str = "info") -> None:
        self._show_toast(msg, kind=kind)

    def _bind_shortcuts(self) -> None:
        self.bind("<Control-h>", lambda _e: self._navigate("home"))
        self.bind("<Control-p>", lambda _e: self._navigate("print"))
        self.bind("<Control-s>", lambda _e: self._navigate("scan"))
        self.bind("<Control-d>", lambda _e: self._navigate("devices"))
        self.bind("<Control-r>", lambda _e: self.refresh_all())
        self.bind("<F5>", lambda _e: self.refresh_all())
        self.bind("<Control-t>", lambda _e: self._toggle_theme())

    def _navigate(self, key: str) -> None:
        meta = {
            "home": ("Home", "Your local print, scan, copy, and PDF workspace"),
            "print": ("Print", "Preview and print documents, PDFs, and photos"),
            "scan": ("Scan Studio", "Capture multi-page scans, clean up, and export PDF"),
            "copy": ("Copy & ID Card", "Quick single-page copies and front/back ID sheets"),
            "workflows": ("Workflows", "One-click saved presets for repeat scanning jobs"),
            "tools": ("PDF & OCR Tools", "Shrink, OCR, archive, watermark, protect, merge, and split"),
            "devices": ("Devices & Wi-Fi", "Printers, scanners, active queue, LAN IP setup, and diagnostics"),
        }
        self._current_page = key
        self.pages[key].tkraise()
        title, sub = meta.get(key, (APP_NAME, ""))
        self.topbar_title.configure(text=title)
        self.topbar_sub.configure(text=sub)
        for k, (bar, btn, ico_name) in self._nav_items.items():
            if k == key:
                bar.configure(fg_color=t.ACCENT)
                btn.configure(
                    fg_color=t.ACCENT_SOFT,
                    hover_color=t.ACCENT_SOFT,
                    text_color=t.ACCENT_TEXT,
                    image=self.icons.get(ico_name, t.ACCENT_TEXT, 18),
                    font=t.font(13, "bold"),
                )
            else:
                bar.configure(fg_color="transparent")
                btn.configure(
                    fg_color="transparent",
                    hover_color=t.BG_CARD_HOVER,
                    text_color=t.TEXT_SECONDARY,
                    image=self.icons.get(ico_name, t.TEXT_SECONDARY, 18),
                    font=t.font(13, "normal"),
                )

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

    # ---------- Sidebar, Topbar & Toast ----------
    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=t.SIDEBAR_W, corner_radius=0, fg_color=t.BG_SIDEBAR, border_width=0)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_rowconfigure(4, weight=1)
        sb.grid_columnconfigure(0, weight=1)

        # Right divider hairline
        div = ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=t.BORDER)
        div.place(x=t.SIDEBAR_W - 1, y=0, relheight=1.0)

        # Brand block
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=16, pady=(18, 16))
        logo = ctk.CTkFrame(brand, width=36, height=36, corner_radius=9, fg_color=t.ACCENT)
        logo.pack(side="left")
        logo.pack_propagate(False)
        ctk.CTkLabel(logo, text="", image=self.icons.get("brand", "#FFFFFF", 20)).place(relx=0.5, rely=0.5, anchor="center")
        btxt = ctk.CTkFrame(brand, fg_color="transparent")
        btxt.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(btxt, text="Open Print Scan", font=t.font(14, "bold"), text_color=t.TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(btxt, text=f"v{WIN_APP_VERSION} · Windows", font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").pack(anchor="w")

        # Main navigation group
        nav_wrap = ctk.CTkFrame(sb, fg_color="transparent")
        nav_wrap.grid(row=1, column=0, sticky="ew", padx=10)
        ctk.CTkLabel(nav_wrap, text="WORKSPACE", font=t.f_section(), text_color=t.TEXT_MUTED, anchor="w").pack(anchor="w", padx=10, pady=(2, 6))
        for key, label, ico_name in [
            ("home", "Home", "home"),
            ("print", "Print", "print"),
            ("scan", "Scan Studio", "scan"),
            ("copy", "Copy & ID Card", "copy"),
        ]:
            self._add_nav_item(nav_wrap, key, label, ico_name)

        ctk.CTkLabel(nav_wrap, text="AUTOMATE & MANAGE", font=t.f_section(), text_color=t.TEXT_MUTED, anchor="w").pack(anchor="w", padx=10, pady=(14, 6))
        for key, label, ico_name in [
            ("workflows", "Workflows", "workflow"),
            ("tools", "PDF & OCR Tools", "tools"),
            ("devices", "Devices & Wi-Fi", "devices"),
        ]:
            self._add_nav_item(nav_wrap, key, label, ico_name)

        # Bottom controls & attribution
        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.grid(row=5, column=0, sticky="sew", padx=12, pady=(8, 14))
        ctk.CTkFrame(bottom, height=1, fg_color=t.BORDER).pack(fill="x", padx=4, pady=(0, 10))

        self.theme_btn = ctk.CTkButton(
            bottom,
            text="Dark Mode",
            image=self.icons.get("moon", t.TEXT_SECONDARY, 16),
            compound="left",
            anchor="w",
            height=34,
            corner_radius=t.RADIUS_SM,
            fg_color="transparent",
            hover_color=t.BG_CARD_HOVER,
            text_color=t.TEXT_SECONDARY,
            font=t.f_small(),
            command=self._toggle_theme,
        )
        self.theme_btn.pack(fill="x", pady=1)

        ctk.CTkButton(
            bottom,
            text="About & License",
            image=self.icons.get("info", t.TEXT_SECONDARY, 16),
            compound="left",
            anchor="w",
            height=34,
            corner_radius=t.RADIUS_SM,
            fg_color="transparent",
            hover_color=t.BG_CARD_HOVER,
            text_color=t.TEXT_SECONDARY,
            font=t.f_small(),
            command=self._show_about,
        ).pack(fill="x", pady=1)

        ctk.CTkLabel(
            bottom,
            text=APP_CREDIT,
            font=t.f_caption(),
            text_color=t.TEXT_MUTED,
            anchor="w",
        ).pack(anchor="w", padx=10, pady=(10, 0))

    def _add_nav_item(self, parent: ctk.CTkFrame, key: str, label: str, ico_name: str) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent", height=38)
        row.pack(fill="x", pady=2)
        bar = ctk.CTkFrame(row, width=3, height=20, corner_radius=2, fg_color="transparent")
        bar.pack(side="left", padx=(2, 4))
        btn = ctk.CTkButton(
            row,
            text=f"  {label}",
            image=self.icons.get(ico_name, t.TEXT_SECONDARY, 18),
            compound="left",
            anchor="w",
            height=36,
            corner_radius=t.RADIUS_SM,
            fg_color="transparent",
            hover_color=t.BG_CARD_HOVER,
            text_color=t.TEXT_SECONDARY,
            font=t.f_body(),
            command=lambda k=key: self._navigate(k),
        )
        btn.pack(side="left", fill="x", expand=True)
        self._nav_items[key] = (bar, btn, ico_name)

    def _build_topbar(self) -> None:
        bar = ctk.CTkFrame(self.main_col, height=t.TOPBAR_H, corner_radius=0, fg_color=t.BG_TOPBAR)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        # Bottom divider
        ctk.CTkFrame(bar, height=1, fg_color=t.BORDER, corner_radius=0).place(relx=0, rely=1.0, anchor="sw", relwidth=1.0)

        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=22, pady=8)
        self.topbar_title = ctk.CTkLabel(left, text="Home", font=t.f_title(), text_color=t.TEXT, anchor="w")
        self.topbar_title.pack(anchor="w")
        self.topbar_sub = ctk.CTkLabel(left, text="", font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w")
        self.topbar_sub.pack(anchor="w")

        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.grid(row=0, column=1, sticky="e", padx=20, pady=12)

        self.topbar_pill = ctk.CTkButton(
            right,
            text="  Checking devices…",
            height=30,
            corner_radius=t.RADIUS_PILL,
            fg_color=t.NEUTRAL_BG,
            hover_color=t.BTN_SEC_HOVER,
            text_color=t.NEUTRAL_FG,
            font=t.font(11, "bold"),
            command=lambda: self._navigate("devices"),
        )
        self.topbar_pill.pack(side="left", padx=(0, 8))

        self.refresh_btn = ctk.CTkButton(
            right,
            text=" Refresh",
            image=self.icons.get("refresh", t.BTN_SEC_TEXT, 15),
            compound="left",
            width=92,
            height=32,
            corner_radius=t.RADIUS_SM,
            fg_color=t.BTN_SEC,
            hover_color=t.BTN_SEC_HOVER,
            border_width=1,
            border_color=t.BORDER,
            text_color=t.BTN_SEC_TEXT,
            font=t.f_small(),
            command=self.refresh_all,
        )
        self.refresh_btn.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            right,
            text="Setup",
            width=68,
            height=32,
            corner_radius=t.RADIUS_SM,
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            text_color=t.ACCENT_FG,
            font=t.font(12, "bold"),
            command=self._show_setup_assistant,
        ).pack(side="left")

    def _build_toast_bar(self) -> None:
        wrap = ctk.CTkFrame(self.main_col, fg_color="transparent")
        wrap.grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 12))
        wrap.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(wrap, height=3, corner_radius=2, mode="indeterminate", progress_color=t.ACCENT)
        self.progress_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.progress_bar.grid_remove()

        self.toast_frame = ctk.CTkFrame(wrap, height=38, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD, border_width=1, border_color=t.BORDER)
        self.toast_frame.grid(row=1, column=0, sticky="ew")
        self.toast_frame.pack_propagate(False)

        self.toast_icon = ctk.CTkLabel(self.toast_frame, text="", image=self.icons.get("info", t.TEXT_MUTED, 15))
        self.toast_icon.pack(side="left", padx=(12, 8))
        self.toast_lbl = ctk.CTkLabel(self.toast_frame, text="Ready", font=t.f_small(), text_color=t.TEXT_MUTED, anchor="w")
        self.toast_lbl.pack(side="left", fill="x", expand=True)

        self.toast_action_btn = ctk.CTkButton(
            self.toast_frame,
            text="Open",
            height=26,
            width=84,
            corner_radius=6,
            fg_color=t.ACCENT_SOFT,
            hover_color=t.BTN_SEC_HOVER,
            text_color=t.ACCENT_TEXT,
            font=t.font(11, "bold"),
        )
        # Packed on demand
        ctk.CTkLabel(self.toast_frame, text="100% Local · Offline", font=t.f_caption(), text_color=t.TEXT_MUTED).pack(side="right", padx=(8, 12))

    def _toggle_theme(self) -> None:
        is_dark = ctk.get_appearance_mode() == "Dark"
        if is_dark:
            ctk.set_appearance_mode("Light")
            self.theme_btn.configure(text="Dark Mode", image=self.icons.get("moon", t.TEXT_SECONDARY, 16))
        else:
            ctk.set_appearance_mode("Dark")
            self.theme_btn.configure(text="Light Mode", image=self.icons.get("sun", t.TEXT_SECONDARY, 16))

    # ---------- Shared Dialog Helpers ----------
    def _ask_text_dialog(self, title: str, prompt: str, placeholder: str = "", default: str = "") -> Optional[str]:
        res: dict[str, Optional[str]] = {"v": None}
        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("420x190")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text=title, font=t.f_h2(), text_color=t.TEXT).pack(anchor="w", padx=22, pady=(18, 4))
        ctk.CTkLabel(dlg, text=prompt, font=t.f_small(), text_color=t.TEXT_SECONDARY, wraplength=375, justify="left").pack(anchor="w", padx=22, pady=(0, 10))
        entry = ctk.CTkEntry(dlg, height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text=placeholder)
        if default:
            entry.insert(0, default)
        entry.pack(fill="x", padx=22)

        def _ok() -> None:
            val = entry.get().strip()
            if val:
                res["v"] = val
            dlg.destroy()

        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(14, 16))
        ctk.CTkButton(row, text="Continue", width=104, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=_ok).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Cancel", width=84, height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, text_color=t.BTN_SEC_TEXT, border_width=1, border_color=t.BORDER, command=dlg.destroy).pack(side="right")
        entry.focus_set()
        dlg.bind("<Return>", lambda _e: _ok())
        self.wait_window(dlg)
        return res["v"]

    def _ask_password_dialog(self, title: str = "Encrypt PDF") -> Optional[str]:
        res: dict[str, Optional[str]] = {"v": None}
        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("410x250")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text=title, font=t.f_h2(), text_color=t.TEXT).pack(anchor="w", padx=22, pady=(18, 2))
        ctk.CTkLabel(dlg, text="Protect this PDF with 128-bit password encryption.", font=t.f_small(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=22, pady=(0, 12))
        pw1 = ctk.CTkEntry(dlg, show="•", height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Password")
        pw1.pack(fill="x", padx=22, pady=(0, 8))
        pw2 = ctk.CTkEntry(dlg, show="•", height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Confirm password")
        pw2.pack(fill="x", padx=22)
        err = ctk.CTkLabel(dlg, text="", font=t.f_caption(), text_color=t.DANGER_FG)
        err.pack(anchor="w", padx=22, pady=(4, 0))

        def _submit() -> None:
            a, b = pw1.get(), pw2.get()
            if not a:
                err.configure(text="Password cannot be empty.")
                return
            if a != b:
                err.configure(text="Passwords do not match.")
                return
            res["v"] = a
            dlg.destroy()

        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(12, 16))
        ctk.CTkButton(row, text="Encrypt PDF", width=116, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=_submit).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Cancel", width=84, height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, text_color=t.BTN_SEC_TEXT, border_width=1, border_color=t.BORDER, command=dlg.destroy).pack(side="right")
        pw1.focus_set()
        dlg.bind("<Return>", lambda _e: _submit())
        self.wait_window(dlg)
        return res["v"]

    def _show_about(self) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"About {APP_NAME}")
        dlg.geometry("460x300")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        hdr = ctk.CTkFrame(dlg, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(22, 10))
        badge = ctk.CTkFrame(hdr, width=48, height=48, corner_radius=12, fg_color=t.ACCENT)
        badge.pack(side="left")
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="", image=self.icons.get("brand", "#FFFFFF", 26)).place(relx=0.5, rely=0.5, anchor="center")
        meta = ctk.CTkFrame(hdr, fg_color="transparent")
        meta.pack(side="left", padx=14)
        ctk.CTkLabel(meta, text=APP_NAME, font=t.f_title(), text_color=t.TEXT).pack(anchor="w")
        ctk.CTkLabel(meta, text=f"Version {WIN_APP_VERSION} · Windows x64 Edition", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w")

        ctk.CTkLabel(
            dlg,
            text="A clean-room, 100% local, open-source print, scan, copy, OCR, PDF, and Wi-Fi suite for Windows.\n\nNo accounts, no cloud uploads, no proprietary SDKs.",
            font=t.f_body(),
            text_color=t.TEXT_SECONDARY,
            justify="left",
            wraplength=410,
        ).pack(anchor="w", padx=24, pady=(6, 12))

        info = Card(dlg, alt=True, radius=t.RADIUS_MD)
        info.pack(fill="x", padx=24, pady=(0, 14))
        ctk.CTkLabel(info, text=f"{APP_CREDIT}   ·   MIT License", font=t.font(12, "bold"), text_color=t.TEXT).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkButton(
            info,
            text=REPO_URL,
            anchor="w",
            height=24,
            fg_color="transparent",
            hover_color=t.BG_CARD_HOVER,
            text_color=t.ACCENT_TEXT,
            font=t.f_caption(),
            command=lambda: webbrowser.open(REPO_URL),
        ).pack(anchor="w", padx=10, pady=(0, 8))

        ctk.CTkButton(dlg, text="Close", width=96, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, command=dlg.destroy).pack(side="right", padx=24, pady=(0, 16))

    # ---------- HOME HUB ----------
    def _build_home_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)

        # Left Hero Machine Card
        left = Card(page, radius=t.RADIUS_LG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left.configure(width=300)
        left.grid_propagate(False)
        left.pack_propagate(False)

        ctk.CTkLabel(left, text="YOUR MACHINE", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=20, pady=(18, 6))
        self.home_hero_lbl = ctk.CTkLabel(left, text="", image=self.icons.hero_machine("off"))
        self.home_hero_lbl.pack(pady=(6, 4))

        self.home_prn_name = ctk.CTkLabel(left, text="No Printer Added", font=t.font(17, "bold"), text_color=t.TEXT, wraplength=260, justify="center")
        self.home_prn_name.pack(padx=16, pady=(6, 6))

        self.home_status_pill = ctk.CTkLabel(left, text="  Not configured  ", corner_radius=t.RADIUS_PILL, fg_color=t.NEUTRAL_BG, text_color=t.NEUTRAL_FG, font=t.font(11, "bold"), padx=12, pady=4)
        self.home_status_pill.pack(pady=2)

        self.home_scanner_lbl = ctk.CTkLabel(left, text="Checking scanners…", font=t.f_small(), text_color=t.TEXT_MUTED, wraplength=255)
        self.home_scanner_lbl.pack(pady=(8, 16))

        self.home_setup_btn = ctk.CTkButton(left, text="Add a Printer", height=38, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(13, "bold"), command=self._show_setup_assistant)
        self.home_setup_btn.pack(fill="x", padx=20, pady=(0, 8))

        pair = ctk.CTkFrame(left, fg_color="transparent")
        pair.pack(fill="x", padx=20)
        pair.grid_columnconfigure((0, 1), weight=1)
        self.home_test_btn = ctk.CTkButton(pair, text="Test Page", height=34, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=self._print_test_page)
        self.home_test_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(pair, text="Devices", height=34, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=lambda: self._navigate("devices")).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # Bottom Wi-Fi strip inside hero card
        wifi_strip = ctk.CTkFrame(left, fg_color=t.BG_CARD_ALT, corner_radius=t.RADIUS_MD, border_width=1, border_color=t.BORDER)
        wifi_strip.pack(side="bottom", fill="x", padx=16, pady=16)
        ctk.CTkLabel(wifi_strip, text="", image=self.icons.get("wifi", t.ACCENT_TEXT, 15)).pack(side="left", padx=(10, 6), pady=8)
        self.home_wifi_lbl = ctk.CTkLabel(wifi_strip, text=wb.wifi_connection_summary(), font=t.f_caption(), text_color=t.TEXT_SECONDARY, anchor="w", wraplength=215)
        self.home_wifi_lbl.pack(side="left", fill="x", expand=True, pady=8, padx=(0, 8))

        # Right column: KPIs + Quick Actions + Recent Activity (plain frame so no ugly idle scrollbar)
        right = ctk.CTkFrame(page, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)

        # 4 KPI Cards
        kpi_row = ctk.CTkFrame(right, fg_color="transparent")
        kpi_row.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        kpi_row.grid_columnconfigure((0, 1, 2, 3), weight=1)
        self.kpi_prn = self._make_kpi(kpi_row, 0, "0", "Printers", "print", t.CAT_BLUE)
        self.kpi_scn = self._make_kpi(kpi_row, 1, "0", "Real Scanners", "scan", t.CAT_GREEN)
        self.kpi_job = self._make_kpi(kpi_row, 2, "0", "Queued Jobs", "file", t.CAT_AMBER)
        self.kpi_hlth = self._make_kpi(kpi_row, 3, "Checking", "System Status", "check", t.CAT_TEAL)

        # Quick Actions 2x3 grid
        ctk.CTkLabel(right, text="QUICK ACTIONS", font=t.f_section(), text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=0, sticky="w", padx=4, pady=(2, 6))
        tiles = ctk.CTkFrame(right, fg_color="transparent")
        tiles.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        tiles.grid_columnconfigure((0, 1), weight=1)
        specs = [
            ("Print", "Documents, PDFs, photos & watermarks", "print", t.CAT_BLUE, "print"),
            ("Scan Studio", "Multi-page scans, clean up & OCR PDF", "scan", t.CAT_GREEN, "scan"),
            ("Copy & ID Card", "Single copy & front/back ID sheet", "idcard", t.CAT_TEAL, "copy"),
            ("Workflows", "One-click saved presets for repeat jobs", "workflow", t.CAT_AMBER, "workflows"),
            ("PDF & OCR Tools", "Shrink, OCR, merge, split, lock & redact", "tools", t.CAT_VIOLET, "tools"),
            ("Devices & Wi-Fi", "Queue, LAN IP setup & diagnostics", "wifi", t.CAT_SLATE, "devices"),
        ]
        for idx, (title, sub, ico_name, cat, dest) in enumerate(specs):
            card = Card(tiles, radius=t.RADIUS_LG)
            card.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=5, pady=5)
            card.grid_columnconfigure(1, weight=1)
            ic.make_badge(card, self.icons, ico_name, cat, size=44, icon_size=22, radius=11).grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=16)
            ctk.CTkLabel(card, text=title, font=t.font(14, "bold"), text_color=t.TEXT, anchor="w").grid(row=0, column=1, sticky="sw", pady=(15, 0))
            ctk.CTkLabel(card, text=sub, font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=1, sticky="nw", pady=(1, 15))
            ctk.CTkLabel(card, text="", image=self.icons.get("chevron", t.TEXT_MUTED, 16)).grid(row=0, column=2, rowspan=2, padx=(6, 16))
            _bind_click_recursive(card, lambda d=dest: self._navigate(d))

        # Recent Activity Card
        act = Card(right, radius=t.RADIUS_LG)
        act.grid(row=3, column=0, sticky="ew", padx=5, pady=(2, 8))
        act.grid_columnconfigure(0, weight=1)
        ah = ctk.CTkFrame(act, fg_color="transparent")
        ah.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 6))
        ctk.CTkLabel(ah, text="RECENT ACTIVITY", font=t.f_section(), text_color=t.TEXT_MUTED).pack(side="left")
        ctk.CTkButton(ah, text="Clear", width=56, height=24, fg_color="transparent", hover_color=t.BG_CARD_HOVER, text_color=t.TEXT_MUTED, font=t.f_caption(), command=self._clear_history).pack(side="right")
        self.activity_box = ctk.CTkFrame(act, fg_color="transparent")
        self.activity_box.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))
        self._rebuild_activity()
        return page

    def _make_kpi(self, parent: ctk.CTkFrame, col: int, val: str, label: str, ico_name: str, cat: tuple[tuple[str, str], tuple[str, str]]) -> ctk.CTkLabel:
        box = Card(parent, radius=t.RADIUS_LG)
        box.grid(row=0, column=col, sticky="ew", padx=5)
        top = ctk.CTkFrame(box, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 4))
        vl = ctk.CTkLabel(top, text=val, font=t.font(20, "bold"), text_color=t.TEXT, anchor="w")
        vl.pack(side="left")
        ic.make_badge(top, self.icons, ico_name, cat, size=28, icon_size=14, radius=7).pack(side="right")
        ctk.CTkLabel(box, text=label, font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").pack(anchor="w", padx=14, pady=(0, 12))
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
            row = ctk.CTkFrame(self.activity_box, fg_color=t.BG_CARD_ALT, corner_radius=t.RADIUS_MD)
            row.pack(fill="x", pady=(2, 0))
            ctk.CTkLabel(row, text="No recent jobs yet. Print, scan, or convert a file to see history here.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(side="left", padx=14, pady=12)
            ctk.CTkButton(row, text="Scan first doc", width=112, height=30, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(11, "bold"), command=lambda: self._navigate("scan")).pack(side="right", padx=(6, 12), pady=8)
            return
        for it in items:
            row = ctk.CTkFrame(self.activity_box, fg_color="transparent")
            row.pack(fill="x", pady=3)
            kind = str(it.get("kind", "")).upper()
            pill = ctk.CTkLabel(row, text=kind, width=54, corner_radius=5, fg_color=t.BG_WELL, text_color=t.TEXT_SECONDARY, font=t.font(9, "bold"), pady=2)
            pill.pack(side="left", padx=(0, 10))
            ctk.CTkLabel(row, text=str(it.get("summary", "")), font=t.f_small(), text_color=t.TEXT, anchor="w").pack(side="left", fill="x", expand=True)
            path = str(it.get("path", ""))
            if path and os.path.exists(path):
                ctk.CTkButton(row, text="Open", width=54, height=24, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, text_color=t.BTN_SEC_TEXT, font=t.f_caption(), command=lambda p=path: _open_file(p)).pack(side="right", padx=(4, 0))
                ctk.CTkButton(row, text="Folder", width=56, height=24, fg_color="transparent", hover_color=t.BG_CARD_HOVER, text_color=t.TEXT_MUTED, font=t.f_caption(), command=lambda p=path: _reveal_path(p)).pack(side="right")

    # ---------- PRINT ----------
    def _build_print_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        # File bar
        top = Card(page, radius=t.RADIUS_LG)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        ic.make_badge(top, self.icons, "file", t.CAT_BLUE, size=38, icon_size=19, radius=9).pack(side="left", padx=(14, 12), pady=12)
        fmeta = ctk.CTkFrame(top, fg_color="transparent")
        fmeta.pack(side="left", fill="x", expand=True, pady=10)
        self.print_file_lbl = ctk.CTkLabel(fmeta, text="No file selected", font=t.f_h3(), text_color=t.TEXT, anchor="w")
        self.print_file_lbl.pack(anchor="w")
        self.print_file_meta = ctk.CTkLabel(fmeta, text="Choose a PDF, PNG, JPG, TIFF, BMP, TXT, or DOCX file to print", font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w")
        self.print_file_meta.pack(anchor="w")
        ctk.CTkButton(top, text=" Choose File…", image=self.icons.get("folder", "#FFFFFF", 15), compound="left", height=36, width=136, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=self._pick_print_file).pack(side="right", padx=14)

        # Preview canvas
        prev_card = Card(page, radius=t.RADIUS_LG)
        prev_card.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        prev_card.grid_rowconfigure(0, weight=1)
        prev_card.grid_columnconfigure(0, weight=1)
        well = ctk.CTkFrame(prev_card, fg_color=t.BG_WELL, corner_radius=t.RADIUS_MD)
        well.grid(row=0, column=0, sticky="nsew", padx=14, pady=14)
        well.grid_rowconfigure(0, weight=1)
        well.grid_columnconfigure(0, weight=1)
        self.print_preview_lbl = ctk.CTkLabel(
            well,
            text="Select a document or photo to see a live preview\n\nSupports live grayscale and watermark simulation",
            image=self.icons.get("print", t.TEXT_MUTED, 44),
            compound="top",
            font=t.f_small(),
            text_color=t.TEXT_MUTED,
        )
        self.print_preview_lbl.grid(row=0, column=0, sticky="nsew", padx=16, pady=16)

        # Right Settings Inspector
        opts = Card(page, radius=t.RADIUS_LG)
        opts.grid(row=1, column=1, sticky="nsew")
        opts.configure(width=320)
        opts.pack_propagate(False)

        ctk.CTkLabel(opts, text="PRINT SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(16, 10))
        ctk.CTkLabel(opts, text="Printer", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        self.prn_combo = ctk.CTkOptionMenu(opts, values=["(No printer)"], height=34, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, button_hover_color=t.BTN_SEC_HOVER, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        self.prn_combo.pack(fill="x", padx=18, pady=(3, 12))

        # Copies stepper
        crow = ctk.CTkFrame(opts, fg_color="transparent")
        crow.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkLabel(crow, text="Copies", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(side="left")
        stepper = ctk.CTkFrame(crow, fg_color="transparent")
        stepper.pack(side="right")
        self.prn_copies_var = ctk.StringVar(value="1")
        ctk.CTkButton(stepper, text="−", width=30, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._step_copies(self.prn_copies_var, -1)).pack(side="left")
        ctk.CTkLabel(stepper, textvariable=self.prn_copies_var, width=36, font=t.font(13, "bold"), text_color=t.TEXT).pack(side="left")
        ctk.CTkButton(stepper, text="+", width=30, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._step_copies(self.prn_copies_var, 1)).pack(side="left")

        ctk.CTkLabel(opts, text="Color Mode", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        self.prn_color = ctk.CTkSegmentedButton(opts, values=["Color", "Grayscale"], height=32, corner_radius=t.RADIUS_SM, fg_color=("#E6ECF4", "#121720"), selected_color=("#FFFFFF", "#2B364A"), selected_hover_color=("#FFFFFF", "#334056"), unselected_color=("#E6ECF4", "#121720"), unselected_hover_color=("#DCE4F0", "#1C2330"), text_color=t.TEXT, command=lambda _v: self._refresh_print_preview())
        self.prn_color.set("Color")
        self.prn_color.pack(fill="x", padx=18, pady=(3, 12))

        ctk.CTkLabel(opts, text="Orientation", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        self.prn_orient = ctk.CTkSegmentedButton(opts, values=["Portrait", "Landscape"], height=32, corner_radius=t.RADIUS_SM, fg_color=("#E6ECF4", "#121720"), selected_color=("#FFFFFF", "#2B364A"), selected_hover_color=("#FFFFFF", "#334056"), unselected_color=("#E6ECF4", "#121720"), unselected_hover_color=("#DCE4F0", "#1C2330"), text_color=t.TEXT, command=lambda _v: self._refresh_print_preview())
        self.prn_orient.set("Portrait")
        self.prn_orient.pack(fill="x", padx=18, pady=(3, 12))

        ctk.CTkLabel(opts, text="Watermark Stamp (optional)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        self.prn_wm = ctk.CTkEntry(opts, height=34, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="e.g. DRAFT or CONFIDENTIAL")
        self.prn_wm.pack(fill="x", padx=18, pady=(3, 4))
        self.prn_wm.bind("<KeyRelease>", lambda _e: self._refresh_print_preview())

        self.print_hint_lbl = ctk.CTkLabel(opts, text="", font=t.f_caption(), text_color=t.WARN_FG, wraplength=280, justify="left")
        self.print_hint_lbl.pack(anchor="w", padx=18, pady=(8, 0))

        # Action footer
        bot = ctk.CTkFrame(opts, fg_color="transparent")
        bot.pack(side="bottom", fill="x", padx=18, pady=18)
        self.print_go_btn = ctk.CTkButton(bot, text=" Print Document", image=self.icons.get("print", "#FFFFFF", 16), compound="left", height=40, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(13, "bold"), command=self._do_print)
        self.print_go_btn.pack(fill="x", pady=(0, 8))
        self.print_test_btn = ctk.CTkButton(bot, text="Print Test Page", height=34, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=self._print_test_page)
        self.print_test_btn.pack(fill="x")
        return page

    def _step_copies(self, var: ctk.StringVar, delta: int) -> None:
        try:
            n = int(var.get() or "1")
        except ValueError:
            n = 1
        var.set(str(max(1, min(99, n + delta))))

    def _pick_print_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select File to Print",
            filetypes=[("Documents & Images", "*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.txt *.docx"), ("All files", "*.*")],
        )
        if not path:
            return
        self.selected_print_file = path
        self.print_file_lbl.configure(text=os.path.basename(path))
        self.print_file_meta.configure(text=f"{Path(path).suffix.upper().lstrip('.') or 'FILE'} · {_human_size(path)} · {os.path.dirname(path)}")
        self._refresh_print_preview()

    def _refresh_print_preview(self) -> None:
        path = self.selected_print_file
        if not path or not os.path.isfile(path):
            return
        ext = Path(path).suffix.lower()
        img_path = ""
        cleanup_dir = ""
        if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
            img_path = path
        elif ext == ".pdf" and printers.has_poppler():
            rendered = printers.render_pdf_page_preview(path, page=1, dpi=110)
            if rendered:
                img_path = rendered
                cleanup_dir = os.path.dirname(rendered)
        if img_path:
            try:
                with Image.open(img_path) as raw:
                    im = ImageOps.exif_transpose(raw).convert("RGB")
                if self.prn_orient.get() == "Landscape" and im.width < im.height:
                    im = im.rotate(90, expand=True)
                wm = self.prn_wm.get().strip()
                if wm:
                    im = imaging.add_watermark_to_image(im, wm)
                if self.prn_color.get() == "Grayscale":
                    im = im.convert("L").convert("RGB")
                im.thumbnail((540, 520))
                ctk_im = ctk.CTkImage(light_image=im, dark_image=im, size=im.size)
                self._image_refs["print"] = ctk_im
                self.print_preview_lbl.configure(image=ctk_im, text="")
            except Exception:
                self.print_preview_lbl.configure(image=self.icons.get("file", t.TEXT_MUTED, 40), text=os.path.basename(path))
            finally:
                if cleanup_dir:
                    shutil.rmtree(cleanup_dir, ignore_errors=True)
        else:
            self.print_preview_lbl.configure(image=self.icons.get("file", t.ACCENT_TEXT, 48), text=f"{os.path.basename(path)}\n\n{_human_size(path)} · Ready to print")

    def _do_print(self) -> None:
        if not self.selected_print_file:
            self._set_status("Select a file to print first.", kind="warn")
            return
        prn = self.prn_combo.get()
        if prn.startswith("("):
            self._show_setup_assistant()
            return
        copies = max(1, int(self.prn_copies_var.get() or "1"))
        gray = self.prn_color.get() == "Grayscale"
        orient = self.prn_orient.get().lower()
        wm = self.prn_wm.get().strip()
        fname = os.path.basename(self.selected_print_file)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._show_toast(msg, kind="success" if ok else "error")
            if ok:
                self._log_activity("print", f"Printed {fname} → {prn}", self.selected_print_file)
                self.refresh_all()

        self._run_async(lambda: wb.print_file(self.selected_print_file, prn, copies=copies, grayscale=gray, orientation=orient, watermark=wm), _done, busy_text=f"Sending '{fname}' to {prn}…")

    def _print_test_page(self, printer_name: str = "") -> None:
        target = printer_name
        if not target:
            ap = self._active_printer()
            if not ap:
                self._show_setup_assistant()
                return
            target = ap.name

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._show_toast(msg, kind="success" if ok else "error")
            if ok:
                self._log_activity("print", f"Test page → {target}")

        self._run_async(lambda: wb.print_test_page(target), _done, busy_text=f"Sending test page to {target}…")

    # ---------- SCAN STUDIO ----------
    def _build_scan_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)

        # Left Pages Filmstrip
        left = Card(page, radius=t.RADIUS_LG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.configure(width=176)
        left.pack_propagate(False)
        lh = ctk.CTkFrame(left, fg_color="transparent")
        lh.pack(fill="x", padx=12, pady=(12, 4))
        ctk.CTkLabel(lh, text="PAGES", font=t.f_section(), text_color=t.TEXT_MUTED).pack(side="left")
        self.scan_count_pill = ctk.CTkLabel(lh, text="0", corner_radius=t.RADIUS_PILL, fg_color=t.BG_WELL, text_color=t.TEXT_SECONDARY, font=t.font(10, "bold"), padx=8, pady=1)
        self.scan_count_pill.pack(side="right")

        self.scan_pages_box = ctk.CTkScrollableFrame(left, fg_color="transparent", scrollbar_button_color=t.BORDER_STRONG, scrollbar_button_hover_color=t.TEXT_MUTED)
        self.scan_pages_box.pack(fill="both", expand=True, padx=6, pady=4)

        lbar = ctk.CTkFrame(left, fg_color="transparent")
        lbar.pack(fill="x", padx=10, pady=(4, 10))
        lbar.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkButton(lbar, text="↑", width=36, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._move_scan_page(-1)).grid(row=0, column=0, sticky="ew", padx=2)
        ctk.CTkButton(lbar, text="↓", width=36, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._move_scan_page(1)).grid(row=0, column=1, sticky="ew", padx=2)
        ctk.CTkButton(lbar, text="", image=self.icons.get("trash", t.DANGER_FG, 14), width=36, height=28, fg_color=t.DANGER_BG, hover_color=t.BTN_SEC_HOVER, command=self._remove_scan_page).grid(row=0, column=2, sticky="ew", padx=2)

        # Center Preview Canvas + Edit Bar
        center = Card(page, radius=t.RADIUS_LG)
        center.grid(row=0, column=1, sticky="nsew", padx=(0, 12))
        center.grid_rowconfigure(0, weight=1)
        center.grid_columnconfigure(0, weight=1)

        well = ctk.CTkFrame(center, fg_color=t.BG_WELL, corner_radius=t.RADIUS_MD)
        well.grid(row=0, column=0, sticky="nsew", padx=14, pady=(14, 10))
        well.grid_rowconfigure(0, weight=1)
        well.grid_columnconfigure(0, weight=1)
        self.scan_preview_lbl = ctk.CTkLabel(
            well,
            text="No scanned pages yet\n\nClick Scan Page or Add Image to begin",
            image=self.icons.get("scan", t.TEXT_MUTED, 44),
            compound="top",
            font=t.f_small(),
            text_color=t.TEXT_MUTED,
        )
        self.scan_preview_lbl.grid(row=0, column=0, sticky="nsew", padx=14, pady=14)

        ebar = ctk.CTkFrame(center, fg_color="transparent")
        ebar.grid(row=1, column=0, pady=(0, 12))
        edit_items = [
            ("Rotate", "rotate", lambda: self._edit_scan_page(rotate=90)),
            ("Straighten", "scan", lambda: self._edit_scan_page(deskew=True)),
            ("Trim", "trim", lambda: self._edit_scan_page(trim=True)),
            ("Gray", "image", lambda: self._edit_scan_page(gray=True)),
            ("B&W", "ocr", lambda: self._edit_scan_page(bw=True)),
            ("Invert", "moon", lambda: self._edit_scan_page(invert=True)),
            ("Clear", "trash", self._clear_scan_pages),
        ]
        row1 = ctk.CTkFrame(ebar, fg_color="transparent")
        row1.pack()
        row2 = ctk.CTkFrame(ebar, fg_color="transparent")
        row2.pack(pady=(5, 0))
        for idx, (txt, ico_name, cb) in enumerate(edit_items):
            parent_row = row1 if idx < 4 else row2
            ctk.CTkButton(
                parent_row,
                text=f" {txt}",
                image=self.icons.get(ico_name, t.TEXT_SECONDARY, 13),
                compound="left",
                height=30,
                width=92,
                corner_radius=t.RADIUS_SM,
                fg_color=t.BTN_SEC,
                hover_color=t.BTN_SEC_HOVER,
                border_width=1,
                border_color=t.BORDER,
                text_color=t.BTN_SEC_TEXT,
                font=t.f_caption(),
                command=cb,
            ).pack(side="left", padx=3)

        # Right Settings Inspector (no idle scrollbar)
        right = Card(page, radius=t.RADIUS_LG)
        right.grid(row=0, column=2, sticky="nsew")
        right.configure(width=308)
        right.pack_propagate(False)

        rscroll = ctk.CTkFrame(right, fg_color="transparent")
        rscroll.pack(fill="x", padx=8, pady=(8, 4))

        ctk.CTkLabel(rscroll, text="QUICK PROFILE", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=10, pady=(8, 4))
        pb = ctk.CTkFrame(rscroll, fg_color="transparent")
        pb.pack(fill="x", padx=8, pady=(0, 10))
        pb.grid_columnconfigure((0, 1, 2, 3), weight=1)
        for col, (key, prof) in enumerate(list(workflows.SCAN_PROFILES.items())[:4]):
            ctk.CTkButton(
                pb,
                text=str(prof["label"]),
                height=28,
                corner_radius=6,
                fg_color=t.BTN_SEC,
                hover_color=t.ACCENT_SOFT,
                border_width=1,
                border_color=t.BORDER,
                text_color=t.BTN_SEC_TEXT,
                font=t.f_caption(),
                command=lambda k=key: self._apply_scan_profile(k),
            ).grid(row=0, column=col, sticky="ew", padx=2)

        ctk.CTkLabel(rscroll, text="Scanner", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=10)
        self.scn_combo = ctk.CTkOptionMenu(rscroll, values=["(No real scanner)"], height=34, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, button_hover_color=t.BTN_SEC_HOVER, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        self.scn_combo.pack(fill="x", padx=10, pady=(3, 10))

        row_ds = ctk.CTkFrame(rscroll, fg_color="transparent")
        row_ds.pack(fill="x", padx=10, pady=(0, 10))
        row_ds.grid_columnconfigure((0, 1), weight=1)
        c1 = ctk.CTkFrame(row_ds, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkLabel(c1, text="Sharpness (DPI)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        self.scn_dpi = ctk.CTkOptionMenu(c1, values=["100", "150", "200", "300", "600", "1200"], height=32, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        self.scn_dpi.set("300")
        self.scn_dpi.pack(fill="x", pady=(3, 0))
        c2 = ctk.CTkFrame(row_ds, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ctk.CTkLabel(c2, text="Paper Size", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        self.scn_paper = ctk.CTkOptionMenu(c2, values=["A4", "Letter", "Legal", "A5"], height=32, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        self.scn_paper.pack(fill="x", pady=(3, 0))

        ctk.CTkLabel(rscroll, text="Color Mode", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=10)
        self.scn_mode = ctk.CTkSegmentedButton(rscroll, values=["Color", "Gray", "B&W"], height=32, corner_radius=t.RADIUS_SM, fg_color=("#E6ECF4", "#121720"), selected_color=("#FFFFFF", "#2B364A"), selected_hover_color=("#FFFFFF", "#334056"), unselected_color=("#E6ECF4", "#121720"), unselected_hover_color=("#DCE4F0", "#1C2330"), text_color=t.TEXT)
        self.scn_mode.set("Color")
        self.scn_mode.pack(fill="x", padx=10, pady=(3, 12))

        self.scn_trim_var = ctk.BooleanVar(value=False)
        self.scn_deskew_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(rscroll, text="Trim white borders", variable=self.scn_trim_var, font=t.f_small(), text_color=t.TEXT, progress_color=t.ACCENT).pack(anchor="w", padx=12, pady=(2, 6))
        ctk.CTkSwitch(rscroll, text="Straighten tilted pages", variable=self.scn_deskew_var, font=t.f_small(), text_color=t.TEXT, progress_color=t.ACCENT).pack(anchor="w", padx=12, pady=(0, 8))

        # Action & Export area
        bot = ctk.CTkFrame(right, fg_color="transparent")
        bot.pack(side="bottom", fill="x", padx=14, pady=(4, 14))
        self.scan_go_btn = ctk.CTkButton(bot, text=" Scan Page", image=self.icons.get("scan", "#FFFFFF", 16), compound="left", height=40, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(13, "bold"), command=self._do_scan_page)
        self.scan_go_btn.pack(fill="x", pady=(0, 6))
        ctk.CTkButton(bot, text=" Add Image…", image=self.icons.get("plus", t.BTN_SEC_TEXT, 14), compound="left", height=32, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=self._import_scan_image).pack(fill="x", pady=(0, 8))

        ctk.CTkFrame(bot, height=1, fg_color=t.BORDER).pack(fill="x", pady=(0, 8))
        erow = ctk.CTkFrame(bot, fg_color="transparent")
        erow.pack(fill="x")
        erow.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(erow, text="Save PDF", height=34, corner_radius=t.RADIUS_SM, fg_color=t.SUCCESS_BG, hover_color=t.BTN_SEC_HOVER, text_color=t.SUCCESS_FG, font=t.font(12, "bold"), command=lambda: self._export_scan("pdf")).grid(row=0, column=0, sticky="ew", padx=(0, 3))
        ctk.CTkButton(erow, text="OCR PDF", height=34, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT_SOFT, hover_color=t.BTN_SEC_HOVER, text_color=t.ACCENT_TEXT, font=t.font(12, "bold"), command=lambda: self._export_scan("ocr-pdf")).grid(row=0, column=1, sticky="ew", padx=(3, 0))
        erow2 = ctk.CTkFrame(bot, fg_color="transparent")
        erow2.pack(fill="x", pady=(6, 0))
        erow2.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(erow2, text="Save TIFF", height=28, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_caption(), command=lambda: self._export_scan("tiff")).grid(row=0, column=0, sticky="ew", padx=(0, 3))
        ctk.CTkButton(erow2, text="Save PNG", height=28, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_caption(), command=lambda: self._export_scan("png")).grid(row=0, column=1, sticky="ew", padx=(3, 0))
        return page

    def _apply_scan_profile(self, key: str) -> None:
        prof = workflows.SCAN_PROFILES.get(key)
        if not prof:
            return
        self.scn_dpi.set(str(prof["resolution"]))
        m = str(prof["mode"])
        self.scn_mode.set("B&W" if m in ("Lineart", "Black & White") else m)
        self.scn_trim_var.set(bool(prof["auto_trim"]))
        self.scn_deskew_var.set(bool(prof["deskew"]))
        self._set_status(f"Applied '{prof['label']}' profile ({prof['resolution']} DPI · {m}).")

    def _import_scan_image(self) -> None:
        paths = filedialog.askopenfilenames(title="Import Image(s)", filetypes=[("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp")])
        if not paths:
            return
        added = 0
        last_err = ""
        for p in paths:
            try:
                dst = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
                imaging.process_image_file(p, dst, imaging.ImageAdjustments(auto_trim=self.scn_trim_var.get(), deskew=self.scn_deskew_var.get()))
                self.scan_pages.append(dst)
                added += 1
            except Exception as exc:
                last_err = str(exc)
        if added:
            self.selected_scan_idx = len(self.scan_pages) - 1
            self._rebuild_scan_pages()
            self._set_status(f"Imported {added} image(s).", kind="success")
        elif last_err:
            self._show_toast(f"Could not import image: {last_err}", kind="error")

    def _do_scan_page(self) -> None:
        real = self._real_scanners()
        sel_lbl = self.scn_combo.get()
        chosen = next((s for s in real if s.display_label() == sel_lbl), self._active_scanner())
        if not chosen:
            self._show_toast("No real WIA scanner detected. Connect your scanner and click Refresh.", kind="warn")
            return
        out_path = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
        dpi = int(self.scn_dpi.get() or "300")
        raw_mode = self.scn_mode.get()
        mode = "Black & White" if raw_mode == "B&W" else raw_mode
        paper = self.scn_paper.get()
        self.scan_go_btn.configure(state="disabled")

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
                self._show_toast(f"Scanned page {len(self.scan_pages)} at {dpi} DPI ({raw_mode}).", kind="success")
            else:
                self._show_toast(msg, kind="error")

        self._run_async(_work, _done, busy_text=f"Scanning at {dpi} DPI ({raw_mode})…")

    def _rebuild_scan_pages(self) -> None:
        self.scan_count_pill.configure(text=str(len(self.scan_pages)))
        self._thumb_refs.clear()
        for w in self.scan_pages_box.winfo_children():
            w.destroy()
        for idx, p in enumerate(self.scan_pages):
            sel = idx == self.selected_scan_idx
            item = ctk.CTkFrame(
                self.scan_pages_box,
                corner_radius=t.RADIUS_MD,
                fg_color=t.ACCENT_SOFT if sel else t.BG_CARD_ALT,
                border_width=2 if sel else 1,
                border_color=t.ACCENT if sel else t.BORDER,
            )
            item.pack(fill="x", pady=4)
            try:
                with Image.open(p) as raw:
                    th = raw.convert("RGB")
                    th.thumbnail((118, 128))
                    ctk_th = ctk.CTkImage(light_image=th, dark_image=th, size=th.size)
                    self._thumb_refs.append(ctk_th)
                    ctk.CTkLabel(item, text="", image=ctk_th).pack(pady=(8, 2))
            except Exception:
                pass
            ctk.CTkLabel(item, text=f"Page {idx + 1}", font=t.font(11, "bold" if sel else "normal"), text_color=t.ACCENT_TEXT if sel else t.TEXT_SECONDARY).pack(pady=(0, 6))
            _bind_click_recursive(item, lambda i=idx: (setattr(self, "selected_scan_idx", i), self._rebuild_scan_pages()))

        if 0 <= self.selected_scan_idx < len(self.scan_pages):
            with Image.open(self.scan_pages[self.selected_scan_idx]) as raw:
                im = raw.convert("RGB")
                im.thumbnail((560, 560))
                ctk_im = ctk.CTkImage(light_image=im, dark_image=im, size=im.size)
                self._image_refs["scan"] = ctk_im
                self.scan_preview_lbl.configure(image=ctk_im, text="")
        else:
            self.scan_preview_lbl.configure(
                image=self.icons.get("scan", t.TEXT_MUTED, 44),
                text="No scanned pages yet\n\nClick Scan Page or Add Image to begin",
            )

    def _move_scan_page(self, delta: int) -> None:
        i = self.selected_scan_idx
        j = i + delta
        if 0 <= i < len(self.scan_pages) and 0 <= j < len(self.scan_pages):
            self.scan_pages[i], self.scan_pages[j] = self.scan_pages[j], self.scan_pages[i]
            self.selected_scan_idx = j
            self._rebuild_scan_pages()

    def _edit_scan_page(self, rotate: int = 0, trim: bool = False, deskew: bool = False, gray: bool = False, bw: bool = False, invert: bool = False) -> None:
        if not (0 <= self.selected_scan_idx < len(self.scan_pages)):
            self._set_status("Scan or import a page first to edit it.", kind="warn")
            return
        try:
            p = self.scan_pages[self.selected_scan_idx]
            imaging.process_image_file(p, p, imaging.ImageAdjustments(rotate_deg=rotate, auto_trim=trim, deskew=deskew, grayscale=gray, black_and_white=bw, invert=invert))
            self._rebuild_scan_pages()
        except Exception as exc:
            self._show_toast(f"Edit failed: {exc}", kind="error")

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
            self._show_toast("Scan or add at least one page first.", kind="warn")
            return
        ext_map = {"pdf": (".pdf", "PDF files", "*.pdf"), "ocr-pdf": (".pdf", "PDF files", "*.pdf"), "tiff": (".tif", "TIFF files", "*.tif *.tiff"), "png": (".png", "PNG image", "*.png")}
        def_ext, lbl, pat = ext_map[fmt]
        dst = filedialog.asksaveasfilename(defaultextension=def_ext, filetypes=[(lbl, pat)])
        if not dst:
            return
        dpi = int(self.scn_dpi.get() or "300")
        pages_copy = list(self.scan_pages)

        def _work() -> tuple[bool, str]:
            if fmt == "ocr-pdf":
                return ocr.ocr_images_to_searchable_pdf(pages_copy, dst, lang="eng")
            if fmt == "tiff":
                return imaging.images_to_tiff(pages_copy, dst, dpi=dpi)
            if fmt == "png":
                shutil.copyfile(pages_copy[max(0, self.selected_scan_idx)], dst)
                return True, dst
            return imaging.images_to_pdf(pages_copy, dst, dpi=dpi)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            if ok:
                self._log_activity("scan", f"Saved {os.path.basename(dst)} ({len(pages_copy)} pg)", dst)
                self._show_toast(f"Saved {os.path.basename(dst)}", kind="success", action_label="Open File", action_cb=lambda p=dst: _open_file(p))
            else:
                self._show_toast(msg, kind="error")

        self._run_async(_work, _done, busy_text=f"Exporting {fmt.upper()}…")

    # ---------- COPY & ID CARD ----------
    def _build_copy_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure((0, 1), weight=1)

        # Card 1: Standard Copy
        c1 = Card(page, radius=t.RADIUS_LG)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 14))
        h1 = ctk.CTkFrame(c1, fg_color="transparent")
        h1.pack(fill="x", padx=22, pady=(22, 12))
        ic.make_badge(h1, self.icons, "copy", t.CAT_BLUE, size=48, icon_size=24, radius=12).pack(side="left")
        t1 = ctk.CTkFrame(h1, fg_color="transparent")
        t1.pack(side="left", padx=14)
        ctk.CTkLabel(t1, text="Standard Copy", font=t.f_h2(), text_color=t.TEXT).pack(anchor="w")
        ctk.CTkLabel(t1, text="Scan straight from glass to your printer", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w")

        opts1 = ctk.CTkFrame(c1, fg_color=t.BG_CARD_ALT, corner_radius=t.RADIUS_MD, border_width=1, border_color=t.BORDER)
        opts1.pack(fill="x", padx=22, pady=(4, 16))
        cr = ctk.CTkFrame(opts1, fg_color="transparent")
        cr.pack(fill="x", padx=14, pady=(12, 8))
        ctk.CTkLabel(cr, text="Copies", font=t.f_small(), text_color=t.TEXT).pack(side="left")
        st = ctk.CTkFrame(cr, fg_color="transparent")
        st.pack(side="right")
        self.copy_copies_var = ctk.StringVar(value="1")
        ctk.CTkButton(st, text="−", width=30, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._step_copies(self.copy_copies_var, -1)).pack(side="left")
        ctk.CTkLabel(st, textvariable=self.copy_copies_var, width=36, font=t.font(13, "bold"), text_color=t.TEXT).pack(side="left")
        ctk.CTkButton(st, text="+", width=30, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: self._step_copies(self.copy_copies_var, 1)).pack(side="left")
        self.copy_mode = ctk.CTkSegmentedButton(opts1, values=["Color", "Grayscale"], height=32, corner_radius=t.RADIUS_SM, fg_color=("#E6ECF4", "#121720"), selected_color=("#FFFFFF", "#2B364A"), selected_hover_color=("#FFFFFF", "#334056"), unselected_color=("#E6ECF4", "#121720"), unselected_hover_color=("#DCE4F0", "#1C2330"), text_color=t.TEXT)
        self.copy_mode.set("Color")
        self.copy_mode.pack(fill="x", padx=14, pady=(4, 14))

        self.copy_go_btn = ctk.CTkButton(c1, text=" Start Copy", image=self.icons.get("copy", "#FFFFFF", 16), compound="left", height=42, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(13, "bold"), command=self._do_copy)
        self.copy_go_btn.pack(fill="x", padx=22, pady=(0, 22))

        # Card 2: ID Card Copy
        c2 = Card(page, radius=t.RADIUS_LG)
        c2.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 14))
        h2 = ctk.CTkFrame(c2, fg_color="transparent")
        h2.pack(fill="x", padx=22, pady=(22, 12))
        ic.make_badge(h2, self.icons, "idcard", t.CAT_TEAL, size=48, icon_size=24, radius=12).pack(side="left")
        t2 = ctk.CTkFrame(h2, fg_color="transparent")
        t2.pack(side="left", padx=14)
        ctk.CTkLabel(t2, text="ID Card Copy", font=t.f_h2(), text_color=t.TEXT).pack(anchor="w")
        ctk.CTkLabel(t2, text="Front + back placed neatly on one sheet", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w")

        steps = ctk.CTkFrame(c2, fg_color=t.BG_CARD_ALT, corner_radius=t.RADIUS_MD, border_width=1, border_color=t.BORDER)
        steps.pack(fill="x", padx=22, pady=(4, 16))
        for n, txt in [("1", "Place ID front side face-down and scan"), ("2", "Flip card over when prompted and scan back"), ("3", "Save a single print-ready A4/Letter PDF")]:
            sr = ctk.CTkFrame(steps, fg_color="transparent")
            sr.pack(fill="x", padx=14, pady=(8 if n == "1" else 4, 8 if n == "3" else 0))
            ctk.CTkLabel(sr, text=n, width=22, height=22, corner_radius=11, fg_color=t.ACCENT_SOFT, text_color=t.ACCENT_TEXT, font=t.font(10, "bold")).pack(side="left", padx=(0, 10))
            ctk.CTkLabel(sr, text=txt, font=t.f_small(), text_color=t.TEXT_SECONDARY, anchor="w").pack(side="left")

        self.id_paper = ctk.CTkSegmentedButton(c2, values=["A4", "Letter"], height=30, corner_radius=t.RADIUS_SM, fg_color=("#E6ECF4", "#121720"), selected_color=("#FFFFFF", "#2B364A"), selected_hover_color=("#FFFFFF", "#334056"), unselected_color=("#E6ECF4", "#121720"), unselected_hover_color=("#DCE4F0", "#1C2330"), text_color=t.TEXT)
        self.id_paper.set("A4")
        self.id_paper.pack(fill="x", padx=22, pady=(0, 10))

        self.id_go_btn = ctk.CTkButton(c2, text=" Start ID Card Copy", image=self.icons.get("idcard", "#FFFFFF", 16), compound="left", height=42, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(13, "bold"), command=self._do_id_card_copy)
        self.id_go_btn.pack(fill="x", padx=22, pady=(0, 22))

        # Readiness banner
        self.copy_status_card = Card(page, alt=True, radius=t.RADIUS_MD)
        self.copy_status_card.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.copy_status_lbl = ctk.CTkLabel(self.copy_status_card, text="Checking scanner and printer availability…", font=t.f_small(), text_color=t.TEXT_SECONDARY, anchor="w")
        self.copy_status_lbl.pack(side="left", padx=18, pady=14)
        ctk.CTkButton(self.copy_status_card, text="Manage Devices", height=30, width=124, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=lambda: self._navigate("devices")).pack(side="right", padx=14, pady=10)
        return page

    def _do_copy(self) -> None:
        sc, prn = self._active_scanner(), self._active_printer()
        if not sc or not prn:
            self._show_toast("Connect both a real scanner and a printer first.", kind="warn")
            return
        tmp = os.path.join(self.scan_temp_dir, "copy.png")
        copies = max(1, int(self.copy_copies_var.get() or "1"))
        mode = self.copy_mode.get()
        gray = mode == "Grayscale"

        def _work() -> tuple[bool, str]:
            ok, msg = wb.scan_page(sc.device_id, tmp, dpi=300, mode="Gray" if gray else "Color", paper_size="A4")
            return wb.print_file(tmp, prn.name, copies=copies, grayscale=gray) if ok else (False, msg)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self._show_toast(msg, kind="success" if ok else "error")
            if ok:
                self._log_activity("copy", f"Copied {copies}× ({mode}) → {prn.name}")

        self._run_async(_work, _done, busy_text=f"Copying {copies}× to {prn.name}…")

    def _do_id_card_copy(self) -> None:
        sc = self._active_scanner()
        if not sc:
            self._show_toast("Connect a real WIA scanner first.", kind="warn")
            return
        out_pdf = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="id_card_sheet.pdf", filetypes=[("PDF", "*.pdf")])
        if not out_pdf:
            return
        f_png = os.path.join(self.scan_temp_dir, "id_front.png")
        b_png = os.path.join(self.scan_temp_dir, "id_back.png")
        paper = self.id_paper.get()

        def _after_back(res2: object) -> None:
            ok2, msg2 = res2  # type: ignore[misc]
            if not ok2:
                self._show_toast(msg2, kind="error")
                return
            ok, msg = imaging.compose_id_card_sheet(f_png, b_png, out_pdf, dpi=300, paper_size=paper)
            if ok:
                self._log_activity("copy", f"Saved ID card sheet: {os.path.basename(out_pdf)}", out_pdf)
                self._show_toast("ID card sheet saved!", kind="success", action_label="Open PDF", action_cb=lambda p=out_pdf: _open_file(p))
            else:
                self._show_toast(msg, kind="error")

        def _after_front(res1: object) -> None:
            ok1, msg1 = res1  # type: ignore[misc]
            if not ok1:
                self._show_toast(msg1, kind="error")
                return
            go = self._ask_confirm("Flip ID Card", "Front side captured.\n\nFlip your ID card over on the glass, then click Scan Back.")
            if go:
                self._run_async(lambda: wb.scan_page(sc.device_id, b_png, dpi=300, mode="Color", paper_size=paper), _after_back, busy_text="Scanning back side…")

        self._run_async(lambda: wb.scan_page(sc.device_id, f_png, dpi=300, mode="Color", paper_size=paper), _after_front, busy_text="Scanning front side…")

    def _ask_confirm(self, title: str, text: str) -> bool:
        ans = {"ok": False}
        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("400x185")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text=title, font=t.f_h2(), text_color=t.TEXT).pack(anchor="w", padx=22, pady=(18, 6))
        ctk.CTkLabel(dlg, text=text, font=t.f_small(), text_color=t.TEXT_SECONDARY, wraplength=355, justify="left").pack(anchor="w", padx=22)
        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=22, pady=18)
        ctk.CTkButton(row, text="Scan Back", width=110, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=lambda: (ans.__setitem__("ok", True), dlg.destroy())).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Cancel", width=84, height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=dlg.destroy).pack(side="right")
        self.wait_window(dlg)
        return ans["ok"]

    # ---------- WORKFLOWS ----------
    def _build_workflows_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        hdr = Card(page, radius=t.RADIUS_LG)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(hdr, text="Saved Scan Presets", font=t.f_h2(), text_color=t.TEXT).pack(side="left", padx=18, pady=14)
        ctk.CTkButton(hdr, text=" New Workflow", image=self.icons.get("plus", "#FFFFFF", 14), compound="left", height=34, width=136, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=self._show_add_workflow_dialog).pack(side="right", padx=16, pady=10)

        self.wf_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=t.BORDER_STRONG, scrollbar_button_hover_color=t.TEXT_MUTED)
        self.wf_scroll.grid(row=1, column=0, sticky="nsew")
        self._rebuild_workflows()
        return page

    def _rebuild_workflows(self) -> None:
        for w in self.wf_scroll.winfo_children():
            w.destroy()
        for idx, wf in enumerate(self.workflow_presets):
            card = Card(self.wf_scroll, radius=t.RADIUS_LG)
            card.pack(fill="x", pady=5)
            ic.make_badge(card, self.icons, "workflow", t.CAT_AMBER, size=40, icon_size=20, radius=10).pack(side="left", padx=(16, 12), pady=14)
            info = ctk.CTkFrame(card, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, pady=10)
            ctk.CTkLabel(info, text=wf.name, font=t.f_h3(), text_color=t.TEXT, anchor="w").pack(anchor="w")
            chips = ctk.CTkFrame(info, fg_color="transparent")
            chips.pack(anchor="w", pady=(3, 0))
            for txt in (f"{wf.resolution} DPI", wf.mode, wf.output_format.upper(), wf.paper_size):
                ctk.CTkLabel(chips, text=txt, corner_radius=5, fg_color=t.BG_WELL, text_color=t.TEXT_SECONDARY, font=t.font(10, "bold"), padx=7, pady=2).pack(side="left", padx=(0, 5))
            ctk.CTkButton(card, text="", image=self.icons.get("trash", t.DANGER_FG, 15), width=34, height=34, corner_radius=t.RADIUS_SM, fg_color="transparent", hover_color=t.DANGER_BG, command=lambda i=idx: self._delete_workflow(i)).pack(side="right", padx=(4, 12))
            ctk.CTkButton(card, text="Run", width=76, height=34, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=lambda p=wf: self._run_workflow(p)).pack(side="right", padx=4)

    def _delete_workflow(self, idx: int) -> None:
        if 0 <= idx < len(self.workflow_presets):
            self.workflow_presets.pop(idx)
            workflows.save_workflows(self.workflow_presets)
            self._rebuild_workflows()
            self._set_status("Workflow deleted.")

    def _show_add_workflow_dialog(self) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("New Workflow Preset")
        dlg.geometry("430x360")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text="New Workflow Preset", font=t.f_h2(), text_color=t.TEXT).pack(anchor="w", padx=22, pady=(18, 12))
        ctk.CTkLabel(dlg, text="Name", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=22)
        name_e = ctk.CTkEntry(dlg, height=34, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="e.g. Monthly Invoice PDF")
        name_e.pack(fill="x", padx=22, pady=(3, 10))
        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(0, 10))
        row.grid_columnconfigure((0, 1), weight=1)
        dpi_m = ctk.CTkOptionMenu(row, values=["150", "200", "300", "600"], height=32, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        dpi_m.set("300")
        dpi_m.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        mode_m = ctk.CTkOptionMenu(row, values=["Color", "Gray", "Black & White"], height=32, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        mode_m.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ctk.CTkLabel(dlg, text="Output Format", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=22)
        fmt_m = ctk.CTkOptionMenu(dlg, values=["pdf", "searchable-pdf", "png", "jpeg"], height=32, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        fmt_m.pack(fill="x", padx=22, pady=(3, 10))
        ctk.CTkLabel(dlg, text="Filename Template", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=22)
        tpl_e = ctk.CTkEntry(dlg, height=34, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT)
        tpl_e.insert(0, "{date}_{type}_{number}")
        tpl_e.pack(fill="x", padx=22, pady=(3, 14))

        def _save() -> None:
            nm = name_e.get().strip()
            if not nm:
                return
            self.workflow_presets.append(
                workflows.WorkflowPreset(name=nm, resolution=int(dpi_m.get()), mode=mode_m.get(), output_format=fmt_m.get(), filename_template=tpl_e.get().strip() or "{date}_{type}_{number}")
            )
            workflows.save_workflows(self.workflow_presets)
            self._rebuild_workflows()
            self._set_status(f"Saved workflow '{nm}'.", kind="success")
            dlg.destroy()

        brow = ctk.CTkFrame(dlg, fg_color="transparent")
        brow.pack(fill="x", padx=22, pady=(4, 16))
        ctk.CTkButton(brow, text="Save Workflow", width=124, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=_save).pack(side="right", padx=(8, 0))
        ctk.CTkButton(brow, text="Cancel", width=84, height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=dlg.destroy).pack(side="right")
        name_e.focus_set()

    def _run_workflow(self, wf: workflows.WorkflowPreset) -> None:
        sc = self._active_scanner()
        if not sc:
            self._show_toast("Connect a real WIA scanner to run this workflow.", kind="warn")
            return
        os.makedirs(wf.output_dir, exist_ok=True)
        ext = "pdf" if wf.output_format in ("pdf", "searchable-pdf") else wf.output_format
        dst = os.path.join(wf.output_dir, workflows.render_filename(wf.filename_template, ext, doc_type=wf.name))
        tmp = os.path.join(self.scan_temp_dir, "wf.png")

        def _work() -> tuple[bool, str]:
            ok, msg = wb.scan_page(sc.device_id, tmp, dpi=wf.resolution, mode=wf.mode, paper_size=wf.paper_size)
            if not ok:
                return False, msg
            if wf.output_format == "searchable-pdf":
                return ocr.ocr_images_to_searchable_pdf([tmp], dst, lang=wf.ocr_lang)
            if wf.output_format in ("png", "jpeg"):
                imaging.process_image_file(tmp, dst, imaging.ImageAdjustments())
                return True, dst
            return imaging.images_to_pdf([tmp], dst, dpi=wf.resolution)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            if ok:
                self._log_activity("scan", f"Workflow '{wf.name}' → {os.path.basename(dst)}", dst)
                self._show_toast(f"Saved {os.path.basename(dst)}", kind="success", action_label="Open File", action_cb=lambda p=dst: _open_file(p))
            else:
                self._show_toast(msg, kind="error")

        self._run_async(_work, _done, busy_text=f"Running '{wf.name}'…")

    # ---------- PDF & OCR TOOLS ----------
    def _build_tools_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)

        # Catalog view (file picker + 10 tool cards)
        self.tools_catalog = ctk.CTkFrame(page, fg_color="transparent")
        self.tools_catalog.grid(row=0, column=0, sticky="nsew")
        self.tools_catalog.grid_columnconfigure(0, weight=1)
        self.tools_catalog.grid_rowconfigure(1, weight=1)

        top = Card(self.tools_catalog, radius=t.RADIUS_LG)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ic.make_badge(top, self.icons, "file", t.CAT_VIOLET, size=38, icon_size=19, radius=9).pack(side="left", padx=(14, 12), pady=12)
        fmeta = ctk.CTkFrame(top, fg_color="transparent")
        fmeta.pack(side="left", fill="x", expand=True, pady=10)
        self.tool_file_lbl = ctk.CTkLabel(fmeta, text="No input PDF selected", font=t.f_h3(), text_color=t.TEXT, anchor="w")
        self.tool_file_lbl.pack(anchor="w")
        self.tool_file_meta = ctk.CTkLabel(fmeta, text="Pick a PDF or click any tool below to configure its individual settings", font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w")
        self.tool_file_meta.pack(anchor="w")
        ctk.CTkButton(top, text=" Browse File…", image=self.icons.get("folder", "#FFFFFF", 15), compound="left", height=36, width=136, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=self._pick_tool_file).pack(side="right", padx=14)

        grid = ctk.CTkFrame(self.tools_catalog, fg_color="transparent")
        grid.grid(row=1, column=0, sticky="nsew")
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, (kind, (title, desc, ico_name, cat)) in enumerate(tp.TOOL_META.items()):
            card = Card(grid, radius=t.RADIUS_LG)
            card.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=5, pady=5)
            card.grid_columnconfigure(1, weight=1)
            ic.make_badge(card, self.icons, ico_name, cat, size=42, icon_size=21, radius=10).grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=14)
            ctk.CTkLabel(card, text=title, font=t.f_h3(), text_color=t.TEXT, anchor="w").grid(row=0, column=1, sticky="sw", pady=(13, 0))
            ctk.CTkLabel(card, text=desc, font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").grid(row=1, column=1, sticky="nw", pady=(1, 13))
            ctk.CTkLabel(card, text="", image=self.icons.get("chevron", t.TEXT_MUTED, 15)).grid(row=0, column=2, rowspan=2, padx=(6, 14))
            _bind_click_recursive(card, lambda k=kind: self._open_tool_settings(k))

        # Dedicated per-tool settings view
        self.tool_settings_view = tp.ToolSettingsView(
            page,
            icons=self.icons,
            on_back=lambda: self.tools_catalog.tkraise(),
            on_run_async=self._run_async,
            on_toast=self._show_toast,
            on_log_activity=self._log_activity,
            on_pick_input=self._pick_tool_file_return,
        )
        self.tool_settings_view.grid(row=0, column=0, sticky="nsew")
        self.tools_catalog.tkraise()
        return page

    def _pick_tool_file_return(self) -> str:
        p = filedialog.askopenfilename(title="Select PDF or Image", filetypes=[("PDF & Images", "*.pdf *.png *.jpg *.jpeg *.tif *.tiff"), ("All files", "*.*")])
        if p:
            self.selected_tool_file = p
            self.tool_file_lbl.configure(text=os.path.basename(p))
            pg = printers.get_pdf_page_count(p) if p.lower().endswith(".pdf") else None
            pg_txt = f" · {pg} page(s)" if pg else ""
            self.tool_file_meta.configure(text=f"{Path(p).suffix.upper().lstrip('.')} · {_human_size(p)}{pg_txt} · {os.path.dirname(p)}")
        return p

    def _pick_tool_file(self) -> None:
        self._pick_tool_file_return()

    def _open_tool_settings(self, kind: str) -> None:
        self.tool_settings_view.open_tool(kind, self.selected_tool_file)
        self.tool_settings_view.tkraise()

    # ---------- DEVICES, WI-FI & DIAGNOSTICS ----------
    def _build_devices_page(self) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=t.BORDER_STRONG, scrollbar_button_hover_color=t.TEXT_MUTED)
        scroll.grid(row=0, column=0, sticky="nsew")

        self.dev_prn_box = Card(scroll, radius=t.RADIUS_LG)
        self.dev_prn_box.pack(fill="x", pady=(0, 10))
        self.dev_scn_box = Card(scroll, radius=t.RADIUS_LG)
        self.dev_scn_box.pack(fill="x", pady=(0, 10))
        self.dev_job_box = Card(scroll, radius=t.RADIUS_LG)
        self.dev_job_box.pack(fill="x", pady=(0, 10))

        # Wi-Fi IP setup
        wifi_card = Card(scroll, radius=t.RADIUS_LG)
        wifi_card.pack(fill="x", pady=(0, 10))
        wh = ctk.CTkFrame(wifi_card, fg_color="transparent")
        wh.pack(fill="x", padx=18, pady=(14, 4))
        ic.make_badge(wh, self.icons, "wifi", t.CAT_BLUE, size=34, icon_size=17, radius=8).pack(side="left", padx=(0, 10))
        wt = ctk.CTkFrame(wh, fg_color="transparent")
        wt.pack(side="left")
        ctk.CTkLabel(wt, text="Wi-Fi / LAN Setup (Add by IP)", font=t.f_h3(), text_color=t.TEXT).pack(anchor="w")
        self.wifi_status_lbl = ctk.CTkLabel(wt, text=wb.wifi_connection_summary(), font=t.f_caption(), text_color=t.TEXT_MUTED)
        self.wifi_status_lbl.pack(anchor="w")
        wrow = ctk.CTkFrame(wifi_card, fg_color="transparent")
        wrow.pack(fill="x", padx=18, pady=(8, 10))
        self.wifi_ip_entry = ctk.CTkEntry(wrow, height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Enter printer/scanner IP (e.g. 192.168.1.50)")
        self.wifi_ip_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(wrow, text="Check IP", width=112, height=36, corner_radius=t.RADIUS_SM, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=self._probe_wifi_ip).pack(side="left")
        self.wifi_results_box = ctk.CTkFrame(wifi_card, fg_color="transparent", height=0)
        self.wifi_results_box.pack(fill="x", padx=18, pady=(0, 10))

        # System Readiness & Diagnostics
        diag = Card(scroll, radius=t.RADIUS_LG)
        diag.pack(fill="x", pady=(0, 10))
        dh = ctk.CTkFrame(diag, fg_color="transparent")
        dh.pack(fill="x", padx=18, pady=(14, 10))
        ctk.CTkLabel(dh, text="System Readiness & Diagnostics", font=t.f_h3(), text_color=t.TEXT).pack(side="left")
        ctk.CTkButton(dh, text="Copy Diagnostic Report", height=32, corner_radius=t.RADIUS_SM, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_small(), command=self._copy_diag).pack(side="right")
        self.caps_grid = ctk.CTkFrame(diag, fg_color="transparent")
        self.caps_grid.pack(fill="x", padx=16, pady=(0, 14))
        self.caps_grid.grid_columnconfigure((0, 1, 2), weight=1)
        self._rebuild_device_cards([], [], [], loading=True)
        self._rebuild_caps_grid()
        return page

    def _rebuild_caps_grid(self) -> None:
        for w in self.caps_grid.winfo_children():
            w.destroy()
        items = [
            ("Windows Spooler", wb.IS_WINDOWS, "Built-in", "Built-in"),
            ("pywin32 GDI Print", wb.HAS_WIN32, "Direct print", "pip install pywin32"),
            ("WIA Scanning", wb.IS_WINDOWS, "USB / WSD", "Built-in"),
            ("Tesseract OCR", bool(wb.find_tesseract_windows() or ocr.has_tesseract()), "Searchable PDF", "winget install UB-Mannheim.TesseractOCR"),
            ("Poppler PDF", printers.has_poppler(), "Preview & redact", "winget install oschwartz10612.Poppler"),
            ("Ghostscript", imaging.has_ghostscript(), "Shrink / encrypt", "choco install ghostscript (Admin)"),
        ]
        for idx, (label, ok, desc, fix_hint) in enumerate(items):
            chip = ctk.CTkFrame(self.caps_grid, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD_ALT, border_width=1, border_color=t.BORDER)
            chip.grid(row=idx // 3, column=idx % 3, sticky="ew", padx=4, pady=4)
            dot = ctk.CTkFrame(chip, width=9, height=9, corner_radius=5, fg_color=t.SUCCESS_DOT if ok else t.WARN_DOT)
            dot.pack(side="left", padx=(12, 8), pady=12)
            meta = ctk.CTkFrame(chip, fg_color="transparent")
            meta.pack(side="left", pady=8)
            ctk.CTkLabel(meta, text=label, font=t.font(12, "bold"), text_color=t.TEXT).pack(anchor="w")
            sub = f"Ready · {desc}" if ok else f"Missing · {fix_hint}"
            ctk.CTkLabel(meta, text=sub, font=t.f_caption(), text_color=t.SUCCESS_FG if ok else t.WARN_FG).pack(anchor="w")

    def _probe_wifi_ip(self) -> None:
        host = self.wifi_ip_entry.get().strip()
        if not host:
            return
        for w in self.wifi_results_box.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.wifi_results_box, text=f"Probing {host}…", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w")

        def _done(res: object) -> None:
            for w in self.wifi_results_box.winfo_children():
                w.destroy()
            devs = res  # type: ignore[assignment]
            if not isinstance(devs, list) or not devs:
                ctk.CTkLabel(self.wifi_results_box, text=f"No printer/scanner services detected at {host}.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w")
                return
            for d in devs:
                r = ctk.CTkFrame(self.wifi_results_box, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD_ALT, border_width=1, border_color=t.BORDER)
                r.pack(fill="x", pady=3)
                ctk.CTkLabel(r, text=f"{d.service_type} — {d.uri}", font=t.mono(11), text_color=t.TEXT).pack(side="left", padx=12, pady=10)
                if d.kind == "printer":
                    ctk.CTkButton(
                        r,
                        text="Add Printer",
                        width=104,
                        height=28,
                        fg_color=t.ACCENT,
                        hover_color=t.ACCENT_HOVER,
                        text_color=t.ACCENT_FG,
                        font=t.f_caption(),
                        command=lambda dev=d: self._run_async(
                            lambda: wb.add_wifi_printer(dev.name, dev.uri, host_ip=dev.address),
                            lambda res: (self._show_toast(res[1], kind="success" if res[0] else "error"), self.refresh_all()),  # type: ignore[index]
                            busy_text=f"Adding '{dev.name}'…",
                        ),
                    ).pack(side="right", padx=10)
                else:
                    ctk.CTkButton(r, text="Save Scanner", width=108, height=28, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.f_caption(), command=lambda dev=d: (self._set_status(network.add_saved_wifi_scanner(dev.name, dev.uri, address=dev.address)[1]), self.refresh_all())).pack(side="right", padx=10)

        self._run_async(lambda: network.probe_ip_device(host), _done, busy_text=f"Checking IP {host}…")

    def _copy_diag(self) -> None:
        rep = wb.build_diagnostic_report(self.printers_list, self.scanners_list, len(self.jobs_list))
        self.clipboard_clear()
        self.clipboard_append(rep)
        self._show_toast("Diagnostic report copied (personal paths removed).", kind="success")

    def _set_default_printer(self, name: str) -> None:
        self.app_settings.default_printer = name
        settings.save_settings(self.app_settings)
        self.refresh_all()
        self._show_toast(f"Default printer set to {name}.", kind="success")

    def _set_default_scanner(self, dev_id: str, label: str) -> None:
        self.app_settings.default_scanner = dev_id
        settings.save_settings(self.app_settings)
        self.refresh_all()
        self._show_toast(f"Default scanner set to {label}.", kind="success")

    def _show_setup_assistant(self) -> None:
        self.refresh_all()
        dlg = ctk.CTkToplevel(self)
        dlg.title("Setup Assistant — Printers & Scanners")
        dlg.geometry("540x410")
        dlg.resizable(False, False)
        dlg.configure(fg_color=t.BG_CARD)
        dlg.transient(self)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text="Printer & Scanner Setup", font=t.f_title(), text_color=t.TEXT).pack(anchor="w", padx=24, pady=(20, 4))
        ctk.CTkLabel(
            dlg,
            text="USB devices (like Brother DCP-T310): install the vendor's Windows full driver package, plug in USB, power on, then click Refresh.\nChoose your default devices below:",
            font=t.f_small(),
            text_color=t.TEXT_SECONDARY,
            justify="left",
            wraplength=490,
        ).pack(anchor="w", padx=24, pady=(0, 14))

        ctk.CTkLabel(dlg, text="Default Printer", font=t.font(12, "bold"), text_color=t.TEXT).pack(anchor="w", padx=24)
        p_vals = [p.name for p in self.printers_list] or ["(No printer detected)"]
        p_menu = ctk.CTkOptionMenu(dlg, values=p_vals, height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        ap = self._active_printer()
        p_menu.set(ap.name if ap else p_vals[0])
        p_menu.pack(fill="x", padx=24, pady=(4, 14))

        ctk.CTkLabel(dlg, text="Default Scanner", font=t.font(12, "bold"), text_color=t.TEXT).pack(anchor="w", padx=24)
        real_s = self._real_scanners()
        s_map = {s.display_label(): s.device_id for s in real_s}
        s_vals = list(s_map.keys()) or ["(No real WIA scanner detected)"]
        s_menu = ctk.CTkOptionMenu(dlg, values=s_vals, height=36, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, button_color=t.BTN_SEC, text_color=t.TEXT, dropdown_fg_color=t.BG_CARD, dropdown_text_color=t.TEXT)
        asc = self._active_scanner()
        s_menu.set(asc.display_label() if asc else s_vals[0])
        s_menu.pack(fill="x", padx=24, pady=(4, 16))

        def _save_defaults() -> None:
            pv = p_menu.get()
            if not pv.startswith("("):
                self.app_settings.default_printer = pv
            sv = s_menu.get()
            if sv in s_map:
                self.app_settings.default_scanner = s_map[sv]
            settings.save_settings(self.app_settings)
            self.refresh_all()
            dlg.destroy()

        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=24, pady=20)
        ctk.CTkButton(row, text="Wi-Fi IP Setup", height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: (dlg.destroy(), self._navigate("devices"))).pack(side="left")
        ctk.CTkButton(row, text="Save Defaults", width=124, height=34, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.font(12, "bold"), command=_save_defaults).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Refresh", width=86, height=34, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=self.refresh_all).pack(side="right")

    # ---------- Refresh All ----------
    def refresh_all(self) -> None:
        def _fetch() -> tuple[list[wb.WinPrinterInfo], list[wb.WinScannerInfo], list[wb.WinPrintJob], str]:
            return wb.list_printers(), wb.list_scanners(), wb.list_jobs(), wb.wifi_connection_summary()

        def _apply(res: object) -> None:
            if not isinstance(res, tuple) or len(res) != 4:
                self._show_toast("Could not refresh devices.", kind="error")
                return
            ps, ss, js, wifi_txt = res  # type: ignore[misc]
            self.printers_list = ps
            self.scanners_list = ss
            self.jobs_list = js
            real_s = self._real_scanners()
            cams = [s for s in ss if s.is_virtual]
            ap = self._active_printer()

            if not ap:
                hero_state, pbg, pfg, ptxt, htxt = "off", t.NEUTRAL_BG, t.NEUTRAL_FG, "Not configured", "No device"
                self.home_prn_name.configure(text="No Printer Added")
                self.home_setup_btn.configure(text="Add a Printer")
            elif ap.state == "idle":
                hero_state, pbg, pfg, ptxt, htxt = "ok", t.SUCCESS_BG, t.SUCCESS_FG, "● Ready", "Healthy"
                self.home_prn_name.configure(text=ap.name)
                self.home_setup_btn.configure(text="Change Default")
            elif ap.state == "printing":
                hero_state, pbg, pfg, ptxt, htxt = "warn", t.WARN_BG, t.WARN_FG, "● Printing", "Printing"
                self.home_prn_name.configure(text=ap.name)
                self.home_setup_btn.configure(text="Manage Devices")
            else:
                hero_state, pbg, pfg, ptxt, htxt = "error", t.DANGER_BG, t.DANGER_FG, f"▲ {ap.status_message or 'Attention'}", "Attention"
                self.home_prn_name.configure(text=ap.name)
                self.home_setup_btn.configure(text="Troubleshoot")

            self.home_hero_lbl.configure(image=self.icons.hero_machine(hero_state))
            self.home_status_pill.configure(text=f"  {ptxt}  ", fg_color=pbg, text_color=pfg)
            self.topbar_pill.configure(text=f"  {ap.name if ap else 'No printer'} · {ptxt.lstrip('●▲ ')}  ", fg_color=pbg, text_color=pfg)
            self.kpi_prn.configure(text=str(len(ps)))
            self.kpi_scn.configure(text=str(len(real_s)))
            self.kpi_job.configure(text=str(len(js)))
            self.kpi_hlth.configure(text=htxt)

            if real_s:
                self.home_scanner_lbl.configure(text=f"{len(real_s)} real scanner{'s' if len(real_s) != 1 else ''} ready")
            elif cams:
                self.home_scanner_lbl.configure(text="0 real scanners (camera ignored)")
            else:
                self.home_scanner_lbl.configure(text="0 scanners connected")

            self.home_wifi_lbl.configure(text=wifi_txt)
            self.wifi_status_lbl.configure(text=wifi_txt)

            self.home_test_btn.configure(state="normal" if ap else "disabled")
            self.print_go_btn.configure(state="normal" if ap else "disabled")
            self.print_test_btn.configure(state="normal" if ap else "disabled")
            self.print_hint_lbl.configure(text="" if ap else "Add or connect a printer before printing.")
            self.copy_go_btn.configure(state="normal" if (ap and real_s) else "disabled")
            self.id_go_btn.configure(state="normal" if real_s else "disabled")
            if ap and real_s:
                self.copy_status_lbl.configure(text=f"Ready: {real_s[0].name} → {ap.name}", text_color=t.SUCCESS_FG)
            else:
                missing = []
                if not real_s:
                    missing.append("scanner")
                if not ap:
                    missing.append("printer")
                self.copy_status_lbl.configure(text=f"Connect a {' and '.join(missing)} to enable direct copy.", text_color=t.TEXT_MUTED)

            p_vals = [p.name for p in ps] or ["(No printer)"]
            self.prn_combo.configure(values=p_vals)
            self.prn_combo.set(ap.name if ap else p_vals[0])

            s_vals = [s.display_label() for s in real_s] or ["(No real scanner)"]
            asc = self._active_scanner()
            self.scn_combo.configure(values=s_vals)
            self.scn_combo.set(asc.display_label() if asc else s_vals[0])

            self._rebuild_device_cards(ps, ss, js)
            self._rebuild_caps_grid()
            self._show_toast(f"{len(ps)} printer(s) · {len(real_s)} real scanner(s) · {len(js)} queued job(s)", kind="info")

        self._run_async(_fetch, _apply, busy_text="Refreshing devices and print queue…")

    def _rebuild_device_cards(self, ps: list[wb.WinPrinterInfo], ss: list[wb.WinScannerInfo], js: list[wb.WinPrintJob], loading: bool = False) -> None:
        # Printers card
        for w in self.dev_prn_box.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.dev_prn_box, text="Printers", font=t.f_h3(), text_color=t.TEXT).pack(anchor="w", padx=18, pady=(14, 8))
        if loading:
            ctk.CTkLabel(self.dev_prn_box, text="Checking installed printers…", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        elif not ps:
            ctk.CTkLabel(self.dev_prn_box, text="No printers found. Install your printer driver or add one by IP below.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        else:
            ap = self._active_printer()
            for p in ps:
                r = ctk.CTkFrame(self.dev_prn_box, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD_ALT, border_width=1, border_color=t.BORDER)
                r.pack(fill="x", padx=16, pady=(0, 8))
                dot_c = t.SUCCESS_DOT if p.state == "idle" else (t.WARN_DOT if p.state == "printing" else t.DANGER_DOT)
                ctk.CTkFrame(r, width=10, height=10, corner_radius=5, fg_color=dot_c).pack(side="left", padx=(14, 10), pady=14)
                meta = ctk.CTkFrame(r, fg_color="transparent")
                meta.pack(side="left", fill="x", expand=True, pady=8)
                nm_row = ctk.CTkFrame(meta, fg_color="transparent")
                nm_row.pack(anchor="w")
                ctk.CTkLabel(nm_row, text=p.name, font=t.font(13, "bold"), text_color=t.TEXT).pack(side="left")
                if ap and p.name == ap.name:
                    ctk.CTkLabel(nm_row, text="DEFAULT", corner_radius=5, fg_color=t.ACCENT_SOFT, text_color=t.ACCENT_TEXT, font=t.font(9, "bold"), padx=6, pady=1).pack(side="left", padx=(8, 0))
                ctk.CTkLabel(meta, text=f"{p.state.capitalize()} · Port: {p.port} · Driver: {p.driver}", font=t.f_caption(), text_color=t.TEXT_MUTED).pack(anchor="w")
                ctk.CTkButton(r, text="Test Page", width=84, height=28, fg_color=t.BTN_SEC, hover_color=t.BTN_SEC_HOVER, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_caption(), command=lambda n=p.name: self._print_test_page(n)).pack(side="right", padx=(4, 12))
                if not (ap and p.name == ap.name):
                    ctk.CTkButton(r, text="Set Default", width=88, height=28, fg_color=t.ACCENT_SOFT, hover_color=t.BTN_SEC_HOVER, text_color=t.ACCENT_TEXT, font=t.f_caption(), command=lambda n=p.name: self._set_default_printer(n)).pack(side="right", padx=4)
            ctk.CTkFrame(self.dev_prn_box, height=6, fg_color="transparent").pack()

        # Scanners card
        for w in self.dev_scn_box.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.dev_scn_box, text="Scanners", font=t.f_h3(), text_color=t.TEXT).pack(anchor="w", padx=18, pady=(14, 8))
        if loading:
            ctk.CTkLabel(self.dev_scn_box, text="Scanning for WIA devices…", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        elif not ss:
            ctk.CTkLabel(self.dev_scn_box, text="No WIA scanners detected. Connect a USB scanner (e.g. Brother DCP-T310) and click Refresh.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        else:
            asc = self._active_scanner()
            for s in ss:
                r = ctk.CTkFrame(self.dev_scn_box, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD_ALT, border_width=1, border_color=t.BORDER)
                r.pack(fill="x", padx=16, pady=(0, 8))
                dot_c = t.NEUTRAL_DOT if s.is_virtual else t.SUCCESS_DOT
                ctk.CTkFrame(r, width=10, height=10, corner_radius=5, fg_color=dot_c).pack(side="left", padx=(14, 10), pady=14)
                meta = ctk.CTkFrame(r, fg_color="transparent")
                meta.pack(side="left", fill="x", expand=True, pady=8)
                ctk.CTkLabel(meta, text=s.display_label(), font=t.font(13, "bold"), text_color=t.TEXT_MUTED if s.is_virtual else t.TEXT).pack(anchor="w")
                ctk.CTkLabel(meta, text=f"{s.manufacturer or 'WIA'} · {s.device_id}", font=t.f_caption(), text_color=t.TEXT_MUTED).pack(anchor="w")
                if not s.is_virtual and not (asc and asc.device_id == s.device_id):
                    ctk.CTkButton(r, text="Set Default", width=88, height=28, fg_color=t.ACCENT_SOFT, hover_color=t.BTN_SEC_HOVER, text_color=t.ACCENT_TEXT, font=t.f_caption(), command=lambda d=s.device_id, l=s.name: self._set_default_scanner(d, l)).pack(side="right", padx=12)
            ctk.CTkFrame(self.dev_scn_box, height=6, fg_color="transparent").pack()

        # Queue card
        for w in self.dev_job_box.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.dev_job_box, text="Active Print Queue", font=t.f_h3(), text_color=t.TEXT).pack(anchor="w", padx=18, pady=(14, 8))
        if loading:
            ctk.CTkLabel(self.dev_job_box, text="Checking active print queue…", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        elif not js:
            ctk.CTkLabel(self.dev_job_box, text="Queue is empty — no pending print jobs.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(0, 14))
        else:
            for j in js:
                r = ctk.CTkFrame(self.dev_job_box, corner_radius=t.RADIUS_MD, fg_color=t.BG_CARD_ALT, border_width=1, border_color=t.BORDER)
                r.pack(fill="x", padx=16, pady=(0, 8))
                ctk.CTkLabel(r, text=f"{j.document} — {j.printer} ({j.status})", font=t.f_small(), text_color=t.TEXT).pack(side="left", padx=14, pady=10)
                ctk.CTkButton(
                    r,
                    text="Cancel",
                    width=76,
                    height=28,
                    fg_color=t.DANGER,
                    hover_color=t.DANGER_HOVER,
                    text_color="#FFFFFF",
                    font=t.f_caption(),
                    command=lambda jj=j: self._run_async(
                        lambda: wb.cancel_job(jj.printer, jj.job_id),
                        lambda res: (self._show_toast(res[1], kind="success" if res[0] else "error"), self.refresh_all()),  # type: ignore[index]
                        busy_text=f"Cancelling job {jj.job_id}…",
                    ),
                ).pack(side="right", padx=12)
            ctk.CTkFrame(self.dev_job_box, height=6, fg_color="transparent").pack()


def run() -> int:
    app = OpenPrintScanWinApp()
    app.mainloop()
    return 0
