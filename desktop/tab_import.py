"""「取込」タブ ── 期間をカレンダーで選んで取り込む（VBA: CommandButton1。VBA は年月6桁＝1か月分だけ）"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from tkinter import ttk
from typing import Optional

from app import actions
from app.services.collect import MAX_DAYS, Span
from app_core import app_config, jobs, ops

from .calendar_picker import DateField, add_months, fmt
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

    def __init__(self, window, *, today: Optional[date] = None) -> None:
        self.window = window
        self.frame = ttk.Frame(window.notebook, padding=12)
        self._watching = False
        self._shown_span: Optional[Span] = None
        self.dates: set = set()            # 元フォルダにある日次ファイルの日付（カレンダーの太字）
        self.today = today or date.today()

        card = ttk.Frame(self.frame, style="Card.TFrame", padding=14)
        card.pack(fill="x")
        row = ttk.Frame(card, style="CardInner.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="期間", style="Card.TLabel", font=window.fonts.bold).pack(side="left")
        span = lambda: (self.start_field.value(), self.end_field.value())  # noqa: E731
        common = dict(marks=lambda: self.dates, span=span, font=window.fonts.big)
        self.start_field = DateField(row, window.fonts, value=self.today.replace(day=1),
                                     on_change=self._start_changed, title="開始日を選ぶ", **common)
        self.start_field.pack(side="left", padx=(8, 4))
        ttk.Label(row, text="〜", style="Card.TLabel", font=window.fonts.bold).pack(side="left")
        self.end_field = DateField(row, window.fonts, value=self.today, on_change=self._end_changed,
                                   title="終了日を選ぶ", **common)
        self.end_field.pack(side="left", padx=(4, 10))
        for field in (self.start_field, self.end_field):
            field.entry.bind("<Return>", lambda e: self.start_selected(), add="+")
        self.button = ttk.Button(row, text="取り込む", style="Primary.TButton", command=self.start_selected)
        self.button.pack(side="left")
        self.span_info = ttk.Label(row, text="", style="CardMuted.TLabel")
        self.span_info.pack(side="left", padx=12)

        quick = ttk.Frame(card, style="CardInner.TFrame")
        quick.pack(fill="x", pady=(8, 0))
        ttk.Label(quick, text="すぐ選ぶ", style="CardMuted.TLabel").pack(side="left", padx=(0, 6))
        self.quick_buttons = {}
        for key, text in (("this_month", "今月"), ("last_month", "先月"), ("week", "直近7日"),
                          ("whole_month", "開始日の月の全部")):
            button = ttk.Button(quick, text=text, command=lambda k=key: self.quick(k))
            button.pack(side="left", padx=2)
            self.quick_buttons[key] = button
        ttk.Label(card, style="CardMuted.TLabel", wraplength=1000, justify="left",
                  text=f"「▼」でカレンダーを開いて、開始日と終了日を選びます（欄に 2024/07/01 の形で打ち込んでも"
                       f"かまいません）。ファイル名の日付で選びます。20240701 のファイルは、記録がおおよそ "
                       f"06/30 07時〜07/01 07時です。一度に {MAX_DAYS}日まで。カレンダーの太字の日は、元フォルダに"
                       f"日次ファイルがある日です。").pack(anchor="w", pady=(8, 0))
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
                                                        "ログの置き場所", "端末IDマスタ"))]

    # -- 期間 ------------------------------------------------------------
    def set_span(self, start: date, end: date) -> None:
        self.start_field.set(start)
        self.end_field.set(end)
        self._update_info()

    def _start_changed(self, day: Optional[date]) -> None:
        end = self.end_field.value()
        if day and end and end < day:          # 開始日を終了日より後にしたら、終了日を合わせる
            self.end_field.set(day)
        self._update_info()

    def _end_changed(self, day: Optional[date]) -> None:
        start = self.start_field.value()
        if day and start and start > day:
            self.start_field.set(day)
        self._update_info()

    def quick(self, key: str) -> None:
        today = self.today
        if key == "this_month":
            self.set_span(today.replace(day=1), today)
        elif key == "last_month":
            first = add_months(today.replace(day=1), -1)
            self.set_span(first, first.replace(day=calendar.monthrange(first.year, first.month)[1]))
        elif key == "week":
            self.set_span(today - timedelta(days=6), today)
        elif key == "whole_month":
            base = self.start_field.value() or today
            first = base.replace(day=1)
            self.set_span(first, first.replace(day=calendar.monthrange(first.year, first.month)[1]))

    def _update_info(self) -> None:
        start, end = self.start_field.value(), self.end_field.value()
        if not (start and end) or start > end:
            self.span_info.configure(text="", style="CardMuted.TLabel")
            return
        days = (end - start).days + 1
        files = sum(1 for d in self.dates if start <= d <= end)
        text = f"{Span(start, end).label}・{days}日間"
        if self.dates:
            text += f"・ファイル {files}件"
        if days > MAX_DAYS:
            text += f"（{MAX_DAYS}日を超えています）"
        self.span_info.configure(text=text, style="CardWarn.TLabel" if days > MAX_DAYS or (self.dates and not files)
                                 else "CardMuted.TLabel")

    def load_dates(self) -> None:
        """元フォルダの日次ファイルの日付を裏で読む（共有フォルダーは遅いことがあるので）。"""
        def done(dates, error) -> None:
            if error is None:
                self.dates = dates
                self._update_info()
        self.window.background.run(actions.file_dates, done)

    # -- 状態 ------------------------------------------------------------
    def refresh(self, view: actions.StateView) -> None:
        s = view.settings
        texts = (str(s.source_dir), f"{s.file_prefix}YYYYMMDD*.xlsx（シート「{s.sheet_name}」）",
                 str(s.export_dir), str(s.log_dir / app_config.log_name()), str(s.master_dir / "端末IDマスタ.csv"))
        for label, text in zip(self.place_labels, texts):
            label.configure(text=text)
        if view.loaded:
            self.days_title.configure(text=f"日ごとの内訳  {view.span_label}・キャンセル {view.cancel_count}件・"
                                           f"理由付き登録 {view.reasoned_count}件")
            self.days.set_rows([(d.file, d.sheet or "—", d.rows, d.registrations, d.continuations, d.cancels,
                                 d.reasoned, d.period) for d in view.days])
            if view.span != self._shown_span:      # 取り込んだ期間を欄に出す（手で変えた欄は消さない）
                self._shown_span = view.span
                self.set_span(view.span.start, view.span.end)
        else:
            self.days_title.configure(text="日ごとの内訳")
            self.days.set_rows([])
            self.start_field.entry.focus_set()
        self.load_dates()
        self._update_info()
        if jobs.get_registry().running() is not None:
            self._watch()

    # -- 取込 ------------------------------------------------------------
    def start_selected(self) -> None:
        self.start_field.commit()
        self.end_field.commit()
        self.start(self.start_field.text(), self.end_field.text())

    def start(self, start_text: str, end_text: Optional[str] = None) -> None:
        """期間（開始日, 終了日）で取り込む。`start("202407")` のように年月6桁ならその月の全部。"""
        if end_text is None:
            yyyymm = to_digits(start_text)
            label, work, given = yyyymm or "空", (lambda: actions.start_import(yyyymm)), {"yyyymm": yyyymm}
            if len(yyyymm) == 6 and 1 <= int(yyyymm[4:]) <= 12:
                whole = Span.month(yyyymm)
                self.set_span(whole.start, whole.end)
        else:
            label = f"{start_text or '空'}〜{end_text or '空'}"
            work, given = (lambda: actions.start_import(start_text, end_text)), {"start": start_text, "end": end_text}
        self.result.pack_forget()
        ok, outcome = self.window.do(f"取込を始める（{label}）", work, input=given, quiet_refusal=True)
        if not ok:
            if isinstance(outcome, ops.Refused):
                self._show_result(False, str(outcome))
                field = self.end_field if outcome.field == "end" else self.start_field
                field.entry.focus_set()
            return
        self._watch()

    def start_span(self, span: Span) -> None:
        self.set_span(span.start, span.end)
        self.start(fmt(span.start), fmt(span.end))

    def _watch(self) -> None:
        if self._watching:
            return
        self._watching = True
        for widget in (self.button, self.start_field, self.end_field, *self.quick_buttons.values()):
            widget.state(["disabled"])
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
        for widget in (self.button, self.start_field, self.end_field, *self.quick_buttons.values()):
            widget.state(["!disabled"])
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
