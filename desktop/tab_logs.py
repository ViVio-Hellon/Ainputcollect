"""「ログ」タブ ── エラーの一覧・なぜなぜシート・CSV（ViVio-Hellon/vba-daily-report-python-migration と同じ考え方）

何を一覧に出すか・経過をどこまで拾うか・シートの形は `app_core/event_rules.py` が決める。
ログの置き場所が共有だと読むのに時間がかかるので、読むのは裏で動かす。
CSV はダウンロードしない。ログの置き場所の「書き出し」に保存して場所を知らせる。
"""
from __future__ import annotations

import tkinter as tk
from datetime import date, timedelta
from tkinter import messagebox, ttk

from app import actions
from app_core import event_rules as rule
from app_core import ops

from . import theme
from .calendar_picker import DateField
from .widgets import Table

SCOPE_KEYS = list(rule.SCOPE_LABELS)


class LogsTab:
    name = title = "ログ"

    def __init__(self, window) -> None:
        self.window = window
        self.frame = ttk.Frame(window.notebook, padding=12)
        self.rows: list[dict] = []
        self.loaded = False
        self.loading = False

        bar = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        today = date.today()
        span = lambda: (self.start.value(), self.end.value())  # noqa: E731
        ttk.Label(bar, text="期間", style="Card.TLabel").pack(side="left")
        self.start = DateField(bar, window.fonts, value=today - timedelta(days=actions.DEFAULT_DAYS - 1),
                               span=span, title="ログの期間（はじめ）", style="CardInner.TFrame",
                               on_change=lambda d: self.load())
        self.start.pack(side="left", padx=(6, 2))
        ttk.Label(bar, text="〜", style="Card.TLabel").pack(side="left")
        self.end = DateField(bar, window.fonts, value=today, span=span, title="ログの期間（おわり）",
                             style="CardInner.TFrame", on_change=lambda d: self.load())
        self.end.pack(side="left", padx=(2, 12))
        ttk.Label(bar, text="見る範囲", style="Card.TLabel").pack(side="left")
        self.scope = ttk.Combobox(bar, values=[rule.SCOPE_LABELS[k] for k in SCOPE_KEYS], state="readonly", width=18)
        self.scope.current(SCOPE_KEYS.index(rule.DEFAULT_SCOPE))
        self.scope.pack(side="left", padx=(6, 12))
        self.scope.bind("<<ComboboxSelected>>", lambda e: self.load())
        ttk.Label(bar, text="端末", style="Card.TLabel").pack(side="left")
        self.terminal = ttk.Combobox(bar, values=["全部の端末"], state="readonly", width=16)
        self.terminal.current(0)
        self.terminal.pack(side="left", padx=(6, 12))
        self.terminal.bind("<<ComboboxSelected>>", lambda e: self.load())
        self.text = tk.StringVar()
        search = ttk.Entry(bar, textvariable=self.text, width=16)
        search.pack(side="left")
        search.bind("<Return>", lambda e: self.load())
        self.reload_button = ttk.Button(bar, text="読み直す", command=self.load)
        self.reload_button.pack(side="left", padx=8)
        ttk.Button(bar, text="置き場所を開く", command=self.open_folder).pack(side="right")
        ttk.Button(bar, text="CSVに書き出す", command=self.export).pack(side="right", padx=8)

        info = ttk.Frame(self.frame)
        info.pack(fill="x", pady=(8, 0))
        self.where = ttk.Label(info, text="", style="Muted.TLabel")
        self.where.pack(side="left")
        goto = ttk.Frame(info)
        goto.pack(side="right")
        ttk.Label(goto, text="番号で開く").pack(side="left")
        self.goto = tk.StringVar()
        entry = ttk.Entry(goto, textvariable=self.goto, width=18, font=window.fonts.mono_font)
        entry.pack(side="left", padx=6)
        entry.bind("<Return>", lambda e: self.open_sheet(self.goto.get()))
        ttk.Button(goto, text="開く", command=lambda: self.open_sheet(self.goto.get())).pack(side="left")
        self.fallback = ttk.Label(self.frame, text="", style="Warn.TLabel", wraplength=1100, justify="left")
        self.counts = ttk.Label(self.frame, text="", style="Muted.TLabel")
        self.counts.pack(anchor="w", pady=(6, 4))

        self.table = Table(self.frame, height=18, on_open=lambda i: self.open_sheet(self.rows[i]["id"]))
        self.table.set_columns([("日時", 120), ("番号", 140), ("種類", 90), ("端末", 120), ("画面", 100),
                                ("操作", 220), ("何と出た", 460), ("なぜなぜ", 80)])
        for tag, color in (("error", theme.BAD), ("client", theme.BAD), ("warn", theme.WARN),
                           ("refused", theme.WARN), ("info", theme.ACCENT)):
            self.table.tree.tag_configure(tag, foreground=color)
        self.table.pack(fill="both", expand=True)
        ttk.Label(self.frame, text="行をダブルクリック（または Enter）で、なぜなぜシートを開きます。",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

    # -- 読む ------------------------------------------------------------
    def filters(self) -> dict:
        terminal = self.terminal.get()
        start, end = self.start.value(), self.end.value()
        return {"start": start.isoformat() if start else self.start.text(),
                "end": end.isoformat() if end else self.end.text(),
                "scope": SCOPE_KEYS[max(0, self.scope.current())],
                "terminal": "" if terminal == "全部の端末" else terminal, "text": self.text.get().strip()}

    def shown(self) -> None:
        if not self.loaded:
            self.load()

    def dirty(self) -> None:
        self.loaded = False

    def refresh(self, _view) -> None:
        self.update_badge()

    def update_badge(self) -> None:
        def done(count, error) -> None:
            if error is None:
                self.window.set_tab_title(self, f"{self.title} ({count})" if count else self.title)
        from app_core import event_log
        self.window.background.run(lambda: event_log.open_errors(), done)

    def load(self) -> None:
        if self.loading:
            return
        self.loading = True
        self.reload_button.state(["disabled"])
        self.counts.configure(text="読んでいます…")
        filters = self.filters()

        def done(data, error) -> None:
            self.loading = False
            self.reload_button.state(["!disabled"])
            if error is not None:
                self.counts.configure(text="")
                self.window.failed_in_background("ログを読む", error)
                return
            self.paint(data)

        self.window.background.run(lambda: actions.log_list(**filters), done)

    def paint(self, data: dict) -> None:
        self.loaded = True
        self.rows = data["rows"]
        status = data["status"]
        self.where.configure(text=f"ログの置き場所: {status['tool_dir']}（{status['tool']} のフォルダー。"
                                  f"ファイル名も {status['tool']}_ で始まる）")
        if status.get("fallback"):
            self.fallback.configure(text=f"{status['fallback']} ── いまはこの端末の {status['default_dir']} へ"
                                         "書いています。届けば元の先へ戻ります。")
            self.fallback.pack(fill="x", pady=(6, 0), before=self.counts)
        else:
            self.fallback.pack_forget()
        terminals = ["全部の端末", *data["terminals"]]
        keep = self.terminal.get()
        self.terminal.configure(values=terminals)
        self.terminal.set(keep if keep in terminals else "全部の端末")
        self.start.set(date.fromisoformat(data["start"]))
        self.end.set(date.fromisoformat(data["end"]))
        c = data["counts"]
        self.counts.configure(text=f"{data['start']} 〜 {data['end']}: エラー {c['errors']}件 / エラー・警告・断り "
                                   f"{c['problems']}件 / 全部 {c['all']}件 ── {len(self.rows)}件を表示")
        lines, tags = [], []
        for r in self.rows:
            state = r["status_label"] or ("未" if r["kind"] in ("error", "client") else "")
            lines.append((r["at"], r["id"], r["kind_label"] + (" ＋" if r["count"] else ""), r["terminal"],
                          r["screen"], r["label"], r["message"], state))
            tags.append((r["kind"],))
        self.table.set_rows(lines, tags)
        count = data["open_errors"]
        self.window.set_tab_title(self, f"{self.title} ({count})" if count else self.title)

    # -- なぜなぜ・CSV ----------------------------------------------------
    def open_sheet(self, event_id: str) -> None:
        event_id = str(event_id or "").strip().upper()
        if not event_id:
            return

        def done(sheet, error) -> None:
            if error is not None:
                self.window.failed_in_background("なぜなぜシートを開く", error)
                return
            from .sheet import SheetWindow
            SheetWindow(self.window, sheet, saved=self.load)

        screen = self.window.current_screen()
        self.window.background.run(
            lambda: ops.perform("なぜなぜシートを開く", lambda: actions.log_sheet(event_id), screen=screen,
                                input={"id": event_id}, record_ok=False), done)

    def export(self) -> None:
        filters = self.filters()

        def done(result, error) -> None:
            if error is not None:
                self.window.failed_in_background("ログをCSVに書き出す", error)
                return
            path, rows = result
            self.window.say(f"{rows}件をCSVに書き出しました: {path}")
            messagebox.showinfo(self.title, f"{rows}件をCSVに書き出しました。\n{path}", parent=self.window.root)

        screen = self.window.current_screen()
        self.window.background.run(
            lambda: ops.perform("ログをCSVに書き出す", lambda: actions.export_log_csv(**filters), screen=screen,
                                input=filters), done)

    def open_folder(self) -> None:
        ok, folder = self.window.do("ログの置き場所を開く", lambda: actions.open_folder("log"))
        if ok:
            self.window.say(f"開きました: {folder}")
