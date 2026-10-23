"""「設定」タブ ── 置き場所（元フォルダ・CSV の保存先・ログの置き場所・端末IDマスタの置き場所）と端末IDマスタ

使えるかどうかの判断は `app/services/places.py`。共有フォルダーに届かないと確かめるのに
数秒かかるので、確かめる・保存するは裏で動かし、窓は固めない。
"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app import actions
from app_core import ops

LEVEL = {"ok": ("使えます", "Ok.TLabel"), "warn": ("注意", "Warn.TLabel"), "bad": ("使えません", "Bad.TLabel")}
WHICH = {"source_dir": "source", "export_dir": "export", "log_dir": "log", "master_dir": "master"}


class SettingsTab:
    name = title = "設定"

    def __init__(self, window) -> None:
        self.window = window
        self.frame = ttk.Frame(window.notebook, padding=12)
        self.sub = ttk.Notebook(self.frame)
        self.sub.pack(fill="both", expand=True)
        page = self.places_page = ttk.Frame(self.sub, padding=8)
        from .master_page import MasterPage
        self.master_page = MasterPage(window, self.sub)
        self.sub.add(page, text="置き場所")
        self.sub.add(self.master_page.frame, text="端末IDマスタ")
        self.sub.bind("<<NotebookTabChanged>>", self._sub_changed)
        self.vars: dict[str, tk.StringVar] = {}
        self.checks: dict[str, ttk.Label] = {}
        self.nows: dict[str, ttk.Label] = {}
        self._busy = False

        ttk.Label(page, style="Muted.TLabel", wraplength=1100, justify="left",
                  text="空にすると既定（config/ainput.json の値・この端末の既定）を使います。「参照…」でフォルダーを選べます。"
                       "エクスプローラーの「パスのコピー」を貼り付けてもかまいません（引用符は取ります）。").pack(anchor="w")
        self.problem = ttk.Label(page, text="", style="Warn.TLabel", wraplength=1100, justify="left")
        self.places = ttk.Frame(page)
        self.places.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(page)
        row.pack(fill="x", pady=(12, 0))
        self.check_button = ttk.Button(row, text="確かめる", command=self.check)
        self.check_button.pack(side="left")
        self.save_button = ttk.Button(row, text="保存", style="Primary.TButton", command=lambda: self.save())
        self.save_button.pack(side="left", padx=8)
        ttk.Button(row, text="既定に戻す", command=self.reset).pack(side="right")
        self.file = ttk.Label(page, text="", style="Muted.TLabel", wraplength=1100, justify="left")
        self.file.pack(anchor="w", pady=(14, 0))
        self.load()

    def _sub_changed(self, _event=None) -> None:
        if self.sub.index(self.sub.select()) == 1:
            ops.remember("設定: 端末IDマスタ")
            self.master_page.shown()

    def show_master(self) -> None:
        self.window.show_tab(self)
        self.sub.select(self.master_page.frame)

    # -- 描く ------------------------------------------------------------
    def load(self) -> None:
        data = actions.settings_view()
        for child in self.places.winfo_children():
            child.destroy()
        for p in data["places"]:
            box = ttk.LabelFrame(self.places, text=p["label"], style="Card.TLabelframe", padding=(10, 6))
            box.pack(fill="x", pady=3)
            var = self.vars.get(p["key"]) or tk.StringVar()
            var.set(p["value"])
            self.vars[p["key"]] = var
            line = ttk.Frame(box, style="CardInner.TFrame")
            line.pack(fill="x")
            ttk.Entry(line, textvariable=var, font=self.window.fonts.mono_font).pack(side="left", fill="x", expand=True)
            ttk.Button(line, text="参照…", command=lambda k=p["key"]: self.browse(k)).pack(side="left", padx=(8, 0))
            ttk.Button(line, text="開く", command=lambda k=p["key"]: self.open(k)).pack(side="left", padx=(6, 0))
            check = ttk.Label(box, text="", style="Ok.TLabel", wraplength=1000, justify="left")
            self.checks[p["key"]] = check
            env = f"・{p['env']}" if p["env"] else ""
            ttk.Label(box, style="CardMuted.TLabel", wraplength=1000, justify="left",
                      text=f"いま使っている場所: {p['path']}（{p['origin_label']}{env}）　空のときの既定: {p['default']}") \
                .pack(anchor="w", pady=(6, 0))
        status = data["log"]
        notes = [data["problem"]] if data["problem"] else []
        if status.get("fallback"):
            notes.append(f"ログ: {status['fallback']}。いまはこの端末の {status['default_dir']} へ書いています"
                         "（5分ごとに元の先を試します）。")
        if notes:
            self.problem.configure(text="\n".join(notes))
            self.problem.pack(fill="x", pady=(8, 0), before=self.places)
        else:
            self.problem.pack_forget()
        self.file.configure(text=f"この設定は、この端末のこの利用者だけに効きます: {data['file']}\n"
                                 f"ログは、ログの置き場所の中に「{data['log']['tool']}」のフォルダーを作ってその中に書きます"
                                 f"（ファイル名も {data['log']['tool']}_ で始まります。ほかのツールのログと混ざらないように）。"
                                 "ログの置き場所に共有フォルダーを指すと、どの端末で起きたことも「ログ」の1つの一覧で見られます"
                                 "（ファイルは端末ごとに分けて書きます）。届かないときは、この端末へ書いて5分ごとに試し直します。"
                                 "細かい動きの記録（ainput_日付.log）はこの端末に残します。")

    def show_checks(self, checks) -> None:
        for c in checks or []:
            label = self.checks.get(c.key)
            if label is None:
                continue
            word, style = LEVEL.get(c.level, (c.level, "Info.TLabel"))
            default = f"（既定: {c.path}）" if c.is_default else ""
            label.configure(text=f"{word}  {c.text}{default}", style=style)
            label.pack(anchor="w", fill="x", pady=(6, 0))

    def values(self) -> dict:
        return {key: var.get().strip() for key, var in self.vars.items()}

    # -- 操作 ------------------------------------------------------------
    def browse(self, key: str) -> None:
        current = self.vars[key].get().strip().strip('"')
        start = current if current and os.path.isdir(current) else ""
        chosen = filedialog.askdirectory(parent=self.window.root, initialdir=start or None,
                                         mustexist=False, title="フォルダーを選ぶ")
        if chosen:
            self.vars[key].set(os.path.normpath(chosen))
            self.check()

    def open(self, key: str) -> None:
        ok, folder = self.window.do("フォルダーを開く", lambda: actions.open_folder(WHICH[key]),
                                    input={"which": WHICH[key]})
        if ok:
            self.window.say(f"開きました: {folder}")

    def _run(self, label: str, work, done, *, input=None) -> None:  # noqa: A002
        """確かめる・保存するを裏で動かす（共有に届かないと数秒かかる）。"""
        if self._busy:
            return
        self._busy = True
        for b in (self.check_button, self.save_button):
            b.state(["disabled"])
        self.window.say(f"{label}…")
        screen = self.window.current_screen()

        def finished(value, error) -> None:
            self._busy = False
            for b in (self.check_button, self.save_button):
                b.state(["!disabled"])
            self.window.say("")
            done(value, error)

        self.window.background.run(lambda: ops.perform(label, work, screen=screen, input=input), finished)

    def check(self) -> None:
        values = self.values()

        def done(checks, error) -> None:
            if error is not None:
                self.window.failed_in_background("置き場所を確かめる", error)
                return
            self.show_checks(checks)

        self._run("置き場所を確かめる", lambda: actions.check_places(values), done, input=values)

    def save(self, *, force: bool = False, reset: bool = False) -> None:
        values = self.values()
        label = "置き場所を既定に戻す" if reset else "置き場所を保存"

        def done(result, error) -> None:
            if isinstance(error, ops.Refused):
                self.show_checks(error.extra.get("checks"))
                if error.extra.get("can_force") and messagebox.askyesno(
                        self.title, f"{error}\n\n共有フォルダーに一時的に届かないだけなら、このまま保存できます。"
                                    "保存しますか？", parent=self.window.root):
                    self.save(force=True)
                    return
                messagebox.showwarning(self.title, str(error), parent=self.window.root)
                return
            if error is not None:
                self.window.failed_in_background(label, error)
                return
            self.load()
            self.show_checks(result["checks"])
            text = result["message"] + ("\n" + "\n".join(result["changes"]) if result["changes"] else "")
            messagebox.showinfo(self.title, text, parent=self.window.root)
            self.window.refresh()
            self.window.tab_logs.dirty()
            self.master_page.loaded = False          # 端末IDマスタの置き場所が変わったかもしれない

        self._run(label, lambda: actions.save_places(values, force=force, reset=reset), done,
                  input={"values": values, "force": force, "reset": reset})

    def reset(self) -> None:
        if messagebox.askyesno(self.title, "4つの置き場所を既定（config/ainput.json の値・この端末の既定）に戻しますか？",
                               parent=self.window.root):
            self.save(reset=True)
