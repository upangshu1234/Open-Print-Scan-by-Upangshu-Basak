"""Crisp 4x-supersampled anti-aliased icons and hero printer illustration (Pillow -> CTkImage).

Made by Upangshu Basak.
Generates paired (light_mode_image, dark_mode_image) CTkImages so icons stay sharp
and contrast-correct in both Light and Dark themes on Windows high-DPI displays.
"""

from __future__ import annotations

import math
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from windows import theme

_SS = 4  # Supersampling factor for crisp anti-aliased strokes


def _draw_icon_canvas(name: str, color: str, size: int) -> Image.Image:
    s = size * _SS
    w = max(2, int(round(s * 0.085)))
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def ln(p1: tuple[float, float], p2: tuple[float, float], sw: int = w) -> None:
        d.line([(p1[0] * s, p1[1] * s), (p2[0] * s, p2[1] * s)], fill=color, width=sw, joint="curve")

    def rrect(x0: float, y0: float, x1: float, y1: float, rad: float = 0.10, fill: str | None = None, outline: str | None = color, sw: int = w) -> None:
        d.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s], radius=rad * s, fill=fill, outline=outline, width=sw)

    def poly(pts: list[tuple[float, float]], closed: bool = False, sw: int = w) -> None:
        coords = [(x * s, y * s) for x, y in pts]
        if closed:
            d.polygon(coords, outline=color, width=sw)
        else:
            d.line(coords, fill=color, width=sw, joint="curve")

    if name == "home":
        poly([(0.16, 0.48), (0.50, 0.18), (0.84, 0.48)])
        poly([(0.24, 0.44), (0.24, 0.82), (0.42, 0.82), (0.42, 0.60), (0.58, 0.60), (0.58, 0.82), (0.76, 0.82), (0.76, 0.44)])
    elif name == "print":
        rrect(0.28, 0.16, 0.72, 0.36, 0.04)
        rrect(0.14, 0.36, 0.86, 0.68, 0.10)
        rrect(0.28, 0.56, 0.72, 0.84, 0.04, fill="#FFFFFF" if color.startswith("#0") else None)
        d.rounded_rectangle([0.28 * s, 0.56 * s, 0.72 * s, 0.84 * s], radius=0.04 * s, outline=color, width=w)
        ln((0.36, 0.66), (0.64, 0.66), max(2, int(w * 0.75)))
        ln((0.36, 0.75), (0.56, 0.75), max(2, int(w * 0.75)))
        d.ellipse([0.70 * s, 0.44 * s, 0.78 * s, 0.52 * s], fill=color)
    elif name == "scan":
        # Four viewfinder corners + horizontal scan bar
        for pts in [
            [(0.18, 0.34), (0.18, 0.18), (0.34, 0.18)],
            [(0.66, 0.18), (0.82, 0.18), (0.82, 0.34)],
            [(0.82, 0.66), (0.82, 0.82), (0.66, 0.82)],
            [(0.34, 0.82), (0.18, 0.82), (0.18, 0.66)],
        ]:
            poly(pts)
        ln((0.16, 0.50), (0.84, 0.50), max(2, int(w * 1.1)))
    elif name == "copy":
        rrect(0.32, 0.16, 0.80, 0.68, 0.09)
        poly([(0.64, 0.84), (0.20, 0.84), (0.20, 0.34)])
    elif name == "idcard":
        rrect(0.12, 0.24, 0.88, 0.76, 0.09)
        d.ellipse([0.23 * s, 0.38 * s, 0.39 * s, 0.54 * s], outline=color, width=w)
        d.arc([0.20 * s, 0.54 * s, 0.42 * s, 0.74 * s], start=180, end=360, fill=color, width=w)
        ln((0.50, 0.42), (0.77, 0.42))
        ln((0.50, 0.54), (0.72, 0.54))
        ln((0.50, 0.65), (0.65, 0.65))
    elif name == "workflow":
        d.ellipse([0.16 * s, 0.22 * s, 0.36 * s, 0.42 * s], outline=color, width=w)
        d.ellipse([0.64 * s, 0.22 * s, 0.84 * s, 0.42 * s], outline=color, width=w)
        d.ellipse([0.40 * s, 0.60 * s, 0.60 * s, 0.80 * s], outline=color, width=w)
        ln((0.36, 0.32), (0.64, 0.32))
        ln((0.28, 0.42), (0.43, 0.62))
        ln((0.72, 0.42), (0.57, 0.62))
    elif name == "tools":
        rrect(0.16, 0.16, 0.45, 0.45, 0.08)
        rrect(0.55, 0.16, 0.84, 0.45, 0.08)
        rrect(0.16, 0.55, 0.45, 0.84, 0.08)
        rrect(0.55, 0.55, 0.84, 0.84, 0.08)
    elif name == "devices":
        rrect(0.14, 0.20, 0.86, 0.64, 0.09)
        ln((0.34, 0.80), (0.66, 0.80))
        ln((0.50, 0.64), (0.50, 0.80))
    elif name == "wifi":
        d.arc([0.12 * s, 0.22 * s, 0.88 * s, 0.98 * s], start=220, end=320, fill=color, width=w)
        d.arc([0.25 * s, 0.36 * s, 0.75 * s, 0.86 * s], start=220, end=320, fill=color, width=w)
        d.arc([0.37 * s, 0.50 * s, 0.63 * s, 0.76 * s], start=220, end=320, fill=color, width=w)
        d.ellipse([0.45 * s, 0.70 * s, 0.55 * s, 0.80 * s], fill=color)
    elif name == "refresh":
        d.arc([0.18 * s, 0.18 * s, 0.82 * s, 0.82 * s], start=35, end=320, fill=color, width=w)
        poly([(0.70, 0.18), (0.83, 0.32), (0.66, 0.38)])
    elif name == "sun":
        d.ellipse([0.34 * s, 0.34 * s, 0.66 * s, 0.66 * s], outline=color, width=w)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            ln((0.5 + 0.26 * math.cos(rad), 0.5 + 0.26 * math.sin(rad)), (0.5 + 0.36 * math.cos(rad), 0.5 + 0.36 * math.sin(rad)))
    elif name == "moon":
        d.ellipse([0.20 * s, 0.18 * s, 0.80 * s, 0.78 * s], fill=color)
        d.ellipse([0.38 * s, 0.10 * s, 0.92 * s, 0.64 * s], fill=(0, 0, 0, 0))
    elif name == "info":
        d.ellipse([0.14 * s, 0.14 * s, 0.86 * s, 0.86 * s], outline=color, width=w)
        d.ellipse([0.46 * s, 0.28 * s, 0.54 * s, 0.36 * s], fill=color)
        ln((0.50, 0.45), (0.50, 0.71))
    elif name == "folder":
        poly([(0.14, 0.28), (0.14, 0.78), (0.86, 0.78), (0.86, 0.36), (0.48, 0.36), (0.40, 0.26), (0.14, 0.26)], closed=True)
    elif name == "file":
        poly([(0.24, 0.14), (0.60, 0.14), (0.78, 0.32), (0.78, 0.86), (0.24, 0.86), (0.24, 0.14)], closed=True)
        poly([(0.60, 0.14), (0.60, 0.32), (0.78, 0.32)])
        ln((0.35, 0.50), (0.66, 0.50))
        ln((0.35, 0.64), (0.60, 0.64))
    elif name == "compress":
        poly([(0.50, 0.16), (0.50, 0.42)])
        poly([(0.38, 0.30), (0.50, 0.42), (0.62, 0.30)])
        poly([(0.50, 0.84), (0.50, 0.58)])
        poly([(0.38, 0.70), (0.50, 0.58), (0.62, 0.70)])
        ln((0.18, 0.50), (0.82, 0.50))
    elif name == "ocr":
        rrect(0.18, 0.16, 0.82, 0.84, 0.08)
        poly([(0.34, 0.66), (0.50, 0.30), (0.66, 0.66)])
        ln((0.40, 0.55), (0.60, 0.55))
    elif name == "archive":
        rrect(0.14, 0.18, 0.86, 0.34, 0.05)
        rrect(0.20, 0.34, 0.80, 0.82, 0.06)
        ln((0.40, 0.52), (0.60, 0.52))
    elif name == "watermark":
        rrect(0.16, 0.16, 0.84, 0.84, 0.08)
        ln((0.26, 0.74), (0.74, 0.26))
        ln((0.26, 0.52), (0.52, 0.26))
    elif name == "lock":
        d.arc([0.31 * s, 0.16 * s, 0.69 * s, 0.56 * s], start=180, end=360, fill=color, width=w)
        ln((0.31, 0.36), (0.31, 0.46))
        ln((0.69, 0.36), (0.69, 0.46))
        rrect(0.20, 0.46, 0.80, 0.84, 0.09)
        d.ellipse([0.45 * s, 0.60 * s, 0.55 * s, 0.70 * s], fill=color)
    elif name == "image":
        rrect(0.14, 0.18, 0.86, 0.82, 0.09)
        d.ellipse([0.27 * s, 0.30 * s, 0.41 * s, 0.44 * s], outline=color, width=w)
        poly([(0.16, 0.72), (0.40, 0.48), (0.58, 0.66), (0.68, 0.56), (0.84, 0.72)])
    elif name == "merge":
        ln((0.24, 0.22), (0.50, 0.50))
        ln((0.76, 0.22), (0.50, 0.50))
        ln((0.50, 0.50), (0.50, 0.82))
        poly([(0.36, 0.68), (0.50, 0.82), (0.64, 0.68)])
    elif name == "split":
        ln((0.50, 0.82), (0.50, 0.50))
        ln((0.50, 0.50), (0.24, 0.22))
        ln((0.50, 0.50), (0.76, 0.22))
        poly([(0.22, 0.38), (0.24, 0.22), (0.40, 0.24)])
        poly([(0.60, 0.24), (0.76, 0.22), (0.78, 0.38)])
    elif name == "book":
        poly([(0.14, 0.24), (0.44, 0.24), (0.50, 0.30), (0.56, 0.24), (0.86, 0.24), (0.86, 0.78), (0.56, 0.78), (0.50, 0.84), (0.44, 0.78), (0.14, 0.78), (0.14, 0.24)], closed=True)
        ln((0.50, 0.30), (0.50, 0.84))
    elif name == "redact":
        rrect(0.16, 0.16, 0.84, 0.84, 0.08)
        d.rectangle([0.28 * s, 0.34 * s, 0.72 * s, 0.48 * s], fill=color)
        ln((0.28, 0.60), (0.66, 0.60))
        ln((0.28, 0.71), (0.56, 0.71))
    elif name == "rotate":
        d.arc([0.20 * s, 0.20 * s, 0.80 * s, 0.80 * s], start=310, end=230, fill=color, width=w)
        poly([(0.62, 0.14), (0.79, 0.24), (0.65, 0.38)])
    elif name == "trim":
        ln((0.28, 0.14), (0.28, 0.72))
        ln((0.28, 0.72), (0.86, 0.72))
        ln((0.14, 0.28), (0.72, 0.28))
        ln((0.72, 0.28), (0.72, 0.86))
    elif name == "plus":
        ln((0.50, 0.20), (0.50, 0.80))
        ln((0.20, 0.50), (0.80, 0.50))
    elif name == "trash":
        ln((0.20, 0.26), (0.80, 0.26))
        rrect(0.38, 0.14, 0.62, 0.26, 0.04)
        poly([(0.26, 0.26), (0.30, 0.84), (0.70, 0.84), (0.74, 0.26)])
        ln((0.43, 0.40), (0.43, 0.70))
        ln((0.57, 0.40), (0.57, 0.70))
    elif name == "check":
        poly([(0.18, 0.52), (0.40, 0.74), (0.82, 0.26)])
    elif name == "warning":
        poly([(0.50, 0.16), (0.86, 0.82), (0.14, 0.82), (0.50, 0.16)], closed=True)
        ln((0.50, 0.42), (0.50, 0.60))
        d.ellipse([0.46 * s, 0.67 * s, 0.54 * s, 0.75 * s], fill=color)
    elif name == "chevron":
        poly([(0.36, 0.24), (0.64, 0.50), (0.36, 0.76)])
    elif name == "brand":
        # Clean layered rounded badge glyph: stacked paper + scan beam
        d.rounded_rectangle([0.20 * s, 0.14 * s, 0.80 * s, 0.86 * s], radius=0.10 * s, outline=color, width=w)
        ln((0.33, 0.34), (0.67, 0.34))
        ln((0.12, 0.52), (0.88, 0.52), max(2, int(w * 1.15)))
        ln((0.33, 0.68), (0.58, 0.68))
    else:
        d.ellipse([0.24 * s, 0.24 * s, 0.76 * s, 0.76 * s], outline=color, width=w)

    return img.resize((size, size), Image.Resampling.LANCZOS)


