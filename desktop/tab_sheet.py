"""「格納シート（全部）」タブ ── 取り込んだ全部の行を、格納シートと同じ表で見る（VER2.5.0）

キャンセル・理由付き登録に関係なく、登録・キャンセル・続きの行（2梱包目以降など）を全部並べる。
上の「端末ID」で絞り込むと、その端末IDの行だけになる（続きの行は1行目の端末ID）。

行が多いので:
- 中身はこのタブを開いたときに作る（取り込んだだけでは作らない）
- 表は決まった列（端末・区分・ロットNO・年月日・時分秒）＋12列ずつ（`WideTable`）
"""
from __future__ import annotations

from collections import Counter
from tkinter import messagebox, ttk

from app import actions
from app.models import columns as C
from app.services.cancels import KIND_LABELS, STORE_COLUMNS

from . import theme
from .widgets import WideTable

KIND_ORDER = ("register", "reasoned", "cancel", "continued", "other")


class SheetTab:
    name = "格納シート"
    title = "格納シート（全部）"

    def __init__(self, window) -> None:
        self.window = window
        self.frame = ttk.Frame(window.notebook, padding=12)
        self.dirty = True
        self.view = None
        self.count_rows = 0

        bar = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        self.count = ttk.Label(bar, text="", style="CardMuted.TLabel")
        self.count.pack(side="left")
        ttk.Button(bar, text="保存先を開く", command=self.open_folder).pack(side="right")
        self.csv = ttk.Button(bar, text="CSVに保存", command=self.export)
        self.csv.pack(side="right", padx=8)
        self.print_button = ttk.Button(bar, text="印刷（全部の列）", command=self.print)
        self.print_button.pack(side="right")
        ttk.Label(self.frame, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="キャンセル・理由付き登録に関係なく、取り込んだ全部の行です（登録・キャンセル・続きの行）。"
                       "上の「端末ID」で選ぶと、その端末IDの行だけになります（続きの行は1行目の端末ID）。"
                       "ロットNO が空欄の行は、上の行のロットNO で埋めています。色: 赤＝ｷｬﾝｾﾙ・茶＝理由付き登録・灰＝続きの行。"
                  ).pack(anchor="w", pady=(6, 0))

        self.empty = ttk.Label(self.frame, text="まだ取り込んでいません。「取込」で期間を選んでください。",
                               style="Info.TLabel", anchor="center")
        keep = [0, 1, 2, 1 + STORE_COLUMNS.index(C.COL_DATE), 1 + STORE_COLUMNS.index(C.COL_TIME)]
        self.table = WideTable(self.frame, keep=keep, height=18)
        for tag, color in (("cancel", theme.BAD), ("reasoned", theme.WARN), ("continued", theme.MUTED)):
            self.table.tree.tag_configure(tag, foreground=color)

    # -- 描く ------------------------------------------------------------
    def refresh(self, view) -> None:
        """取り込み直した・端末IDを替えたとき。開いているときだけ描き直す（重いので）。"""
        self.view = view
        self.dirty = True
        if not (view and view.loaded):
            self.window.set_tab_title(self, self.title)
        if self.window.current_screen() == self.name:
            self.paint()

    def shown(self) -> None:
        if self.dirty:
            self.paint()

    def paint(self) -> None:
        self.dirty = False
        view = self.view
        loaded = bool(view and view.loaded)
        if not loaded:
            self.table.pack_forget()
            self.count.configure(text="")
            for b in (self.csv, self.print_button):
                b.state(["disabled"])
            self.empty.pack(fill="x", pady=12, ipady=16)
            return
        terminal = self.terminal = self.window.terminal
        found = actions.rows_view("all", terminal)
        lines = self.window.lines_for()
        header = found.header.to_json()
        header = {"top": [{"text": "", "span": 1}, *header["top"]],
                  "names": ["端末（ライン）", *header["names"]], "letters": ["—", *header["letters"]]}
        rows, tags = [], []
        for r in found.rows:
            line = lines.get(r.terminal, "")
            rows.append([f"{r.terminal} {line}".strip(), *r.values])
            tags.append((r.kind,))
        self.table.set_data(header, rows, tags)
        self.empty.pack_forget()
        self.table.pack(fill="both", expand=True, pady=(10, 0))
        kinds = Counter(r.kind for r in found.rows)
        parts = "・".join(f"{KIND_LABELS[k]} {kinds[k]}" for k in KIND_ORDER if kinds.get(k))
        where = self.window.terminal_text(terminal) if terminal else "全部の端末"
        self.count.configure(text=f"{view.span_label}・{where}: {len(found.rows)}行（{parts or '0行'}）",
                             style="CardWarn.TLabel" if terminal else "CardMuted.TLabel")
        self.count_rows = len(found.rows)
        self.window.set_tab_title(self, f"{self.title} ({len(found.rows)})")
        for b in (self.csv, self.print_button):
            b.state(["!disabled"] if found.rows else ["disabled"])

    # -- 保存・印刷 --------------------------------------------------------
    def export(self) -> None:
        terminal = self.window.terminal
        ok, result = self.window.do("格納シートをCSVに保存", lambda: actions.export("all", terminal=terminal),
                                    input={"kind": "all", "terminal": terminal})
        if ok:
            path, rows = result
            self.window.say(f"CSVに保存しました（{rows}行）: {path}")
            messagebox.showinfo(self.title, f"CSVに保存しました（{rows}行）\n{path}", parent=self.window.root)

    def print(self) -> None:
        terminal = self.window.terminal
        if self.count_rows > 500 and not messagebox.askyesno(
                self.title, f"{self.count_rows}行あります。紙が多くなります（全部の列を12列ずつ区切るので、"
                            "行の数の約9倍の量）。印刷の窓を開きますか？\n上の「端末ID」で絞ると少なくなります。",
                parent=self.window.root):
            return
        ok, path = self.window.do("格納シートを印刷", lambda: actions.print_rows("all", "sheet", -1, terminal),
                                  input={"terminal": terminal})
        if ok:
            self.window.say(f"印刷の窓を開きました: {path}")

    def open_folder(self) -> None:
        ok, folder = self.window.do("CSVの保存先を開く", lambda: actions.open_folder("export"))
        if ok:
            self.window.say(f"開きました: {folder}")
