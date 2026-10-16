"""「印刷…」の小窓 ── 何を印刷するかを選ぶ"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from app import actions

from . import theme
from .widgets import center_over


class PrintDialog:
    def __init__(self, window, title: str, *, has_selection: bool, on_print: Callable[[str], None]) -> None:
        top = self.top = tk.Toplevel(window.root)
        top.title(f"{title}を印刷")
        top.transient(window.root)
        top.configure(background=theme.SURFACE, padx=20, pady=16)
        tk.Label(top, text=f"{title}を印刷", font=window.fonts.big, background=theme.SURFACE).pack(anchor="w")
        tk.Label(top, text="印刷の窓（プリンターを選ぶ・仕上がりを見る）が開きます。", background=theme.SURFACE,
                 foreground=theme.MUTED).pack(anchor="w", pady=(2, 10))
        self.mode = tk.StringVar(value="detail_one" if has_selection else "list")
        for key, label in actions.PRINT_MODES.items():
            button = ttk.Radiobutton(top, text=label, value=key, variable=self.mode, style="Card.TRadiobutton")
            button.pack(anchor="w", pady=2)
            if key == "detail_one" and not has_selection:
                button.state(["disabled"])
        row = tk.Frame(top, background=theme.SURFACE)
        row.pack(fill="x", pady=(14, 0))

        def go() -> None:
            mode = self.mode.get()
            top.destroy()
            on_print(mode)

        ttk.Button(row, text="印刷する", style="Primary.TButton", command=go).pack(side="right")
        ttk.Button(row, text="やめる", command=top.destroy).pack(side="right", padx=8)
        top.bind("<Return>", lambda e: go())
        top.bind("<Escape>", lambda e: top.destroy())
        center_over(top, window.root)
