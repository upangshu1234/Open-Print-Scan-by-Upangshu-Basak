"""Dedicated per-tool settings panels for OpenPrintScan Windows Edition (PDF & OCR Tools).

Made by Upangshu Basak.
Provides a rich, tailored settings studio for every tool (Shrink PDF, OCR, PDF/A,
Watermark, Encrypt, Images->PDF, Merge, Split, Booklet, True Redact), including
live estimated size readouts, before->after compression summary, and Poppler/Pillow
fallbacks when Ghostscript is not installed.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from tkinter import filedialog
from typing import Callable, Optional

import customtkinter as ctk

from openprintscan.backends import imaging, ocr, pdf_tools, printers
from windows import icons as ic
from windows import theme as t

TOOL_META: dict[str, tuple[str, str, str, tuple[tuple[str, str], tuple[str, str]]]] = {
    "compress": ("Shrink PDF Size", "Choose engine, quality, DPI, grayscale & see estimated size", "compress", t.CAT_BLUE),
    "ocr": ("Make Searchable (OCR)", "Extract text or add a searchable layer via Tesseract", "ocr", t.CAT_GREEN),
    "pdfa": ("Export PDF/A", "Convert to long-term archival PDF/A standard", "archive", t.CAT_TEAL),
    "watermark": ("Watermark PDF", "Customize text, opacity, angle, color, size & pages", "watermark", t.CAT_AMBER),
    "encrypt": ("Encrypt PDF", "Set password, owner password & printing permissions", "lock", t.CAT_VIOLET),
    "img2pdf": ("Images → PDF", "Order photos and configure page size, DPI & quality", "image", t.CAT_SLATE),
    "merge": ("Merge PDFs", "Combine multiple PDFs in custom order", "merge", t.CAT_BLUE),
    "split": ("Split PDF", "Extract a page range or single page cleanly", "split", t.CAT_TEAL),
    "booklet": ("Booklet Spread PDF", "Create saddle-stitch 2-up printable spreads", "book", t.CAT_AMBER),
    "redact": ("True Redact PDF", "Rasterize and permanently erase sensitive regions", "redact", t.CAT_ROSE),
}

_SEG_STYLE = dict(
    height=32,
    corner_radius=t.RADIUS_SM,
    fg_color=("#E6ECF4", "#121720"),
    selected_color=("#FFFFFF", "#2B364A"),
    selected_hover_color=("#FFFFFF", "#334056"),
    unselected_color=("#E6ECF4", "#121720"),
    unselected_hover_color=("#DCE4F0", "#1C2330"),
    text_color=t.TEXT,
)

_MENU_STYLE = dict(
    height=32,
    corner_radius=t.RADIUS_SM,
    fg_color=t.BG_INPUT,
    button_color=t.BTN_SEC,
    button_hover_color=t.BTN_SEC_HOVER,
    text_color=t.TEXT,
    dropdown_fg_color=t.BG_CARD,
    dropdown_text_color=t.TEXT,
)


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _parse_page_set(spec: str) -> Optional[set[int]]:
    txt = (spec or "").strip().lower()
    if not txt or txt == "all":
        return None
    out: set[int] = set()
    for part in txt.split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            a_s, b_s = p.split("-", 1)
            if a_s.strip().isdigit() and b_s.strip().isdigit():
                a, b = int(a_s.strip()), int(b_s.strip())
                for n in range(min(a, b), max(a, b) + 1):
                    out.add(n)
        elif p.isdigit():
            out.add(int(p))
    return out or None


def _reveal_file(path: str) -> None:
    if not path:
        return
    try:
        if os.name == "nt" and os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif os.name == "nt" and os.path.isdir(path):
            os.startfile(path)  # type: ignore[attr-defined]
    except OSError:
        pass


def _open_file(path: str) -> None:
    if path and os.path.exists(path):
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
        except OSError:
            pass


class ToolSettingsView(ctk.CTkFrame):
    """Tailored settings panel for one selected PDF/OCR tool."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        icons: ic.IconStore,
        on_back: Callable[[], None],
        on_run_async: Callable[[Callable[[], object], Callable[[object], None], str], None],
        on_toast: Callable[..., None],
        on_log_activity: Callable[[str, str, str], None],
        on_pick_input: Callable[[], str],
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.icons = icons
        self.on_back = on_back
        self.on_run_async = on_run_async
        self.on_toast = on_toast
        self.on_log_activity = on_log_activity
        self.on_pick_input = on_pick_input

        self.tool_kind: str = ""
        self.input_file: str = ""
        self.input_pages: Optional[int] = None
        self.multi_files: list[str] = []
        self.multi_sel_idx: int = -1

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Top header bar
        self.hdr = ctk.CTkFrame(
            self,
            fg_color=t.BG_CARD,
            border_width=1,
            border_color=t.BORDER,
            corner_radius=t.RADIUS_LG,
        )
        self.hdr.grid(row=0, column=0, sticky="ew", pady=(0, 12))

        self.scroll = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            scrollbar_button_color=t.BORDER_STRONG,
            scrollbar_button_hover_color=t.TEXT_MUTED,
        )
        self.scroll.grid(row=1, column=0, sticky="nsew")
        self.scroll.grid_columnconfigure(0, weight=1)

        self.result_card: Optional[ctk.CTkFrame] = None
        self.out_entry: Optional[ctk.CTkEntry] = None
        self.run_btn: Optional[ctk.CTkButton] = None

    def _card(self, parent: ctk.CTkBaseClass | None = None, alt: bool = False) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent or self.scroll,
            fg_color=t.BG_CARD_ALT if alt else t.BG_CARD,
            border_width=1,
            border_color=t.BORDER,
            corner_radius=t.RADIUS_LG,
        )

    def _clear(self, frame: ctk.CTkBaseClass) -> None:
        for w in frame.winfo_children():
            w.destroy()

    def _default_out(self, suffix: str, ext: str = ".pdf") -> str:
        if self.input_file:
            p = Path(self.input_file)
            return str(p.with_name(f"{p.stem}{suffix}{ext}"))
        return os.path.join(os.path.expanduser("~"), "Documents", f"openprintscan{suffix}{ext}")

    def _add_output_picker(self, default_path: str, file_types: list[tuple[str, str]], def_ext: str = ".pdf") -> None:
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="OUTPUT FILE", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(12, 4))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 14))
        self.out_entry = ctk.CTkEntry(
            row,
            height=34,
            corner_radius=t.RADIUS_SM,
            fg_color=t.BG_INPUT,
            border_color=t.BORDER_STRONG,
            text_color=t.TEXT,
        )
        self.out_entry.insert(0, default_path)
        self.out_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        def _browse() -> None:
            cur = self.out_entry.get().strip() if self.out_entry else default_path
            dst = filedialog.asksaveasfilename(
                defaultextension=def_ext,
                initialdir=os.path.dirname(cur) or None,
                initialfile=os.path.basename(cur),
                filetypes=file_types,
            )
            if dst and self.out_entry:
                self.out_entry.delete(0, "end")
                self.out_entry.insert(0, dst)

        ctk.CTkButton(
            row,
            text="Browse…",
            width=92,
            height=34,
            fg_color=t.BTN_SEC,
            hover_color=t.BTN_SEC_HOVER,
            border_width=1,
            border_color=t.BORDER,
            text_color=t.BTN_SEC_TEXT,
            font=t.f_small(),
            command=_browse,
        ).pack(side="right")

    def _add_run_footer(self, cta_text: str, run_cb: Callable[[], None], hint: str = "") -> None:
        bar = ctk.CTkFrame(self.scroll, fg_color="transparent")
        bar.pack(fill="x", pady=(4, 6))
        if hint:
            ctk.CTkLabel(bar, text=hint, font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").pack(side="left", padx=4)
        self.run_btn = ctk.CTkButton(
            bar,
            text=cta_text,
            height=40,
            width=190,
            corner_radius=t.RADIUS_SM,
            fg_color=t.ACCENT,
            hover_color=t.ACCENT_HOVER,
            text_color=t.ACCENT_FG,
            font=t.font(13, "bold"),
            command=run_cb,
        )
        self.run_btn.pack(side="right")

        self.result_card = self._card(alt=True)
        # Packed on completion

    def _show_result(self, ok: bool, message: str, out_path: str = "", summary_line: str = "") -> None:
        if not self.result_card:
            return
        self._clear(self.result_card)
        self.result_card.configure(border_color=t.SUCCESS_FG if ok else t.DANGER_FG)
        row = ctk.CTkFrame(self.result_card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        ctk.CTkLabel(
            row,
            text="",
            image=self.icons.get("check" if ok else "warning", t.SUCCESS_FG if ok else t.DANGER_FG, 18),
        ).pack(side="left", padx=(0, 10))
        txt_col = ctk.CTkFrame(row, fg_color="transparent")
        txt_col.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            txt_col,
            text=summary_line or ("Completed successfully" if ok else "Action failed"),
            font=t.f_h3(),
            text_color=t.SUCCESS_FG if ok else t.DANGER_FG,
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(txt_col, text=message, font=t.f_caption(), text_color=t.TEXT_SECONDARY, anchor="w", wraplength=540, justify="left").pack(anchor="w")
        if ok and out_path and os.path.exists(out_path):
            ctk.CTkButton(
                row,
                text="Open File",
                width=86,
                height=30,
                fg_color=t.ACCENT,
                hover_color=t.ACCENT_HOVER,
                text_color=t.ACCENT_FG,
                font=t.f_caption(),
                command=lambda p=out_path: _open_file(p),
            ).pack(side="right", padx=(6, 0))
            ctk.CTkButton(
                row,
                text="Show Folder",
                width=92,
                height=30,
                fg_color=t.BTN_SEC,
                hover_color=t.BTN_SEC_HOVER,
                border_width=1,
                border_color=t.BORDER,
                text_color=t.BTN_SEC_TEXT,
                font=t.f_caption(),
                command=lambda p=out_path: _reveal_file(p),
            ).pack(side="right")
        self.result_card.pack(fill="x", pady=(6, 12))

    def _finish_async(self, res: object, out_path: str, label: str, src_bytes: int = 0) -> None:
        if self.run_btn:
            self.run_btn.configure(state="normal")
        ok, msg = res  # type: ignore[misc]
        summary = ""
        if ok:
            self.on_log_activity("pdf", f"{label}: {os.path.basename(out_path)}", out_path)
            if src_bytes > 0 and os.path.isfile(out_path):
                dst_bytes = os.path.getsize(out_path)
                pct = (1.0 - dst_bytes / src_bytes) * 100.0
                summary = f"{_fmt_size(src_bytes)} → {_fmt_size(dst_bytes)} ({pct:+.1f}% change)"
            self._show_result(True, msg, out_path, summary)
            self.on_toast(summary or f"{label} saved!", kind="success", action_label="Show File", action_cb=lambda p=out_path: _reveal_file(p))
        else:
            self._show_result(False, msg)
            self.on_toast(msg, kind="error")

    def open_tool(self, kind: str, input_file: str = "") -> None:
        self.tool_kind = kind
        self.input_file = input_file
        self.input_pages = printers.get_pdf_page_count(input_file) if (input_file and input_file.lower().endswith(".pdf")) else None
        if kind in ("merge", "img2pdf") and input_file and not self.multi_files:
            ext = Path(input_file).suffix.lower()
            if (kind == "merge" and ext == ".pdf") or (kind == "img2pdf" and ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")):
                self.multi_files = [input_file]

        self._render_header()
        self._clear(self.scroll)
        self.result_card = None
        self.out_entry = None
        self.run_btn = None

        builders: dict[str, Callable[[], None]] = {
            "compress": self._build_compress,
            "ocr": self._build_ocr,
            "pdfa": self._build_pdfa,
            "watermark": self._build_watermark,
            "encrypt": self._build_encrypt,
            "img2pdf": self._build_img2pdf,
            "merge": self._build_merge,
            "split": self._build_split,
            "booklet": self._build_booklet,
            "redact": self._build_redact,
        }
        builders[kind]()

    def _render_header(self) -> None:
        self._clear(self.hdr)
        title, sub, ico_name, cat = TOOL_META[self.tool_kind]
        ctk.CTkButton(
            self.hdr,
            text="← All Tools",
            width=96,
            height=32,
            corner_radius=t.RADIUS_SM,
            fg_color=t.BTN_SEC,
            hover_color=t.BTN_SEC_HOVER,
            border_width=1,
            border_color=t.BORDER,
            text_color=t.BTN_SEC_TEXT,
            font=t.f_small(),
            command=self.on_back,
        ).pack(side="left", padx=(14, 12), pady=12)
        ic.make_badge(self.hdr, self.icons, ico_name, cat, size=36, icon_size=18, radius=9).pack(side="left", padx=(0, 10))
        info = ctk.CTkFrame(self.hdr, fg_color="transparent")
        info.pack(side="left", fill="x", expand=True, pady=10)
        ctk.CTkLabel(info, text=title, font=t.f_h2(), text_color=t.TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(info, text=sub, font=t.f_caption(), text_color=t.TEXT_MUTED, anchor="w").pack(anchor="w")

        # Dependency readiness chip
        has_gs = imaging.has_ghostscript()
        has_pop = printers.has_poppler()
        has_ocr = ocr.has_tesseract()
        if self.tool_kind == "ocr":
            ok, label = (has_ocr and has_pop), ("Tesseract + Poppler Ready" if (has_ocr and has_pop) else "Missing OCR/Poppler")
        elif self.tool_kind in ("pdfa", "encrypt"):
            ok, label = has_gs, ("Ghostscript Ready" if has_gs else "Needs Ghostscript")
        elif self.tool_kind in ("compress", "merge", "split"):
            ok = has_gs or has_pop
            label = "Ghostscript Ready" if has_gs else ("Poppler Fallback Ready" if has_pop else "Missing GS/Poppler")
        elif self.tool_kind == "img2pdf":
            ok, label = True, "Pillow Ready"
        else:
            ok, label = has_pop, ("Poppler Ready" if has_pop else "Needs Poppler")
        ctk.CTkLabel(
            self.hdr,
            text=f"  {label}  ",
            corner_radius=t.RADIUS_PILL,
            fg_color=t.SUCCESS_BG if ok else t.WARN_BG,
            text_color=t.SUCCESS_FG if ok else t.WARN_FG,
            font=t.font(10, "bold"),
            padx=10,
            pady=4,
        ).pack(side="right", padx=14)

    def _add_single_input_card(self) -> None:
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="INPUT FILE", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(12, 4))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 12))
        if self.input_file and os.path.isfile(self.input_file):
            sz = _fmt_size(os.path.getsize(self.input_file))
            pg = f" · {self.input_pages} page(s)" if self.input_pages else ""
            ctk.CTkLabel(row, text=os.path.basename(self.input_file), font=t.f_h3(), text_color=t.TEXT).pack(side="left")
            ctk.CTkLabel(row, text=f"  {sz}{pg}", font=t.f_small(), text_color=t.ACCENT_TEXT).pack(side="left", padx=(6, 0))
        else:
            ctk.CTkLabel(row, text="No file selected yet", font=t.f_small(), text_color=t.WARN_FG).pack(side="left")

        def _change() -> None:
            picked = self.on_pick_input()
            if picked:
                self.open_tool(self.tool_kind, picked)

        ctk.CTkButton(
            row,
            text="Change File…" if self.input_file else "Choose File…",
            width=118,
            height=30,
            fg_color=t.BTN_SEC,
            hover_color=t.BTN_SEC_HOVER,
            border_width=1,
            border_color=t.BORDER,
            text_color=t.BTN_SEC_TEXT,
            font=t.f_small(),
            command=_change,
        ).pack(side="right")

    # ---------- 1. SHRINK PDF ----------
    def _build_compress(self) -> None:
        self._add_single_input_card()
        has_gs = imaging.has_ghostscript()
        src_sz = os.path.getsize(self.input_file) if (self.input_file and os.path.isfile(self.input_file)) else 0

        card = self._card()
        card.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(card, text="COMPRESSION SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(10, 6))

        top_row = ctk.CTkFrame(card, fg_color="transparent")
        top_row.pack(fill="x", padx=18, pady=(0, 6))
        top_row.grid_columnconfigure((0, 1), weight=1)
        e_col = ctk.CTkFrame(top_row, fg_color="transparent")
        e_col.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(e_col, text="Engine", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        engine_seg = ctk.CTkSegmentedButton(e_col, values=["Poppler + Pillow", "Ghostscript (Vector)"], command=lambda _v: _update_est(), **_SEG_STYLE)
        engine_seg.set("Ghostscript (Vector)" if has_gs else "Poppler + Pillow")
        engine_seg.pack(fill="x", pady=(3, 0))

        p_col = ctk.CTkFrame(top_row, fg_color="transparent")
        p_col.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(p_col, text="Quality Preset", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        preset_map = {
            "Maximum (72 DPI · Email)": ("screen", 72, 48),
            "Balanced (150 DPI · eBook)": ("ebook", 150, 72),
            "High (200 DPI · Share)": ("printer", 200, 82),
            "Print Master (300 DPI)": ("prepress", 300, 92),
        }
        preset_seg = ctk.CTkOptionMenu(p_col, values=list(preset_map.keys()), **_MENU_STYLE)
        preset_seg.set("Balanced (150 DPI · eBook)")
        preset_seg.pack(fill="x", pady=(3, 0))

        eng_note = ctk.CTkLabel(
            card,
            text="Ghostscript preserves vector text & fonts." if has_gs else "Ghostscript not installed — Poppler + Pillow engine works right now! (Install GS later with Admin: choco install ghostscript -y)",
            font=t.f_caption(),
            text_color=t.TEXT_MUTED if has_gs else t.WARN_FG,
            anchor="w",
            wraplength=680,
            justify="left",
        )
        eng_note.pack(anchor="w", padx=18, pady=(0, 8))

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 8))
        grid.grid_columnconfigure((0, 1), weight=1)

        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        ctk.CTkLabel(c1, text="Image Resolution (DPI)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(c1, values=["72", "96", "120", "150", "200", "300"], command=lambda _v: _update_est(), **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", pady=(3, 0))

        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        q_hdr = ctk.CTkFrame(c2, fg_color="transparent")
        q_hdr.pack(fill="x")
        ctk.CTkLabel(q_hdr, text="JPEG Quality (Poppler engine)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(side="left")
        q_val_lbl = ctk.CTkLabel(q_hdr, text="72%", font=t.font(11, "bold"), text_color=t.ACCENT_TEXT)
        q_val_lbl.pack(side="right")
        q_slider = ctk.CTkSlider(c2, from_=20, to=95, number_of_steps=75, progress_color=t.ACCENT, button_color=t.ACCENT)
        q_slider.set(72)
        q_slider.pack(fill="x", pady=(8, 0))

        gray_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(
            card,
            text="Convert to Grayscale (cuts file size ~35–55% extra for scans)",
            variable=gray_var,
            font=t.f_small(),
            text_color=t.TEXT,
            progress_color=t.ACCENT,
            command=lambda: _update_est(),
        ).pack(anchor="w", padx=18, pady=(0, 8))

        est_box = ctk.CTkFrame(card, corner_radius=t.RADIUS_MD, fg_color=t.BG_WELL, border_width=1, border_color=t.BORDER)
        est_box.pack(fill="x", padx=18, pady=(0, 10))
        est_lbl = ctk.CTkLabel(est_box, text="", font=t.f_small(), text_color=t.TEXT, anchor="w")
        est_lbl.pack(side="left", padx=14, pady=10)
        est_tag = ctk.CTkLabel(est_box, text="", font=t.font(11, "bold"), text_color=t.ACCENT_TEXT)
        est_tag.pack(side="right", padx=14, pady=10)

        def _update_est(*_a: object) -> None:
            q = int(round(q_slider.get()))
            dpi = int(dpi_menu.get() or "150")
            q_val_lbl.configure(text=f"{q}%")
            factor = (q / 100.0) * (dpi / 180.0) * (0.55 if gray_var.get() else 1.0)
            factor = max(0.08, min(0.95, factor))
            if src_sz > 0:
                lo = max(16 * 1024, int(src_sz * factor * 0.6))
                hi = max(lo + 16 * 1024, int(src_sz * min(1.0, factor * 1.15)))
                est_lbl.configure(text=f"Input: {_fmt_size(src_sz)}   →   Estimated output: ~{_fmt_size(lo)} – {_fmt_size(hi)}")
                est_tag.configure(text=f"Target: {dpi} DPI · Q{q}{' · Gray' if gray_var.get() else ''}")
            else:
                est_lbl.configure(text="Pick a PDF to preview estimated compressed size.")
                est_tag.configure(text=f"{dpi} DPI · Q{q}")

        def _on_preset(choice: str) -> None:
            _p, d, q = preset_map[choice]
            dpi_menu.set(str(d))
            q_slider.set(q)
            _update_est()

        preset_seg.configure(command=_on_preset)
        q_slider.configure(command=lambda _v: _update_est())
        _update_est()

        self._add_output_picker(self._default_out("_compressed"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_compressed")
            p_key = preset_map[preset_seg.get()][0]
            dpi = int(dpi_menu.get() or "150")
            q = int(round(q_slider.get()))
            use_gs = engine_seg.get().startswith("Ghostscript")
            gray = gray_var.get()
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            if use_gs:
                fn = lambda: imaging.compress_pdf(self.input_file, out, preset=p_key)
                btxt = f"Compressing with Ghostscript ({p_key})…"
            else:
                fn = lambda: imaging.compress_pdf_raster(self.input_file, out, dpi=dpi, jpeg_quality=q, grayscale=gray)
                btxt = f"Compressing at {dpi} DPI · Q{q}{' · Grayscale' if gray else ''}…"
            self.on_run_async(fn, lambda r: self._finish_async(r, out, "Compressed PDF", src_sz), btxt)

        self._add_run_footer("Compress PDF", _run, hint="Tip: 150 DPI · Q72 gives crisp readable text at a fraction of the size.")

    # ---------- 2. OCR ----------
    def _build_ocr(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="OCR SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))

        langs = ocr.list_languages() or ["eng"]
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)
        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(c1, text="OCR Language", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        lang_menu = ctk.CTkOptionMenu(c1, values=langs, **_MENU_STYLE)
        lang_menu.set("eng" if "eng" in langs else langs[0])
        lang_menu.pack(fill="x", pady=(3, 0))
        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(c2, text="Scan / Render DPI", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(c2, values=["150", "200", "250", "300", "400"], **_MENU_STYLE)
        dpi_menu.set("250")
        dpi_menu.pack(fill="x", pady=(3, 0))

        self._add_output_picker(self._default_out("_searchable"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_searchable")
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: ocr.ocr_pdf_to_searchable_pdf(self.input_file, out, lang=lang_menu.get(), dpi=int(dpi_menu.get())),
                lambda r: self._finish_async(r, out, "Searchable PDF (OCR)"),
                f"Running OCR ({lang_menu.get()} · {dpi_menu.get()} DPI)…",
            )

        self._add_run_footer("Run OCR", _run, hint="Higher DPI (300) improves small-font accuracy.")

    # ---------- 3. PDF/A ----------
    def _build_pdfa(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="ARCHIVAL PDF/A SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))
        ctk.CTkLabel(card, text="Standard", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        std_seg = ctk.CTkSegmentedButton(card, values=["PDF/A-2b (Recommended)"], **_SEG_STYLE)
        std_seg.set("PDF/A-2b (Recommended)")
        std_seg.pack(fill="x", padx=18, pady=(3, 10))
        ctk.CTkLabel(
            card,
            text="Requires Ghostscript (gswin64c.exe). Embeds fonts and standardizes colors for long-term archival compliance.",
            font=t.f_caption(),
            text_color=t.TEXT_MUTED if imaging.has_ghostscript() else t.WARN_FG,
            wraplength=680,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 14))
        self._add_output_picker(self._default_out("_pdfa"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_pdfa")
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: pdf_tools.convert_to_pdfa(self.input_file, out),
                lambda r: self._finish_async(r, out, "Archival PDF/A-2b"),
                "Exporting archival PDF/A-2b…",
            )

        self._add_run_footer("Export PDF/A-2b", _run)

    # ---------- 4. WATERMARK ----------
    def _build_watermark(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="WATERMARK SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))

        ctk.CTkLabel(card, text="Watermark Text", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        wm_entry = ctk.CTkEntry(card, height=34, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT)
        wm_entry.insert(0, "CONFIDENTIAL")
        wm_entry.pack(fill="x", padx=18, pady=(3, 12))

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 12))
        grid.grid_columnconfigure((0, 1), weight=1)

        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        op_h = ctk.CTkFrame(c1, fg_color="transparent")
        op_h.pack(fill="x")
        ctk.CTkLabel(op_h, text="Opacity", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(side="left")
        op_lbl = ctk.CTkLabel(op_h, text="35%", font=t.font(11, "bold"), text_color=t.ACCENT_TEXT)
        op_lbl.pack(side="right")
        op_sl = ctk.CTkSlider(c1, from_=10, to=85, progress_color=t.ACCENT, button_color=t.ACCENT, command=lambda v: op_lbl.configure(text=f"{int(round(v))}%"))
        op_sl.set(35)
        op_sl.pack(fill="x", pady=(6, 0))

        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        sc_h = ctk.CTkFrame(c2, fg_color="transparent")
        sc_h.pack(fill="x")
        ctk.CTkLabel(sc_h, text="Font Scale", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(side="left")
        sc_lbl = ctk.CTkLabel(sc_h, text="100%", font=t.font(11, "bold"), text_color=t.ACCENT_TEXT)
        sc_lbl.pack(side="right")
        sc_sl = ctk.CTkSlider(c2, from_=50, to=160, progress_color=t.ACCENT, button_color=t.ACCENT, command=lambda v: sc_lbl.configure(text=f"{int(round(v))}%"))
        sc_sl.set(100)
        sc_sl.pack(fill="x", pady=(6, 0))

        grid2 = ctk.CTkFrame(card, fg_color="transparent")
        grid2.pack(fill="x", padx=18, pady=(0, 12))
        grid2.grid_columnconfigure((0, 1, 2), weight=1)
        a_col = ctk.CTkFrame(grid2, fg_color="transparent")
        a_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(a_col, text="Angle", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        ang_menu = ctk.CTkOptionMenu(a_col, values=["0", "32", "45", "-30", "90"], **_MENU_STYLE)
        ang_menu.set("32")
        ang_menu.pack(fill="x", pady=(3, 0))
        col_c = ctk.CTkFrame(grid2, fg_color="transparent")
        col_c.grid(row=0, column=1, sticky="ew", padx=6)
        ctk.CTkLabel(col_c, text="Color", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        color_map = {"Red": (192, 28, 40), "Slate": (71, 85, 105), "Blue": (15, 98, 254), "Black": (20, 20, 20)}
        col_menu = ctk.CTkOptionMenu(col_c, values=list(color_map.keys()), **_MENU_STYLE)
        col_menu.set("Red")
        col_menu.pack(fill="x", pady=(3, 0))
        d_col = ctk.CTkFrame(grid2, fg_color="transparent")
        d_col.grid(row=0, column=2, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(d_col, text="Render DPI", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(d_col, values=["100", "150", "200", "300"], **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", pady=(3, 0))

        ctk.CTkLabel(card, text="Pages (blank or 'all' for every page, or e.g. 1-3,5)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        pg_entry = ctk.CTkEntry(card, height=34, corner_radius=t.RADIUS_SM, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="all")
        pg_entry.pack(fill="x", padx=18, pady=(3, 14))

        self._add_output_picker(self._default_out("_watermarked"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            txt = wm_entry.get().strip()
            if not txt:
                self.on_toast("Enter watermark text.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_watermarked")
            op_255 = int((op_sl.get() / 100.0) * 255)
            ang = float(ang_menu.get())
            rgb = color_map[col_menu.get()]
            scale = sc_sl.get() / 100.0
            dpi = int(dpi_menu.get())
            tpages = _parse_page_set(pg_entry.get())
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: imaging.watermark_pdf(self.input_file, out, txt, dpi=dpi, opacity=op_255, angle=ang, color=rgb, font_scale=scale, target_pages=tpages),
                lambda r: self._finish_async(r, out, "Watermarked PDF"),
                f"Stamping '{txt}' watermark…",
            )

        self._add_run_footer("Apply Watermark", _run)

    # ---------- 5. ENCRYPT ----------
    def _build_encrypt(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="SECURITY & PERMISSIONS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))

        ctk.CTkLabel(card, text="User Password (required to open PDF)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        pw1 = ctk.CTkEntry(card, show="•", height=34, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Enter password")
        pw1.pack(fill="x", padx=18, pady=(3, 8))
        ctk.CTkLabel(card, text="Confirm Password", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        pw2 = ctk.CTkEntry(card, show="•", height=34, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Confirm password")
        pw2.pack(fill="x", padx=18, pady=(3, 8))
        ctk.CTkLabel(card, text="Owner Password (optional — defaults to user password)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        pw_owner = ctk.CTkEntry(card, show="•", height=34, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT, placeholder_text="Optional permissions password")
        pw_owner.pack(fill="x", padx=18, pady=(3, 10))

        show_var = ctk.BooleanVar(value=False)
        allow_print = ctk.BooleanVar(value=True)
        row_sw = ctk.CTkFrame(card, fg_color="transparent")
        row_sw.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkSwitch(row_sw, text="Show passwords", variable=show_var, font=t.f_small(), text_color=t.TEXT, progress_color=t.ACCENT, command=lambda: [e.configure(show="" if show_var.get() else "•") for e in (pw1, pw2, pw_owner)]).pack(side="left", padx=(0, 24))
        ctk.CTkSwitch(row_sw, text="Allow printing", variable=allow_print, font=t.f_small(), text_color=t.TEXT, progress_color=t.ACCENT).pack(side="left")

        self._add_output_picker(self._default_out("_protected"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            a, b = pw1.get(), pw2.get()
            if not a:
                self.on_toast("Enter a password to protect the PDF.", kind="warn")
                return
            if a != b:
                self.on_toast("Passwords do not match.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_protected")
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: pdf_tools.encrypt_pdf(self.input_file, out, a, owner_password=pw_owner.get(), allow_print=allow_print.get()),
                lambda r: self._finish_async(r, out, "Encrypted PDF"),
                "Encrypting PDF (128-bit)…",
            )

        self._add_run_footer("Encrypt PDF", _run, hint="Requires Ghostscript (gswin64c.exe).")

    # ---------- 6 & 7. MULTI-FILE LIST HELPER ----------
    def _add_multi_file_card(self, label: str, file_types: list[tuple[str, str]]) -> None:
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(12, 6))
        ctk.CTkLabel(hdr, text=label, font=t.f_section(), text_color=t.TEXT_MUTED).pack(side="left")
        total_lbl = ctk.CTkLabel(hdr, text="", font=t.f_caption(), text_color=t.ACCENT_TEXT)
        total_lbl.pack(side="left", padx=(10, 0))
        box = ctk.CTkFrame(card, fg_color=t.BG_WELL, corner_radius=t.RADIUS_MD, border_width=1, border_color=t.BORDER)
        box.pack(fill="x", padx=18, pady=(0, 8))

        def _refresh() -> None:
            self._clear(box)
            if not self.multi_files:
                ctk.CTkLabel(box, text="No files added yet. Click Add Files… below.", font=t.f_small(), text_color=t.TEXT_MUTED).pack(padx=14, pady=14)
                total_lbl.configure(text="")
                return
            tot = 0
            for idx, p in enumerate(self.multi_files):
                sz = os.path.getsize(p) if os.path.isfile(p) else 0
                tot += sz
                sel = idx == self.multi_sel_idx
                r = ctk.CTkFrame(box, fg_color=t.ACCENT_SOFT if sel else "transparent", corner_radius=6)
                r.pack(fill="x", padx=6, pady=2)
                ctk.CTkLabel(r, text=f"{idx + 1}. {os.path.basename(p)}", font=t.f_small(), text_color=t.ACCENT_TEXT if sel else t.TEXT, anchor="w").pack(side="left", padx=8, pady=5)
                ctk.CTkLabel(r, text=_fmt_size(sz), font=t.f_caption(), text_color=t.TEXT_MUTED).pack(side="right", padx=8)
                r.bind("<Button-1>", lambda _e, i=idx: (setattr(self, "multi_sel_idx", i), _refresh()))
            total_lbl.configure(text=f"{len(self.multi_files)} file(s) · {_fmt_size(tot)}")

        def _add() -> None:
            picked = filedialog.askopenfilenames(title="Select Files", filetypes=file_types)
            if picked:
                self.multi_files.extend(picked)
                self.multi_sel_idx = len(self.multi_files) - 1
                _refresh()

        def _move(d: int) -> None:
            i, j = self.multi_sel_idx, self.multi_sel_idx + d
            if 0 <= i < len(self.multi_files) and 0 <= j < len(self.multi_files):
                self.multi_files[i], self.multi_files[j] = self.multi_files[j], self.multi_files[i]
                self.multi_sel_idx = j
                _refresh()

        def _rm() -> None:
            if 0 <= self.multi_sel_idx < len(self.multi_files):
                self.multi_files.pop(self.multi_sel_idx)
                self.multi_sel_idx = min(self.multi_sel_idx, len(self.multi_files) - 1)
                _refresh()

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkButton(btns, text="+ Add Files…", width=110, height=30, fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color=t.ACCENT_FG, font=t.f_caption(), command=_add).pack(side="left", padx=(0, 6))
        ctk.CTkButton(btns, text="↑", width=34, height=30, fg_color=t.BTN_SEC, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: _move(-1)).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="↓", width=34, height=30, fg_color=t.BTN_SEC, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, command=lambda: _move(1)).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="Remove", width=72, height=30, fg_color=t.DANGER_BG, text_color=t.DANGER_FG, font=t.f_caption(), command=_rm).pack(side="left", padx=6)
        ctk.CTkButton(btns, text="Clear", width=62, height=30, fg_color="transparent", text_color=t.TEXT_MUTED, font=t.f_caption(), command=lambda: (self.multi_files.clear(), setattr(self, "multi_sel_idx", -1), _refresh())).pack(side="right")
        _refresh()

    # ---------- 6. IMAGES -> PDF ----------
    def _build_img2pdf(self) -> None:
        self._add_multi_file_card("IMAGES ORDER", [("Images", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp")])
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="PDF EXPORT SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 12))
        grid.grid_columnconfigure((0, 1), weight=1)
        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(c1, text="Resolution (DPI)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(c1, values=["100", "150", "200", "300"], **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", pady=(3, 0))
        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(c2, text="Color", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        col_seg = ctk.CTkSegmentedButton(c2, values=["Color", "Grayscale"], **_SEG_STYLE)
        col_seg.set("Color")
        col_seg.pack(fill="x", pady=(3, 0))
        self._add_output_picker(self._default_out("_images"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.multi_files:
                self.on_toast("Add at least one image first.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_images")
            dpi = int(dpi_menu.get())
            gray = col_seg.get() == "Grayscale"
            files = list(self.multi_files)
            if self.run_btn:
                self.run_btn.configure(state="disabled")

            def _work() -> tuple[bool, str]:
                if not gray:
                    return imaging.images_to_pdf(files, out, dpi=dpi)
                import tempfile
                from PIL import Image

                with tempfile.TemporaryDirectory(prefix="ops_i2p_") as tmp:
                    conv = []
                    for i, fp in enumerate(files):
                        dst = os.path.join(tmp, f"g_{i:04d}.png")
                        with Image.open(fp) as im:
                            im.convert("L").save(dst)
                        conv.append(dst)
                    return imaging.images_to_pdf(conv, out, dpi=dpi)

            self.on_run_async(_work, lambda r: self._finish_async(r, out, "Images → PDF"), f"Creating PDF from {len(files)} image(s)…")

        self._add_run_footer("Create PDF", _run)

    # ---------- 7. MERGE PDFS ----------
    def _build_merge(self) -> None:
        self._add_multi_file_card("PDFs TO MERGE (TOP TO BOTTOM)", [("PDF files", "*.pdf")])
        has_gs = imaging.has_ghostscript()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="MERGE SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))
        eng = ctk.CTkSegmentedButton(card, values=["Poppler + Pillow (No GS)", "Ghostscript (Vector)"], **_SEG_STYLE)
        eng.set("Ghostscript (Vector)" if has_gs else "Poppler + Pillow (No GS)")
        eng.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(card, text="Fallback DPI (Poppler engine)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        dpi_menu = ctk.CTkOptionMenu(card, values=["120", "150", "200", "300"], **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", padx=18, pady=(3, 14))
        self._add_output_picker(self._default_out("_merged"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if len(self.multi_files) < 2:
                self.on_toast("Add at least two PDF files to merge.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_merged")
            files = list(self.multi_files)
            use_gs = eng.get().startswith("Ghostscript")
            dpi = int(dpi_menu.get())
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            fn = (lambda: imaging.merge_pdfs(files, out)) if use_gs else (lambda: imaging.merge_pdfs_raster(files, out, dpi=dpi))
            self.on_run_async(fn, lambda r: self._finish_async(r, out, "Merged PDF"), f"Merging {len(files)} PDF(s)…")

        self._add_run_footer("Merge PDFs", _run)

    # ---------- 8. SPLIT PDF ----------
    def _build_split(self) -> None:
        self._add_single_input_card()
        has_gs = imaging.has_ghostscript()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="SPLIT SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))
        eng = ctk.CTkSegmentedButton(card, values=["Poppler + Pillow (No GS)", "Ghostscript (Vector)"], **_SEG_STYLE)
        eng.set("Ghostscript (Vector)" if has_gs else "Poppler + Pillow (No GS)")
        eng.pack(fill="x", padx=18, pady=(0, 12))
        pg_hint = f" (1–{self.input_pages})" if self.input_pages else ""
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 14))
        grid.grid_columnconfigure((0, 1, 2), weight=1)
        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(c1, text=f"From Page{pg_hint}", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        fp_e = ctk.CTkEntry(c1, height=32, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT)
        fp_e.insert(0, "1")
        fp_e.pack(fill="x", pady=(3, 0))
        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=6)
        ctk.CTkLabel(c2, text="To Page", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        lp_e = ctk.CTkEntry(c2, height=32, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT)
        lp_e.insert(0, str(self.input_pages or 1))
        lp_e.pack(fill="x", pady=(3, 0))
        c3 = ctk.CTkFrame(grid, fg_color="transparent")
        c3.grid(row=0, column=2, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(c3, text="DPI (Poppler)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(c3, values=["120", "150", "200", "300"], **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", pady=(3, 0))
        self._add_output_picker(self._default_out("_split"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            try:
                fp = max(1, int(fp_e.get().strip()))
                lp = max(fp, int(lp_e.get().strip()))
            except ValueError:
                self.on_toast("Enter valid integer page numbers.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out(f"_p{fp}-{lp}")
            use_gs = eng.get().startswith("Ghostscript")
            dpi = int(dpi_menu.get())
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            fn = (lambda: imaging.split_pdf(self.input_file, out, fp, lp)) if use_gs else (lambda: imaging.split_pdf_raster(self.input_file, out, fp, lp, dpi=dpi))
            self.on_run_async(fn, lambda r: self._finish_async(r, out, f"Split PDF ({fp}-{lp})"), f"Extracting pages {fp}–{lp}…")

        self._add_run_footer("Extract Pages", _run)

    # ---------- 9. BOOKLET ----------
    def _build_booklet(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="BOOKLET SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 8))
        ctk.CTkLabel(card, text="Render Resolution (DPI)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        dpi_menu = ctk.CTkOptionMenu(card, values=["120", "150", "200", "300"], **_MENU_STYLE)
        dpi_menu.set("150")
        dpi_menu.pack(fill="x", padx=18, pady=(3, 14))
        self._add_output_picker(self._default_out("_booklet"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_booklet")
            dpi = int(dpi_menu.get())
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: pdf_tools.make_booklet_pdf(self.input_file, out, dpi=dpi),
                lambda r: self._finish_async(r, out, "Booklet PDF"),
                f"Creating saddle-stitch booklet ({dpi} DPI)…",
            )

        self._add_run_footer("Build Booklet", _run, hint="Arranges pages 2-up with a subtle center fold guideline.")

    # ---------- 10. TRUE REDACT ----------
    def _build_redact(self) -> None:
        self._add_single_input_card()
        card = self._card()
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(card, text="TRUE REDACTION SETTINGS", font=t.f_section(), text_color=t.TEXT_MUTED).pack(anchor="w", padx=18, pady=(14, 6))
        ctk.CTkLabel(
            card,
            text="Rasterizes pages and permanently blacks out selected areas — destroying both visible pixels and hidden searchable text.",
            font=t.f_caption(),
            text_color=t.WARN_FG,
            wraplength=680,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 10))

        presets = ctk.CTkFrame(card, fg_color="transparent")
        presets.pack(fill="x", padx=18, pady=(0, 8))
        for lbl, val in [("Top Header", "0.0,0.0,1.0,0.12"), ("Bottom Footer", "0.0,0.88,1.0,1.0"), ("Upper Band", "0.08,0.12,0.92,0.24")]:
            ctk.CTkButton(presets, text=lbl, height=28, width=108, fg_color=t.BTN_SEC, border_width=1, border_color=t.BORDER, text_color=t.BTN_SEC_TEXT, font=t.f_caption(), command=lambda v=val: (box_txt.delete("1.0", "end"), box_txt.insert("1.0", v))).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(card, text="Redaction Boxes — one per line as x0,y0,x1,y1 (0.0 to 1.0)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w", padx=18)
        box_txt = ctk.CTkTextbox(card, height=74, fg_color=t.BG_INPUT, border_width=1, border_color=t.BORDER_STRONG, text_color=t.TEXT, font=t.mono(12))
        box_txt.insert("1.0", "0.08,0.12,0.92,0.24")
        box_txt.pack(fill="x", padx=18, pady=(3, 10))

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)
        c1 = ctk.CTkFrame(grid, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(c1, text="Target Page (0 = All pages)", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        tp_e = ctk.CTkEntry(c1, height=32, fg_color=t.BG_INPUT, border_color=t.BORDER_STRONG, text_color=t.TEXT)
        tp_e.insert(0, "0")
        tp_e.pack(fill="x", pady=(3, 0))
        c2 = ctk.CTkFrame(grid, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(c2, text="Render DPI", font=t.f_caption(), text_color=t.TEXT_SECONDARY).pack(anchor="w")
        dpi_menu = ctk.CTkOptionMenu(c2, values=["150", "180", "250", "300"], **_MENU_STYLE)
        dpi_menu.set("180")
        dpi_menu.pack(fill="x", pady=(3, 0))

        self._add_output_picker(self._default_out("_redacted"), [("PDF files", "*.pdf")])

        def _run() -> None:
            if not self.input_file:
                self.on_toast("Choose an input PDF first.", kind="warn")
                return
            regions: list[tuple[float, float, float, float]] = []
            for line in box_txt.get("1.0", "end").splitlines():
                ln = line.strip()
                if not ln:
                    continue
                try:
                    parts = tuple(float(x.strip()) for x in ln.split(","))
                    if len(parts) != 4:
                        raise ValueError("need 4")
                    regions.append(parts)  # type: ignore[arg-type]
                except ValueError:
                    self.on_toast(f"Invalid redaction box: '{ln}' (need x0,y0,x1,y1).", kind="warn")
                    return
            if not regions:
                self.on_toast("Enter at least one redaction box.", kind="warn")
                return
            try:
                tpage = max(0, int(tp_e.get().strip() or "0"))
            except ValueError:
                tpage = 0
            out = self.out_entry.get().strip() if self.out_entry else self._default_out("_redacted")
            dpi = int(dpi_menu.get())
            if self.run_btn:
                self.run_btn.configure(state="disabled")
            self.on_run_async(
                lambda: pdf_tools.redact_pdf_regions(self.input_file, out, regions, target_page=tpage, dpi=dpi),
                lambda r: self._finish_async(r, out, "Redacted PDF"),
                "Redacting PDF permanently…",
            )

        self._add_run_footer("Permanently Redact", _run)
