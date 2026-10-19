"""「設定」の「端末IDマスタ」── 端末ID → ライン名を登録・変更・削除する（VER2.4.0）

直した中身は「保存」を押すまでファイルに書かない（押す前なら「読み直す」で元に戻せる）。
読む・保存するは共有フォルダーのこともあるので裏で動かす。
保存は、読んだあとでほかの端末がファイルを変えていたら断る（`app/services/terminal_master.py`）。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from app import actions
from app.services.terminal_master import normalize_id
from app_core import ops

from .widgets import Table


class MasterPage:
    title = "端末IDマスタ"

    def __init__(self, window, master: tk.Misc) -> None:
        self.window = window
        self.frame = ttk.Frame(master, padding=8)
        self.rows: list[dict] = []          # 画面で直している中身 [{id, name}]
        self.stamp = ""                     # 読んだときのファイルの印
        self.dirty = False
        self.busy = False
        self.loaded = False
        self.unknown: list[str] = []        # 取り込んだデータにあってマスタに無い端末ID

        ttk.Label(self.frame, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="端末ID（日次ファイルの CZ列）とライン名の対応です。「端末ごと」タブと上の「端末ID」の絞り込みで、"
                       "端末ID の代わりにライン名を出します（マスタに無い端末ID はそのまま）。直したら「保存」を押してください。"
                       ).pack(anchor="w")
        self.where = ttk.Label(self.frame, text="", style="Muted.TLabel", wraplength=1100, justify="left")
        self.where.pack(anchor="w", pady=(4, 0))
        self.problem = ttk.Label(self.frame, text="", style="Warn.TLabel", wraplength=1100, justify="left")

        body = ttk.Frame(self.frame)
        body.pack(fill="both", expand=True, pady=(8, 0))
        left = ttk.Frame(body, style="Card.TFrame", padding=2)
        left.pack(side="left", fill="y")
        self.table = Table(left, height=14, on_select=self.select)
        self.table.set_columns([("端末ID", 90), ("ライン名", 220)])
        self.table.pack(fill="both", expand=True)

        form = ttk.Frame(body, style="Card.TFrame", padding=14)
        form.pack(side="left", fill="both", expand=True, padx=(12, 0))
        ttk.Label(form, text="端末ID", style="Card.TLabel", font=window.fonts.bold).grid(row=0, column=0, sticky="w")
        self.id_var = tk.StringVar()
        self.id_entry = ttk.Entry(form, textvariable=self.id_var, width=10, font=window.fonts.mono_font)
        self.id_entry.grid(row=0, column=1, sticky="w", padx=8, pady=4)
        ttk.Label(form, text="ライン名", style="Card.TLabel", font=window.fonts.bold).grid(row=1, column=0, sticky="w")
        self.name_var = tk.StringVar()
        self.name_entry = ttk.Entry(form, textvariable=self.name_var, width=24)
        self.name_entry.grid(row=1, column=1, sticky="w", padx=8, pady=4)
        self.name_entry.bind("<Return>", lambda e: self.put())
        buttons = ttk.Frame(form, style="CardInner.TFrame")
        buttons.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(buttons, text="追加・変更", style="Primary.TButton", command=self.put).pack(side="left")
        ttk.Button(buttons, text="削除", command=self.remove).pack(side="left", padx=8)
        ttk.Button(buttons, text="欄を空にする", command=self.clear_fields).pack(side="left")
        ttk.Label(form, style="CardMuted.TLabel", wraplength=760, justify="left",
                  text="同じ端末IDを入れると、ライン名を変えます。表で選ぶと欄に入ります。\n"
                       "全角で入れても半角の大文字にそろえます（ｉ６→I6）。").grid(row=3, column=0, columnspan=2,
                                                                         sticky="w", pady=(10, 0))
        self.unknown_box = ttk.Frame(form, style="CardInner.TFrame")
        self.unknown_box.grid(row=4, column=0, columnspan=2, sticky="w", pady=(14, 0))

        foot = ttk.Frame(self.frame)
        foot.pack(fill="x", pady=(10, 0))
        self.save_button = ttk.Button(foot, text="保存", style="Primary.TButton", command=self.save)
        self.save_button.pack(side="left")
        self.reload_button = ttk.Button(foot, text="読み直す", command=lambda: self.load(ask=True))
        self.reload_button.pack(side="left", padx=8)
        self.state_label = ttk.Label(foot, text="", style="Muted.TLabel")
        self.state_label.pack(side="left", padx=8)
        ttk.Button(foot, text="置き場所を開く", command=self.open_folder).pack(side="right")

    # -- 読む ------------------------------------------------------------
    def shown(self) -> None:
        if not self.loaded:
            self.load()

    def load(self, *, ask: bool = False) -> None:
        if self.busy:
            return
        if ask and self.dirty and not messagebox.askyesno(
                self.title, "保存していない変更があります。捨てて読み直しますか？", parent=self.window.root):
            return
        self._set_busy(True, "読んでいます…")

        def done(data, error) -> None:
            self._set_busy(False)
            if error is not None:
                self.window.failed_in_background("端末IDマスタを読む", error)
                return
            self.paint(data)

        self.window.background.run(actions.master_view, done)

    def paint(self, data: dict) -> None:
        self.loaded = True
        self.rows = [dict(r) for r in data["entries"]]
        self.stamp = data["stamp"]
        self.dirty = False
        where = f"置き場所: {data['path']}"
        if not data["exists"]:
            where += "（まだありません。アプリに入れてある最初のマスタを出しています。保存するとここに作ります）"
        self.where.configure(text=where + "　置き場所は「置き場所」の「端末IDマスタの置き場所」で変えられます"
                                          "（共有フォルダーにすると全部の端末で同じマスタ）。")
        if data["error"]:
            self.problem.configure(text=data["error"])
            self.problem.pack(fill="x", pady=(6, 0), after=self.where)
        else:
            self.problem.pack_forget()
        for child in self.unknown_box.winfo_children():
            child.destroy()
        self.unknown = list(data.get("unknown") or [])
        self._paint_unknown()
        self._paint_rows()

    def _paint_unknown(self) -> None:
        for child in self.unknown_box.winfo_children():
            child.destroy()
        known = {r["id"] for r in self.rows}
        missing = [t for t in self.unknown if t not in known]
        if not missing:
            return
        ttk.Label(self.unknown_box, text="取り込んだデータにあって、マスタに無い端末ID:", style="CardWarn.TLabel") \
            .pack(side="left")
        for terminal in missing[:10]:
            ttk.Button(self.unknown_box, text=terminal, style="Small.TButton",
                       command=lambda t=terminal: self._start_new(t)).pack(side="left", padx=2)

    def _paint_rows(self, select_id: str = "") -> None:
        self.table.set_rows([(r["id"], r["name"]) for r in self.rows])
        if select_id:
            ids = [r["id"] for r in self.rows]
            if select_id in ids:
                self.table.select(ids.index(select_id))
        self.state_label.configure(text=(f"{len(self.rows)}台・保存していない変更があります" if self.dirty
                                         else f"{len(self.rows)}台"),
                                   style="Warn.TLabel" if self.dirty else "Muted.TLabel")

    # -- 直す ------------------------------------------------------------
    def select(self, index: int) -> None:
        if 0 <= index < len(self.rows):
            self.id_var.set(self.rows[index]["id"])
            self.name_var.set(self.rows[index]["name"])

    def _start_new(self, terminal: str) -> None:
        self.id_var.set(terminal)
        self.name_var.set("")
        self.name_entry.focus_set()

    def clear_fields(self) -> None:
        self.id_var.set("")
        self.name_var.set("")
        self.table.select(-1)
        self.id_entry.focus_set()

    def put(self) -> None:
        key = normalize_id(self.id_var.get())
        name = self.name_var.get().strip()
        if not key or not name:
            messagebox.showwarning(self.title, "端末ID とライン名の両方を入れてください。", parent=self.window.root)
            (self.id_entry if not key else self.name_entry).focus_set()
            return
        for row in self.rows:
            if row["id"] == key:
                if row["name"] == name:
                    return
                row["name"] = name
                break
        else:
            self.rows.append({"id": key, "name": name})
        self.id_var.set(key)
        self.dirty = True
        self._paint_rows(select_id=key)
        self._paint_unknown()
        self.window.say(f"端末ID {key} を {name} にしました（まだ保存していません）")

    def remove(self) -> None:
        key = normalize_id(self.id_var.get())
        ids = [r["id"] for r in self.rows]
        if key not in ids:
            messagebox.showwarning(self.title, "削除する端末ID を表で選んでください。", parent=self.window.root)
            return
        if not messagebox.askyesno(self.title, f"端末ID {key}（{self.rows[ids.index(key)]['name']}）を削除しますか？",
                                   parent=self.window.root):
            return
        del self.rows[ids.index(key)]
        self.dirty = True
        self.clear_fields()
        self._paint_rows()
        self._paint_unknown()

    # -- 保存 ------------------------------------------------------------
    def save(self) -> None:
        if self.busy:
            return
        rows, stamp = [dict(r) for r in self.rows], self.stamp
        self._set_busy(True, "保存しています…")
        screen = self.window.current_screen()

        def done(data, error) -> None:
            self._set_busy(False)
            if isinstance(error, ops.Refused):
                messagebox.showwarning(self.title, str(error), parent=self.window.root)
                return
            if error is not None:
                self.window.failed_in_background("端末IDマスタを保存", error)
                return
            self.paint(data)
            self.window.say(f"端末IDマスタを保存しました（{len(rows)}台）: {data['path']}")
            messagebox.showinfo(self.title, f"保存しました（{len(rows)}台）。\n{data['path']}", parent=self.window.root)
            self.window.refresh()

        self.window.background.run(
            lambda: ops.perform("端末IDマスタを保存", lambda: actions.save_master(rows, stamp), screen=screen,
                                input={"count": len(rows)}), done)

    def open_folder(self) -> None:
        ok, folder = self.window.do("端末IDマスタの置き場所を開く", lambda: actions.open_folder("master"))
        if ok:
            self.window.say(f"開きました: {folder}")

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        for b in (self.save_button, self.reload_button):
            b.state(["disabled"] if busy else ["!disabled"])
        if text:
            self.window.say(text)
