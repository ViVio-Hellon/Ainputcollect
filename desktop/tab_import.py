"""「取込」タブ ── 年月を入れて取り込む（VBA: CommandButton1）"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from app import actions
from app_core import app_config, jobs, ops

from .widgets import Table, labeled_value


def to_digits(text: str) -> str:
    """全角の数字も半角にして、数字だけ残す。"""
    out = []
    for ch in text or "":
        code = ord(ch)
        if 0xFF10 <= code <= 0xFF19:
            ch = chr(code - 0xFF10 + 48)
        if ch.isdigit() and ch.isascii():
            out.append(ch)
    return "".join(out)


class ImportTab:
    name = title = "取込"

    def __init__(self, window) -> None:
        self.window = window
        self.frame = ttk.Frame(window.notebook, padding=12)
        self._watching = False

        card = ttk.Frame(self.frame, style="Card.TFrame", padding=14)
        card.pack(fill="x")
        row = ttk.Frame(card, style="CardInner.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="年月", style="Card.TLabel", font=window.fonts.bold).pack(side="left")
        self.month = tk.StringVar()
        self.entry = ttk.Entry(row, textvariable=self.month, width=10, font=window.fonts.big)
        self.entry.pack(side="left", padx=8)
        self.entry.bind("<KeyRelease>", self._digits_only)
        self.entry.bind("<Return>", lambda e: self.start(self.month.get()))
        self.button = ttk.Button(row, text="取り込む", style="Primary.TButton",
                                 command=lambda: self.start(self.month.get()))
        self.button.pack(side="left")
        ttk.Label(card, style="CardMuted.TLabel", wraplength=900, justify="left",
                  text="西暦4桁と月2桁（例: 202401）。ファイル名の日付で選びます。202407 なら 20240701〜20240731 の"
                       "ファイル（記録はおおよそ 06/30 07時〜07/30 07時）です。").pack(anchor="w", pady=(8, 0))
        self.progress_row = ttk.Frame(card, style="CardInner.TFrame")
        self.progress_text = ttk.Label(self.progress_row, text="", style="Card.TLabel")
        self.progress_text.pack(side="left")
        self.progress_time = ttk.Label(self.progress_row, text="", style="CardMuted.TLabel")
        self.progress_time.pack(side="right")
        self.progress = ttk.Progressbar(card, maximum=100, length=520)
        self.result = ttk.Label(card, text="", style="Ok.TLabel", wraplength=900, justify="left")

        days = ttk.Frame(self.frame, style="Card.TFrame", padding=14)
        days.pack(fill="both", expand=True, pady=(12, 0))
        self.days_title = ttk.Label(days, text="日ごとの内訳", style="CardTitle.TLabel")
        self.days_title.pack(anchor="w")
        self.days = Table(days, height=8)
        self.days.set_columns([("ファイル", 260), ("シート名", 160), ("行", 60, "e"), ("ﾄｳﾛｸ", 60, "e"),
                               ("続き行", 70, "e"), ("ｷｬﾝｾﾙ", 70, "e"), ("理由付き", 80, "e"),
                               ("記録の期間", 260)])
        self.days.pack(fill="both", expand=True, pady=(6, 0))

        places = ttk.Frame(self.frame, style="Card.TFrame", padding=14)
        places.pack(fill="x", pady=(12, 0))
        head = ttk.Frame(places, style="CardInner.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="置き場所", style="CardTitle.TLabel").pack(side="left")
        ttk.Button(head, text="「設定」で変える",
                   command=lambda: window.show_tab(window.tab_settings)).pack(side="right")
        grid = ttk.Frame(places, style="CardInner.TFrame")
        grid.pack(fill="x", pady=(6, 0))
        self.place_labels = [labeled_value(grid, i, label, "—", style_prefix="Card")
                             for i, label in enumerate(("元フォルダ（読むだけ）", "対象ファイル", "CSV の保存先",
                                                        "ログの置き場所"))]

    # -- 入力 ------------------------------------------------------------
    def _digits_only(self, _event=None) -> None:
        digits = to_digits(self.month.get())[:6]
        if digits != self.month.get():
            self.month.set(digits)
            self.entry.icursor("end")

    # -- 状態 ------------------------------------------------------------
    def refresh(self, view: actions.StateView) -> None:
        s = view.settings
        texts = (str(s.source_dir), f"{s.file_prefix}YYYYMM*.xlsx（シート「{s.sheet_name}」）",
                 str(s.export_dir), str(s.log_dir))
        for label, text in zip(self.place_labels, texts):
            label.configure(text=text)
        if view.loaded:
            self.days_title.configure(text=f"日ごとの内訳  {view.month_label}・キャンセル {view.cancel_count}件・"
                                           f"理由付き登録 {view.reasoned_count}件")
            self.days.set_rows([(d.file, d.sheet or "—", d.rows, d.registrations, d.continuations, d.cancels,
                                 d.reasoned, d.period) for d in view.days])
            if not self.month.get():
                self.month.set(view.yyyymm)
        else:
            self.days_title.configure(text="日ごとの内訳")
            self.days.set_rows([])
            self.entry.focus_set()
        if jobs.get_registry().running() is not None:
            self._watch()

    # -- 取込 ------------------------------------------------------------
    def start(self, text: str) -> None:
        yyyymm = to_digits(text)
        self.result.pack_forget()
        ok, outcome = self.window.do(f"取込を始める（{yyyymm or '空'}）",
                                     lambda: actions.start_import(yyyymm), input={"yyyymm": yyyymm},
                                     quiet_refusal=True)
        if not ok:
            if isinstance(outcome, ops.Refused):
                self._show_result(False, str(outcome))
                self.entry.focus_set()
            return
        self._watch()

    def _watch(self) -> None:
        if self._watching:
            return
        self._watching = True
        self.button.state(["disabled"])
        self.progress_row.pack(fill="x", pady=(12, 2))
        self.progress.pack(anchor="w", fill="x")
        self._tick()

    def _tick(self) -> None:
        registry = jobs.get_registry()
        job = registry.running()
        if job is not None:
            self.progress["value"] = job.pct
            self.progress_text.configure(text=job.message or job.label)
            self.progress_time.configure(text=f"{round(job.elapsed_sec)}秒")
            self.window.say(job.message or job.label)
            self.frame.after(app_config.job_poll_ms(), self._tick)
            return
        self._watching = False
        self.button.state(["!disabled"])
        self.progress_row.pack_forget()
        self.progress.pack_forget()
        recent = registry.recent()
        if recent:
            last = recent[0]
            text = f"{last.label}: {last.summary}" if last.ok else (last.summary or last.error or "取込を止めました。")
            self._show_result(last.ok, text)
            self.window.say(f"{last.label}が終わりました" if last.ok else "取込を止めました")
        self.window.refresh()

    def _show_result(self, ok: bool, text: str) -> None:
        self.result.configure(text=("完了  " if ok else "止めました  ") + text,
                              style="Ok.TLabel" if ok else "Bad.TLabel")
        self.result.pack(anchor="w", fill="x", pady=(12, 0))
