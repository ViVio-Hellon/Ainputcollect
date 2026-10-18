"""カレンダーで日付を選ぶ部品（tkinter には無いので、標準ライブラリの calendar で作る）

    DateField       … 日付の欄（2024/07/01）＋「▼」ボタン。欄に打ち込んでもよい
    CalendarPopup   … ボタンで開く月のカレンダー。日をクリック（または Enter）で決まる

カレンダーの見方:
    太字の日      … 元フォルダに、その日付の日次ファイルがある（印が渡されたとき）
    薄い日        … ファイルが無い（選べるが、取り込むものは無い）
    塗った日      … いま選んでいる日（開始日・終了日）。間の日は薄く塗る
    枠の付いた日  … 今日

見出しの ◀ ▶ で月、« » で年を替える。
キー: ← → で1日、↑ ↓ で1週、PageUp / PageDown で月、Home で今日、Enter で決める、Esc で閉じる。
"""
from __future__ import annotations

import calendar
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk
from typing import Callable, Iterable, Optional

from app.services.collect import parse_day

from . import theme

WEEK = ("日", "月", "火", "水", "木", "金", "土")
SUNDAY = "#b3261e"
SATURDAY = "#1d5fa8"
OUTSIDE = "#b9c5cd"        # 前後の月の日
NO_FILE = "#8d9aa3"        # ファイルが無い日
TODAY_RING = theme.ACCENT

Span = Callable[[], tuple]          # () -> (開始日, 終了日)。塗る範囲


def fmt(day: Optional[date]) -> str:
    return day.strftime("%Y/%m/%d") if day else ""


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def month_cells(year: int, month: int) -> list[date]:
    """日曜始まり 6週ぶん（42日）。前後の月の日も入る。"""
    first = date(year, month, 1)
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return [start + timedelta(days=i) for i in range(42)]