class IconStore:
    """Caches crisp paired Light/Dark CTkImages to keep memory low and switching instant."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str, str, int], ctk.CTkImage] = {}

    def get(
        self,
        name: str,
        color: tuple[str, str] | str = theme.TEXT_SECONDARY,
        size: int = 18,
    ) -> ctk.CTkImage:
        if isinstance(color, str):
            lc = dc = color
        else:
            lc, dc = color
        key = (name, lc, dc, size)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        light_img = _draw_icon_canvas(name, lc, size)
        dark_img = light_img if lc == dc else _draw_icon_canvas(name, dc, size)
        ctk_img = ctk.CTkImage(light_image=light_img, dark_image=dark_img, size=(size, size))
        self._cache[key] = ctk_img
        return ctk_img

    def hero_machine(self, status: str = "off", width: int = 216, height: int = 148) -> ctk.CTkImage:
        """Render a crisp 4x-supersampled multifunction printer illustration with status LED."""
        palette = {
            "ok": ("#22C55E", "#DCFCE7", "#14532D", "#0F62FE"),
            "warn": ("#F59E0B", "#FEF3C7", "#78350F", "#D97706"),
            "error": ("#EF4444", "#FEE2E2", "#7F1D1D", "#DC2626"),
            "off": ("#94A3B8", "#E2E8F0", "#334155", "#64748B"),
        }
        led, led_glow_l, led_glow_d, lcd_accent = palette.get(status, palette["off"])
        key = ("__hero__", status, led, width * 1000 + height)
        if key in self._cache:
            return self._cache[key]

        def _render(dark: bool) -> Image.Image:
            ss = 3
            W, H = width * ss, height * ss
            im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)

            # Soft floor shadow
            d.ellipse([26 * ss, 124 * ss, (width - 26) * ss, 141 * ss], fill=(0, 0, 0, 75 if dark else 28))

            # Rear vertical paper feed tray
            tray_bg = "#2A3342" if dark else "#E5EBF3"
            tray_edge = "#3E4A5F" if dark else "#CBD5E1"
            d.rounded_rectangle([66 * ss, 10 * ss, 150 * ss, 46 * ss], radius=6 * ss, fill=tray_bg, outline=tray_edge, width=2 * ss)
            # Crisp paper sheet standing inside tray
            d.rounded_rectangle([74 * ss, 15 * ss, 142 * ss, 46 * ss], radius=3 * ss, fill="#F8FAFC", outline="#CBD5E1", width=ss)
            d.line([(84 * ss, 24 * ss), (126 * ss, 24 * ss)], fill="#CBD5E1", width=2 * ss)
            d.line([(84 * ss, 31 * ss), (114 * ss, 31 * ss)], fill="#E2E8F0", width=2 * ss)

            # Flatbed scanner lid / top deck
            lid_fill = "#252D3B" if dark else "#334155"
            lid_hi = "#343F52" if dark else "#475569"
            d.rounded_rectangle([24 * ss, 34 * ss, 192 * ss, 58 * ss], radius=9 * ss, fill=lid_fill, outline=lid_hi, width=2 * ss)
            # Subtle brushed top highlight strip
            d.line([(36 * ss, 39 * ss), (180 * ss, 39 * ss)], fill="#526078" if dark else "#64748B", width=2 * ss)

            # Main chassis body
            body_fill = "#2B3444" if dark else "#FFFFFF"
            body_edge = "#3C485C" if dark else "#CBD5E1"
            d.rounded_rectangle([18 * ss, 52 * ss, 198 * ss, 122 * ss], radius=12 * ss, fill=body_fill, outline=body_edge, width=2 * ss)

            # Recessed dark control panel strip
            panel_fill = "#151A24" if dark else "#1E293B"
            d.rounded_rectangle([32 * ss, 59 * ss, 184 * ss, 84 * ss], radius=6 * ss, fill=panel_fill)

            # Tiny LCD screen with status bar accent
            lcd_bg = "#0B1220" if dark else "#0F172A"
            d.rounded_rectangle([40 * ss, 64 * ss, 94 * ss, 79 * ss], radius=3 * ss, fill=lcd_bg, outline="#334155", width=ss)
            d.rounded_rectangle([44 * ss, 68 * ss, 78 * ss, 75 * ss], radius=2 * ss, fill=lcd_accent)

            # Micro control buttons
            for bx in (106, 120, 134):
                d.ellipse([bx * ss, 69 * ss, (bx + 7) * ss, 76 * ss], fill="#475569")

            # Glowing status LED
            glow = led_glow_d if dark else led_glow_l
            d.ellipse([155 * ss, 63 * ss, 173 * ss, 81 * ss], fill=glow)
            d.ellipse([159 * ss, 67 * ss, 169 * ss, 77 * ss], fill=led)

            # Output paper slot & printed sheet resting in front tray
            slot_bg = "#0F141C" if dark else "#334155"
            d.rounded_rectangle([54 * ss, 92 * ss, 162 * ss, 100 * ss], radius=4 * ss, fill=slot_bg)
            d.rounded_rectangle([62 * ss, 96 * ss, 154 * ss, 127 * ss], radius=3 * ss, fill="#FFFFFF", outline="#CBD5E1", width=ss)
            d.line([(74 * ss, 106 * ss), (140 * ss, 106 * ss)], fill="#CBD5E1", width=2 * ss)
            d.line([(74 * ss, 113 * ss), (128 * ss, 113 * ss)], fill="#E2E8F0", width=2 * ss)
            d.line([(74 * ss, 120 * ss), (112 * ss, 120 * ss)], fill="#E2E8F0", width=2 * ss)

            # Subtle ink tank window on right cheek (Brother InkBenefit hint, clean-room!)
            d.rounded_rectangle([170 * ss, 92 * ss, 188 * ss, 114 * ss], radius=3 * ss, fill="#1E2532" if dark else "#F1F5F9", outline=body_edge, width=ss)
            for idx, col in enumerate(("#0EA5E9", "#EC4899", "#EAB308", "#334155")):
                tx = (173 + idx * 3.5) * ss
                d.rounded_rectangle([tx, 97 * ss, tx + 2.3 * ss, 111 * ss], radius=1 * ss, fill=col)

            return im.resize((width, height), Image.Resampling.LANCZOS)

        img = ctk.CTkImage(light_image=_render(False), dark_image=_render(True), size=(width, height))
        self._cache[key] = img
        return img


def make_badge(
    parent: ctk.CTkBaseClass,
    icons: IconStore,
    icon_name: str,
    cat: tuple[tuple[str, str], tuple[str, str]],
    size: int = 40,
    icon_size: int = 20,
    radius: int = 10,
) -> ctk.CTkFrame:
    bg, fg = cat
    badge = ctk.CTkFrame(parent, width=size, height=size, corner_radius=radius, fg_color=bg)
    badge.pack_propagate(False)
    badge.grid_propagate(False)
    lbl = ctk.CTkLabel(badge, text="", image=icons.get(icon_name, fg, icon_size))
    lbl.place(relx=0.5, rely=0.5, anchor="center")
    return badge
