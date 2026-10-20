"""「端末ごと」タブ ── 取り込んだデータを端末ID（CZ列）ごとに分けて見る・保存する（VER2.3.0。VBA には無い）

- 端末IDごとの件数（ﾄｳﾛｸ・続き行・ｷｬﾝｾﾙ・理由付き登録・日数・記録の期間）を並べる
- 行を選んで「この端末で絞り込む」（またはダブルクリック）→ 窓の上の「端末ID」が変わり、
  キャンセル一覧・理由付き登録・ロット履歴がその端末IDの行だけになる
- 「端末ごとにCSVに分けて保存」→ 端末IDごとに別の CSV（キャンセル一覧_202407_端末ID-HH_….csv）
"""
from __future__ import annotations

from tkinter import messagebox, ttk

from app import actions

from . import theme
from .widgets import Table

COLUMNS = [("ライン", 130), ("端末ID", 70), ("ﾄｳﾛｸ", 70, "e"), ("続き行", 70, "e"), ("ｷｬﾝｾﾙ", 70, "e"), ("理由付き", 80, "e"),
           ("日数", 60, "e"), ("最初の記録", 170), ("最後の記録", 170)]


class TerminalsTab:
    name = title = "端末ごと"

    def __init__(self, window) -> None:
        self.window = window
        self.items: list = []
        self.frame = ttk.Frame(window.notebook, padding=12)

        bar = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        self.pick_button = ttk.Button(bar, text="この端末で絞り込む", style="Primary.TButton", command=self.pick)
        self.pick_button.pack(side="left")
        self.sheet_button = ttk.Button(bar, text="この端末の格納シート（全部の行）を見る", command=self.show_sheet)
        self.sheet_button.pack(side="left", padx=(8, 0))
        self.count = ttk.Label(bar, text="", style="CardMuted.TLabel")
        self.count.pack(side="left", padx=12)
        ttk.Button(bar, text="保存先を開く", command=self.open_folder).pack(side="right")
        ttk.Button(bar, text="端末IDマスタを直す", command=lambda: window.tab_settings.show_master()) \
            .pack(side="right", padx=(0, 8))
        self.print_button = ttk.Button(bar, text="印刷", command=self.print)
        self.print_button.pack(side="right", padx=8)
        self.csv_button = ttk.Button(bar, text="この表をCSVに保存", command=self.export_table)
        self.csv_button.pack(side="right")

        split = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        split.pack(fill="x", pady=(8, 0))
        ttk.Label(split, text="端末ごとにCSVに分けて保存", style="Card.TLabel", font=window.fonts.bold) \
            .pack(side="left")
        self.split_buttons = []
        for kind in ("cancels", "reasoned", "all"):
            button = ttk.Button(split, text=actions.KIND_NAMES[kind], command=lambda k=kind: self.export_split(k))
            button.pack(side="left", padx=(8, 0))
            self.split_buttons.append(button)
        ttk.Label(split, style="CardMuted.TLabel",
                  text="端末IDごとに別のファイル（例 キャンセル一覧_202407_端末ID-HH_….csv）を保存先に書きます") \
            .pack(side="left", padx=12)

        self.empty = ttk.Label(self.frame, text="まだ取り込んでいません。「取込」で期間を選んでください。",
                               style="Info.TLabel", anchor="center")
        self.table = Table(self.frame, height=16, on_open=lambda i: self.pick(i))
        self.table.set_columns(COLUMNS)
        self.table.tree.tag_configure("total", font=window.fonts.mono_bold, background=theme.PARENT)
        self.table.tree.tag_configure("current", foreground=theme.ACCENT, font=window.fonts.mono_bold)
        self.note = ttk.Label(self.frame, style="Muted.TLabel", wraplength=1100, justify="left",
                              text="ライン は「設定」の端末IDマスタで端末ID から引きます（マスタに無ければ端末ID のまま）。"
                                   "端末ID は日次ファイルの CZ列（詳細30項目の「端末ID」）。続き行（2梱包目以降）は端末ID が"
                                   "空白なので、すぐ上の登録・キャンセルの行の端末ID に数えます。端末ID が空白の登録は「（空白）」。"
                                   "行をダブルクリック（または Enter）でも絞り込めます。")

    # -- 描く ------------------------------------------------------------
    def refresh(self, view) -> None:
        self.items = list(view.terminals or []) if view and view.loaded else []
        loaded = bool(view and view.loaded)
        for widget in (self.pick_button, self.sheet_button, self.csv_button, self.print_button, *self.split_buttons):
            widget.state(["!disabled"] if self.items else ["disabled"])
        self.window.set_tab_title(self, f"{self.title} ({len(self.items)})" if loaded else self.title)
        if not loaded:
            self.table.pack_forget()
            self.note.pack_forget()
            self.count.configure(text="")
            self.empty.pack(fill="x", pady=12, ipady=16)
            return
        self.empty.pack_forget()
        self.table.pack(fill="both", expand=True, pady=(10, 0))
        self.note.pack(anchor="w", pady=(6, 0))
        current = self.window.terminal
        lines, tags = [], []
        for t in self.items:
            lines.append((t.name, t.terminal, t.registrations, t.continuations, t.cancels, t.reasoned, t.days,
                          t.first_at or "—", t.last_at or "—"))
            tags.append(("current",) if t.terminal == current else ())
        totals = [sum(getattr(t, name) for t in self.items)
                  for name in ("registrations", "continuations", "cancels", "reasoned")]
        lines.append(("合計", "", *totals, "", "", ""))
        tags.append(("total",))
        self.table.set_rows(lines, tags)
        unknown = [t.terminal for t in self.items if not t.line and t.terminal != "（空白）"]
        self.count.configure(text=f"{view.span_label}・{len(self.items)}台"
                                  + (f"・いま {self.window.terminal_text(current)} で絞り込み中" if current else "")
                                  + (f"・マスタに無い端末ID: {'、'.join(unknown)}" if unknown else ""))
        if current in [t.terminal for t in self.items]:
            self.table.select([t.terminal for t in self.items].index(current))

    # -- 操作 ------------------------------------------------------------
    def pick(self, index: int = -1) -> None:
        index = self.table.selected() if index < 0 else index
        if not (0 <= index < len(self.items)):
            if index == len(self.items):          # 合計の行 = 全部の端末
                self.window.set_terminal("")
                return
            messagebox.showinfo(self.title, "表から端末IDを1つ選んでください。", parent=self.window.root)
            return
        self.window.set_terminal(self.items[index].terminal)

    def show_sheet(self) -> None:
        """選んだ端末で絞り込んで、格納シート（全部の行）を開く。合計の行なら全部の端末。"""
        index = self.table.selected()
        if 0 <= index < len(self.items):
            self.window.set_terminal(self.items[index].terminal)
        elif index == len(self.items):
            self.window.set_terminal("")
        self.window.show_tab(self.window.tab_sheet)

    def export_split(self, kind: str) -> None:
        name = actions.KIND_NAMES[kind]
        ok, written = self.window.do(f"{name}を端末ごとにCSVに分けて保存", lambda: actions.export_by_terminal(kind),
                                     input={"kind": kind})
        if not ok:
            return
        lines = "\n".join(f"{self.window.terminal_text(t)}: {rows}行  {path.name}" for t, path, rows in written)
        folder = written[0][1].parent if written else ""
        self.window.say(f"{name}を{len(written)}つのCSVに分けて保存しました: {folder}")
        messagebox.showinfo(self.title, f"{name}を端末IDごとに {len(written)}つのCSVに分けて保存しました。\n"
                                        f"{folder}\n\n{lines}", parent=self.window.root)

    def export_table(self) -> None:
        ok, result = self.window.do("端末IDごとの表をCSVに保存", lambda: actions.export("terminals"))
        if ok:
            path, rows = result
            self.window.say(f"CSVに保存しました（{rows}行）: {path}")
            messagebox.showinfo(self.title, f"CSVに保存しました（{rows}行）\n{path}", parent=self.window.root)

    def print(self) -> None:
        ok, path = self.window.do("端末IDごとの表を印刷", actions.print_terminals)
        if ok:
            self.window.say(f"印刷の窓を開きました: {path}")

    def open_folder(self) -> None:
        ok, folder = self.window.do("CSVの保存先を開く", lambda: actions.open_folder("export"))
        if ok:
            self.window.say(f"開きました: {folder}")