class CalendarPopup:
    """月のカレンダー。日を選ぶと `on_pick(date)` を呼んで閉じる。"""

    def __init__(self, anchor: tk.Misc, fonts, *, selected: Optional[date], on_pick: Callable[[date], None],
                 marks: Optional[Iterable[date]] = None, span: Optional[Span] = None,
                 title: str = "日付を選ぶ", today: Optional[date] = None) -> None:
        self.fonts = fonts
        self.on_pick = on_pick
        self.marks = set(marks or ())
        self.span = span
        self.today = today or date.today()
        self.cursor = selected or self.today
        self.selected = selected
        self.shown = self.cursor.replace(day=1)

        top = self.top = tk.Toplevel(anchor.winfo_toplevel())
        top.title(title)
        top.resizable(False, False)
        top.configure(background=theme.SURFACE)
        top.transient(anchor.winfo_toplevel())

        head = tk.Frame(top, background=theme.SURFACE)
        head.pack(fill="x", padx=10, pady=(10, 4))
        for text, months, side in (("«", -12, "left"), ("◀", -1, "left"), ("»", 12, "right"), ("▶", 1, "right")):
            ttk.Button(head, text=text, width=3, style="Small.TButton",
                       command=lambda m=months: self.move_month(m)) \
                .pack(side=side, padx=1)
        self.caption = tk.Label(head, text="", font=fonts.bold, background=theme.SURFACE, foreground=theme.INK)
        self.caption.pack(side="left", expand=True)

        grid = tk.Frame(top, background=theme.SURFACE)
        grid.pack(padx=10)
        for col, name in enumerate(WEEK):
            color = SUNDAY if col == 0 else (SATURDAY if col == 6 else theme.MUTED)
            tk.Label(grid, text=name, font=fonts.body, foreground=color, background=theme.SURFACE, width=4) \
                .grid(row=0, column=col, pady=(0, 2))
        self.cells: list[tk.Label] = []
        self.cell_days: list[date] = []
        for i in range(42):
            cell = tk.Label(grid, text="", width=4, height=1, font=fonts.body, background=theme.SURFACE,
                            highlightthickness=2, highlightbackground=theme.SURFACE, cursor="hand2")
            cell.grid(row=1 + i // 7, column=i % 7, padx=1, pady=1, ipady=3)
            cell.bind("<Button-1>", lambda e, n=i: self.pick(self.cell_days[n]))
            cell.bind("<Enter>", lambda e, n=i: self.hover(n))
            self.cells.append(cell)

        foot = tk.Frame(top, background=theme.SURFACE)
        foot.pack(fill="x", padx=10, pady=(6, 10))
        self.legend = tk.Label(foot, text="", font=fonts.body, foreground=theme.MUTED, background=theme.SURFACE,
                               justify="left")
        self.legend.pack(side="left")
        ttk.Button(foot, text="閉じる", command=self.close).pack(side="right")
        self.today_button = ttk.Button(foot, text=f"今日（{self.today:%m/%d}）", command=lambda: self.pick(self.today))
        self.today_button.pack(side="right", padx=6)

        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Up>", -7), ("<Down>", 7)):
            top.bind(key, lambda e, s=step: self.move_cursor(s))
        top.bind("<Prior>", lambda e: self.move_month(-1))
        top.bind("<Next>", lambda e: self.move_month(1))
        top.bind("<Home>", lambda e: self.set_cursor(self.today))
        top.bind("<Return>", lambda e: self.pick(self.cursor))
        top.bind("<KP_Enter>", lambda e: self.pick(self.cursor))
        top.bind("<Escape>", lambda e: self.close())
        top.bind("<MouseWheel>", lambda e: self.move_month(-1 if e.delta > 0 else 1))
        top.bind("<Button-4>", lambda e: self.move_month(-1))
        top.bind("<Button-5>", lambda e: self.move_month(1))
        top.protocol("WM_DELETE_WINDOW", self.close)

        self.paint()
        self._place(anchor)
        top.focus_set()
        top.after(10, self._grab)

    # -- 置き場所 ---------------------------------------------------------
    def _place(self, anchor: tk.Misc) -> None:
        """欄のすぐ下に出す。画面からはみ出すなら上へ・左へずらす。"""
        top = self.top
        top.update_idletasks()
        width, height = top.winfo_reqwidth(), top.winfo_reqheight()
        x = anchor.winfo_rootx()
        y = anchor.winfo_rooty() + anchor.winfo_height() + 2
        screen_w, screen_h = top.winfo_screenwidth(), top.winfo_screenheight()
        if x + width > screen_w:
            x = max(0, screen_w - width - 8)
        if y + height > screen_h - 40:
            y = max(0, anchor.winfo_rooty() - height - 2)
        top.geometry(f"+{x}+{y}")

    def _grab(self) -> None:
        try:
            self.top.grab_set()
        except tk.TclError:
            pass  # まだ出ていない・もう閉じた

    # -- 動き ------------------------------------------------------------
    def move_month(self, months: int) -> None:
        self.shown = add_months(self.shown, months)
        self.cursor = add_months(self.cursor, months)
        self.paint()

    def move_cursor(self, days: int) -> None:
        self.set_cursor(self.cursor + timedelta(days=days))

    def set_cursor(self, day: date) -> None:
        self.cursor = day
        self.shown = day.replace(day=1)
        self.paint()

    def hover(self, index: int) -> None:
        day = self.cell_days[index]
        if day.month == self.shown.month and day != self.cursor:
            self.cursor = day
            self.paint()

    def pick(self, day: date) -> None:
        self.close()
        self.on_pick(day)

    def close(self) -> None:
        try:
            self.top.grab_release()
            self.top.destroy()
        except tk.TclError:
            pass

    # -- 描く ------------------------------------------------------------
    def paint(self) -> None:
        year, month = self.shown.year, self.shown.month
        in_month = [d for d in self.marks if (d.year, d.month) == (year, month)]
        files = f"（ファイル {len(in_month)}件）" if self.marks else ""
        self.caption.configure(text=f"{year}年{month}月{files}")
        start, end = self.span() if self.span else (None, None)
        if start and end and start > end:
            start, end = end, start
        self.cell_days = month_cells(year, month)
        for cell, day in zip(self.cells, self.cell_days):
            inside = day.month == month
            has_file = day in self.marks
            weekday = (day.weekday() + 1) % 7
            if not inside:
                color = OUTSIDE
            elif self.marks and not has_file:
                color = NO_FILE
            else:
                color = SUNDAY if weekday == 0 else (SATURDAY if weekday == 6 else theme.INK)
            background = theme.SURFACE
            if start and end and start <= day <= end and inside:
                background = theme.ACCENT_SOFT
            if day in (start, end, self.selected) and inside:
                background, color = theme.ACCENT, "#ffffff"
            ring = theme.SURFACE
            if day == self.today:
                ring = TODAY_RING
            if day == self.cursor and inside:
                ring = theme.INK
            bold = has_file or (not self.marks and inside)
            cell.configure(text=str(day.day), foreground=color, background=background,
                           highlightbackground=ring, highlightcolor=ring,
                           font=self.fonts.bold if bold and inside else self.fonts.body)
        lines = ["太字の日＝日次ファイルあり・薄い日＝なし"] if self.marks else []
        lines.append("← → ↑ ↓ で動かして Enter・Esc で閉じる")
        self.legend.configure(text="\n".join(lines))


class DateField(ttk.Frame):
    """日付の欄 ＋ カレンダーを開くボタン。値は `value()`（date か None）。"""

    def __init__(self, master: tk.Misc, fonts, *, value: Optional[date] = None,
                 on_change: Optional[Callable[[Optional[date]], None]] = None,
                 marks: Optional[Callable[[], Iterable[date]]] = None, span: Optional[Span] = None,
                 title: str = "日付を選ぶ", style: str = "CardInner.TFrame", font=None) -> None:
        super().__init__(master, style=style)
        self.fonts = fonts
        self.on_change = on_change
        self.marks = marks
        self.span = span
        self.title = title
        self.popup: Optional[CalendarPopup] = None
        self.var = tk.StringVar(value=fmt(value))
        self._last = value
        self.entry = ttk.Entry(self, textvariable=self.var, width=11, font=font or fonts.body)
        self.entry.pack(side="left")
        self.button = ttk.Button(self, text="▼", width=3, style="Small.TButton", command=self.open)
        self.button.pack(side="left", padx=(2, 0))
        self.entry.bind("<FocusOut>", lambda e: self.commit())
        self.entry.bind("<Return>", lambda e: self.commit(), add="+")
        self.entry.bind("<Alt-Down>", lambda e: self.open())
        self.entry.bind("<F4>", lambda e: self.open())
        self.entry.bind("<Double-Button-1>", lambda e: self.open())

    # -- 値 ---------------------------------------------------------------
    def value(self) -> Optional[date]:
        return parse_day(self.var.get())

    def text(self) -> str:
        return self.var.get().strip()

    def set(self, day: Optional[date], *, notify: bool = False) -> None:
        self.var.set(fmt(day))
        changed = day != self._last
        self._last = day
        if notify and changed and self.on_change:
            self.on_change(day)

    def commit(self) -> None:
        """打ち込んだ文字を 2024/07/01 の形に揃える（読めない文字はそのまま残し、取込のときに断る）。"""
        day = self.value()
        if day is not None:
            self.set(day, notify=True)

    def state(self, spec=None):  # noqa: D401 - ttk の state と同じ形
        if spec is not None:
            self.entry.state(spec)
            self.button.state(spec)
        return self.entry.state()

    # -- カレンダー -------------------------------------------------------
    def open(self) -> None:
        if "disabled" in self.entry.state():
            return
        marks = self.marks() if self.marks else None
        self.popup = CalendarPopup(self.entry, self.fonts, selected=self.value(), marks=marks, span=self.span,
                                   title=self.title, on_pick=lambda d: self.set(d, notify=True))
