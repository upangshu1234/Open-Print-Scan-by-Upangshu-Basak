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

# ---------- Typography ----------
FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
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
    return font(13, "bold")


def f_body() -> ctk.CTkFont:
    return font(13, "normal")


def f_small() -> ctk.CTkFont:
    return font(12, "normal")


def f_caption() -> ctk.CTkFont:
    return font(11, "normal")


def f_section() -> ctk.CTkFont:
    return font(10, "bold")
