"""なぜなぜシートの窓 ── 記録から言えること（上）と、人が書くこと（下）"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from app import actions
from app_core import event_rules as rule

from . import theme
from .widgets import ScrollFrame


class SheetWindow:
    def __init__(self, window, sheet: dict, *, saved: Callable[[], None]) -> None:
        self.window = window
        self.sheet = sheet
        self.saved = saved
        fonts = window.fonts
        top = self.top = tk.Toplevel(window.root)
        top.title(f"なぜなぜシート {sheet['id']}")
        top.geometry("980x760")
        scroll = ScrollFrame(top, background=theme.SURFACE)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        pad = {"padx": 18}

        tk.Label(body, text=f"なぜなぜシート  {sheet['id']}", font=fonts.title, background=theme.SURFACE) \
            .pack(anchor="w", pady=(14, 6), **pad)
        for title, items in (("起きたこと", sheet["facts"]),
                             ("直接の原因", sheet["cause"] or [{"label": "記録", "value": "例外はありません（断り・警告・記録）"}]),
                             ("そのときの状態", sheet["state"])):
            self._kv(body, title, items)
        self._head(body, "それまでの経過（同じ窓の前30分・後5分。起動・終了・取込の結果も並びます）")
        for step in sheet["steps"]:
            color = theme.BAD if step["is_target"] else (theme.ACCENT if step["kind"] == "info" else theme.INK)
            tk.Label(body, text=step["text"], font=fonts.mono_bold if step["is_target"] else fonts.mono_font,
                     foreground=color, background=theme.SURFACE, anchor="w", justify="left",
                     wraplength=900).pack(anchor="w", **pad)
        if sheet["input"]:
            self._kv(body, "送った中身", [{"label": k, "value": v} for k, v in sheet["input"].items()])
        if sheet["crumbs"]:
            self._head(body, "その前にしたこと")
            for crumb in sheet["crumbs"]:
                tk.Label(body, text=crumb, font=fonts.mono_font, background=theme.SURFACE, anchor="w") \
                    .pack(anchor="w", **pad)
        if sheet["trace"]:
            self._head(body, "トレースバック（開発者向け）")
            trace = tk.Text(body, height=8, wrap="none", font=fonts.mono_font, background=theme.GROUND)
            trace.insert("1.0", sheet["trace"])
            trace.configure(state="disabled")
            trace.pack(fill="x", **pad)

        self._head(body, "なぜなぜ（人が書く）")
        if sheet["hint"]:
            tk.Label(body, text=f"手がかり（記録から）: {sheet['hint']}", foreground=theme.MUTED,
                     background=theme.SURFACE, wraplength=900, justify="left").pack(anchor="w", **pad)
        analysis = sheet["analysis"]
        self.whys: list[tk.Text] = []
        for i in range(rule.WHY_COUNT):
            text = "なぜ1 ── なぜそれが起きたか" if i == 0 else f"なぜ{i + 1} ── なぜ{i}の答えは、なぜそうなったか"
            tk.Label(body, text=text, font=fonts.bold, background=theme.SURFACE).pack(anchor="w", pady=(8, 2), **pad)
            box = tk.Text(body, height=2, wrap="word", font=fonts.body)
            box.insert("1.0", (analysis["whys"] + [""] * rule.WHY_COUNT)[i])
            box.pack(fill="x", **pad)
            self.whys.append(box)
        tk.Label(body, text="対策", font=fonts.bold, background=theme.SURFACE).pack(anchor="w", pady=(8, 2), **pad)
        self.measure = tk.Text(body, height=2, wrap="word", font=fonts.body)
        self.measure.insert("1.0", analysis["measure"])
        self.measure.pack(fill="x", **pad)

        row = tk.Frame(body, background=theme.SURFACE)
        row.pack(fill="x", pady=(10, 18), **pad)
        tk.Label(row, text="状態", background=theme.SURFACE).pack(side="left")
        keys = list(rule.STATUS_LABELS)
        self.status = ttk.Combobox(row, values=[rule.STATUS_LABELS[k] for k in keys], state="readonly", width=8)
        self.status.current(keys.index(analysis["status"]) if analysis["status"] in keys else 0)
        self.status.pack(side="left", padx=(6, 14))
        tk.Label(row, text="書いた人", background=theme.SURFACE).pack(side="left")
        self.by = tk.StringVar(value=analysis["by"])
        ttk.Entry(row, textvariable=self.by, width=16).pack(side="left", padx=(6, 14))
        ttk.Button(row, text="残す", style="Primary.TButton", command=self.save).pack(side="left")
        ttk.Button(row, text="閉じる", command=top.destroy).pack(side="right")
        ttk.Button(row, text="印刷", command=self.print).pack(side="right", padx=8)
        saved_text = (f"前に残したもの: {analysis['at'].replace('T', ' ')}（{analysis['terminal']}）"
                      if analysis["at"] else "まだ書いていません")
        self.saved_label = tk.Label(row, text=saved_text, foreground=theme.MUTED, background=theme.SURFACE)
        self.saved_label.pack(side="left", padx=12)

    def print(self) -> None:
        event_id = self.sheet["id"]
        ok, path = self.window.do(f"なぜなぜシートを印刷（{event_id}）", lambda: actions.print_sheet(event_id),
                                  input={"id": event_id})
        if ok:
            self.window.say(f"印刷の窓を開きました: {path}")

    def _head(self, body: tk.Misc, text: str) -> None:
        tk.Label(body, text=text, font=self.window.fonts.bold, foreground=theme.MUTED, background=theme.SURFACE) \
            .pack(anchor="w", padx=18, pady=(14, 4))

    def _kv(self, body: tk.Misc, title: str, items: list) -> None:
        self._head(body, title)
        grid = tk.Frame(body, background=theme.SURFACE)
        grid.pack(fill="x", padx=18)
        for i, item in enumerate(items):
            tk.Label(grid, text=item["label"], foreground=theme.MUTED, background=theme.SURFACE) \
                .grid(row=i, column=0, sticky="nw", padx=(0, 14))
            tk.Label(grid, text=item["value"], background=theme.SURFACE, wraplength=760, justify="left") \
                .grid(row=i, column=1, sticky="nw")

    def save(self) -> None:
        keys = list(rule.STATUS_LABELS)
        body = {"whys": [w.get("1.0", "end").strip() for w in self.whys],
                "measure": self.measure.get("1.0", "end").strip(),
                "status": keys[max(0, self.status.current())], "by": self.by.get().strip()}
        event_id = self.sheet["id"]
        ok, sheet = self.window.do(f"なぜなぜを残す（{event_id}）", lambda: actions.save_analysis(event_id, body),
                                   input={"id": event_id, "status": body["status"]})
        if not ok:
            return
        a = sheet["analysis"]
        self.saved_label.configure(text=f"残しました: {a['at'].replace('T', ' ')}（{a['status_label']}）")
        messagebox.showinfo("なぜなぜシート", f"{event_id} のなぜなぜを残しました", parent=self.top)
        self.saved()
