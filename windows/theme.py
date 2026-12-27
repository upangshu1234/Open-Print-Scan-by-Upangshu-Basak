"""Fluent-inspired Light/Dark design system for OpenPrintScan Windows Edition.

Made by Upangshu Basak.
Every color is a paired (light, dark) tuple so CustomTkinter switches themes cleanly
with zero hardcoded mismatched surfaces.
"""

from __future__ import annotations

import customtkinter as ctk

# ---------- Color Palette (Light, Dark) ----------
BG_CANVAS = ("#F3F5F9", "#0F1218")
BG_SIDEBAR = ("#EAEFF6", "#141820")
BG_TOPBAR = ("#FFFFFF", "#151A23")
BG_CARD = ("#FFFFFF", "#191F29")
BG_CARD_ALT = ("#F8FAFD", "#1F2632")
BG_CARD_HOVER = ("#F1F5FB", "#232B38")
BG_INPUT = ("#F6F8FC", "#12161E")
BG_WELL = ("#EDF1F7", "#121720")

BORDER = ("#DDE3EC", "#28303E")
BORDER_STRONG = ("#C6D0DE", "#364154")
BORDER_ACCENT = ("#8FB4FA", "#3B6BD6")

TEXT = ("#111827", "#F2F5FA")
TEXT_SECONDARY = ("#4F5B6E", "#A1AAB8")
TEXT_MUTED = ("#748094", "#707B8E")

ACCENT = ("#0F62FE", "#3B82F6")
ACCENT_HOVER = ("#0353E9", "#2563EB")
ACCENT_SOFT = ("#E8F0FE", "#1A2942")
ACCENT_TEXT = ("#0B4EDB", "#7CB3FF")
ACCENT_FG = ("#FFFFFF", "#FFFFFF")

BTN_SEC = ("#EEF2F7", "#232A37")
BTN_SEC_HOVER = ("#E2E8F1", "#2C3546")
BTN_SEC_TEXT = ("#1E293B", "#E5EAF2")

# Semantic status colors
SUCCESS_BG = ("#E6F5EC", "#14291E")
SUCCESS_FG = ("#136F40", "#4ADE80")
SUCCESS_DOT = "#22C55E"

WARN_BG = ("#FEF4DC", "#2F2411")
WARN_FG = ("#946200", "#FBBF24")
WARN_DOT = "#F59E0B"

DANGER = ("#C62828", "#DC4A4A")
DANGER_HOVER = ("#A61F1F", "#C53A3A")
DANGER_BG = ("#FDECEC", "#32171A")
DANGER_FG = ("#B42318", "#F87171")
DANGER_DOT = "#EF4444"

INFO_BG = ("#E8F0FE", "#1A2942")
INFO_FG = ("#0F52BA", "#7CB3FF")

NEUTRAL_BG = ("#ECEFF5", "#222935")
NEUTRAL_FG = ("#4B5563", "#9AA4B2")
NEUTRAL_DOT = "#94A3B8"

# Tasteful muted category accents (for icon badges only, never loud button fills)
CAT_BLUE = (("#E7F0FF", "#192A44"), ("#0F62FE", "#6BA3FF"))
CAT_GREEN = (("#E6F6EC", "#152B21"), ("#15803D", "#4ADE80"))
CAT_TEAL = (("#E5F5F5", "#142A2C"), ("#0F766E", "#2DD4BF"))
CAT_AMBER = (("#FEF4DF", "#2D2414"), ("#B45309", "#FBBF24"))
CAT_VIOLET = (("#F1ECFE", "#241D38"), ("#6D28D9", "#A78BFA"))
CAT_SLATE = (("#EDF1F6", "#222936"), ("#475569", "#94A3B8"))
CAT_ROSE = (("#FDECEF", "#31191E"), ("#BE123C", "#FB7185"))

# ---------- Spacing & Radii ----------
SIDEBAR_W = 228
TOPBAR_H = 60
RADIUS_SM = 7
RADIUS_MD = 10
RADIUS_LG = 13
RADIUS_PILL = 999

