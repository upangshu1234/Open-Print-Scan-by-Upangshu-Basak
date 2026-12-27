"""OpenPrintScan 1.3.0 — Clean, accessible GTK4 + libadwaita interface.

Made by Upangshu Basak.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from openprintscan import (
    APP_AUTHOR,
    APP_CREDIT,
    APP_DESCRIPTION,
    APP_ID,
    APP_NAME,
    APP_VERSION,
)
from openprintscan.backends import (
    diagnostics,
    imaging,
    network,
    ocr,
    pdf_tools,
    printers,
    scanners,
    settings,
    watcher,
    workflows,
)


def _run_async(fn: Callable[[], object], on_done: Callable[[object], None]) -> None:
    def _worker() -> None:
        result = fn()
        GLib.idle_add(lambda: (on_done(result), False)[1])

    threading.Thread(target=_worker, daemon=True).start()


def _a11y_label(widget: Gtk.Widget, label: str) -> None:
    try:
        widget.update_property([Gtk.AccessibleProperty.LABEL], [label])
    except Exception:
        pass


def _icon_label_button(label: str, icon_name: str, tooltip: str = "") -> Gtk.Button:
    btn = Gtk.Button()
    btn.set_child(Adw.ButtonContent(label=label, icon_name=icon_name))
    if tooltip:
        btn.set_tooltip_text(tooltip)
    return btn


def _esc(text: object) -> str:
    return GLib.markup_escape_text(str(text or ""))


def _make_string_combo(title: str, items: list[str], subtitle: str = "") -> Adw.ComboRow:
    row = Adw.ComboRow(title=title)
    if subtitle:
        row.set_subtitle(subtitle)
    row.set_model(Gtk.StringList.new(items))
    return row


def _combo_value(row: Adw.ComboRow) -> str:
    idx = row.get_selected()
    model = row.get_model()
    if model and 0 <= idx < model.get_n_items():
        return model.get_string(idx)
    return ""


def _set_combo_items(row: Adw.ComboRow, items: list[str], prefer: str = "") -> None:
    row.set_model(Gtk.StringList.new(items))
    if prefer and prefer in items:
        row.set_selected(items.index(prefer))
    elif items:
        row.set_selected(0)


def _open_file_dialog(
    parent: Gtk.Window,
    title: str,
    on_selected: Callable[[str], None],
    save: bool = False,
    suggested_name: str = "",
    patterns: Optional[list[tuple[str, list[str]]]] = None,
) -> None:
    action = Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN
    dialog = Gtk.FileChooserNative.new(title, parent, action, "Save" if save else "Open", "Cancel")
    if save and suggested_name:
        dialog.set_current_name(suggested_name)
    if patterns:
        for label, globs in patterns:
            flt = Gtk.FileFilter()
            flt.set_name(label)
            for g in globs:
                flt.add_pattern(g)
            dialog.add_filter(flt)

    def _on_resp(dlg: Gtk.FileChooserNative, resp: int) -> None:
        if resp == Gtk.ResponseType.ACCEPT:
            f = dlg.get_file()
            if f and f.get_path():
                on_selected(f.get_path())
        dlg.destroy()

    dialog.connect("response", _on_resp)
    dialog.show()


def _open_multi_file_dialog(
    parent: Gtk.Window,
    title: str,
    on_selected: Callable[[list[str]], None],
    patterns: Optional[list[tuple[str, list[str]]]] = None,
) -> None:
    dialog = Gtk.FileChooserNative.new(title, parent, Gtk.FileChooserAction.OPEN, "Select", "Cancel")
    dialog.set_select_multiple(True)
    if patterns:
        for label, globs in patterns:
            flt = Gtk.FileFilter()
            flt.set_name(label)
            for g in globs:
                flt.add_pattern(g)
            dialog.add_filter(flt)

    def _on_resp(dlg: Gtk.FileChooserNative, resp: int) -> None:
        if resp == Gtk.ResponseType.ACCEPT:
            files = dlg.get_files()
            paths: list[str] = []
            for i in range(files.get_n_items()):
                item = files.get_item(i)
                if item and hasattr(item, "get_path") and item.get_path():
                    paths.append(item.get_path())
            if paths:
                on_selected(paths)
        dlg.destroy()

    dialog.connect("response", _on_resp)
    dialog.show()


def _make_supply_bar(supply: printers.SupplyLevel) -> Gtk.Widget:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    top = Gtk.Box(spacing=6)
    name_lbl = Gtk.Label(label=supply.name, xalign=0, hexpand=True, ellipsize=3)
    name_lbl.add_css_class("caption")
    lvl_txt = f"{supply.level}%" if supply.level >= 0 else "Unknown"
    if 0 <= supply.level <= 15:
        lvl_txt += " (Low)"
    lvl_lbl = Gtk.Label(label=lvl_txt, xalign=1)
    lvl_lbl.add_css_class("caption")
    if 0 <= supply.level <= 15:
        lvl_lbl.add_css_class("error")
    top.append(name_lbl)
    top.append(lvl_lbl)

    bar = Gtk.ProgressBar()
    bar.set_fraction(max(0.0, min(1.0, supply.level / 100.0)) if supply.level >= 0 else 0.0)
    bar.add_css_class("ops-supply-bar")
    low = supply.name.lower()
    if "cyan" in low or supply.color_hex.lower() in ("#00a8e8", "#00ffff"):
        bar.add_css_class("ops-bar-cyan")
    elif "magenta" in low or supply.color_hex.lower() in ("#d81b60", "#ff00ff"):
        bar.add_css_class("ops-bar-magenta")
    elif "yellow" in low or supply.color_hex.lower() in ("#e5a50a", "#ffff00", "#f5c211"):
        bar.add_css_class("ops-bar-yellow")
    else:
        bar.add_css_class("ops-bar-black")
    box.append(top)
    box.append(bar)
    return box


def _attach_file_drop(widget: Gtk.Widget, on_paths: Callable[[list[str]], None]) -> None:
    drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)

    def _on_drop(_target: Gtk.DropTarget, value: object, _x: float, _y: float) -> bool:
        try:
            files = value.get_files()  # type: ignore[attr-defined]
            paths = [f.get_path() for f in files if f and f.get_path()]
            if paths:
                on_paths(paths)
                return True
        except Exception:
            pass
        return False

    drop.connect("drop", _on_drop)
    widget.add_controller(drop)


class OpenPrintScanWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(1140, 770)
        self.set_size_request(480, 520)

        self.app_settings = settings.load_settings()
        self._css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self._css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        style_mgr = Adw.StyleManager.get_default()
        style_mgr.connect("notify::dark", lambda *_: self._apply_css())
        self._apply_color_scheme(self.app_settings.color_scheme)
        self._apply_css()

        self.printers_list: list[printers.PrinterInfo] = []
        self.scanners_list: list[scanners.ScannerInfo] = []
        self._combo_scanners: list[scanners.ScannerInfo] = []
        self.scanner_hints: list[scanners.ScannerDriverHint] = []
        self.current_supplies: list[printers.SupplyLevel] = []
        self.scan_pages: list[str] = []
        self.selected_scan_idx: int = -1
        self.scan_temp_dir = tempfile.mkdtemp(prefix="openprintscan_session_")
        self._watch_stop = threading.Event()
        self._watch_running = False
        self.selected_print_file: str = ""
        self.print_pdf_page: int = 1
        self.print_pdf_total: int = 0
        self.selected_tool_file: str = ""
        self.workflow_presets: list[workflows.WorkflowPreset] = workflows.load_workflows()
        self._dynamic_rows: dict[int, list[Gtk.Widget]] = {}
        self._machine_badges: list[Gtk.Label] = []
        self._hub_tile_buttons: list[Gtk.Button] = []
        self._is_narrow: bool = False
        self.connect("close-request", self._on_close)

        self.toast_overlay = Adw.ToastOverlay()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.toast_overlay.set_child(root)
        self.set_content(self.toast_overlay)

        # Clean, uncluttered header bar (no duplicate version or Select Machine!)
        header = Adw.HeaderBar()
        brand_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        icon_path = settings.find_asset("openprintscan.svg")
        if icon_path:
            brand_icon = Gtk.Image.new_from_file(icon_path)
            brand_icon.set_pixel_size(22)
        else:
            brand_icon = Gtk.Image.new_from_icon_name("document-print-symbolic")
            brand_icon.set_pixel_size(20)
        brand_lbl = Gtk.Label(label=APP_NAME)
        brand_lbl.add_css_class("ops-brand")
        brand_box.append(brand_icon)
        brand_box.append(brand_lbl)
        header.set_title_widget(brand_box)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh devices and status (Ctrl+R)")
        _a11y_label(refresh_btn, "Refresh devices and status")
        refresh_btn.connect("clicked", lambda *_: self.refresh_all())
        header.pack_start(refresh_btn)

        # Menu sits right next to the window controls on the right
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Application menu")
        _a11y_label(menu_btn, "Application menu")
        menu_model = Gio.Menu()
        menu_model.append("Setup Assistant…", "win.setup-assistant")
        menu_model.append("Print Test Page", "win.test-page")
        menu_model.append("Status, Queue & Diagnostics", "win.open-devices")
        theme_menu = Gio.Menu()
        theme_menu.append("Follow System", "win.theme-default")
        theme_menu.append("Light Theme", "win.theme-light")
        theme_menu.append("Dark Theme", "win.theme-dark")
        menu_model.append_submenu("Appearance", theme_menu)
        menu_model.append("Keyboard Shortcuts", "win.shortcuts")
        menu_model.append("Clear Recent History", "win.clear-history")
        menu_model.append("About OpenPrintScan", "win.about")
        menu_btn.set_menu_model(menu_model)
        header.pack_end(menu_btn)

        self._register_actions(app)
        root.append(header)

        # Slide-animated page stack
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(180)
        self.stack.set_vexpand(True)
        root.append(self.stack)

        self.stack.add_named(self._build_home_page(), "home")
        self.stack.add_named(self._build_print_page(), "print")
        self.stack.add_named(self._build_scan_page(), "scan")
        self.stack.add_named(self._build_copy_page(), "copy")
        self.stack.add_named(self._build_workflows_page(), "workflows")
        self.stack.add_named(self._build_tools_page(), "tools")
        self.stack.add_named(self._build_devices_page(), "devices")

        # Responsive breakpoint: stack machine panel + 1-col tiles on narrow windows
        bp = Adw.Breakpoint.new(Adw.breakpoint_condition_parse("max-width: 820sp"))
        bp.connect("apply", lambda *_: self._set_narrow_layout(True))
        bp.connect("unapply", lambda *_: self._set_narrow_layout(False))
        self.add_breakpoint(bp)

        self.stack.set_visible_child_name("home")
        self.refresh_all()

        # Subtle bottom credit bar keeping "Made by Upangshu Basak" cleanly in the design
        credit_bar = Gtk.Box(spacing=10)
        credit_bar.add_css_class("ops-credit-footer")
        c_lbl = Gtk.Label(label=f"{APP_CREDIT}  •  {APP_NAME} {APP_VERSION}", xalign=0.5, hexpand=True)
        c_lbl.add_css_class("caption")
        c_lbl.add_css_class("dim-label")
        credit_bar.append(c_lbl)
        root.append(credit_bar)

    def _register_actions(self, app: Adw.Application) -> None:
        actions: list[tuple[str, Callable[..., object], list[str]]] = [
            ("home", lambda *_: self._navigate("home"), ["<Control>h"]),
            ("nav-print", lambda *_: self._navigate("print"), ["<Control>p"]),
            ("nav-scan", lambda *_: self._navigate("scan"), ["<Control>s"]),
            ("nav-copy", lambda *_: self._navigate("copy"), ["<Control><Shift>c"]),
            ("nav-workflows", lambda *_: self._navigate("workflows"), ["<Control>w"]),
            ("nav-tools", lambda *_: self._navigate("tools"), ["<Control>t"]),
            ("open-devices", lambda *_: self._navigate("devices"), ["<Control>d"]),
            ("refresh", lambda *_: self.refresh_all(), ["<Control>r"]),
            ("setup-assistant", self._show_setup_assistant, []),
            ("test-page", self._print_test_page, ["<Control><Shift>t"]),
            ("theme-default", lambda *_: self._set_theme("default"), []),
            ("theme-light", lambda *_: self._set_theme("light"), []),
            ("theme-dark", lambda *_: self._set_theme("dark"), []),
            ("clear-history", self._clear_history, []),
            ("shortcuts", self._show_shortcuts, ["<Control>question"]),
            ("about", self._show_about, []),
            ("quit", lambda *_: self.close(), ["<Control>q"]),
        ]
        for name, cb, accels in actions:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
            if accels:
                app.set_accels_for_action(f"win.{name}", accels)

    def _apply_color_scheme(self, scheme: str) -> None:
        mgr = Adw.StyleManager.get_default()
        if scheme == "light":
            mgr.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
        elif scheme == "dark":
            mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        else:
            mgr.set_color_scheme(Adw.ColorScheme.DEFAULT)

    def _set_theme(self, scheme: str) -> None:
        self.app_settings.color_scheme = scheme
        settings.save_settings(self.app_settings)
        self._apply_color_scheme(scheme)
        self._apply_css()
        self.toast(f"Appearance set to {scheme.capitalize()}.")

    def _apply_css(self) -> None:
        dark = Adw.StyleManager.get_default().get_dark()
        if dark:
            ok_bg, ok_fg = "rgba(51, 209, 122, 0.22)", "#7be9ab"
            warn_bg, warn_fg = "rgba(245, 194, 17, 0.24)", "#f9da67"
            err_bg, err_fg = "rgba(246, 97, 81, 0.24)", "#ff9c90"
            off_bg, off_fg = "rgba(255, 255, 255, 0.12)", "#d5d8de"
            pill_bg, pill_fg = "rgba(98, 160, 234, 0.22)", "#99c1f1"
        else:
            ok_bg, ok_fg = "rgba(38, 162, 105, 0.16)", "#13613c"
            warn_bg, warn_fg = "rgba(229, 165, 10, 0.20)", "#7a5100"
            err_bg, err_fg = "rgba(224, 27, 36, 0.14)", "#9c121b"
            off_bg, off_fg = "rgba(0, 0, 0, 0.08)", "#3d3846"
            pill_bg, pill_fg = "rgba(28, 113, 216, 0.12)", "#164e96"

        css = f"""
        .ops-brand {{
            font-size: 1.06em;
            font-weight: 800;
            letter-spacing: -0.015em;
        }}
        .ops-hub-bg {{
            background: alpha(@window_fg_color, 0.03);
        }}
        .ops-panel {{
            background: @card_bg_color;
            border: 1px solid alpha(@window_fg_color, 0.12);
            border-radius: 14px;
            padding: 18px;
        }}
        .ops-kpi-card {{
            background: @card_bg_color;
            border: 1px solid alpha(@window_fg_color, 0.12);
            border-radius: 12px;
            padding: 10px 14px;
        }}
        .ops-kpi-num {{
            font-size: 1.28em;
            font-weight: 800;
        }}
        .ops-machine-title {{
            font-size: 1.14em;
            font-weight: 700;
        }}
        .ops-status-ok {{
            padding: 4px 11px;
            border-radius: 99px;
            background: {ok_bg};
            color: {ok_fg};
            font-size: 0.84em;
            font-weight: 700;
        }}
        .ops-status-warn {{
            padding: 4px 11px;
            border-radius: 99px;
            background: {warn_bg};
            color: {warn_fg};
            font-size: 0.84em;
            font-weight: 700;
        }}
        .ops-status-error {{
            padding: 4px 11px;
            border-radius: 99px;
            background: {err_bg};
            color: {err_fg};
            font-size: 0.84em;
            font-weight: 700;
        }}
        .ops-status-off {{
            padding: 4px 11px;
            border-radius: 99px;
            background: {off_bg};
            color: {off_fg};
            font-size: 0.84em;
            font-weight: 700;
        }}
        .ops-chip-ok {{
            padding: 4px 10px;
            border-radius: 99px;
            background: {ok_bg};
            color: {ok_fg};
            font-size: 0.82em;
            font-weight: 700;
        }}
        .ops-chip-miss {{
            padding: 4px 10px;
            border-radius: 99px;
            background: {warn_bg};
            color: {warn_fg};
            font-size: 0.82em;
            font-weight: 700;
        }}
        .ops-machine-pill {{
            padding: 4px 10px;
            border-radius: 99px;
            background: {pill_bg};
            color: {pill_fg};
            font-size: 0.84em;
            font-weight: 700;
        }}
        .ops-hub-tile {{
            background: @card_bg_color;
            border: 1px solid alpha(@window_fg_color, 0.12);
            border-radius: 14px;
            padding: 18px 16px;
        }}
        .ops-hub-tile:hover {{
            border-color: alpha(@accent_bg_color, 0.65);
            background: alpha(@accent_bg_color, 0.06);
        }}
        .ops-hub-tile:focus-visible {{
            outline: 2px solid @accent_bg_color;
            outline-offset: 2px;
        }}
        .ops-tile-badge {{
            border-radius: 12px;
            padding: 11px;
            min-width: 48px;
            min-height: 48px;
        }}
        .ops-badge-blue {{ background: rgba(28, 113, 216, 0.18); color: {"#78aeed" if dark else "#1a5fb4"}; }}
        .ops-badge-green {{ background: rgba(38, 162, 105, 0.18); color: {"#7be9ab" if dark else "#1c7d50"}; }}
        .ops-badge-teal {{ background: rgba(0, 150, 136, 0.18); color: {"#6ee7d8" if dark else "#00695c"}; }}
        .ops-badge-amber {{ background: rgba(229, 165, 10, 0.20); color: {"#f9da67" if dark else "#8c5c00"}; }}
        .ops-badge-purple {{ background: rgba(129, 61, 156, 0.20); color: {"#dc8add" if dark else "#613583"}; }}
        .ops-badge-slate {{ background: rgba(154, 153, 150, 0.22); color: {"#e1e3e6" if dark else "#3d3846"}; }}
        .ops-badge-red {{ background: rgba(224, 27, 36, 0.18); color: {"#ff9c90" if dark else "#a51d2d"}; }}
        .ops-subbar {{
            background: @card_bg_color;
            border-bottom: 1px solid alpha(@window_fg_color, 0.10);
            padding: 10px 16px;
        }}
        .ops-footer {{
            background: @card_bg_color;
            border-top: 1px solid alpha(@window_fg_color, 0.10);
            padding: 10px 18px;
        }}
        .ops-preview {{
            background: @card_bg_color;
            border: 1px solid alpha(@window_fg_color, 0.12);
            border-radius: 12px;
            padding: 12px;
        }}
        .ops-thumb-row {{
            padding: 6px 8px;
            border-radius: 8px;
        }}
        .ops-primary-btn {{
            background: #1c71d8;
            color: #ffffff;
            font-weight: 600;
            padding: 8px 18px;
            border-radius: 8px;
        }}
        .ops-primary-btn:hover {{
            background: #1a5fb4;
        }}
        .ops-primary-btn:disabled {{
            opacity: 0.45;
        }}
        .ops-supply-bar trough, .ops-supply-bar progress {{
            min-height: 7px;
            border-radius: 99px;
        }}
        .ops-bar-cyan progress {{ background: #00a8e8; }}
        .ops-bar-magenta progress {{ background: #d81b60; }}
        .ops-bar-yellow progress {{ background: #e5a50a; }}
        .ops-bar-black progress {{ background: {"#c0bfbc" if dark else "#3d3846"}; }}
        .ops-credit-footer {{
            background: @card_bg_color;
            border-top: 1px solid alpha(@window_fg_color, 0.08);
            padding: 5px 16px;
        }}
        """.encode("utf-8")
        self._css_provider.load_from_data(css)

    def _on_close(self, *_args: object) -> bool:
        self._watch_stop.set()
        shutil.rmtree(self.scan_temp_dir, ignore_errors=True)
        return False

    def _navigate(self, page: str) -> None:
        self.stack.set_visible_child_name(page)

    def toast(self, msg: str, timeout: int = 4) -> None:
        t = Adw.Toast.new(msg)
        t.set_timeout(timeout)
        self.toast_overlay.add_toast(t)

    def _active_printer(self) -> Optional[printers.PrinterInfo]:
        if self.app_settings.default_printer:
            for p in self.printers_list:
                if p.name == self.app_settings.default_printer:
                    return p
        return next((p for p in self.printers_list if p.is_default), self.printers_list[0] if self.printers_list else None)

    def _active_scanner(self) -> Optional[scanners.ScannerInfo]:
        real_s, _ = scanners.split_real_and_virtual_scanners(self.scanners_list)
        pool = scanners.selectable_scanners(self.scanners_list)
        if self.app_settings.default_scanner:
            # Never let a previously saved virtual/webcam device override real hardware.
            for s in real_s:
                if s.device == self.app_settings.default_scanner:
                    return s
            if not real_s:
                for s in pool:
                    if s.device == self.app_settings.default_scanner:
                        return s
        return pool[0] if pool else None

    def _scanner_for_combo(self, combo: Adw.ComboRow) -> Optional[scanners.ScannerInfo]:
        idx = combo.get_selected()
        if 0 <= idx < len(self._combo_scanners):
            return self._combo_scanners[idx]
        return None

    def _log_activity(self, kind: str, summary: str, path: str = "") -> None:
        settings.record_activity(self.app_settings, kind, summary, path)
        self._rebuild_activity_list()

    def _clear_history(self, *_args: object) -> None:
        self.app_settings.recent_activity = []
        settings.save_settings(self.app_settings)
        self._rebuild_activity_list()
        self.toast("Recent history cleared.")

    def _wrap_workspace(
        self,
        title: str,
        icon_name: str,
        body: Gtk.Widget,
        footer_left: Gtk.Widget,
        footer_right: list[Gtk.Widget],
    ) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.add_css_class("ops-hub-bg")

        sub = Gtk.Box(spacing=12)
        sub.add_css_class("ops-subbar")
        back = _icon_label_button("Home", "go-previous-symbolic", tooltip="Back to Home (Ctrl+H)")
        back.add_css_class("flat")
        back.connect("clicked", lambda *_: self._navigate("home"))
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(22)
        lbl = Gtk.Label(label=title, xalign=0, hexpand=True)
        lbl.add_css_class("title-3")
        badge = Gtk.Label(label="No printer added")
        badge.add_css_class("ops-machine-pill")
        self._machine_badges.append(badge)
        sub.append(back)
        sub.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        sub.append(icon)
        sub.append(lbl)
        sub.append(badge)
        outer.append(sub)

        body.set_vexpand(True)
        outer.append(body)

        footer = Gtk.Box(spacing=10)
        footer.add_css_class("ops-footer")
        footer_left.set_hexpand(True)
        footer.append(footer_left)
        for w in footer_right:
            footer.append(w)
        outer.append(footer)
        return outer

    # ---------- HOME HUB ----------
    def _build_home_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.add_css_class("ops-hub-bg")

        self.home_main = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=22,
            margin_top=22,
            margin_bottom=22,
            margin_start=22,
            margin_end=22,
        )
        scroll.set_child(self.home_main)

        # Left column: Machine card (single setup button, status-matched LED illustration!)
        self.home_left_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        self.home_left_card.add_css_class("ops-panel")
        self.home_left_card.set_size_request(295, -1)
        self.home_left_card.set_valign(Gtk.Align.START)

        sec_lbl = Gtk.Label(label="YOUR MACHINE", xalign=0)
        sec_lbl.add_css_class("caption-heading")
        sec_lbl.add_css_class("dim-label")
        self.home_left_card.append(sec_lbl)

        self.home_machine_pic = Gtk.Picture()
        self.home_machine_pic.set_size_request(210, 138)
        self.home_machine_pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.home_machine_pic.set_halign(Gtk.Align.CENTER)
        self._update_machine_illustration("off")
        self.home_left_card.append(self.home_machine_pic)

        self.home_machine_name = Gtk.Label(label="No Printer Added", xalign=0.5, wrap=True)
        self.home_machine_name.add_css_class("ops-machine-title")
        self.home_left_card.append(self.home_machine_name)

        status_row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.home_status_pill = Gtk.Label(label="○ Not configured")
        self.home_status_pill.add_css_class("ops-status-off")
        status_row.append(self.home_status_pill)
        self.home_left_card.append(status_row)

        self.home_scanner_label = Gtk.Label(label="Checking scanners…", xalign=0.5, wrap=True)
        self.home_scanner_label.add_css_class("dim-label")
        self.home_left_card.append(self.home_scanner_label)

        self.home_supply_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=2)
        self.home_left_card.append(self.home_supply_box)

        self.home_setup_btn = Gtk.Button(label="Add a Printer")
        self.home_setup_btn.add_css_class("ops-primary-btn")
        self.home_setup_btn.connect("clicked", self._show_setup_assistant)
        self.home_left_card.append(self.home_setup_btn)

        quick_row = Gtk.Box(spacing=8, homogeneous=True)
        self.home_test_page_btn = Gtk.Button(label="Test Page", tooltip_text="Add a printer first")
        self.home_test_page_btn.set_sensitive(False)
        self.home_test_page_btn.connect("clicked", self._print_test_page)
        st_btn = Gtk.Button(label="Diagnostics")
        st_btn.connect("clicked", lambda *_: self._navigate("devices"))
        quick_row.append(self.home_test_page_btn)
        quick_row.append(st_btn)
        self.home_left_card.append(quick_row)

        self.home_main.append(self.home_left_card)

        # Right column: Friendly heading + KPI strip + Action Tiles + Recent Activity
        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, hexpand=True)
        self.home_main.append(right_col)

        title_lbl = Gtk.Label(label="What would you like to do?", xalign=0)
        title_lbl.add_css_class("title-1")
        sub_lbl = Gtk.Label(label="Print, scan, copy, and manage documents privately on your computer.", xalign=0, wrap=True)
        sub_lbl.add_css_class("dim-label")
        right_col.append(title_lbl)
        right_col.append(sub_lbl)

        # User-friendly KPI strip (no developer jargon!)
        self.kpi_box = Gtk.Box(spacing=12, homogeneous=True)
        self.kpi_printers = self._make_kpi_card(self.kpi_box, "0", "Printers")
        self.kpi_scanners = self._make_kpi_card(self.kpi_box, "0", "Real Scanners")
        self.kpi_jobs = self._make_kpi_card(self.kpi_box, "0", "Active Jobs")
        self.kpi_health = self._make_kpi_card(self.kpi_box, "Checking", "System Status")
        right_col.append(self.kpi_box)

        # Action Hub Grid (re-arranged dynamically for narrow windows!)
        self.home_grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        tiles = [
            ("Print", "Documents, photos, page layouts & watermarks", "document-print-symbolic", "ops-badge-blue", "print"),
            ("Scan Studio", "Multi-page scans, straighten & searchable PDF", "scanner-symbolic", "ops-badge-green", "scan"),
            ("Copy", "Regular copy & front/back ID card copy", "edit-copy-symbolic", "ops-badge-teal", "copy"),
            ("Workflows", "One-click saved presets for repeat jobs", "format-unordered-list-symbolic", "ops-badge-amber", "workflows"),
            ("PDF & OCR Tools", "Merge, split, shrink, watermark & OCR", "document-edit-symbolic", "ops-badge-purple", "tools"),
            ("Status & Queue", "Printers, Wi-Fi setup, queue & diagnostics", "gnome-system-monitor-symbolic", "ops-badge-slate", "devices"),
        ]
        self._hub_tile_buttons = []
        self._tile_targets: dict[str, Gtk.Button] = {}
        self._tile_sublabels: dict[str, Gtk.Label] = {}
        for label, desc, icon_name, badge_cls, target in tiles:
            btn = Gtk.Button()
            btn.add_css_class("ops-hub-tile")
            _a11y_label(btn, f"{label}: {desc}")
            inner = Gtk.Box(spacing=14, valign=Gtk.Align.CENTER)
            badge = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            badge.add_css_class("ops-tile-badge")
            badge.add_css_class(badge_cls)
            img = Gtk.Image.new_from_icon_name(icon_name)
            img.set_pixel_size(26)
            badge.append(img)

            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
            tl = Gtk.Label(label=label, xalign=0)
            tl.add_css_class("title-3")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("dim-label")
            text_box.append(tl)
            text_box.append(dl)

            arrow = Gtk.Image.new_from_icon_name("go-next-symbolic")
            arrow.add_css_class("dim-label")
            arrow.set_hexpand(True)
            arrow.set_halign(Gtk.Align.END)

            inner.append(badge)
            inner.append(text_box)
            inner.append(arrow)
            btn.set_child(inner)
            btn.connect("clicked", lambda _b, t=target: self._on_hub_tile_clicked(t))
            self._hub_tile_buttons.append(btn)
            self._tile_targets[target] = btn
            self._tile_sublabels[target] = dl
        self._layout_home_grid(narrow=False)
        right_col.append(self.home_grid)

        # Recent Activity Card with actionable empty state
        act_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        act_card.add_css_class("ops-panel")
        act_hdr = Gtk.Box(spacing=8)
        act_title = Gtk.Label(label="RECENT ACTIVITY", xalign=0, hexpand=True)
        act_title.add_css_class("caption-heading")
        act_title.add_css_class("dim-label")
        clear_btn = Gtk.Button(label="Clear", tooltip_text="Clear recent activity history")
        clear_btn.add_css_class("flat")
        clear_btn.connect("clicked", self._clear_history)
        act_hdr.append(act_title)
        act_hdr.append(clear_btn)
        act_card.append(act_hdr)

        self.activity_group = Adw.PreferencesGroup()
        act_card.append(self.activity_group)
        right_col.append(act_card)
        self._rebuild_activity_list()

        return scroll

    def _layout_home_grid(self, narrow: bool) -> None:
        for btn in self._hub_tile_buttons:
            if btn.get_parent() is self.home_grid:
                self.home_grid.remove(btn)
        cols = 1 if narrow else 2
        for idx, btn in enumerate(self._hub_tile_buttons):
            self.home_grid.attach(btn, idx % cols, idx // cols, 1, 1)

    def _set_narrow_layout(self, narrow: bool) -> None:
        if narrow == self._is_narrow:
            return
        self._is_narrow = narrow
        if narrow:
            self.home_main.set_orientation(Gtk.Orientation.VERTICAL)
            self.home_left_card.set_size_request(-1, -1)
        else:
            self.home_main.set_orientation(Gtk.Orientation.HORIZONTAL)
            self.home_left_card.set_size_request(295, -1)
        self._layout_home_grid(narrow)

    def _on_hub_tile_clicked(self, target: str) -> None:
        if target in ("print", "copy") and not self.printers_list:
            self.toast("Add a printer first to print or copy.")
            self._show_setup_assistant()
            return
        self._navigate(target)

    def _update_machine_illustration(self, status_kind: str) -> None:
        svg_str = diagnostics.render_machine_svg(status_kind)
        svg_path = os.path.join(self.scan_temp_dir, f"machine_{status_kind}.svg")
        try:
            Path(svg_path).write_text(svg_str, encoding="utf-8")
            self.home_machine_pic.set_filename(svg_path)
        except OSError:
            pass

    def _make_kpi_card(self, parent: Gtk.Box, value: str, label: str) -> Gtk.Label:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("ops-kpi-card")
        num = Gtk.Label(label=value, xalign=0, ellipsize=3)
        num.add_css_class("ops-kpi-num")
        cap = Gtk.Label(label=label, xalign=0)
        cap.add_css_class("caption")
        cap.add_css_class("dim-label")
        card.append(num)
        card.append(cap)
        parent.append(card)
        return num

    def _rebuild_activity_list(self) -> None:
        self._clear_rows(self.activity_group)
        if not self.app_settings.recent_activity:
            empty_row = Adw.ActionRow(
                title="No recent jobs yet",
                subtitle="Get started by adding a printer or scanning your first document.",
            )
            btn_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
            scan_now = Gtk.Button(label="Scan your first document")
            scan_now.connect("clicked", lambda *_: self._navigate("scan"))
            add_prn = Gtk.Button(label="Add a printer")
            add_prn.add_css_class("ops-primary-btn")
            add_prn.connect("clicked", self._show_setup_assistant)
            btn_box.append(scan_now)
            btn_box.append(add_prn)
            empty_row.add_suffix(btn_box)
            self._add_row(self.activity_group, empty_row)
            return
        for item in self.app_settings.recent_activity[:5]:
            row = Adw.ActionRow(
                title=_esc(item.get("summary", "Job")),
                subtitle=_esc(f"{item.get('kind', '').upper()} · {item.get('timestamp', '')}"),
            )
            path = item.get("path", "")
            if path and os.path.exists(path):
                open_btn = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
                open_btn.add_css_class("flat")
                open_btn.connect("clicked", lambda _b, p=path: workflows.open_path(p))
                row.add_suffix(open_btn)
            self._add_row(self.activity_group, row)

    def _rebuild_supply_widgets(self, box: Gtk.Box, supplies: list[printers.SupplyLevel], empty_note: str = "") -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt
        if not supplies:
            if empty_note:
                lbl = Gtk.Label(label=empty_note, xalign=0, wrap=True)
                lbl.add_css_class("caption")
                lbl.add_css_class("dim-label")
                box.append(lbl)
            return
        title = Gtk.Label(label="INK / TONER LEVELS", xalign=0)
        title.add_css_class("caption-heading")
        title.add_css_class("dim-label")
        box.append(title)
        for sup in supplies:
            box.append(_make_supply_bar(sup))

    # ---------- FIRST-RUN SETUP ASSISTANT & MACHINE PICKER ----------
    def _show_setup_assistant(self, *_args: object) -> None:
        dlg = Gtk.Dialog(title="Printer & Scanner Setup Assistant", transient_for=self, modal=True)
        dlg.set_default_size(560, 480)
        dlg.add_button("Close", Gtk.ResponseType.CANCEL)
        dlg.add_button("Save Defaults", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)

        sc = Gtk.ScrolledWindow(vexpand=True)
        area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=14, margin_bottom=14, margin_start=16, margin_end=16)
        sc.set_child(area)
        dlg.get_content_area().append(sc)

        # Step 1: Select detected devices
        dev_grp = Adw.PreferencesGroup(
            title="1. Select Your Devices",
            description="OpenPrintScan uses CUPS (IPP Everywhere) and SANE (AirScan/eSCL) for driverless setup.",
        )
        p_items = [p.name for p in self.printers_list] or ["(No printers found)"]
        selectable = scanners.selectable_scanners(self.scanners_list)
        s_items = [s.display_label() for s in selectable] or ["(No real scanner found)"]
        p_row = _make_string_combo("Printer", p_items)
        s_row = _make_string_combo("Scanner", s_items)
        ap = self._active_printer()
        if ap and ap.name in p_items:
            p_row.set_selected(p_items.index(ap.name))
        asc = self._active_scanner()
        if asc and asc.display_label() in s_items:
            s_row.set_selected(s_items.index(asc.display_label()))
        dev_grp.add(p_row)
        dev_grp.add(s_row)

        disc_box = Gtk.Box(spacing=8, homogeneous=True)
        disc_btn = Gtk.Button(label="Search Wi-Fi / LAN")
        disc_btn.connect("clicked", lambda *_: (self._discover_network(), self._navigate("devices"), dlg.destroy()))
        ip_btn = Gtk.Button(label="Add Wi-Fi by IP…")
        ip_btn.connect("clicked", lambda *_: (dlg.destroy(), self._show_add_wifi_dialog()))
        disc_box.append(disc_btn)
        disc_box.append(ip_btn)
        dev_grp.add(disc_box)
        area.append(dev_grp)

        # Step 2: Defaults
        pref_grp = Adw.PreferencesGroup(title="2. Paper Size & OCR Preferences")
        paper_row = _make_string_combo("Default Paper Size", ["A4", "Letter", "Legal", "A5"])
        if self.app_settings.scan_paper_size in ("A4", "Letter", "Legal", "A5"):
            paper_row.set_selected(["A4", "Letter", "Legal", "A5"].index(self.app_settings.scan_paper_size))
        langs = ocr.list_languages() if ocr.has_tesseract() else ["eng"]
        lang_row = _make_string_combo("Default OCR Language", langs)
        pref_grp.add(paper_row)
        pref_grp.add(lang_row)
        area.append(pref_grp)

        # Step 3: Troubleshooting when nothing is found
        if not self.printers_list or not scanners.split_real_and_virtual_scanners(self.scanners_list)[0]:
            tr_grp = Adw.PreferencesGroup(
                title="Troubleshooting Checklist",
                description="If your device does not appear yet:",
            )
            for h in self.scanner_hints:
                tr_grp.add(Adw.ActionRow(title=h.summary, subtitle=h.detail))
            for title, detail in [
                ("Power & connection", "Confirm the USB cable is plugged in securely or both devices share the same Wi-Fi network."),
                ("CUPS printing service", "Open http://localhost:631 or run: sudo systemctl enable --now cups"),
                ("Driverless discovery", "Install Avahi & AirScan: sudo apt install avahi-utils sane-airscan"),
                ("Firewall", "Allow IPP (631/TCP) and mDNS discovery (5353/UDP) if your firewall is active."),
                ("User permissions", "Ensure your account belongs to the `lp` and `scanner` groups, then log out and back in."),
            ]:
                tr_grp.add(Adw.ActionRow(title=title, subtitle=detail))
            area.append(tr_grp)

        def _on_resp(d: Gtk.Dialog, resp: int) -> None:
            if resp == Gtk.ResponseType.OK:
                p_val = _combo_value(p_row)
                self.app_settings.default_printer = "" if p_val.startswith("(") else p_val
                s_idx = s_row.get_selected()
                if selectable and 0 <= s_idx < len(selectable):
                    self.app_settings.default_scanner = selectable[s_idx].device
                else:
                    self.app_settings.default_scanner = ""
                self.app_settings.scan_paper_size = _combo_value(paper_row) or "A4"
                settings.save_settings(self.app_settings)
                self._sync_machine_ui()
                self._refresh_supplies()
                self.toast("Device preferences saved.")
            d.destroy()

        dlg.connect("response", _on_resp)
        dlg.present()

    def _show_backend_dialog(self, info: diagnostics.BackendInfo, installed: bool) -> None:
        dlg = Gtk.Dialog(title=info.label, transient_for=self, modal=True)
        dlg.set_default_size(460, 220)
        dlg.add_button("Close", Gtk.ResponseType.CLOSE)
        if not installed:
            dlg.add_button("Copy Install Command", Gtk.ResponseType.APPLY)

        area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=12, margin_start=18, margin_end=18)
        status_lbl = Gtk.Label(label="✓ Installed and ready" if installed else "○ Not installed", xalign=0)
        status_lbl.add_css_class("ops-chip-ok" if installed else "ops-chip-miss")
        desc = Gtk.Label(label=info.summary, xalign=0, wrap=True)
        area.append(status_lbl)
        area.append(desc)
        if not installed:
            cmd_lbl = Gtk.Label(label=f"Install command:\n{info.install_cmd}", xalign=0, selectable=True, wrap=True)
            cmd_lbl.add_css_class("monospace")
            area.append(cmd_lbl)
        dlg.get_content_area().append(area)

        def _resp(d: Gtk.Dialog, resp: int) -> None:
            if resp == Gtk.ResponseType.APPLY:
                Gdk.Display.get_default().get_clipboard().set(info.install_cmd)
                self.toast("Install command copied to clipboard.")
                return
            d.destroy()

        dlg.connect("response", _resp)
        dlg.present()

    def _sync_machine_ui(self) -> None:
        ap = self._active_printer()
        real_s, virt_s = scanners.split_real_and_virtual_scanners(self.scanners_list)
        has_prn = ap is not None

        # Match illustration LED & screen color directly to real printer state!
        if not ap:
            status_kind = "off"
            self.home_machine_name.set_label("No Printer Added")
            self.home_status_pill.set_label("○ Not configured")
            self.home_status_pill.set_css_classes(["ops-status-off"])
            self.home_setup_btn.set_label("Add a Printer")
            badge_txt = "No printer added"
        elif ap.state == "idle":
            status_kind = "ok"
            self.home_machine_name.set_label(ap.name)
            self.home_status_pill.set_label("● Ready")
            self.home_status_pill.set_css_classes(["ops-status-ok"])
            self.home_setup_btn.set_label("Change Machine")
            badge_txt = f"{ap.name} · Ready"
        elif ap.state == "printing":
            status_kind = "warn"
            self.home_machine_name.set_label(ap.name)
            self.home_status_pill.set_label("◐ Printing")
            self.home_status_pill.set_css_classes(["ops-status-warn"])
            self.home_setup_btn.set_label("Change Machine")
            badge_txt = f"{ap.name} · Printing"
        else:
            status_kind = "error"
            title, _fix = diagnostics.explain_printer_error(ap.status_message or ap.state)
            self.home_machine_name.set_label(ap.name)
            self.home_status_pill.set_label(f"▲ {title}")
            self.home_status_pill.set_css_classes(["ops-status-error"])
            self.home_setup_btn.set_label("Change Machine")
            badge_txt = f"{ap.name} · {title}"

        self._update_machine_illustration(status_kind)
        if not real_s and self.scanner_hints:
            self.home_scanner_label.set_label(f"0 scanners · {self.scanner_hints[0].summary}")
        else:
            self.home_scanner_label.set_label(scanners.format_scanner_count(self.scanners_list))

        # Disable print/copy/test controls cleanly when 0 printers or 0 real scanners exist!
        self.home_test_page_btn.set_sensitive(has_prn)
        self.home_test_page_btn.set_tooltip_text(
            "Print a diagnostic calibration page (Ctrl+Shift+T)" if has_prn else "Add a printer first"
        )
        self.print_go_btn.set_sensitive(has_prn)
        self.print_go_btn.set_tooltip_text("" if has_prn else "Add a printer first")
        self.copy_btn.set_sensitive(has_prn and bool(real_s))
        self.copy_btn.set_tooltip_text(
            "" if (has_prn and real_s) else ("Add a printer first" if not has_prn else "Connect a real scanner first")
        )

        if not has_prn:
            self._tile_sublabels["print"].set_label("Add a printer first to print")
            self._tile_sublabels["copy"].set_label("Add a printer first to copy")
        elif not real_s:
            self._tile_sublabels["print"].set_label("Documents, photos, page layouts & watermarks")
            self._tile_sublabels["copy"].set_label("Connect a real scanner to copy")
        else:
            self._tile_sublabels["print"].set_label("Documents, photos, page layouts & watermarks")
            self._tile_sublabels["copy"].set_label("Regular copy & front/back ID card copy")

        health_label, _hk = diagnostics.system_health_summary(len(self.printers_list), self.scanners_list)
        self.kpi_health.set_label(health_label)
        test_only = [s for s in virt_s if s.virtual_kind != "webcam"]
        self.kpi_scanners.set_label(f"{len(real_s)} (+test)" if (not real_s and test_only) else str(len(real_s)))

        for b in self._machine_badges:
            b.set_label(badge_txt)

    def _refresh_supplies(self) -> None:
        ap = self._active_printer()
        if not ap:
            self._rebuild_supply_widgets(self.home_supply_box, [])
            self._rebuild_supply_widgets(self.dev_supply_box, [], "Add a network IPP printer to see ink or toner levels.")
            return

        def _done(res: object) -> None:
            sups = res  # type: ignore[assignment]
            self.current_supplies = sups
            note = "Supply levels unavailable (needs an IPP printer and `cups-ipp-utils`)." if not sups else ""
            self._rebuild_supply_widgets(self.home_supply_box, sups, "")
            self._rebuild_supply_widgets(self.dev_supply_box, sups, note)

        _run_async(lambda: printers.get_printer_supplies(ap), _done)

    def _print_test_page(self, *_args: object, printer_name: str = "") -> None:
        ap = self._active_printer()
        target = printer_name or (ap.name if ap else "")
        if not target:
            self.toast("Add a printer first before printing a test page.")
            self._show_setup_assistant()
            return
        self.toast(f"Sending test page to {target}…")

        def _work() -> tuple[bool, str, str]:
            pdf_path = os.path.join(self.scan_temp_dir, "openprintscan_test_page.pdf")
            ok, msg = printers.generate_test_page(pdf_path, printer_name=target)
            if not ok:
                return False, msg, ""
            opts = printers.PrintOptions(printer=target, title="OpenPrintScan Test Page", fit_to_page=True)
            ok_p, msg_p = printers.print_file(pdf_path, opts)
            return ok_p, msg_p, pdf_path

        def _done(res: object) -> None:
            ok, msg, path = res  # type: ignore[misc]
            self.toast(msg)
            if ok:
                self._log_activity("print", f"Test page → {target}", path)
                workflows.notify("Test Page Sent", msg)
                self.refresh_jobs()

        _run_async(_work, _done)

    # ---------- PRINT WORKSPACE ----------
    def _build_print_page(self) -> Gtk.Widget:
        body = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=18,
            margin_top=14,
            margin_bottom=14,
            margin_start=18,
            margin_end=18,
        )

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        left.add_css_class("ops-preview")
        hdr = Gtk.Box(spacing=10)
        self.print_file_label = Gtk.Label(label="Drop a file here or click Browse…", xalign=0, hexpand=True, ellipsize=3)
        self.print_file_label.add_css_class("heading")
        pick_btn = Gtk.Button(label="Browse File…")
        pick_btn.connect("clicked", self._choose_print_file)
        hdr.append(self.print_file_label)
        hdr.append(pick_btn)
        left.append(hdr)

        self.print_preview = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN, vexpand=True)
        left.append(self.print_preview)
        _attach_file_drop(left, lambda paths: self._load_print_file(paths[0]))

        nav_bar = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.print_prev_pg_btn = Gtk.Button(icon_name="go-previous-symbolic", sensitive=False, tooltip_text="Previous page")
        _a11y_label(self.print_prev_pg_btn, "Previous preview page")
        self.print_prev_pg_btn.connect("clicked", lambda *_: self._step_print_preview(-1))
        self.print_pg_lbl = Gtk.Label(label="Page - / -")
        self.print_pg_lbl.add_css_class("dim-label")
        self.print_next_pg_btn = Gtk.Button(icon_name="go-next-symbolic", sensitive=False, tooltip_text="Next page")
        _a11y_label(self.print_next_pg_btn, "Next preview page")
        self.print_next_pg_btn.connect("clicked", lambda *_: self._step_print_preview(1))
        nav_bar.append(self.print_prev_pg_btn)
        nav_bar.append(self.print_pg_lbl)
        nav_bar.append(self.print_next_pg_btn)
        left.append(nav_bar)
        body.append(left)

        right_scroll = Gtk.ScrolledWindow()
        right_scroll.set_size_request(390, -1)
        right_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right_card.add_css_class("ops-panel")
        right_scroll.set_child(right_card)

        grp = Adw.PreferencesGroup(title="Print Settings")
        self.print_printer_row = _make_string_combo("Printer", ["(No printer added)"])
        self.print_copies_spin = Gtk.SpinButton.new_with_range(1, 999, 1)
        self.print_copies_spin.set_valign(Gtk.Align.CENTER)
        self.print_copies_spin.connect("value-changed", lambda *_: self._update_sheet_estimate())
        copies_row = Adw.ActionRow(title="Copies")
        copies_row.add_suffix(self.print_copies_spin)

        self.print_media_row = _make_string_combo("Paper Size", ["A4", "Letter", "Legal", "A5", "Photo 4x6"])
        self.print_sides_row = _make_string_combo(
            "2-Sided Printing",
            ["Single-sided", "2-sided (flip on long edge)", "2-sided (flip on short edge)", "Manual 2-sided (guided)"],
        )
        self.print_sides_row.connect("notify::selected", lambda *_: self._update_sheet_estimate())
        self.print_color_row = _make_string_combo("Color", ["Color", "Black & white"])
        self.print_color_row.connect("notify::selected", lambda *_: self._refresh_print_preview())
        self.print_quality_row = _make_string_combo("Print Quality", ["Normal", "Best", "Draft (faster)"])
        self.print_orient_row = _make_string_combo("Orientation", ["Automatic", "Portrait", "Landscape"])

        self.print_pages_entry = Gtk.Entry(placeholder_text="All (e.g. 1-3,5)", valign=Gtk.Align.CENTER)
        pages_row = Adw.ActionRow(title="Pages to Print")
        pages_row.add_suffix(self.print_pages_entry)
        for r in (
            self.print_printer_row,
            copies_row,
            self.print_media_row,
            self.print_sides_row,
            self.print_color_row,
            self.print_quality_row,
            self.print_orient_row,
            pages_row,
        ):
            grp.add(r)
        right_card.append(grp)

        adv = Adw.PreferencesGroup(title="Layout & Extras")
        self.print_special_row = _make_string_combo("Special Layout", ["Normal", "Booklet (fold in half)", "Poster (2×2 sheets)", "Poster (3×3 sheets)"])
        self.print_nup_row = _make_string_combo("Print several pages per sheet", ["1", "2", "4", "6", "9", "16"])
        self.print_nup_row.connect("notify::selected", lambda *_: self._update_sheet_estimate())
        self.print_scale_row = _make_string_combo("Sizing", ["Fit to page", "Actual size (100%)", "Fill page"])
        self.print_subset_row = _make_string_combo("Page Set", ["All pages", "Odd pages only", "Even pages only"])
        self.print_toner_saver_switch = Gtk.Switch(active=False, valign=Gtk.Align.CENTER)
        self.print_toner_saver_switch.connect("notify::active", lambda *_: self._refresh_print_preview())
        ts_row = Adw.ActionRow(title="Save ink / toner", subtitle="Prints in lighter black & white draft mode")
        ts_row.add_suffix(self.print_toner_saver_switch)
        self.print_collate_switch = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        col_row = Adw.ActionRow(title="Collate copies (1-2-3, 1-2-3)")
        col_row.add_suffix(self.print_collate_switch)
        self.print_reverse_switch = Gtk.Switch(active=False, valign=Gtk.Align.CENTER)
        rev_row = Adw.ActionRow(title="Reverse page order")
        rev_row.add_suffix(self.print_reverse_switch)
        self.print_wm_entry = Gtk.Entry(placeholder_text="Optional (e.g. DRAFT)", valign=Gtk.Align.CENTER)
        wm_row = Adw.ActionRow(title="Watermark Stamp")
        wm_btn = Gtk.Button(label="Preview", valign=Gtk.Align.CENTER)
        wm_btn.add_css_class("flat")
        wm_btn.connect("clicked", lambda *_: self._refresh_print_preview())
        wm_row.add_suffix(self.print_wm_entry)
        wm_row.add_suffix(wm_btn)
        for r in (self.print_special_row, self.print_nup_row, self.print_scale_row, self.print_subset_row, ts_row, col_row, rev_row, wm_row):
            adv.add(r)
        right_card.append(adv)
        body.append(right_scroll)

        self.print_status_label = Gtk.Label(label="Choose or drop a file to print", xalign=0, ellipsize=3)
        self.print_status_label.add_css_class("dim-label")
        self.print_go_btn = Gtk.Button(label="Print")
        self.print_go_btn.add_css_class("ops-primary-btn")
        self.print_go_btn.connect("clicked", self._do_print)
        return self._wrap_workspace("Print", "document-print-symbolic", body, self.print_status_label, [self.print_go_btn])

    def _choose_print_file(self, *_args: object) -> None:
        patterns = [
            ("Documents & Images", ["*.pdf", "*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.txt", "*.doc", "*.docx", "*.odt", "*.xls", "*.xlsx", "*.ppt", "*.pptx"]),
            ("All Files", ["*"]),
        ]
        _open_file_dialog(self, "Choose File to Print", self._load_print_file, patterns=patterns)

    def _load_print_file(self, path: str) -> None:
        self.selected_print_file = path
        self.print_file_label.set_label(os.path.basename(path))
        self.print_pdf_page = 1
        ext = Path(path).suffix.lower()
        if ext in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"):
            self.print_pdf_total = 1
            self.print_pg_lbl.set_label("Image (1 / 1)")
            self.print_prev_pg_btn.set_sensitive(False)
            self.print_next_pg_btn.set_sensitive(False)
            self.print_preview.set_filename(path)
            self._update_sheet_estimate()
        elif ext == ".pdf":
            def _fetch() -> tuple[int, Optional[str]]:
                tot = printers.get_pdf_page_count(path)
                png = printers.render_pdf_page_preview(path, 1, 120)
                return tot, png

            def _apply(res: object) -> None:
                tot, png = res  # type: ignore[misc]
                self.print_pdf_total = tot
                self._update_print_nav_label()
                self._update_sheet_estimate()
                if png:
                    self.print_preview.set_filename(png)

            _run_async(_fetch, _apply)
        else:
            self.print_pdf_total = 0
            self.print_pg_lbl.set_label("No preview")
            self.print_prev_pg_btn.set_sensitive(False)
            self.print_next_pg_btn.set_sensitive(False)
            self.print_preview.set_paintable(None)
            self.print_status_label.set_label(os.path.basename(path))

    def _update_sheet_estimate(self) -> None:
        if self.print_pdf_total <= 0:
            return
        nup = int(_combo_value(self.print_nup_row) or "1")
        copies = int(self.print_copies_spin.get_value())
        sides_idx = self.print_sides_row.get_selected()
        duplex = sides_idx in (1, 2, 3)
        sides_per_sheet = nup * (2 if duplex else 1)
        sheets = max(1, (self.print_pdf_total + sides_per_sheet - 1) // sides_per_sheet) * copies
        self.print_status_label.set_label(
            f"{os.path.basename(self.selected_print_file)} · ~{sheets} sheet{'s' if sheets != 1 else ''} estimated"
        )

    def _update_print_nav_label(self) -> None:
        tot = self.print_pdf_total
        pg = self.print_pdf_page
        self.print_pg_lbl.set_label(f"Page {pg} / {tot}" if tot else f"Page {pg}")
        self.print_prev_pg_btn.set_sensitive(pg > 1)
        self.print_next_pg_btn.set_sensitive(tot > 0 and pg < tot)

    def _refresh_print_preview(self) -> None:
        if not self.selected_print_file or not os.path.isfile(self.selected_print_file):
            return
        ext = Path(self.selected_print_file).suffix.lower()
        if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"):
            return
        path = self.selected_print_file
        pg = self.print_pdf_page
        gray = self.print_color_row.get_selected() == 1
        ts = self.print_toner_saver_switch.get_active()
        wm = self.print_wm_entry.get_text().strip()
        out_png = os.path.join(self.scan_temp_dir, "live_print_preview.png")
        _run_async(
            lambda: pdf_tools.render_live_print_preview(path, out_png, page=pg, grayscale=gray, toner_saver=ts, watermark_text=wm),
            lambda p: self.print_preview.set_filename(p) if p else None,
        )

    def _step_print_preview(self, delta: int) -> None:
        if not self.selected_print_file.lower().endswith(".pdf"):
            return
        new_pg = max(1, min(max(1, self.print_pdf_total), self.print_pdf_page + delta))
        if new_pg == self.print_pdf_page:
            return
        self.print_pdf_page = new_pg
        self._update_print_nav_label()
        self._refresh_print_preview()

    def _do_print(self, *_args: object) -> None:
        if not self.printers_list:
            self.toast("Add a printer first.")
            self._show_setup_assistant()
            return
        if not self.selected_print_file:
            self.toast("Please choose a file to print first.")
            return
        pname = _combo_value(self.print_printer_row)
        if pname.startswith("("):
            pname = ""
        media = _combo_value(self.print_media_row)
        if media == "Photo 4x6":
            media = "na_index-4x6_4x6in"
        sides_map = ["one-sided", "two-sided-long-edge", "two-sided-short-edge", "manual-duplex"]
        sides_sel = sides_map[self.print_sides_row.get_selected()]
        scale_map = ["fit", "actual", "fill"]
        scale_mode = scale_map[self.print_scale_row.get_selected()]
        qual_map = ["normal", "high", "draft"]
        subset_map = ["all", "odd", "even"]
        orient_map = ["auto", "portrait", "landscape"]
        special_idx = self.print_special_row.get_selected()
        poster_map = {2: "2x2", 3: "3x3"}

        base_opts = printers.PrintOptions(
            printer=pname,
            copies=int(self.print_copies_spin.get_value()),
            media=media,
            sides="one-sided" if sides_sel == "manual-duplex" else sides_sel,
            color_mode="gray" if self.print_color_row.get_selected() == 1 else "color",
            quality=qual_map[self.print_quality_row.get_selected()],
            orientation=orient_map[self.print_orient_row.get_selected()],
            number_up=int(_combo_value(self.print_nup_row) or "1"),
            scale_mode=scale_mode,
            fit_to_page=(scale_mode == "fit"),
            page_ranges=self.print_pages_entry.get_text(),
            page_set="odd" if sides_sel == "manual-duplex" else subset_map[self.print_subset_row.get_selected()],
            toner_saver=self.print_toner_saver_switch.get_active(),
            booklet=(special_idx == 1),
            poster_grid=poster_map.get(special_idx, ""),
            collate=self.print_collate_switch.get_active(),
            reverse_order=self.print_reverse_switch.get_active(),
            watermark_text=self.print_wm_entry.get_text().strip(),
            title=os.path.basename(self.selected_print_file),
        )
        self.print_go_btn.set_sensitive(False)
        self.print_status_label.set_label("Sending job to printer…")

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.print_go_btn.set_sensitive(bool(self.printers_list))
            if not ok:
                short, fix = diagnostics.explain_printer_error(msg)
                self.print_status_label.set_label(f"{short} — {fix}")
                self.toast(f"{short}: {fix}", timeout=6)
                return
            self.print_status_label.set_label(msg)
            self.toast(msg)
            self._log_activity("print", f"Printed {os.path.basename(self.selected_print_file)} ({base_opts.copies}×)", self.selected_print_file)
            self.refresh_jobs()
            if sides_sel == "manual-duplex":
                self._prompt_manual_duplex_flip(base_opts)

        _run_async(lambda: printers.print_file(self.selected_print_file, base_opts), _done)

    def _prompt_manual_duplex_flip(self, odd_opts: printers.PrintOptions) -> None:
        dlg = Gtk.Dialog(title="Manual 2-Sided Printing — Step 2", transient_for=self, modal=True)
        dlg.set_default_size(430, 180)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Print Even Pages", Gtk.ResponseType.OK)
        lbl = Gtk.Label(
            label="Odd pages have been sent to your printer.\n\n"
            "When finished, flip the printed stack and place it back in the paper tray, "
            "then click “Print Even Pages”.",
            wrap=True,
            xalign=0,
            margin_top=14,
            margin_bottom=14,
            margin_start=18,
            margin_end=18,
        )
        dlg.get_content_area().append(lbl)

        def _resp(d: Gtk.Dialog, resp: int) -> None:
            d.destroy()
            if resp == Gtk.ResponseType.OK:
                odd_opts.page_set = "even"
                odd_opts.reverse_order = True
                _run_async(
                    lambda: printers.print_file(self.selected_print_file, odd_opts),
                    lambda r: self.toast(r[1]),  # type: ignore[index]
                )

        dlg.connect("response", _resp)
        dlg.present()

    # ---------- SCAN STUDIO ----------
    def _build_scan_page(self) -> Gtk.Widget:
        body = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=14,
            margin_top=14,
            margin_bottom=14,
            margin_start=16,
            margin_end=16,
        )

        thumbs_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        thumbs_card.add_css_class("ops-panel")
        thumbs_card.set_size_request(196, -1)
        self.scan_pages_label = Gtk.Label(label="PAGES (0)", xalign=0)
        self.scan_pages_label.add_css_class("caption-heading")
        self.scan_pages_label.add_css_class("dim-label")
        thumbs_card.append(self.scan_pages_label)

        t_scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scan_listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.scan_listbox.add_css_class("boxed-list")
        self.scan_listbox.connect("row-selected", self._on_scan_row_selected)
        t_scroll.set_child(self.scan_listbox)
        thumbs_card.append(t_scroll)

        t_actions = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)
        for icon, tip, cb in [
            ("go-up-symbolic", "Move page up", lambda *_: self._move_scan_page(-1)),
            ("go-down-symbolic", "Move page down", lambda *_: self._move_scan_page(1)),
            ("user-trash-symbolic", "Remove selected page", self._remove_selected_scan_page),
        ]:
            b = Gtk.Button(icon_name=icon, tooltip_text=tip)
            _a11y_label(b, tip)
            b.add_css_class("flat")
            b.connect("clicked", cb)
            t_actions.append(b)
        thumbs_card.append(t_actions)
        body.append(thumbs_card)

        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        center.add_css_class("ops-preview")
        self.scan_preview = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN, vexpand=True)
        center.append(self.scan_preview)
        _attach_file_drop(center, self._add_dropped_scan_images)

        edit_bar = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, row_spacing=4, column_spacing=4, halign=Gtk.Align.CENTER)
        for label, icon, cb in [
            ("Rotate 90°", "object-rotate-right-symbolic", lambda *_: self._edit_selected_page(rotate=90)),
            ("Straighten", "object-flip-horizontal-symbolic", lambda *_: self._edit_selected_page(deskew=True)),
            ("Perspective", "zoom-fit-best-symbolic", self._perspective_selected_page),
            ("Trim Margins", "edit-select-all-symbolic", lambda *_: self._edit_selected_page(trim=True)),
            ("Gray", "applications-graphics-symbolic", lambda *_: self._edit_selected_page(gray=True)),
            ("Black & White", "format-text-bold-symbolic", lambda *_: self._edit_selected_page(bw=True)),
            ("Invert", "weather-clear-night-symbolic", lambda *_: self._edit_selected_page(invert=True)),
            ("Read Text (OCR)", "edit-find-symbolic", self._inspect_page_ocr),
            ("Clear", "edit-clear-symbolic", self._clear_scan_pages),
        ]:
            b = _icon_label_button(label, icon)
            b.add_css_class("flat")
            b.connect("clicked", cb)
            edit_bar.append(b)
        center.append(edit_bar)
        body.append(center)

        r_scroll = Gtk.ScrolledWindow()
        r_scroll.set_size_request(340, -1)
        r_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        r_card.add_css_class("ops-panel")
        r_scroll.set_child(r_card)

        pg = Adw.PreferencesGroup(title="Quick Profile")
        prof_box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, row_spacing=6, column_spacing=6)
        for key, info in workflows.SCAN_PROFILES.items():
            pb = Gtk.Button(label=str(info["label"]))
            pb.connect("clicked", lambda _b, k=key: self._apply_scan_profile(k))
            prof_box.append(pb)
        pg.add(prof_box)
        r_card.append(pg)

        sg = Adw.PreferencesGroup(title="Scan Settings")
        self.scan_device_row = _make_string_combo("Scanner", ["(No scanner found)"])
        self.scan_device_row.connect("notify::selected", lambda *_: self._refresh_active_scanner_caps())
        self.scan_source_row = _make_string_combo("Source", ["Flatbed", "ADF", "Automatic Document Feeder", "Default"])
        self.scan_dpi_row = _make_string_combo("Sharpness (DPI)", ["150", "200", "300", "600", "1200"])
        self.scan_dpi_row.set_selected(2)
        self.scan_mode_row = _make_string_combo("Color", ["Color", "Gray", "Lineart"])
        self.scan_paper_row = _make_string_combo("Page Size", ["A4", "Letter", "Legal", "A5", "Max"])
        for r in (self.scan_device_row, self.scan_source_row, self.scan_dpi_row, self.scan_mode_row, self.scan_paper_row):
            sg.add(r)
        r_card.append(sg)

        ag = Adw.PreferencesGroup(title="Automatic Cleanup & OCR")
        self.scan_trim_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        tr = Adw.ActionRow(title="Trim white borders")
        tr.add_suffix(self.scan_trim_switch)
        self.scan_deskew_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        dsk = Adw.ActionRow(title="Straighten tilted pages")
        dsk.add_suffix(self.scan_deskew_switch)
        self.scan_skip_blank_switch = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        sb = Adw.ActionRow(title="Skip blank pages (feeder)")
        sb.add_suffix(self.scan_skip_blank_switch)
        self.scan_compress_switch = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        cr = Adw.ActionRow(title="Shrink PDF file size")
        cr.add_suffix(self.scan_compress_switch)
        self.scan_ocr_lang_row = _make_string_combo(
            "OCR Language",
            ocr.list_languages() if ocr.has_tesseract() else ["eng (install tesseract-ocr)"],
        )
        for r in (tr, dsk, sb, cr, self.scan_ocr_lang_row):
            ag.add(r)
        r_card.append(ag)

        eg = Adw.PreferencesGroup(title="Brightness & Contrast")
        self.bri_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.6, 1.4, 0.05)
        self.bri_scale.set_value(1.0)
        self.bri_scale.set_size_request(125, -1)
        br = Adw.ActionRow(title="Brightness")
        br.add_suffix(self.bri_scale)
        self.con_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.6, 1.8, 0.05)
        self.con_scale.set_value(1.0)
        self.con_scale.set_size_request(125, -1)
        cor = Adw.ActionRow(title="Contrast")
        cor.add_suffix(self.con_scale)
        self.shp_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1.0, 2.2, 0.1)
        self.shp_scale.set_value(1.0)
        self.shp_scale.set_size_request(125, -1)
        shr = Adw.ActionRow(title="Sharpen")
        shr.add_suffix(self.shp_scale)
        apply_adj_btn = Gtk.Button(label="Apply to Selected Page")
        apply_adj_btn.connect("clicked", self._apply_tone_sliders)
        for r in (br, cor, shr):
            eg.add(r)
        eg.add(apply_adj_btn)
        r_card.append(eg)
        body.append(r_scroll)

        self.scan_status = Gtk.Label(label="Ready to scan (drag images here to test)", xalign=0, ellipsize=3)
        self.scan_status.add_css_class("dim-label")

        add_img_btn = Gtk.Button(label="Add Image…")
        add_img_btn.connect("clicked", self._import_scan_image)
        self.scan_btn = Gtk.Button(label="Scan")
        self.scan_btn.add_css_class("ops-primary-btn")
        self.scan_btn.connect("clicked", self._do_scan_page)
        self.scan_adf_btn = Gtk.Button(label="Scan Feeder")
        self.scan_adf_btn.connect("clicked", self._do_adf_batch_scan)
        save_btn = Gtk.Button(label="Save PDF")
        save_btn.connect("clicked", lambda *_: self._export_scan("pdf"))
        tiff_btn = Gtk.Button(label="Save TIFF")
        tiff_btn.connect("clicked", lambda *_: self._export_scan("tiff"))
        ocr_btn = Gtk.Button(label="Searchable PDF")
        ocr_btn.connect("clicked", lambda *_: self._export_scan("searchable-pdf"))
        pdfa_btn = Gtk.Button(label="PDF/A")
        pdfa_btn.set_tooltip_text("Export archival PDF/A-2b")
        pdfa_btn.connect("clicked", lambda *_: self._export_scan("pdfa"))
        split_btn = Gtk.Button(label="Split Batch")
        split_btn.set_tooltip_text("Split by QR/barcode or blank separator pages")
        split_btn.connect("clicked", self._split_scan_batch)
        email_btn = Gtk.Button(label="Email")
        email_btn.connect("clicked", lambda *_: self._export_scan("email"))
        to_print_btn = Gtk.Button(label="Print")
        to_print_btn.connect("clicked", self._send_scan_to_print)

        return self._wrap_workspace(
            "Scan Studio",
            "scanner-symbolic",
            body,
            self.scan_status,
            [add_img_btn, save_btn, tiff_btn, ocr_btn, pdfa_btn, split_btn, email_btn, to_print_btn, self.scan_adf_btn, self.scan_btn],
        )

    def _refresh_active_scanner_caps(self) -> None:
        sc = self._scanner_for_combo(self.scan_device_row)
        if not sc or sc.is_virtual:
            return
        dev = sc.device

        def _probe() -> scanners.ScannerCapabilities:
            return scanners.probe_scanner_capabilities(dev)

        def _apply(res: object) -> None:
            caps = res  # type: ignore[assignment]
            cur = self._scanner_for_combo(self.scan_device_row)
            if not cur or cur.device != dev:
                return
            if caps.sources:
                cur_src = _combo_value(self.scan_source_row)
                prefer_src = scanners.resolve_scan_source(cur_src, caps.sources) or caps.sources[0]
                _set_combo_items(self.scan_source_row, caps.sources, prefer=prefer_src)
                has_adf = any(("adf" in s.lower() or "feeder" in s.lower() or "automatic" in s.lower()) for s in caps.sources)
                self.scan_adf_btn.set_sensitive(has_adf)
                self.scan_adf_btn.set_tooltip_text(
                    "Scan multiple pages from feeder" if has_adf else "This scanner has no Automatic Document Feeder (flatbed only)"
                )
            if caps.resolutions:
                cur_dpi = _combo_value(self.scan_dpi_row) or "300"
                # Keep practical everyday DPIs plus whatever else the device supports.
                dpi_items = [str(d) for d in caps.resolutions]
                try:
                    prefer_dpi = str(scanners.resolve_scan_resolution(int(cur_dpi), caps.resolutions))
                except ValueError:
                    prefer_dpi = str(scanners.resolve_scan_resolution(300, caps.resolutions))
                _set_combo_items(self.scan_dpi_row, dpi_items, prefer=prefer_dpi)

        _run_async(_probe, _apply)

    def _apply_scan_profile(self, key: str) -> None:
        prof = workflows.SCAN_PROFILES.get(key)
        if not prof:
            return
        modes = ["Color", "Gray", "Lineart"]
        if prof["mode"] in modes:
            self.scan_mode_row.set_selected(modes.index(str(prof["mode"])))
        model = self.scan_dpi_row.get_model()
        dpi_items = [model.get_item(i).get_string() for i in range(model.get_n_items())] if model else []
        target_dpi = str(prof["resolution"])
        if target_dpi in dpi_items:
            self.scan_dpi_row.set_selected(dpi_items.index(target_dpi))
        elif dpi_items:
            avail = [int(x) for x in dpi_items if x.isdigit()]
            if avail:
                nearest = str(scanners.resolve_scan_resolution(int(target_dpi), avail))
                if nearest in dpi_items:
                    self.scan_dpi_row.set_selected(dpi_items.index(nearest))
        self.scan_trim_switch.set_active(bool(prof["auto_trim"]))
        self.scan_deskew_switch.set_active(bool(prof["deskew"]))
        self.scan_compress_switch.set_active(bool(prof["compress"]))
        self.toast(f"Applied {prof['label']} profile.")

    def _add_dropped_scan_images(self, paths: list[str]) -> None:
        exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
        added = 0
        for p in paths:
            if Path(p).suffix.lower() not in exts:
                continue
            dst = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
            imaging.process_image_file(
                p, dst, imaging.ImageAdjustments(auto_trim=self.scan_trim_switch.get_active(), deskew=self.scan_deskew_switch.get_active())
            )
            self.scan_pages.append(dst)
            added += 1
        if added:
            self.selected_scan_idx = len(self.scan_pages) - 1
            self._rebuild_scan_thumbs()
            self.toast(f"Added {added} image(s).")

    def _rebuild_scan_thumbs(self) -> None:
        while True:
            row = self.scan_listbox.get_row_at_index(0)
            if row is None:
                break
            self.scan_listbox.remove(row)
        self.scan_pages_label.set_label(f"PAGES ({len(self.scan_pages)})")
        for idx, path in enumerate(self.scan_pages):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=8)
            box.add_css_class("ops-thumb-row")
            pic = Gtk.Picture.new_for_filename(path)
            pic.set_size_request(44, 56)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
            col.append(Gtk.Label(label=f"Page {idx + 1}", xalign=0))
            if imaging.is_blank_page(path):
                b = Gtk.Label(label="⚠ Looks blank", xalign=0)
                b.add_css_class("caption")
                b.add_css_class("warning")
                col.append(b)
            box.append(pic)
            box.append(col)
            row.set_child(box)
            # Drag-to-reorder thumbnail rows (plus Up/Down buttons for keyboard access)
            drag_src = Gtk.DragSource.new()
            drag_src.set_actions(Gdk.DragAction.MOVE)
            drag_src.connect("prepare", lambda _s, _x, _y, i=idx: Gdk.ContentProvider.new_for_value(str(i)))
            row.add_controller(drag_src)

            drop_tgt = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)

            def _on_thumb_drop(_t: Gtk.DropTarget, val: object, _x: float, _y: float, target_idx: int = idx) -> bool:
                try:
                    src_idx = int(str(val))
                    if 0 <= src_idx < len(self.scan_pages) and src_idx != target_idx:
                        item = self.scan_pages.pop(src_idx)
                        self.scan_pages.insert(target_idx, item)
                        self.selected_scan_idx = target_idx
                        self._rebuild_scan_thumbs()
                        return True
                except ValueError:
                    pass
                return False

            drop_tgt.connect("drop", _on_thumb_drop)
            row.add_controller(drop_tgt)
            self.scan_listbox.append(row)
        if self.scan_pages:
            sel = max(0, min(self.selected_scan_idx, len(self.scan_pages) - 1))
            self.selected_scan_idx = sel
            target_row = self.scan_listbox.get_row_at_index(sel)
            if target_row:
                self.scan_listbox.select_row(target_row)
            self.scan_preview.set_filename(self.scan_pages[sel])
        else:
            self.selected_scan_idx = -1
            self.scan_preview.set_paintable(None)

    def _on_scan_row_selected(self, _box: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is not None:
            idx = row.get_index()
            if 0 <= idx < len(self.scan_pages):
                self.selected_scan_idx = idx
                self.scan_preview.set_filename(self.scan_pages[idx])

    def _move_scan_page(self, delta: int) -> None:
        i = self.selected_scan_idx
        j = i + delta
        if 0 <= i < len(self.scan_pages) and 0 <= j < len(self.scan_pages):
            self.scan_pages[i], self.scan_pages[j] = self.scan_pages[j], self.scan_pages[i]
            self.selected_scan_idx = j
            self._rebuild_scan_thumbs()

    def _remove_selected_scan_page(self, *_args: object) -> None:
        if 0 <= self.selected_scan_idx < len(self.scan_pages):
            self.scan_pages.pop(self.selected_scan_idx)
            self._rebuild_scan_thumbs()

    def _edit_selected_page(
        self,
        rotate: int = 0,
        trim: bool = False,
        deskew: bool = False,
        gray: bool = False,
        bw: bool = False,
        invert: bool = False,
    ) -> None:
        if not (0 <= self.selected_scan_idx < len(self.scan_pages)):
            return
        path = self.scan_pages[self.selected_scan_idx]
        imaging.process_image_file(
            path, path, imaging.ImageAdjustments(rotate_deg=rotate, auto_trim=trim, deskew=deskew, grayscale=gray, black_and_white=bw, invert=invert)
        )
        self._rebuild_scan_thumbs()

    def _perspective_selected_page(self, *_args: object) -> None:
        if not (0 <= self.selected_scan_idx < len(self.scan_pages)):
            return
        from PIL import Image
        path = self.scan_pages[self.selected_scan_idx]
        with Image.open(path) as im:
            pdf_tools.perspective_correct_image(im).save(path)
        self._rebuild_scan_thumbs()
        self.toast("Applied automatic perspective & straighten correction.")

    def _split_scan_batch(self, *_args: object) -> None:
        if not self.scan_pages:
            self.toast("Scan or add pages first.")
            return
        out_dir = os.path.join(workflows.default_output_dir(), "batches")
        _run_async(
            lambda: pdf_tools.split_batch_by_separators(self.scan_pages, out_dir),
            lambda r: (self.scan_status.set_label(r[1]), self.toast(r[1]), self._log_activity("scan", r[1], out_dir)),  # type: ignore[index]
        )

    def _apply_tone_sliders(self, *_args: object) -> None:
        if not (0 <= self.selected_scan_idx < len(self.scan_pages)):
            self.toast("Select a page first.")
            return
        path = self.scan_pages[self.selected_scan_idx]
        imaging.process_image_file(
            path, path, imaging.ImageAdjustments(brightness=self.bri_scale.get_value(), contrast=self.con_scale.get_value(), sharpen=self.shp_scale.get_value())
        )
        self.bri_scale.set_value(1.0)
        self.con_scale.set_value(1.0)
        self.shp_scale.set_value(1.0)
        self._rebuild_scan_thumbs()
        self.toast("Adjustments applied.")

    def _inspect_page_ocr(self, *_args: object) -> None:
        if not (0 <= self.selected_scan_idx < len(self.scan_pages)):
            self.toast("Select a page first.")
            return
        path = self.scan_pages[self.selected_scan_idx]
        lang = _combo_value(self.scan_ocr_lang_row).split()[0] or "eng"
        self.scan_status.set_label("Reading text with Tesseract OCR…")

        def _done(res: object) -> None:
            ok, text = res  # type: ignore[misc]
            self.scan_status.set_label("Text extracted." if ok else text)
            if not ok:
                self.toast(text)
                return
            dlg = Gtk.Dialog(title=f"Extracted Text — Page {self.selected_scan_idx + 1}", transient_for=self, modal=True)
            dlg.set_default_size(640, 480)
            dlg.add_button("Copy All", Gtk.ResponseType.APPLY)
            dlg.add_button("Close", Gtk.ResponseType.CLOSE)
            sc = Gtk.ScrolledWindow(vexpand=True)
            tv = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10, bottom_margin=10, left_margin=12, right_margin=12)
            tv.get_buffer().set_text(text)
            sc.set_child(tv)
            dlg.get_content_area().append(sc)

            def _resp(d: Gtk.Dialog, resp: int) -> None:
                if resp == Gtk.ResponseType.APPLY:
                    Gdk.Display.get_default().get_clipboard().set(text)
                    self.toast("Copied text to clipboard.")
                    return
                d.destroy()

            dlg.connect("response", _resp)
            dlg.present()

        _run_async(lambda: ocr.ocr_image_to_text(path, lang=lang), _done)

    def _import_scan_image(self, *_args: object) -> None:
        _open_multi_file_dialog(
            self, "Add Image(s) to Scan Session", self._add_dropped_scan_images,
            patterns=[("Images", ["*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.bmp", "*.webp"])],
        )

    def _clear_scan_pages(self, *_args: object) -> None:
        self.scan_pages.clear()
        self._rebuild_scan_thumbs()
        self.scan_status.set_label("Cleared session.")

    def _send_scan_to_print(self, *_args: object) -> None:
        if not self.scan_pages:
            self.toast("Scan or add a page first.")
            return
        if not self.printers_list:
            self.toast("Add a printer first to print your scan.")
            self._show_setup_assistant()
            return
        out_pdf = os.path.join(self.scan_temp_dir, "scan_to_print.pdf")
        dpi = int(_combo_value(self.scan_dpi_row) or "300")
        ok, msg = imaging.images_to_pdf(self.scan_pages, out_pdf, dpi=dpi)
        if not ok:
            self.toast(msg)
            return
        self._load_print_file(out_pdf)
        self._navigate("print")

    def _do_scan_page(self, *_args: object) -> None:
        sc = self._scanner_for_combo(self.scan_device_row)
        if not sc:
            msg = self.scanner_hints[0].detail if self.scanner_hints else "No real scanner detected. Connect a scanner or drop an image file."
            self.toast(msg)
            return
        device = sc.device
        opts = scanners.ScanOptions(
            device=device,
            resolution=int(_combo_value(self.scan_dpi_row) or "300"),
            mode=_combo_value(self.scan_mode_row) or "Color",
            source=_combo_value(self.scan_source_row) or "Flatbed",
            paper_size=_combo_value(self.scan_paper_row) or "A4",
        )
        out_path = os.path.join(self.scan_temp_dir, f"page_{len(self.scan_pages) + 1:03d}.png")
        self.scan_btn.set_sensitive(False)
        self.scan_status.set_label("Scanning…")

        def _work() -> tuple[bool, str]:
            ok, msg = scanners.scan_page(opts, out_path)
            if ok and (self.scan_trim_switch.get_active() or self.scan_deskew_switch.get_active()):
                imaging.process_image_file(
                    out_path, out_path,
                    imaging.ImageAdjustments(auto_trim=self.scan_trim_switch.get_active(), deskew=self.scan_deskew_switch.get_active()),
                )
            return ok, msg

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.scan_btn.set_sensitive(True)
            if ok:
                self.scan_pages.append(out_path)
                self.selected_scan_idx = len(self.scan_pages) - 1
                self._rebuild_scan_thumbs()
                self.scan_status.set_label(f"Scanned page {len(self.scan_pages)}.")
                workflows.notify("Scan Complete", f"Page {len(self.scan_pages)} captured.")
            else:
                self.scan_status.set_label(msg)
                self.toast(msg)

        _run_async(_work, _done)

    def _do_adf_batch_scan(self, *_args: object) -> None:
        sc = self._scanner_for_combo(self.scan_device_row)
        if not sc:
            msg = self.scanner_hints[0].detail if self.scanner_hints else "No real scanner detected for feeder scan."
            self.toast(msg)
            return
        device = sc.device
        opts = scanners.ScanOptions(
            device=device,
            resolution=int(_combo_value(self.scan_dpi_row) or "300"),
            mode=_combo_value(self.scan_mode_row) or "Color",
            source=_combo_value(self.scan_source_row) or "ADF",
            paper_size=_combo_value(self.scan_paper_row) or "A4",
        )
        batch_dir = tempfile.mkdtemp(dir=self.scan_temp_dir, prefix="adf_")
        self.scan_btn.set_sensitive(False)
        self.scan_status.set_label("Scanning pages from document feeder…")

        def _work() -> tuple[list[str], int, str]:
            pages, err = scanners.scan_adf_batch(opts, batch_dir)
            kept: list[str] = []
            skipped = 0
            for p in pages:
                if self.scan_skip_blank_switch.get_active() and imaging.is_blank_page(p):
                    skipped += 1
                    continue
                if self.scan_trim_switch.get_active() or self.scan_deskew_switch.get_active():
                    imaging.process_image_file(
                        p, p,
                        imaging.ImageAdjustments(auto_trim=self.scan_trim_switch.get_active(), deskew=self.scan_deskew_switch.get_active()),
                    )
                kept.append(p)
            return kept, skipped, err

        def _done(res: object) -> None:
            kept, skipped, err = res  # type: ignore[misc]
            self.scan_btn.set_sensitive(True)
            if kept:
                self.scan_pages.extend(kept)
                self.selected_scan_idx = len(self.scan_pages) - 1
                self._rebuild_scan_thumbs()
                msg = f"Added {len(kept)} page(s)" + (f" (skipped {skipped} blank)." if skipped else ".")
                self.scan_status.set_label(msg)
                self.toast(msg)
            else:
                self.scan_status.set_label(err or "No pages captured.")
                self.toast(err or "No pages captured.")

        _run_async(_work, _done)

    def _export_scan(self, fmt: str) -> None:
        if not self.scan_pages:
            self.toast("No scanned pages yet. Scan a page or drop images.")
            return
        dpi = int(_combo_value(self.scan_dpi_row) or "300")
        ocr_lang = _combo_value(self.scan_ocr_lang_row).split()[0] or "eng"
        ext = "pdf" if fmt in ("pdf", "searchable-pdf", "pdfa", "email") else fmt
        suggested = workflows.render_filename("scan_{date}_{type}_{number}", ext, doc_type="scan", number=len(self.scan_pages))

        def _perform(dst: str) -> None:
            self.scan_status.set_label(f"Saving {fmt}…")

            def _work() -> tuple[bool, str]:
                if fmt in ("png", "jpeg"):
                    imaging.process_image_file(self.scan_pages[self.selected_scan_idx], dst, imaging.ImageAdjustments())
                    return True, f"Saved {dst}"
                if fmt == "tiff":
                    return imaging.images_to_tiff(self.scan_pages, dst, dpi=dpi)
                if fmt in ("searchable-pdf", "pdfa"):
                    if ocr.has_tesseract() and fmt == "searchable-pdf":
                        ok, msg = ocr.ocr_images_to_searchable_pdf(self.scan_pages, dst, lang=ocr_lang)
                    else:
                        ok, msg = imaging.images_to_pdf(self.scan_pages, dst, dpi=dpi)
                    if not ok:
                        return False, msg
                    if fmt == "pdfa":
                        tmp_a = dst + ".pdfa.pdf"
                        ok_a, msg_a = pdf_tools.convert_to_pdfa(dst, tmp_a)
                        if not ok_a:
                            return False, msg_a
                        shutil.move(tmp_a, dst)
                else:
                    ok, msg = imaging.images_to_pdf(self.scan_pages, dst, dpi=dpi)
                    if not ok:
                        return False, msg
                if fmt != "pdfa" and self.scan_compress_switch.get_active() and imaging.has_ghostscript():
                    comp_tmp = dst + ".compressed.pdf"
                    if imaging.compress_pdf(dst, comp_tmp, preset="ebook")[0]:
                        shutil.move(comp_tmp, dst)
                if fmt == "email":
                    workflows.compose_email_with_file(dst)
                return True, f"Saved {dst}"

            def _done(res: object) -> None:
                ok, msg = res  # type: ignore[misc]
                self.scan_status.set_label(msg)
                self.toast(msg)
                if ok:
                    self._log_activity("scan", f"Saved {os.path.basename(dst)} ({len(self.scan_pages)} pg)", dst)
                    workflows.notify("Export Complete", msg)

            _run_async(_work, _done)

        if fmt == "email":
            _perform(os.path.join(self.scan_temp_dir, suggested))
        else:
            _open_file_dialog(self, "Save Scan", _perform, save=True, suggested_name=suggested)

    # ---------- COPY & ID CARD COPY WORKSPACE ----------
    def _build_copy_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=740, margin_top=22, margin_bottom=22, margin_start=20, margin_end=20)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(box)
        scroll.set_child(clamp)

        flow_card = Gtk.Box(spacing=18, halign=Gtk.Align.CENTER)
        flow_card.add_css_class("ops-panel")
        sc_icon = Gtk.Image.new_from_icon_name("scanner-symbolic")
        sc_icon.set_pixel_size(34)
        arr = Gtk.Image.new_from_icon_name("go-next-symbolic")
        arr.set_pixel_size(22)
        pr_icon = Gtk.Image.new_from_icon_name("document-print-symbolic")
        pr_icon.set_pixel_size(34)
        flow_card.append(sc_icon)
        flow_card.append(Gtk.Label(label="Scan Page"))
        flow_card.append(arr)
        flow_card.append(pr_icon)
        flow_card.append(Gtk.Label(label="Print Copies"))
        box.append(flow_card)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("ops-panel")
        grp = Adw.PreferencesGroup(title="Copy Settings")
        self.copy_scanner_row = _make_string_combo("Scanner", ["(No scanner found)"])
        self.copy_printer_row = _make_string_combo("Target Printer", ["(No printer added)"])
        self.copy_copies_spin = Gtk.SpinButton.new_with_range(1, 99, 1)
        self.copy_copies_spin.set_valign(Gtk.Align.CENTER)
        c_row = Adw.ActionRow(title="Copies")
        c_row.add_suffix(self.copy_copies_spin)
        self.copy_color_row = _make_string_combo("Color", ["Color", "Gray", "Black & white"])
        self.copy_dpi_row = _make_string_combo("Sharpness (DPI)", ["150", "200", "300", "600"])
        self.copy_dpi_row.set_selected(2)
        self.copy_paper_row = _make_string_combo("Paper Size", ["A4", "Letter", "Legal"])
        self.copy_sides_row = _make_string_combo("2-Sided Printing", ["Single-sided", "2-sided (flip on long edge)"])
        for r in (self.copy_scanner_row, self.copy_printer_row, c_row, self.copy_color_row, self.copy_dpi_row, self.copy_paper_row, self.copy_sides_row):
            grp.add(r)
        card.append(grp)
        box.append(card)

        id_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        id_card.add_css_class("ops-panel")
        id_grp = Adw.PreferencesGroup(
            title="ID Card Copy",
            description="Scans front and back of an ID card and arranges both neatly on one sheet.",
        )
        id_btn = Gtk.Button(label="Start ID Card Copy (Front + Back)")
        id_btn.connect("clicked", self._do_id_card_copy)
        id_grp.add(id_btn)
        id_card.append(id_grp)
        box.append(id_card)

        self.copy_status = Gtk.Label(label="Ready to copy", xalign=0)
        self.copy_status.add_css_class("dim-label")
        self.copy_btn = Gtk.Button(label="Start Copy")
        self.copy_btn.add_css_class("ops-primary-btn")
        self.copy_btn.connect("clicked", self._do_copy)
        return self._wrap_workspace("Copy", "edit-copy-symbolic", scroll, self.copy_status, [self.copy_btn])

    def _do_copy(self, *_args: object) -> None:
        if not self.printers_list:
            self.toast("Add a printer first.")
            self._show_setup_assistant()
            return
        sc = self._scanner_for_combo(self.copy_scanner_row)
        if not sc:
            msg = self.scanner_hints[0].detail if self.scanner_hints else "No real scanner available for Copy."
            self.toast(msg)
            return
        pname = _combo_value(self.copy_printer_row)
        mode_map = ["Color", "Gray", "Lineart"]
        s_opts = scanners.ScanOptions(
            device=sc.device,
            resolution=int(_combo_value(self.copy_dpi_row) or "300"),
            mode=mode_map[self.copy_color_row.get_selected()],
            paper_size=_combo_value(self.copy_paper_row) or "A4",
        )
        p_opts = printers.PrintOptions(
            printer=pname,
            copies=int(self.copy_copies_spin.get_value()),
            media=_combo_value(self.copy_paper_row) or "A4",
            sides="two-sided-long-edge" if self.copy_sides_row.get_selected() == 1 else "one-sided",
            color_mode="gray" if s_opts.mode != "Color" else "color",
            title="OpenPrintScan Copy",
        )
        self.copy_btn.set_sensitive(False)
        self.copy_status.set_label("Scanning page for copy…")

        def _work() -> tuple[bool, str]:
            tmp_png = os.path.join(self.scan_temp_dir, "copy_page.png")
            tmp_pdf = os.path.join(self.scan_temp_dir, "copy_page.pdf")
            ok, msg = scanners.scan_page(s_opts, tmp_png)
            if not ok:
                return False, f"Scan failed: {msg}"
            ok_pdf, msg_pdf = imaging.images_to_pdf([tmp_png], tmp_pdf, dpi=s_opts.resolution)
            if not ok_pdf:
                return False, msg_pdf
            return printers.print_file(tmp_pdf, p_opts)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            real_now, _ = scanners.split_real_and_virtual_scanners(self.scanners_list)
            self.copy_btn.set_sensitive(bool(self.printers_list) and bool(real_now))
            self.copy_status.set_label(msg)
            self.toast(msg)
            if ok:
                self._log_activity("copy", f"Copied {p_opts.copies}× to {pname}")
                self.refresh_jobs()

        _run_async(_work, _done)

    def _do_id_card_copy(self, *_args: object) -> None:
        sc = self._scanner_for_combo(self.copy_scanner_row)
        if not sc:
            msg = self.scanner_hints[0].detail if self.scanner_hints else "No real scanner detected for ID card copy."
            self.toast(msg)
            return
        dev = sc.device
        front_png = os.path.join(self.scan_temp_dir, "id_front.png")
        back_png = os.path.join(self.scan_temp_dir, "id_back.png")
        sheet_pdf = os.path.join(self.scan_temp_dir, "id_card_sheet.pdf")
        paper = _combo_value(self.copy_paper_row) or "A4"
        s_opts = scanners.ScanOptions(device=dev, resolution=300, mode="Color", paper_size=paper)
        self.copy_status.set_label("Scanning front side of ID card…")

        def _after_front(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            if not ok:
                self.copy_status.set_label(msg)
                self.toast(msg)
                return
            dlg = Gtk.Dialog(title="ID Card Copy — Flip Card", transient_for=self, modal=True)
            dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dlg.add_button("Scan Back Side", Gtk.ResponseType.OK)
            lbl = Gtk.Label(
                label="Front side captured!\nFlip the ID card over on the scanner glass, then click “Scan Back Side”.",
                wrap=True,
                margin_top=14,
                margin_bottom=14,
                margin_start=18,
                margin_end=18,
            )
            dlg.get_content_area().append(lbl)

            def _resp(d: Gtk.Dialog, resp: int) -> None:
                d.destroy()
                if resp != Gtk.ResponseType.OK:
                    return
                self.copy_status.set_label("Scanning back side of ID card…")

                def _work_back() -> tuple[bool, str]:
                    ok2, msg2 = scanners.scan_page(s_opts, back_png)
                    if not ok2:
                        return False, msg2
                    ok3, msg3 = imaging.compose_id_card_sheet(front_png, back_png, sheet_pdf, dpi=300, paper_size=paper)
                    if not ok3:
                        return False, msg3
                    if self.printers_list:
                        pname = _combo_value(self.copy_printer_row)
                        return printers.print_file(sheet_pdf, printers.PrintOptions(printer=pname, media=paper, title="ID Card Copy"))
                    return True, f"Saved ID sheet to {sheet_pdf}"

                def _done_back(r2: object) -> None:
                    okf, msgf = r2  # type: ignore[misc]
                    self.copy_status.set_label(msgf)
                    self.toast(msgf)
                    if okf:
                        self._log_activity("copy", "ID card copy (front + back)", sheet_pdf)

                _run_async(_work_back, _done_back)

            dlg.connect("response", _resp)
            dlg.present()

        _run_async(lambda: scanners.scan_page(s_opts, front_png), _after_front)

    # ---------- WORKFLOWS ----------
    def _build_workflows_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=840, margin_top=20, margin_bottom=20, margin_start=20, margin_end=20)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(box)
        scroll.set_child(clamp)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("ops-panel")
        self.wf_group = Adw.PreferencesGroup(
            title="Saved Workflow Presets",
            description="Supports filename placeholders: {date}, {type}, {number}.",
        )
        card.append(self.wf_group)
        box.append(card)
        self._rebuild_workflow_rows()

        # Visual Workflow Pipeline Builder
        bld_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        bld_card.add_css_class("ops-panel")
        bld_card.append(Gtk.Label(label="Visual Pipeline Builder", xalign=0, css_classes=["title-4"]))
        self.pipeline_preview_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.pipeline_preview_lbl.add_css_class("ops-machine-pill")
        bld_card.append(self.pipeline_preview_lbl)

        self.wf_step_clean = Gtk.CheckButton(label="Clean (trim + straighten)", active=True)
        self.wf_step_ocr = Gtk.CheckButton(label="OCR (searchable PDF)", active=True)
        self.wf_step_compress = Gtk.CheckButton(label="Shrink PDF", active=True)
        self.wf_step_email = Gtk.CheckButton(label="Email after saving", active=False)
        chk_box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, row_spacing=6, column_spacing=12)
        for ck in (self.wf_step_clean, self.wf_step_ocr, self.wf_step_compress, self.wf_step_email):
            ck.connect("toggled", lambda *_: self._refresh_pipeline_preview())
            chk_box.append(ck)
        bld_card.append(chk_box)
        self._refresh_pipeline_preview()
        save_pipe_btn = Gtk.Button(label="Save Pipeline as Workflow", halign=Gtk.Align.START)
        save_pipe_btn.connect("clicked", self._save_pipeline_workflow)
        bld_card.append(save_pipe_btn)
        box.append(bld_card)

        # Watched Folder Automation
        wt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        wt_card.add_css_class("ops-panel")
        wt_grp = Adw.PreferencesGroup(
            title="Watched Folder Automation",
            description="Automatically cleans, runs OCR, and compresses new PDFs/images dropped into a folder.",
        )
        self.watch_in_entry = Gtk.Entry(text=str(Path.home() / "Documents" / "OpenPrintScan" / "Inbox"), hexpand=True, valign=Gtk.Align.CENTER)
        self.watch_out_entry = Gtk.Entry(text=str(Path.home() / "Documents" / "OpenPrintScan" / "Processed"), hexpand=True, valign=Gtk.Align.CENTER)
        r_in = Adw.ActionRow(title="Watch Folder")
        r_in.add_suffix(self.watch_in_entry)
        r_out = Adw.ActionRow(title="Output Folder")
        r_out.add_suffix(self.watch_out_entry)
        wt_grp.add(r_in)
        wt_grp.add(r_out)
        wt_card.append(wt_grp)
        self.watch_toggle_btn = Gtk.Button(label="Start Watching Folder", halign=Gtk.Align.START)
        self.watch_toggle_btn.connect("clicked", self._toggle_watch_folder)
        wt_card.append(self.watch_toggle_btn)
        box.append(wt_card)

        # Desktop / File Manager Integration
        int_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        int_card.add_css_class("ops-panel")
        int_grp = Adw.PreferencesGroup(
            title="File Manager Integration",
            description="Adds “Print with OpenPrintScan” to the right-click menu in GNOME Files (Nautilus).",
        )
        ib_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        inst_btn = Gtk.Button(label="Install Right-Click Menu")
        inst_btn.connect("clicked", lambda *_: self.toast(watcher.install_nautilus_script()[1]))
        rem_btn = Gtk.Button(label="Remove")
        rem_btn.add_css_class("flat")
        rem_btn.connect("clicked", lambda *_: self.toast(watcher.remove_nautilus_script()[1]))
        ib_box.append(inst_btn)
        ib_box.append(rem_btn)
        int_grp.add(ib_box)
        int_card.append(int_grp)
        box.append(int_card)

        status = Gtk.Label(label=f"{len(self.workflow_presets)} preset(s) configured", xalign=0)
        status.add_css_class("dim-label")
        add_btn = _icon_label_button("New Workflow", "list-add-symbolic")
        add_btn.add_css_class("ops-primary-btn")
        add_btn.connect("clicked", self._show_add_workflow_dialog)
        return self._wrap_workspace("Workflows", "format-unordered-list-symbolic", scroll, status, [add_btn])

    def _refresh_pipeline_preview(self) -> None:
        steps = ["Scan"]
        if self.wf_step_clean.get_active():
            steps.append("Clean")
        if self.wf_step_ocr.get_active():
            steps.append("OCR")
        if self.wf_step_compress.get_active():
            steps.append("Shrink PDF")
        steps.append("Rename")
        steps.append("Email" if self.wf_step_email.get_active() else "Save")
        self.pipeline_preview_lbl.set_label("  →  ".join(steps))

    def _save_pipeline_workflow(self, *_args: object) -> None:
        fmt = "searchable-pdf" if self.wf_step_ocr.get_active() else "pdf"
        preset = workflows.WorkflowPreset(
            name=f"Pipeline ({'OCR' if self.wf_step_ocr.get_active() else 'PDF'})",
            description=self.pipeline_preview_lbl.get_text(),
            auto_trim=self.wf_step_clean.get_active(),
            compress_pdf=self.wf_step_compress.get_active(),
            output_format=fmt,
            email_after=self.wf_step_email.get_active(),
            filename_template="{date}_{type}_{number}",
        )
        self.workflow_presets.append(preset)
        workflows.save_workflows(self.workflow_presets)
        self._rebuild_workflow_rows()
        self.toast("Pipeline saved to Workflows.")

    def _toggle_watch_folder(self, *_args: object) -> None:
        if self._watch_running:
            self._watch_stop.set()
            self._watch_running = False
            self.watch_toggle_btn.set_label("Start Watching Folder")
            self.toast("Stopped folder watcher.")
            return
        wdir = self.watch_in_entry.get_text().strip()
        odir = self.watch_out_entry.get_text().strip()
        if not wdir or not odir:
            self.toast("Enter both watch and output folders.")
            return
        cfg = watcher.WatchConfig(watch_dir=wdir, output_dir=odir, run_ocr=ocr.has_tesseract())
        self._watch_stop.clear()
        self._watch_running = True
        self.watch_toggle_btn.set_label("Stop Watching Folder")
        self.toast(f"Watching {wdir}")

        def _worker() -> None:
            watcher.watch_loop(
                cfg,
                stop_flag=lambda: self._watch_stop.is_set(),
                on_event=lambda f, ok, m: GLib.idle_add(lambda: (self.toast(m), self._log_activity("workflow", os.path.basename(f), odir) if ok else None, False)[2]),
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _rebuild_workflow_rows(self) -> None:
        self._clear_rows(self.wf_group)
        for idx, wf in enumerate(self.workflow_presets):
            sub = f"{wf.resolution} DPI · {wf.mode} · {wf.output_format}"
            if wf.description:
                sub = f"{wf.description} ({sub})"
            row = Adw.ActionRow(title=_esc(wf.name), subtitle=_esc(sub))
            run_btn = Gtk.Button(label="Run", valign=Gtk.Align.CENTER)
            run_btn.add_css_class("ops-primary-btn")
            run_btn.connect("clicked", lambda _b, w=wf: self._run_workflow(w))
            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete workflow", valign=Gtk.Align.CENTER)
            _a11y_label(del_btn, f"Delete {wf.name}")
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", lambda _b, i=idx: self._delete_workflow(i))
            row.add_suffix(run_btn)
            row.add_suffix(del_btn)
            self._add_row(self.wf_group, row)

    def _delete_workflow(self, idx: int) -> None:
        if 0 <= idx < len(self.workflow_presets):
            self.workflow_presets.pop(idx)
            workflows.save_workflows(self.workflow_presets)
            self._rebuild_workflow_rows()
            self.toast("Workflow deleted.")

    def _show_add_workflow_dialog(self, *_args: object) -> None:
        dlg = Gtk.Dialog(title="New Workflow Preset", transient_for=self, modal=True)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Save", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        content = dlg.get_content_area()
        content.set_margin_top(14)
        content.set_margin_bottom(14)
        content.set_margin_start(14)
        content.set_margin_end(14)

        grp = Adw.PreferencesGroup()
        name_e = Gtk.Entry(placeholder_text="e.g. Contracts OCR", valign=Gtk.Align.CENTER)
        nr = Adw.ActionRow(title="Name")
        nr.add_suffix(name_e)
        mode_r = _make_string_combo("Color", ["Color", "Gray", "Lineart"])
        dpi_r = _make_string_combo("Sharpness (DPI)", ["150", "200", "300", "600"])
        dpi_r.set_selected(2)
        fmt_r = _make_string_combo("Output Format", ["pdf", "searchable-pdf", "png", "jpeg", "txt"])
        tpl_e = Gtk.Entry(text="{date}_{type}_{number}", valign=Gtk.Align.CENTER)
        tr = Adw.ActionRow(title="Filename Template")
        tr.add_suffix(tpl_e)
        comp_s = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        cr = Adw.ActionRow(title="Shrink PDF file size")
        cr.add_suffix(comp_s)
        for r in (nr, mode_r, dpi_r, fmt_r, tr, cr):
            grp.add(r)
        content.append(grp)

        def _on_resp(d: Gtk.Dialog, resp: int) -> None:
            if resp == Gtk.ResponseType.OK and name_e.get_text().strip():
                self.workflow_presets.append(
                    workflows.WorkflowPreset(
                        name=name_e.get_text().strip(),
                        mode=_combo_value(mode_r),
                        resolution=int(_combo_value(dpi_r)),
                        output_format=_combo_value(fmt_r),
                        filename_template=tpl_e.get_text().strip() or "{date}_{type}_{number}",
                        compress_pdf=comp_s.get_active(),
                    )
                )
                workflows.save_workflows(self.workflow_presets)
                self._rebuild_workflow_rows()
                self.toast("Workflow saved.")
            d.destroy()

        dlg.connect("response", _on_resp)
        dlg.present()

    def _run_workflow(self, wf: workflows.WorkflowPreset) -> None:
        asc = self._active_scanner()
        if not asc:
            self.toast("No scanner detected. Connect a scanner to run this workflow.")
            return
        os.makedirs(wf.output_dir, exist_ok=True)
        ext = "pdf" if wf.output_format in ("pdf", "searchable-pdf") else wf.output_format
        dst = os.path.join(wf.output_dir, workflows.render_filename(wf.filename_template, ext, doc_type=wf.name))
        self.toast(f"Running workflow: {wf.name}…")

        def _work() -> tuple[bool, str]:
            tmp_png = os.path.join(self.scan_temp_dir, "wf_page.png")
            s_opts = scanners.ScanOptions(
                device=asc.device, resolution=wf.resolution, mode=wf.mode, source=wf.source, paper_size=wf.paper_size
            )
            ok, msg = scanners.scan_page(s_opts, tmp_png)
            if not ok:
                return False, msg
            if wf.auto_trim:
                imaging.process_image_file(tmp_png, tmp_png, imaging.ImageAdjustments(auto_trim=True))
            if wf.output_format in ("png", "jpeg"):
                imaging.process_image_file(tmp_png, dst, imaging.ImageAdjustments())
            elif wf.output_format == "txt":
                ok_t, text = ocr.ocr_image_to_text(tmp_png, lang=wf.ocr_lang)
                if not ok_t:
                    return False, text
                Path(dst).write_text(text, encoding="utf-8")
            elif wf.output_format == "searchable-pdf":
                ok_o, msg_o = ocr.ocr_images_to_searchable_pdf([tmp_png], dst, lang=wf.ocr_lang)
                if not ok_o:
                    return False, msg_o
            else:
                ok_p, msg_p = imaging.images_to_pdf([tmp_png], dst, dpi=wf.resolution)
                if not ok_p:
                    return False, msg_p
            if wf.compress_pdf and ext == "pdf" and imaging.has_ghostscript():
                comp = dst + ".tmp.pdf"
                if imaging.compress_pdf(dst, comp, preset="ebook")[0]:
                    shutil.move(comp, dst)
            if wf.email_after:
                workflows.compose_email_with_file(dst, subject=wf.name)
            elif wf.open_after:
                workflows.open_path(dst)
            return True, f"Workflow finished: {dst}"

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.toast(msg)
            if ok:
                self._log_activity("workflow", wf.name, dst)
                workflows.notify(wf.name, msg)

        _run_async(_work, _done)

    # ---------- PDF & OCR TOOLS ----------
    def _build_tools_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=900, margin_top=20, margin_bottom=22, margin_start=20, margin_end=20)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(box)
        scroll.set_child(clamp)

        picker_card = Gtk.Box(spacing=12)
        picker_card.add_css_class("ops-panel")
        self.tool_file_label = Gtk.Label(label="Select an input PDF, image, or Office file", xalign=0, hexpand=True, ellipsize=3)
        browse_btn = Gtk.Button(label="Browse File…")
        browse_btn.add_css_class("ops-primary-btn")
        browse_btn.connect("clicked", self._choose_tool_file)
        picker_card.append(Gtk.Image.new_from_icon_name("document-open-symbolic"))
        picker_card.append(self.tool_file_label)
        picker_card.append(browse_btn)
        box.append(picker_card)

        opt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        opt_card.add_css_class("ops-panel")
        og = Adw.PreferencesGroup(title="Tool Options")
        self.tool_preset_row = _make_string_combo("PDF Quality", ["ebook", "screen", "printer", "prepress"])
        self.tool_ocr_lang_row = _make_string_combo(
            "OCR Language",
            ocr.list_languages() if ocr.has_tesseract() else ["eng (install tesseract-ocr)"],
        )
        self.tool_range_entry = Gtk.Entry(placeholder_text="e.g. 1-3", text="1-1", valign=Gtk.Align.CENTER)
        rr = Adw.ActionRow(title="Pages to Extract (First-Last)")
        rr.add_suffix(self.tool_range_entry)
        self.tool_wm_entry = Gtk.Entry(text="CONFIDENTIAL", valign=Gtk.Align.CENTER)
        wr = Adw.ActionRow(title="Watermark Text")
        wr.add_suffix(self.tool_wm_entry)
        self.tool_pw_entry = Gtk.PasswordEntry(show_peek_icon=True, valign=Gtk.Align.CENTER)
        pr_row = Adw.ActionRow(title="PDF Password (for Encrypt)")
        pr_row.add_suffix(self.tool_pw_entry)
        self.tool_redact_entry = Gtk.Entry(placeholder_text="0.1,0.1,0.9,0.2", text="0.1,0.1,0.9,0.2", valign=Gtk.Align.CENTER)
        rd_row = Adw.ActionRow(title="Redact Box (x0,y0,x1,y1 in 0..1)")
        rd_row.add_suffix(self.tool_redact_entry)
        for r in (self.tool_preset_row, self.tool_ocr_lang_row, rr, wr, pr_row, rd_row):
            og.add(r)
        opt_card.append(og)
        box.append(opt_card)

        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        tools = [
            ("Shrink PDF Size", "Compress using Ghostscript", "application-x-addon-symbolic", "ops-badge-blue", "compress"),
            ("Make PDF Searchable", "Add selectable text via OCR", "format-text-rich-symbolic", "ops-badge-green", "ocr-pdf"),
            ("Export PDF/A-2b", "Long-term archival PDF format", "document-save-symbolic", "ops-badge-teal", "pdfa"),
            ("Encrypt PDF", "Password-protect with 128-bit encryption", "dialog-password-symbolic", "ops-badge-purple", "encrypt"),
            ("True Redact PDF", "Black out area & strip hidden text", "security-high-symbolic", "ops-badge-red", "redact"),
            ("Merge PDFs", "Combine 2 or more PDF files", "edit-copy-symbolic", "ops-badge-teal", "merge"),
            ("Extract Pages", "Save a page range from a PDF", "edit-cut-symbolic", "ops-badge-amber", "split"),
            ("Watermark PDF", "Stamp diagonal text on pages", "emblem-important-symbolic", "ops-badge-red", "watermark"),
            ("PDF to PNG Images", "Export every page as an image", "image-x-generic-symbolic", "ops-badge-purple", "pdf-png"),
            ("Images to PDF", "Combine multiple images into one PDF", "insert-image-symbolic", "ops-badge-blue", "images-pdf"),
            ("Office to PDF", "Convert Word/Excel via LibreOffice", "x-office-document-symbolic", "ops-badge-slate", "office-pdf"),
        ]
        for idx, (label, desc, icon_name, badge_cls, kind) in enumerate(tools):
            btn = Gtk.Button()
            btn.add_css_class("ops-hub-tile")
            inner = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
            badge = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            badge.add_css_class("ops-tile-badge")
            badge.add_css_class(badge_cls)
            im = Gtk.Image.new_from_icon_name(icon_name)
            im.set_pixel_size(24)
            badge.append(im)
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tl = Gtk.Label(label=label, xalign=0)
            tl.add_css_class("title-4")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("dim-label")
            tb.append(tl)
            tb.append(dl)
            inner.append(badge)
            inner.append(tb)
            btn.set_child(inner)
            btn.connect("clicked", lambda _b, k=kind: self._run_tool(k))
            grid.attach(btn, idx % 2, idx // 2, 1, 1)
        box.append(grid)

        self.tool_status = Gtk.Label(label="Pick a file or click Merge / Images to PDF.", xalign=0, ellipsize=3)
        self.tool_status.add_css_class("dim-label")
        return self._wrap_workspace("PDF & OCR Tools", "document-edit-symbolic", scroll, self.tool_status, [])

    def _choose_tool_file(self, *_args: object) -> None:
        _open_file_dialog(self, "Choose Document for Tool", lambda p: (setattr(self, "selected_tool_file", p), self.tool_file_label.set_label(os.path.basename(p)), self.tool_status.set_label(p)))

    def _run_tool(self, kind: str) -> None:
        if kind == "merge":
            _open_multi_file_dialog(
                self, "Select PDFs to Merge",
                lambda paths: _open_file_dialog(
                    self, "Save Merged PDF",
                    lambda out: _run_async(lambda: imaging.merge_pdfs(paths, out), lambda r: self._finish_tool("merge", out, r)),  # type: ignore[arg-type]
                    save=True, suggested_name="merged.pdf",
                ),
                patterns=[("PDF Files", ["*.pdf"])],
            )
            return
        if kind == "images-pdf":
            _open_multi_file_dialog(
                self, "Select Images to Combine",
                lambda paths: _open_file_dialog(
                    self, "Save Combined PDF",
                    lambda out: _run_async(lambda: imaging.images_to_pdf(paths, out, dpi=200), lambda r: self._finish_tool("images-pdf", out, r)),  # type: ignore[arg-type]
                    save=True, suggested_name="images_combined.pdf",
                ),
                patterns=[("Images", ["*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.bmp"])],
            )
            return

        src = self.selected_tool_file
        if not src or not os.path.isfile(src):
            self.toast("Choose an input file first.")
            return
        stem = str(Path(src).with_suffix(""))
        preset = _combo_value(self.tool_preset_row) or "ebook"
        lang = _combo_value(self.tool_ocr_lang_row).split()[0] or "eng"
        wm_text = self.tool_wm_entry.get_text().strip() or "CONFIDENTIAL"
        pw_text = self.tool_pw_entry.get_text()
        redact_txt = self.tool_redact_entry.get_text().strip()
        rng = self.tool_range_entry.get_text().strip()
        self.tool_status.set_label(f"Running {kind}…")

        def _work() -> tuple[bool, str, str]:
            if kind == "compress":
                out = f"{stem}_{preset}.pdf"
                ok, msg = imaging.compress_pdf(src, out, preset=preset)
                return ok, msg, out
            if kind == "ocr-pdf":
                out = f"{stem}_searchable.pdf"
                ok, msg = ocr.ocr_pdf_to_searchable_pdf(src, out, lang=lang)
                return ok, msg, out
            if kind == "pdfa":
                out = f"{stem}_pdfa.pdf"
                ok, msg = pdf_tools.convert_to_pdfa(src, out)
                return ok, msg, out
            if kind == "encrypt":
                out = f"{stem}_protected.pdf"
                ok, msg = pdf_tools.encrypt_pdf(src, out, pw_text)
                return ok, msg, out
            if kind == "redact":
                try:
                    coords = tuple(float(v.strip()) for v in redact_txt.split(","))
                    if len(coords) != 4:
                        raise ValueError()
                except ValueError:
                    return False, "Use 4 normalized coordinates like 0.1,0.1,0.9,0.2", ""
                out = f"{stem}_redacted.pdf"
                ok, msg = pdf_tools.redact_pdf_regions(src, out, [coords])  # type: ignore[list-item]
                return ok, msg, out
            if kind == "split":
                parts = rng.split("-", 1)
                try:
                    fp = int(parts[0].strip())
                    lp = int(parts[1].strip()) if len(parts) > 1 else fp
                except ValueError:
                    return False, "Use a page range like 1-3.", ""
                out = f"{stem}_p{fp}-{lp}.pdf"
                ok, msg = imaging.split_pdf(src, out, fp, lp)
                return ok, msg, out
            if kind == "watermark":
                out = f"{stem}_watermarked.pdf"
                ok, msg = imaging.watermark_pdf(src, out, wm_text)
                return ok, msg, out
            if kind == "pdf-png":
                out_dir = f"{stem}_pages"
                pages, err = printers.pdf_to_png_pages(src, out_dir, dpi=150)
                return (False, err, "") if err else (True, f"Saved {len(pages)} PNG page(s) to {out_dir}", out_dir)
            if kind == "office-pdf":
                if not printers.has_libreoffice():
                    return False, "LibreOffice is not installed. Run: sudo apt install libreoffice-core-nogui", ""
                out_pdf, err = printers.convert_office_to_pdf(src, str(Path(src).parent))
                return (False, err, "") if not out_pdf else (True, f"Converted to {out_pdf}", out_pdf)
            return False, "Unknown tool.", ""

        def _done(res: object) -> None:
            ok, msg, out_path = res  # type: ignore[misc]
            self.tool_status.set_label(msg)
            self.toast(msg)
            if ok:
                self._log_activity("tool", f"{kind}: {os.path.basename(src)}", out_path)

        _run_async(_work, _done)

    def _finish_tool(self, kind: str, out_path: str, res: tuple[bool, str]) -> None:
        ok, msg = res
        self.tool_status.set_label(msg)
        self.toast(msg)
        if ok:
            self._log_activity("tool", f"{kind}: {os.path.basename(out_path)}", out_path)

    # ---------- STATUS, QUEUE & DIAGNOSTICS ----------
    def _build_devices_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=900, margin_top=20, margin_bottom=24, margin_start=20, margin_end=20)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        clamp.set_child(box)
        scroll.set_child(clamp)

        sup_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sup_card.add_css_class("ops-panel")
        sup_hdr = Gtk.Label(label="Ink & Toner Levels", xalign=0)
        sup_hdr.add_css_class("title-4")
        sup_card.append(sup_hdr)
        self.dev_supply_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sup_card.append(self.dev_supply_box)
        box.append(sup_card)

        for attr, title in [
            ("printers_group", "Printers"),
            ("scanners_group", "Scanners"),
            ("jobs_group", "Active Print Queue"),
        ]:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            card.add_css_class("ops-panel")
            grp = Adw.PreferencesGroup(title=title)
            setattr(self, attr, grp)
            card.append(grp)
            box.append(card)

        net_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        net_card.add_css_class("ops-panel")
        self.net_group = Adw.PreferencesGroup(
            title="Wi-Fi & Network Devices",
            description=network.wifi_connection_summary(),
        )
        net_hdr_btns = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        add_ip_btn = Gtk.Button(label="Add by IP…")
        add_ip_btn.connect("clicked", self._show_add_wifi_dialog)
        scan_net_btn = Gtk.Button(label="Search Wi-Fi / LAN")
        scan_net_btn.add_css_class("ops-primary-btn")
        scan_net_btn.connect("clicked", self._discover_network)
        net_hdr_btns.append(add_ip_btn)
        net_hdr_btns.append(scan_net_btn)
        self.net_group.set_header_suffix(net_hdr_btns)
        net_card.append(self.net_group)
        box.append(net_card)

        # Dedicated Diagnostics & Privacy Card (backend chips live here, NOT on Home!)
        diag_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        diag_card.add_css_class("ops-panel")
        diag_hdr = Gtk.Box(spacing=10)
        diag_title = Gtk.Label(label="System Diagnostics & Privacy", xalign=0, hexpand=True)
        diag_title.add_css_class("title-4")
        copy_rep_btn = Gtk.Button(label="Copy Diagnostic Report")
        copy_rep_btn.set_tooltip_text("Copies a support report with personal paths stripped")
        copy_rep_btn.connect("clicked", self._copy_diagnostic_report)
        diag_hdr.append(diag_title)
        diag_hdr.append(copy_rep_btn)
        diag_card.append(diag_hdr)

        priv_lbl = Gtk.Label(
            label="All printing, scanning, OCR, and PDF processing happens locally on your computer. Click any item below to see what it enables or how to install it.",
            xalign=0,
            wrap=True,
        )
        priv_lbl.add_css_class("caption")
        priv_lbl.add_css_class("dim-label")
        diag_card.append(priv_lbl)

        chip_flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, row_spacing=8, column_spacing=8)
        for info, ok in diagnostics.get_backend_statuses():
            btn = Gtk.Button(label=("✓ " if ok else "○ ") + info.label)
            btn.add_css_class("ops-chip-ok" if ok else "ops-chip-miss")
            btn.set_tooltip_text(info.summary)
            btn.connect("clicked", lambda _b, i=info, s=ok: self._show_backend_dialog(i, s))
            chip_flow.append(btn)
        diag_card.append(chip_flow)
        box.append(diag_card)

        self.dev_status = Gtk.Label(label="", xalign=0)
        self.dev_status.add_css_class("dim-label")
        ref_btn = Gtk.Button(label="Refresh All")
        ref_btn.add_css_class("ops-primary-btn")
        ref_btn.connect("clicked", lambda *_: self.refresh_all())
        return self._wrap_workspace("Status, Queue & Diagnostics", "gnome-system-monitor-symbolic", scroll, self.dev_status, [ref_btn])

    def _copy_diagnostic_report(self, *_args: object) -> None:
        report = diagnostics.build_diagnostic_report(self.printers_list, self.scanners_list, len(printers.list_jobs()))
        Gdk.Display.get_default().get_clipboard().set(report)
        self.toast("Diagnostic report copied (personal paths removed).")

    def _discover_network(self, *_args: object) -> None:
        self.net_group.set_description(f"{network.wifi_connection_summary()} · Scanning…")
        self.toast("Searching Wi-Fi / local network for printers and scanners…")

        def _done(res: object) -> None:
            devices = res  # type: ignore[assignment]
            self.net_group.set_description(network.wifi_connection_summary())
            self._clear_rows(self.net_group)
            if not printers.has_avahi():
                self._add_row(
                    self.net_group,
                    Adw.ActionRow(
                        title="Network discovery tool missing",
                        subtitle="Install with: sudo apt install avahi-utils — or use 'Add by IP…'.",
                    ),
                )
                return
            if not devices:
                self._add_row(
                    self.net_group,
                    Adw.ActionRow(
                        title="No Wi-Fi printers or scanners found",
                        subtitle="Ensure devices are powered on and on the same Wi-Fi, or try 'Add by IP…'.",
                    ),
                )
                return
            for d in devices:
                row = Adw.ActionRow(
                    title=d.name,
                    subtitle=f"{d.service_type} · {d.uri}",
                )
                if d.kind == "printer":
                    ab = Gtk.Button(label="Add Printer", valign=Gtk.Align.CENTER)
                    ab.add_css_class("ops-primary-btn")
                    ab.connect("clicked", lambda _b, dev=d: self._add_wifi_printer_action(dev.name, dev.uri))
                    row.add_suffix(ab)
                else:
                    ab = Gtk.Button(label="Add Scanner", valign=Gtk.Align.CENTER)
                    ab.connect("clicked", lambda _b, dev=d: self._add_wifi_scanner_action(dev.name, dev.uri, dev.address, dev.model))
                    row.add_suffix(ab)
                self._add_row(self.net_group, row)

        _run_async(network.discover_wifi_devices, _done)

    def _add_wifi_printer_action(self, name: str, uri: str, set_default: bool = False) -> None:
        self.toast(f"Adding Wi-Fi printer {name}…")

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.toast(msg)
            if ok:
                self._log_activity("print", f"Added Wi-Fi printer {network.sanitize_printer_name(name)}")
                self.refresh_all()

        _run_async(lambda: network.add_wifi_printer(name, uri, set_default=set_default), _done)

    def _add_wifi_scanner_action(self, name: str, uri: str, address: str = "", model: str = "") -> None:
        ok, msg = network.add_saved_wifi_scanner(name, uri, address=address, model=model)
        self.toast(msg)
        if ok:
            self.refresh_all()

    def _confirm_remove_printer(self, printer_name: str) -> None:
        dlg = Gtk.Dialog(title="Remove Printer", transient_for=self, modal=True)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Remove", Gtk.ResponseType.OK)
        lbl = Gtk.Label(
            label=f"Remove '{printer_name}' from CUPS?\nYou can re-add it later via Setup Assistant or Wi-Fi search.",
            wrap=True,
            margin_top=16,
            margin_bottom=14,
            margin_start=18,
            margin_end=18,
        )
        dlg.get_content_area().append(lbl)

        def _resp(d: Gtk.Dialog, r: int) -> None:
            if r == Gtk.ResponseType.OK:
                ok, msg = network.remove_printer(printer_name)
                self.toast(msg)
                if ok:
                    self.refresh_all()
            d.destroy()

        dlg.connect("response", _resp)
        dlg.present()

    def _show_add_wifi_dialog(self, *_args: object) -> None:
        dlg = Gtk.Dialog(title="Add Wi-Fi Printer or Scanner by IP", transient_for=self, modal=True)
        dlg.set_default_size(520, 440)
        dlg.add_button("Close", Gtk.ResponseType.CLOSE)

        area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=12, margin_start=18, margin_end=18)
        dlg.get_content_area().append(area)

        net_lbl = Gtk.Label(label=network.wifi_connection_summary(), xalign=0)
        net_lbl.add_css_class("dim-label")
        area.append(net_lbl)

        probe_grp = Adw.PreferencesGroup(
            title="1. Check Printer or Scanner IP",
            description="Checks IPP (631), JetDirect (9100), LPD (515), eSCL/AirScan, and Brother (54921).",
        )
        ip_row = Adw.EntryRow(title="IP Address or Hostname")
        ip_row.set_text("192.168.1.")
        probe_grp.add(ip_row)
        check_btn = Gtk.Button(label="Check IP")
        check_btn.add_css_class("ops-primary-btn")
        probe_grp.add(check_btn)
        area.append(probe_grp)

        res_grp = Adw.PreferencesGroup(title="Detected Services")
        area.append(res_grp)
        dynamic_res: list[Gtk.Widget] = []

        def _clear_probe() -> None:
            for w in dynamic_res:
                res_grp.remove(w)
            dynamic_res.clear()

        def _run_probe(*_a: object) -> None:
            host = ip_row.get_text().strip()
            if not host:
                return
            check_btn.set_sensitive(False)
            _clear_probe()
            loading = Adw.ActionRow(title=f"Checking {host}…")
            res_grp.add(loading)
            dynamic_res.append(loading)

            def _done(res: object) -> None:
                check_btn.set_sensitive(True)
                _clear_probe()
                devs = res  # type: ignore[assignment]
                if not devs:
                    r = Adw.ActionRow(
                        title=f"No printer/scanner ports found on {host}",
                        subtitle="Confirm the device is powered on, connected to Wi-Fi, and allows port 631/9100/80.",
                    )
                    res_grp.add(r)
                    dynamic_res.append(r)
                    return
                for d in devs:
                    r = Adw.ActionRow(title=d.service_type, subtitle=d.uri)
                    if d.kind == "printer":
                        b = Gtk.Button(label="Add Printer", valign=Gtk.Align.CENTER)
                        b.add_css_class("ops-primary-btn")
                        b.connect("clicked", lambda _b, dev=d: (self._add_wifi_printer_action(dev.name, dev.uri), dlg.destroy()))
                        r.add_suffix(b)
                    elif d.protocol == "brother-net" and network.has_brsaneconfig():
                        b = Gtk.Button(label="Setup Hint", valign=Gtk.Align.CENTER)
                        b.connect(
                            "clicked",
                            lambda _b, ip=d.address: self.toast(
                                f"Run: sudo brsaneconfig4 -a name=Brother_WiFi model=<MODEL> ip={ip}"
                            ),
                        )
                        r.add_suffix(b)
                    else:
                        b = Gtk.Button(label="Add Scanner", valign=Gtk.Align.CENTER)
                        b.connect(
                            "clicked",
                            lambda _b, dev=d: (self._add_wifi_scanner_action(dev.name, dev.uri, dev.address), dlg.destroy()),
                        )
                        r.add_suffix(b)
                    res_grp.add(r)
                    dynamic_res.append(r)

            _run_async(lambda: network.probe_ip_device(host), _done)

        check_btn.connect("clicked", _run_probe)
        dlg.connect("response", lambda d, _r: d.destroy())
        dlg.present()

    def _add_row(self, grp: Adw.PreferencesGroup, row: Gtk.Widget) -> None:
        grp.add(row)
        self._dynamic_rows.setdefault(id(grp), []).append(row)

    def _clear_rows(self, grp: Adw.PreferencesGroup) -> None:
        for row in self._dynamic_rows.pop(id(grp), []):
            grp.remove(row)

    def refresh_all(self) -> None:
        def _fetch() -> tuple[list[printers.PrinterInfo], list[scanners.ScannerInfo], str, list[printers.PrintJob], list[scanners.ScannerDriverHint]]:
            ps = printers.list_printers()
            ss, serr = scanners.list_scanners()
            hints = scanners.detect_installed_scanner_hints([p.name for p in ps], ss)
            js = printers.list_jobs()
            return ps, ss, serr, js, hints

        def _apply(res: object) -> None:
            ps, ss, serr, js, hints = res  # type: ignore[misc]
            self.printers_list = ps
            self.scanners_list = ss
            self.scanner_hints = hints
            self._combo_scanners = scanners.selectable_scanners(ss)

            self.kpi_printers.set_label(str(len(ps)))
            self.kpi_jobs.set_label(str(len(js)))

            ap = self._active_printer()
            p_names = [p.name for p in ps] or ["(No printer added)"]
            _set_combo_items(self.print_printer_row, p_names, prefer=ap.name if ap else p_names[0])
            _set_combo_items(self.copy_printer_row, p_names, prefer=ap.name if ap else p_names[0])

            s_labels = [s.display_label() for s in self._combo_scanners] or ["(No real scanner found)"]
            asc = self._active_scanner()
            prefer_s = asc.display_label() if asc else s_labels[0]
            _set_combo_items(self.scan_device_row, s_labels, prefer=prefer_s)
            _set_combo_items(self.copy_scanner_row, s_labels, prefer=prefer_s)

            self.dev_status.set_label(f"{len(ps)} printer(s) · {scanners.format_scanner_count(ss)} · {len(js)} queued job(s)")
            self._sync_machine_ui()
            self._refresh_active_scanner_caps()
            self._refresh_supplies()

            self._clear_rows(self.printers_group)
            if not ps:
                r = Adw.ActionRow(
                    title="No printers configured yet",
                    subtitle="Run the Setup Assistant or add one in System Settings.",
                )
                ab = Gtk.Button(label="Setup Assistant", valign=Gtk.Align.CENTER)
                ab.connect("clicked", self._show_setup_assistant)
                r.add_suffix(ab)
                self._add_row(self.printers_group, r)
            for p in ps:
                tag = " (Default)" if p.is_default else ""
                err_title, err_fix = diagnostics.explain_printer_error(p.status_message) if p.state == "disabled" else ("", "")
                sub = f"{p.state.capitalize()} · {settings.connection_badge(p.uri)}"
                if err_title:
                    sub += f" · {err_title}: {err_fix}"
                row = Adw.ActionRow(title=_esc(p.name + tag), subtitle=_esc(sub))
                btns = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
                toggle_lbl = "Pause" if p.accepting else "Resume"
                tog_btn = Gtk.Button(label=toggle_lbl)
                tog_btn.add_css_class("flat")
                tog_btn.connect("clicked", lambda _b, name=p.name, en=(not p.accepting): (self.toast(printers.set_printer_enabled(name, en)[1]), self.refresh_all()))
                tp_btn = Gtk.Button(label="Test Page")
                tp_btn.add_css_class("flat")
                tp_btn.connect("clicked", lambda _b, name=p.name: self._print_test_page(printer_name=name))
                rm_btn = Gtk.Button(label="Remove")
                rm_btn.add_css_class("flat")
                rm_btn.connect("clicked", lambda _b, name=p.name: self._confirm_remove_printer(name))
                btns.append(tog_btn)
                btns.append(tp_btn)
                btns.append(rm_btn)
                row.add_suffix(btns)
                self._add_row(self.printers_group, row)

            self._clear_rows(self.scanners_group)
            real_s, _ = scanners.split_real_and_virtual_scanners(ss)
            if not real_s:
                if hints:
                    for h in hints:
                        self._add_row(self.scanners_group, Adw.ActionRow(title=_esc(h.summary), subtitle=_esc(h.detail)))
                else:
                    self._add_row(
                        self.scanners_group,
                        Adw.ActionRow(title="No real scanners detected", subtitle=serr or "Connect a USB scanner or install sane-airscan."),
                    )
            for s in ss:
                row = Adw.ActionRow(title=_esc(s.display_label()), subtitle=_esc(s.device))
                if s.description.endswith(" (Wi-Fi)"):
                    rm_s = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
                    rm_s.add_css_class("flat")
                    rm_s.connect(
                        "clicked",
                        lambda _b, uri=s.device: (self.toast(network.remove_saved_wifi_scanner(uri)[1]), self.refresh_all()),
                    )
                    row.add_suffix(rm_s)
                self._add_row(self.scanners_group, row)

            self._populate_jobs(js)

        _run_async(_fetch, _apply)

    def refresh_jobs(self) -> None:
        _run_async(printers.list_jobs, self._populate_jobs)  # type: ignore[arg-type]

    def _populate_jobs(self, jobs: list[printers.PrintJob]) -> None:
        self.kpi_jobs.set_label(str(len(jobs)))
        self._clear_rows(self.jobs_group)
        if not jobs:
            self._add_row(self.jobs_group, Adw.ActionRow(title="Print queue is empty"))
            return
        for j in jobs:
            row = Adw.ActionRow(title=_esc(f"{j.job_id} ({j.printer})"), subtitle=_esc(f"Owner: {j.owner} · {j.submitted}"))
            jbox = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
            for lbl, fn in [
                ("Pause", lambda _b, jid=j.job_id: self.toast(printers.hold_job(jid)[1])),
                ("Resume", lambda _b, jid=j.job_id: self.toast(printers.resume_job(jid)[1])),
                ("Retry", lambda _b, jid=j.job_id: self.toast(printers.restart_job(jid)[1])),
            ]:
                jb = Gtk.Button(label=lbl)
                jb.add_css_class("flat")
                jb.connect("clicked", fn)
                jbox.append(jb)
            btn = Gtk.Button(label="Cancel")
            btn.add_css_class("destructive-action")
            btn.connect("clicked", lambda _b, jid=j.job_id: self._cancel_job(jid))
            jbox.append(btn)
            row.add_suffix(jbox)
            self._add_row(self.jobs_group, row)

    def _cancel_job(self, job_id: str) -> None:
        ok, msg = printers.cancel_job(job_id)
        self.toast(msg)
        if ok:
            self.refresh_jobs()

    def _show_shortcuts(self, *_args: object) -> None:
        dlg = Gtk.Dialog(title="Keyboard Shortcuts", transient_for=self, modal=True)
        dlg.set_default_size(430, 410)
        dlg.add_button("Close", Gtk.ResponseType.CLOSE)
        area = dlg.get_content_area()
        area.set_margin_top(14)
        area.set_margin_bottom(14)
        area.set_margin_start(16)
        area.set_margin_end(16)
        grp = Adw.PreferencesGroup(title="Navigation & Actions")
        for key, desc in [
            ("Ctrl + H", "Go to Home"),
            ("Ctrl + P", "Open Print"),
            ("Ctrl + S", "Open Scan Studio"),
            ("Ctrl + Shift + C", "Open Copy"),
            ("Ctrl + W", "Open Workflows"),
            ("Ctrl + T", "Open PDF & OCR Tools"),
            ("Ctrl + D", "Open Status, Queue & Diagnostics"),
            ("Ctrl + R", "Refresh Devices & Status"),
            ("Ctrl + Shift + T", "Print Test Page"),
            ("Ctrl + ?", "Keyboard Shortcuts"),
            ("Ctrl + Q", "Quit"),
        ]:
            row = Adw.ActionRow(title=desc)
            lbl = Gtk.Label(label=key, valign=Gtk.Align.CENTER)
            lbl.add_css_class("ops-machine-pill")
            row.add_suffix(lbl)
            grp.add(row)
        area.append(grp)
        dlg.connect("response", lambda d, _r: d.destroy())
        dlg.present()

    def _show_about(self, *_args: object) -> None:
        win = Adw.AboutWindow(
            transient_for=self,
            application_name=APP_NAME,
            application_icon="openprintscan",
            version=APP_VERSION,
            developer_name=APP_AUTHOR,
            developers=[f"{APP_AUTHOR} (Creator & Maintainer)"],
            copyright=f"© 2026 {APP_AUTHOR}",
            license_type=Gtk.License.MIT_X11,
            comments=APP_DESCRIPTION,
        )
        win.present()


class OpenPrintScanApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = OpenPrintScanWindow(self)
        win.present()


def run() -> int:
    app = OpenPrintScanApp()
    return app.run(None)
