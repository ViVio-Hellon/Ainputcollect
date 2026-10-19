"""「キャンセル一覧」と「理由付き登録」タブ（同じ形）

    キャンセル一覧 … VBA の格納シート ＋ フォーム ALoad（コンボで選ぶと詳細30項目）
    理由付き登録   … 区分が ﾄｳﾛｸ で理由が入った行（Q16。キャンセルではないので別の一覧）
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from app import actions
from app_core.text_input import to_narrow_alnum

from .widgets import DetailPanel, Table, WideTable

KINDS = {
    "cancels": {
        "title": "キャンセル一覧", "export": "キャンセル一覧をCSVに保存",
        "none": "{span}にキャンセルはありません（区分が ｷｬﾝｾﾙ の行が0件）。",
        "pick": "一覧から選ぶか、ロットNOを入れると、キャンセルした行の30項目を出します。"
                "ロットNO が空欄の行（2梱包目以降など）は上の行と同じロットとして一覧に入れ、「行」に 2/3 のように出します。",
        "intro": "",
        "reason_label": "キャンセル理由",
    },
    "reasoned": {
        "title": "理由付き登録", "export": "理由付き登録をCSVに保存",
        "none": "{span}に理由付きの登録はありません（区分が ﾄｳﾛｸ で理由が入った行が0件）。",
        "pick": "一覧から選ぶか、ロットNOを入れると、その登録の30項目を出します。",
        "intro": "区分（B列）が ﾄｳﾛｸ で、理由（DB列）が入っている登録の行です。キャンセルではありません"
                 "（キャンセル一覧には入りません）。同じロットのキャンセルが取り込んだ期間にあれば「直前のキャンセル」に出します。",
        "reason_label": "理由",
    },
}


def field_of(row: dict, label: str) -> str:
    for group in row["detail"]:
        for f in group["fields"]:
            if f["label"] == label:
                return f["value"]
    return ""


class RowsTab:
    def __init__(self, window, kind: str) -> None:
        self.window = window
        self.kind = kind
        self.conf = KINDS[kind]
        self.name = self.title = self.conf["title"]
        self.data: Optional[dict] = None
        self.terminal = ""        # 描いたときの端末IDの絞り込み
        self.frame = ttk.Frame(window.notebook, padding=12)

        if self.conf["intro"]:
            ttk.Label(self.frame, text=self.conf["intro"], style="Muted.TLabel", wraplength=1100,
                      justify="left").pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="ロットNO", style="Card.TLabel", font=window.fonts.bold).pack(side="left")
        self.lot = tk.StringVar()
        self.combo = ttk.Combobox(bar, textvariable=self.lot, width=14, font=window.fonts.mono_font)
        self.combo.pack(side="left", padx=8)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.find(self.lot.get()))
        self.combo.bind("<Return>", lambda e: self.find(self.lot.get()))
        self.combo.bind("<KeyRelease>", self._narrow)
        self.count = ttk.Label(bar, text="", style="CardMuted.TLabel")
        self.count.pack(side="left", padx=8)
        ttk.Button(bar, text="保存先を開く", command=self.open_folder).pack(side="right")
        self.csv = ttk.Button(bar, text="CSVに保存", command=self.export)
        self.csv.pack(side="right", padx=8)
        self.print_button = ttk.Button(bar, text="印刷…", command=self.print_dialog)
        self.print_button.pack(side="right")
        self.sheet_button = ttk.Button(bar, text="格納シートと同じ表（107列）", command=self.open_sheet)
        self.sheet_button.pack(side="right", padx=8)

        self.empty = ttk.Label(self.frame, text="", style="Info.TLabel", anchor="center")
        self.split = ttk.PanedWindow(self.frame, orient="horizontal")
        left = ttk.Frame(self.split, style="Card.TFrame", padding=2)
        self.table = Table(left, height=18, on_select=self.select)
        columns = [("年月日", 100), ("時分秒", 80), ("ロットNO", 100), ("行", 60, "center"), ("検査NO", 100),
                   ("端末ID", 70),
                   ("担当者", 130), ("理由", 120)]
        if kind == "reasoned":
            columns.append(("直前のキャンセル", 130))
        self.table.set_columns(columns)
        self.table.pack(fill="both", expand=True)
        self.detail = DetailPanel(self.split, window.fonts, empty_text=self.conf["pick"])
        self.split.add(left, weight=1)
        self.split.add(self.detail, weight=1)

    # -- 状態 ------------------------------------------------------------
    def refresh(self, view: actions.StateView) -> None:
        terminal = self.terminal = self.window.terminal
        found = actions.rows_view(self.kind, terminal)
        self.data = found.to_json() if found is not None else None
        count = len(self.data["rows"]) if self.data else 0
        events = self.data["events"] if self.data else 0
        self.window.set_tab_title(self, f"{self.title} ({events})" if self.data else self.title)
        has = bool(self.data and count)
        for widget in (self.csv, self.sheet_button, self.print_button):
            widget.state(["!disabled"] if has else ["disabled"])
        where = f"（{self.window.terminal_text(terminal)}）" if terminal else ""
        self.count.configure(text=f"{events}件・{count}行{where}" if self.data else "",
                             style="CardWarn.TLabel" if terminal else "CardMuted.TLabel")
        if not has:
            self.split.pack_forget()
            if not self.data:
                text = "まだ取り込んでいません。「取込」で期間を選んでください。"
            elif terminal:
                every = actions.rows_view(self.kind).events
                text = (f"{view.span_label}の{self.window.terminal_text(terminal)} には{self.title}の行がありません"
                        f"（全部の端末なら {every}件）。上の「端末ID」で替えられます。")
            else:
                text = self.conf["none"].format(span=view.span_label or "この期間")
            self.empty.configure(text=text)
            self.empty.pack(fill="x", pady=12, ipady=16)
            return
        self.empty.pack_forget()
        self.split.pack(fill="both", expand=True, pady=(10, 0))
        self.combo.configure(values=self.data["lots"])
        rows = []
        for r in self.data["rows"]:
            reason = r["reason"] if self.kind == "reasoned" else field_of(r, self.conf["reason_label"])
            line = [r["date"], r["time"], r["lot"], r["pack_label"], field_of(r, "検番"),
                    r["terminal"], field_of(r, "担当者"), reason]
            if self.kind == "reasoned":
                line.append(r["after_cancel"][5:] if r["after_cancel"] else "—")
            rows.append(line)
        self.table.set_rows(rows)
        self.detail.show(None)

    # -- 選ぶ ------------------------------------------------------------
    def _narrow(self, _event=None) -> None:
        value = to_narrow_alnum(self.lot.get())
        if value != self.lot.get():
            self.lot.set(value)
            self.combo.icursor("end")

    def select(self, index: int) -> None:
        if not self.data or not (0 <= index < len(self.data["rows"])):
            self.detail.show(None)
            return
        row = self.data["rows"][index]
        self.lot.set(row["lot"])
        self.detail.show(row)

    def find(self, text: str) -> None:
        value = to_narrow_alnum(text)
        self.lot.set(value)
        if not value or not self.data:
            return
        for index, row in enumerate(self.data["rows"]):
            if row["lot"] == value:
                self.table.select(index)
                self.detail.show(row)
                return
        self.table.select(-1)
        self.detail.show(None)
        where = f"の{self.window.terminal_text(self.terminal)} の行" if self.terminal else ""
        self.detail.warn(f"{value} は{self.title}{where}にありません。ロット履歴で探せます。")

    # -- 保存 ------------------------------------------------------------
    def export(self) -> None:
        terminal = self.terminal
        ok, result = self.window.do(self.conf["export"], lambda: actions.export(self.kind, terminal=terminal),
                                    input={"kind": self.kind, "terminal": terminal})
        if ok:
            path, rows = result
            self.window.say(f"CSVに保存しました（{rows}行）: {path}")
            messagebox.showinfo(self.title, f"CSVに保存しました（{rows}行）\n{path}", parent=self.window.root)

    def print_dialog(self) -> None:
        from .print_dialog import PrintDialog
        index = self.table.selected()
        PrintDialog(self.window, self.title, has_selection=index >= 0,
                    on_print=lambda mode: self.print(mode, index))

    def print(self, mode: str, index: int = -1) -> None:
        label = f"{self.title}を印刷（{actions.PRINT_MODES.get(mode, mode)}）"
        terminal = self.terminal
        ok, path = self.window.do(label, lambda: actions.print_rows(self.kind, mode, index, terminal),
                                  input={"mode": mode, "index": index, "terminal": terminal})
        if ok:
            self.window.say(f"印刷の窓を開きました: {path}")

    def open_folder(self) -> None:
        ok, folder = self.window.do("CSVの保存先を開く", lambda: actions.open_folder("export"))
        if ok:
            self.window.say(f"開きました: {folder}")

    def open_sheet(self) -> None:
        if not self.data:
            return
        top = tk.Toplevel(self.window.root)
        where = f"・{self.window.terminal_text(self.terminal)}" if self.terminal else ""
        top.title(f"{self.title}（格納シートと同じ表・{len(self.data['rows'])}件{where}）")
        top.geometry("1200x560")
        from app.models import columns as C
        from app.services.cancels import STORE_COLUMNS
        keep = [STORE_COLUMNS.index(c) for c in (C.COL_LOT, C.COL_DATE, C.COL_TIME)]
        table = WideTable(top, keep=keep, height=20)          # ロットNO・年月日・時分秒 ＋ 12列ずつ（軽くする）
        table.set_data(self.data["header"], [r["values"] for r in self.data["rows"]])
        table.pack(fill="both", expand=True, padx=8, pady=8)
        self.sheet_table = table