# ---------- Typography (SF Pro-style clean Regular hierarchy via bundled Inter) ----------
import ctypes
import os
import sys

FONT_FAMILY = "Segoe UI"
FONT_MEDIUM = "Segoe UI"
FONT_SEMIBOLD = "Segoe UI"
MONO_FAMILY = "Consolas"
_FONTS_INITIALIZED = False


def _fonts_dir() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "data", "fonts")


def init_fonts() -> str:
    """Load bundled open-source Inter TTFs privately on Windows and select the cleanest SF-Pro-style font."""
    global FONT_FAMILY, FONT_MEDIUM, FONT_SEMIBOLD, _FONTS_INITIALIZED
    if _FONTS_INITIALIZED:
        return FONT_FAMILY
    _FONTS_INITIALIZED = True

    # Load bundled Inter fonts privately into this process (no admin / system install needed).
    if os.name == "nt":
        fdir = _fonts_dir()
        if os.path.isdir(fdir):
            try:
                gdi = ctypes.windll.gdi32
                gdi.AddFontResourceExW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
                gdi.AddFontResourceExW.restype = ctypes.c_int
                for name in ("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf"):
                    fpath = os.path.join(fdir, name)
                    if os.path.isfile(fpath):
                        gdi.AddFontResourceExW(fpath, 0x10, None)  # FR_PRIVATE
            except Exception:
                pass

    try:
        import tkinter.font as tkfont

        fams = {f.lower(): f for f in tkfont.families()}
    except Exception:
        fams = {}

    if "sf pro text" in fams:
        FONT_FAMILY = FONT_MEDIUM = FONT_SEMIBOLD = fams["sf pro text"]
    elif "inter" in fams:
        FONT_FAMILY = fams["inter"]
        FONT_MEDIUM = fams.get("inter medium", FONT_FAMILY)
        FONT_SEMIBOLD = fams.get("inter semibold", FONT_MEDIUM)
    elif "inter 18pt" in fams:
        FONT_FAMILY = fams["inter 18pt"]
        FONT_MEDIUM = fams.get("inter 18pt medium", FONT_FAMILY)
        FONT_SEMIBOLD = FONT_MEDIUM
    elif "segoe ui variable" in fams:
        FONT_FAMILY = FONT_MEDIUM = FONT_SEMIBOLD = fams["segoe ui variable"]
    else:
        FONT_FAMILY = FONT_MEDIUM = FONT_SEMIBOLD = "Segoe UI"
    return FONT_FAMILY


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    # Map bold requests to crisp SemiBold / Medium when Inter is loaded (SF Pro Regular aesthetic).
    if weight == "bold" and FONT_SEMIBOLD != FONT_FAMILY:
        return ctk.CTkFont(family=FONT_SEMIBOLD, size=size, weight="normal")
    if weight == "medium" and FONT_MEDIUM != FONT_FAMILY:
        return ctk.CTkFont(family=FONT_MEDIUM, size=size, weight="normal")
    if weight == "medium":
        return ctk.CTkFont(family=FONT_FAMILY, size=size, weight="normal")
    return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight)


def mono(size: int = 11) -> ctk.CTkFont:
    return ctk.CTkFont(family=MONO_FAMILY, size=size)


def f_display() -> ctk.CTkFont:
    return font(24, "bold")


def f_title() -> ctk.CTkFont:
    return font(19, "bold")


def f_h2() -> ctk.CTkFont:
    return font(15, "bold")


def f_h3() -> ctk.CTkFont:
    return font(13, "medium")


def f_body() -> ctk.CTkFont:
    return font(13, "normal")


def f_small() -> ctk.CTkFont:
    return font(12, "normal")


def f_caption() -> ctk.CTkFont:
    return font(11, "normal")


def f_section() -> ctk.CTkFont:
    return font(10, "bold")
