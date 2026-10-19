"""「ロット履歴」タブ ── ロットNOで全部の日から探す（VBA: 摘出シート）"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from app import actions
from app_core.text_input import to_narrow_alnum

from . import theme
from .widgets import WideTable


class LotTab:
    name = title = "ロット履歴"

    def __init__(self, window) -> None:
        self.window = window
        self.shown_no = ""
        self.terminal = ""        # 描いたときの端末IDの絞り込み
        self.frame = ttk.Frame(window.notebook, padding=12)
        bar = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="ロットNO", style="Card.TLabel", font=window.fonts.bold).pack(side="left")
        self.no = tk.StringVar()
        self.entry = ttk.Entry(bar, textvariable=self.no, width=14, font=window.fonts.mono_font)
        self.entry.pack(side="left", padx=8)
        self.entry.bind("<Return>", lambda e: self.search())
        self.entry.bind("<KeyRelease>", self._narrow)
        ttk.Button(bar, text="探す", style="Primary.TButton", command=self.search).pack(side="left")
        self.summary = ttk.Label(bar, text="", style="CardMuted.TLabel")
        self.summary.pack(side="left", padx=12)
        ttk.Button(bar, text="保存先を開く", command=self.open_folder).pack(side="right")
        self.csv = ttk.Button(bar, text="CSVに保存", command=self.export)
        self.csv.pack(side="right", padx=8)
        self.csv.state(["disabled"])
        self.print_button = ttk.Button(bar, text="印刷", command=self.print)
        self.print_button.pack(side="right")
        self.print_button.state(["disabled"])

        self.empty = ttk.Label(self.frame, style="Info.TLabel", anchor="center", wraplength=900,
                               text="ロットNOを入れて「探す」を押すと、取り込んだ期間の全部の日から、登録・キャンセル・"
                                    "2梱包目以降の行を新しい順に並べます。")
        self.empty.pack(fill="x", pady=12, ipady=16)
        from app.models import columns as C
        from app.services.lot_history import HISTORY_COLUMNS
        keep = [HISTORY_COLUMNS.index(c) for c in (1, C.COL_KUBUN, C.COL_LOT, C.COL_DATE, C.COL_TIME)]
        self.table = WideTable(self.frame, keep=keep, height=18)   # SEQ・区分・ロットNO・日時 ＋ 12列ずつ
        self.table.tree.tag_configure("parent", font=window.fonts.mono_bold, background=theme.PARENT)
        self.table.tree.tag_configure("odd", background="#f7fafc")

    def _narrow(self, _event=None) -> None:
        value = to_narrow_alnum(self.no.get())
        if value != self.no.get():
            self.no.set(value)
            self.entry.icursor("end")

    def refresh(self, _view) -> None:
        if self.shown_no:
            self.search(self.shown_no, quiet=True)

    def search(self, value: str = "", *, quiet: bool = False) -> None:
        value = to_narrow_alnum(value or self.no.get())
        terminal = self.window.terminal
        ok, history = self.window.do(f"ロット履歴を探す（{value or '空'}）", lambda: actions.lot(value, terminal),
                                     input={"no": value, "terminal": terminal}, quiet_refusal=quiet,
                                     record_ok=not quiet)
        if not ok:
            return
        data = history.to_json()
        self.shown_no = data["keyword"]
        self.terminal = terminal
        self.no.set(data["keyword"])
        for widget in (self.csv, self.print_button):
            widget.state(["!disabled"] if data["count"] else ["disabled"])
        if not data["count"]:
            self.table.pack_forget()
            self.summary.configure(text="")
            span = self.window.view.span_label if self.window.view and self.window.view.loaded else "取り込んだ期間"
            if terminal and data["all_blocks"]:
                self.empty.configure(text=f"{data['keyword']} は{self.window.terminal_text(terminal)} では見つかりません"
                                          f"（全部の端末なら 登録 {data['all_blocks']}回）。上の「端末ID」で替えられます。")
            else:
                self.empty.configure(text=f"{data['keyword']} は{span}の日次ファイルに見つかりません。")
            self.empty.pack(fill="x", pady=12, ipady=16)
            return
        self.empty.pack_forget()
        where = (f"・{self.window.terminal_text(terminal)} だけ（全部の端末なら {data['all_blocks']}回）" if terminal else "")
        self.summary.configure(text=f"登録 {data['blocks']}回・{data['count']}行（新しい順）{where}",
                               style="CardWarn.TLabel" if terminal else "CardMuted.TLabel")
        tags = [("parent",) if r["parent"] else (("odd",) if r["block"] % 2 else ()) for r in data["rows"]]
        self.table.set_data(data["header"], [r["values"] for r in data["rows"]], tags)
        self.table.pack(fill="both", expand=True, pady=(10, 0))

    def export(self) -> None:
        no, terminal = self.shown_no, self.terminal
        ok, result = self.window.do("ロット履歴をCSVに保存", lambda: actions.export("lot", no, terminal),
                                    input={"no": no, "terminal": terminal})
        if ok:
            path, rows = result
            self.window.say(f"CSVに保存しました（{rows}行）: {path}")
            messagebox.showinfo(self.title, f"CSVに保存しました（{rows}行）\n{path}", parent=self.window.root)

    def print(self) -> None:
        no, terminal = self.shown_no, self.terminal
        ok, path = self.window.do(f"ロット履歴を印刷（{no}）", lambda: actions.print_lot(no, terminal),
                                  input={"no": no, "terminal": terminal})
        if ok:
            self.window.say(f"印刷の窓を開きました: {path}")

    def open_folder(self) -> None:
        ok, folder = self.window.do("CSVの保存先を開く", lambda: actions.open_folder("export"))
        if ok:
            self.window.say(f"開きました: {folder}")
