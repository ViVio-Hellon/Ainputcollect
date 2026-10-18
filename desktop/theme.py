"""文字・色・高解像度の画面（Windows の拡大表示）への対応"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# 色は python-web-tools・ブラウザー版と同じ（上の帯は濃紺、地は淡いグレー、骨格はティール）
BAR = "#153247"
BAR_INK = "#ffffff"
BAR_MUTED = "#c3dbe4"
GROUND = "#f3f6f8"
SURFACE = "#ffffff"
INK = "#17232d"
MUTED = "#5b6d79"
RULE = "#dde5ea"
ACCENT = "#0b6d86"
ACCENT_SOFT = "#e7f2f5"
OK, OK_SOFT = "#1f6b45", "#e3f3ea"
WARN, WARN_SOFT = "#8a4b0b", "#fbefdf"
BAD, BAD_SOFT = "#a3282a", "#fbe7e6"
PARENT = "#eef4f8"

# Windows の文字を先に。後ろは Windows 以外（試験機など）で日本語が出るものを順に
SANS = ("Yu Gothic UI", "Meiryo UI", "Meiryo", "Noto Sans CJK JP", "ipapgothic", "IPAPGothic",
        "WenQuanYi Zen Hei", "TkDefaultFont")
MONO = ("BIZ UDGothic", "MS Gothic", "Noto Sans Mono CJK JP", "ipagothic", "IPAGothic",
        "WenQuanYi Zen Hei Mono", "TkFixedFont")


def set_dpi_awareness() -> None:
    """Windows の拡大表示（125%・150%）で文字がぼやけないようにする。Tk を作る前に呼ぶ。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001 - ぼやけるだけで動く
        pass


def _pick(root: tk.Misc, names: tuple) -> str:
    have = set(tkfont.families(root))
    for name in names:
        if name in have:
            return name
    return names[-1]


class Fonts:
    def __init__(self, root: tk.Misc) -> None:
        sans = _pick(root, SANS)
        mono = _pick(root, MONO)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
            try:
                tkfont.nametofont(name).configure(family=sans, size=10)
            except tk.TclError:
                pass
        self.sans = sans
        self.mono = mono
        self.body = tkfont.Font(root, family=sans, size=10)
        self.small = tkfont.Font(root, family=sans, size=9)
        self.bold = tkfont.Font(root, family=sans, size=10, weight="bold")
        self.title = tkfont.Font(root, family=sans, size=13, weight="bold")
        self.big = tkfont.Font(root, family=sans, size=12, weight="bold")
        self.value = tkfont.Font(root, family=mono, size=11)
        self.mono_font = tkfont.Font(root, family=mono, size=10)
        self.mono_bold = tkfont.Font(root, family=mono, size=10, weight="bold")


def apply(root: tk.Tk) -> Fonts:
    fonts = Fonts(root)
    root.configure(background=GROUND)
    style = ttk.Style(root)
    style.theme_use("vista" if "vista" in style.theme_names() and os.name == "nt" else "clam")
    line = fonts.mono_font.metrics("linespace")
    style.configure(".", font=fonts.body, background=GROUND, foreground=INK)
    style.configure("TFrame", background=GROUND)
    style.configure("Card.TFrame", background=SURFACE, relief="solid", borderwidth=1,
                    bordercolor=RULE, lightcolor=RULE, darkcolor=RULE)
    style.configure("CardInner.TFrame", background=SURFACE, borderwidth=0, relief="flat")
    style.configure("TLabel", background=GROUND, foreground=INK)
    style.configure("Card.TLabel", background=SURFACE)
    style.configure("Muted.TLabel", foreground=MUTED, font=fonts.small)
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED, font=fonts.small)
    style.configure("CardWarn.TLabel", background=SURFACE, foreground=WARN, font=fonts.small)
    style.configure("Title.TLabel", font=fonts.big)
    style.configure("CardTitle.TLabel", background=SURFACE, font=fonts.big)
    style.configure("Bar.TFrame", background=BAR)
    style.configure("Bar.TLabel", background=BAR, foreground=BAR_INK, font=fonts.title)
    style.configure("BarMuted.TLabel", background=BAR, foreground=BAR_MUTED, font=fonts.small)
    style.configure("Chip.TLabel", background="#24475e", foreground=BAR_INK, padding=(8, 2))
    style.configure("ChipMuted.TLabel", background="#24475e", foreground=BAR_MUTED, padding=(8, 2))
    for name, ink, soft in (("Ok", OK, OK_SOFT), ("Warn", WARN, WARN_SOFT), ("Bad", BAD, BAD_SOFT),
                            ("Info", ACCENT, ACCENT_SOFT)):
        style.configure(f"{name}.TLabel", background=soft, foreground=ink, padding=(10, 6))
    style.configure("TButton", padding=(12, 5))
    style.configure("Card.TRadiobutton", background=SURFACE)
    style.configure("Primary.TButton", font=fonts.bold)
    style.configure("Small.TButton", padding=(4, 3))          # カレンダーの ▼・‹ › など
    style.configure("TNotebook", background=GROUND)
    style.configure("TNotebook.Tab", padding=(14, 6))
    style.configure("Treeview", rowheight=line + 8, font=fonts.mono_font, background=SURFACE,
                    fieldbackground=SURFACE)
    style.configure("Treeview.Heading", font=fonts.small)
    style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#ffffff")])
    style.configure("TLabelframe", background=GROUND)
    style.configure("TLabelframe.Label", background=GROUND, font=fonts.bold)
    style.configure("Card.TLabelframe", background=SURFACE)
    style.configure("Card.TLabelframe.Label", background=GROUND, font=fonts.bold)
    return fonts
