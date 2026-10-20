"""窓の骨組み ── 上の帯（取り込んである期間）・端末IDの絞り込み・タブ・知らせ・操作の包み"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable, Optional

from app import actions
from app_core import app_config, event_log, jobs, ops
from app_core.logging_utils import get_logger

from . import theme
from .widgets import Background, center_over

log = get_logger("desktop")


class MainWindow:
    """窓1つ。タブは取込・端末ごと・キャンセル一覧・理由付き登録・ロット履歴・設定・ログ。

    端末IDの絞り込み（`terminal`。"" は全部の端末）は窓に1つ。キャンセル一覧・理由付き登録・
    ロット履歴が同じ値で絞る。
    """

    def __init__(self, root: tk.Tk, fonts: theme.Fonts, *, on_close: Callable[[str], None]) -> None:
        self.root = root
        self.fonts = fonts
        self._on_close = on_close
        self.background = Background(root)
        self.view: Optional[actions.StateView] = None
        self.terminal = ""                 # 端末IDの絞り込み（"" は全部の端末）
        self._lines: dict = {}             # 端末ID → ライン名（端末IDマスタ）
        self._terminal_keys: list[str] = [""]
        root.title(self.title())
        root.minsize(960, 640)
        root.report_callback_exception = self._callback_error
        root.protocol("WM_DELETE_WINDOW", self.ask_close)

        self._build_bar()
        self.stale = ttk.Frame(root, style="TFrame")
        self.stale_text = ttk.Label(self.stale, text="", style="Warn.TLabel")
        self.stale_text.pack(side="left", fill="x", expand=True)
        ttk.Button(self.stale, text="取り込み直す", command=self.recollect).pack(side="right", padx=8)
        self._build_filter()

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(8, 4))
        from .tab_import import ImportTab
        from .tab_logs import LogsTab
        from .tab_lot import LotTab
        from .tab_rows import RowsTab
        from .tab_settings import SettingsTab
        from .tab_sheet import SheetTab
        from .tab_terminals import TerminalsTab
        self.tab_import = ImportTab(self)
        self.tab_terminals = TerminalsTab(self)
        self.tab_cancels = RowsTab(self, "cancels")
        self.tab_reasoned = RowsTab(self, "reasoned")
        self.tab_sheet = SheetTab(self)
        self.tab_lot = LotTab(self)
        self.tab_settings = SettingsTab(self)
        self.tab_logs = LogsTab(self)
        self.tabs = [self.tab_import, self.tab_terminals, self.tab_cancels, self.tab_reasoned, self.tab_sheet, self.tab_lot,
                     self.tab_settings, self.tab_logs]
        for tab in self.tabs:
            self.notebook.add(tab.frame, text=tab.title)
        self.notebook.bind("<<NotebookTabChanged>>", self._tab_changed)

        self.status = ttk.Label(root, text="", style="Muted.TLabel", anchor="w")
        self.status.pack(fill="x", padx=14, pady=(0, 6))
        self.refresh()

    # -- 見た目 ----------------------------------------------------------
    @staticmethod
    def title() -> str:
        return f"{app_config.display_name()} {app_config.version_label()}"

    def _build_bar(self) -> None:
        bar = ttk.Frame(self.root, style="Bar.TFrame", padding=(16, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text=app_config.display_name(), style="Bar.TLabel").pack(side="left")
        ttk.Label(bar, text=app_config.version_label(), style="BarMuted.TLabel").pack(side="left", padx=(8, 16))
        self.chips = ttk.Frame(bar, style="Bar.TFrame")
        self.chips.pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="終了", command=self.ask_close).pack(side="right")

    def _build_filter(self) -> None:
        """端末IDの絞り込み（取り込んだあとだけ出す）。"""
        strip = self.filter_strip = ttk.Frame(self.root, style="Card.TFrame", padding=(12, 6))
        ttk.Label(strip, text="端末ID", style="Card.TLabel", font=self.fonts.bold).pack(side="left")
        self.terminal_box = ttk.Combobox(strip, state="readonly", width=46, font=self.fonts.mono_font)
        self.terminal_box.pack(side="left", padx=8)
        self.terminal_box.bind("<<ComboboxSelected>>",
                               lambda e: self.set_terminal(self._terminal_keys[max(0, self.terminal_box.current())]))
        self.terminal_clear = ttk.Button(strip, text="全部の端末に戻す", command=lambda: self.set_terminal(""))
        self.terminal_clear.pack(side="left")
        self.terminal_note = ttk.Label(strip, text="", style="CardMuted.TLabel")
        self.terminal_note.pack(side="left", padx=12)

    def _paint_filter(self) -> None:
        view = self.view
        if not view or not view.loaded:
            self.filter_strip.pack_forget()
            return
        keys = [""] + [t.terminal for t in view.terminals]
        if self.terminal not in keys:
            self.terminal = ""
        self._terminal_keys = keys
        self._lines = {t.terminal: t.line for t in view.terminals}
        values = ["全部の端末"] + [f"{t.name}（{t.terminal}）  ﾄｳﾛｸ {t.registrations}・ｷｬﾝｾﾙ {t.cancels}・理由付き {t.reasoned}"
                                   if t.line else
                                   f"{t.terminal}  ﾄｳﾛｸ {t.registrations}・ｷｬﾝｾﾙ {t.cancels}・理由付き {t.reasoned}"
                                   for t in view.terminals]
        self.terminal_box.configure(values=values)
        self.terminal_box.current(keys.index(self.terminal))
        self.terminal_clear.state(["!disabled"] if self.terminal else ["disabled"])
        self.terminal_note.configure(
            text=(f"キャンセル一覧・理由付き登録・格納シート・ロット履歴を、{self.terminal_text(self.terminal)} の行だけにしています"
                  if self.terminal else "選ぶと、キャンセル一覧・理由付き登録・格納シート（全部の行）・ロット履歴をその端末IDの行だけにします"),
            style="CardWarn.TLabel" if self.terminal else "CardMuted.TLabel")
        self.filter_strip.pack(fill="x", padx=12, pady=(8, 0), before=self.notebook)

    def set_terminal(self, terminal: str) -> None:
        """端末IDで絞る（"" で全部の端末）。絞る一覧を描き直す。"""
        if terminal == self.terminal and self.view is not None:
            self._paint_filter()
            return
        self.terminal = terminal
        ops.remember(f"端末ID: {terminal or '全部'}")
        self._paint_filter()
        for tab in (self.tab_terminals, self.tab_cancels, self.tab_reasoned, self.tab_sheet, self.tab_lot):
            tab.refresh(self.view)
        self.say(f"{self.terminal_text(terminal)} の行だけにしました" if terminal else "全部の端末に戻しました")

    def lines_for(self) -> dict:
        """端末ID → ライン名（端末IDマスタ。取り込んだ端末だけ）。"""
        return dict(getattr(self, "_lines", {}))

    def terminal_text(self, terminal: str) -> str:
        """「端末ID I6（L-1）」。ライン名は端末IDマスタから（無ければ端末IDだけ）。"""
        line = getattr(self, "_lines", {}).get(terminal, "")
        return f"端末ID {terminal}（{line}）" if line else f"端末ID {terminal}"

    def current_screen(self) -> str:
        try:
            index = self.notebook.index(self.notebook.select())
        except tk.TclError:
            return ""
        return self.tabs[index].name if 0 <= index < len(self.tabs) else ""

    def show_tab(self, tab) -> None:
        self.notebook.select(tab.frame)

    def set_tab_title(self, tab, text: str) -> None:
        self.notebook.tab(tab.frame, text=text)

    def _tab_changed(self, _event=None) -> None:
        index = self.notebook.index(self.notebook.select())
        tab = self.tabs[index]
        ops.remember(f"タブ: {tab.name}")
        if hasattr(tab, "shown"):
            tab.shown()

    def say(self, text: str) -> None:
        self.status.configure(text=text)

    # -- 状態 ------------------------------------------------------------
    def refresh(self) -> None:
        """取り込んである月が変わったら（取込が終わったら）、全部のタブを描き直す。"""
        self.view = actions.state_view()
        for child in self.chips.winfo_children():
            child.destroy()
        for i, text in enumerate(self.view.chips):
            muted = not self.view.loaded or i == len(self.view.chips) - 1
            ttk.Label(self.chips, text=text, style="ChipMuted.TLabel" if muted else "Chip.TLabel") \
                .pack(side="left", padx=3)
        changed = self.view.changed or []
        if self.view.loaded and changed:
            more = f" ほか{len(changed) - 3}件" if len(changed) > 3 else ""
            self.stale_text.configure(text=f"取り込んだあとで元のファイルが変わりました: "
                                           f"{'、'.join(changed[:3])}{more}。")
            self.stale.pack(fill="x", padx=12, pady=(8, 0), after=self.chips.master)
        else:
            self.stale.pack_forget()
        if self.view.settings.load_error:
            self.say(f"【注意】{self.view.settings.load_error}")
        self._paint_filter()
        for tab in self.tabs:
            if hasattr(tab, "refresh"):
                tab.refresh(self.view)

    def recollect(self) -> None:
        if self.view and self.view.loaded:
            self.show_tab(self.tab_import)
            self.tab_import.start_span(self.view.span)

    # -- 操作 ------------------------------------------------------------
    def do(self, label: str, work: Callable[[], Any], *, input: Optional[dict] = None,  # noqa: A002
           record_ok: bool = True, quiet_refusal: bool = False) -> tuple[bool, Any]:
        """ボタン1つぶんの操作。断りと思わぬエラーは窓に出す。(できたか, 結果) を返す。"""
        try:
            return True, ops.perform(label, work, screen=self.current_screen(), input=input,
                                     record_ok=record_ok)
        except ops.Refused as exc:
            if not quiet_refusal:
                messagebox.showwarning(app_config.display_name(), str(exc), parent=self.root)
            return False, exc
        except ops.Failed as exc:
            self.show_failure(exc)
            return False, exc

    def show_failure(self, exc: ops.Failed) -> None:
        ErrorDialog(self, exc.event_id, str(exc))

    def failed_in_background(self, label: str, error: BaseException) -> None:
        """裏で動かした仕事が思わぬエラーで落ちたとき。"""
        if isinstance(error, ops.Refused):
            messagebox.showwarning(app_config.display_name(), str(error), parent=self.root)
            return
        if isinstance(error, ops.Failed):
            self.show_failure(error)
            return
        self.show_failure(ops.unexpected(error, label=label))

    def _callback_error(self, exc_type, exc, tb) -> None:
        """ボタンの処理の中で拾われなかったエラー。番号を付けて残し、窓に出す（窓は落とさない）。"""
        if exc is None:
            exc = exc_type()
        exc.__traceback__ = tb
        self.show_failure(ops.unexpected(exc, label=f"窓の操作（{self.current_screen()}）"))

    def goto_log(self, event_id: str) -> None:
        self.show_tab(self.tab_logs)
        self.tab_logs.open_sheet(event_id)

    # -- 終わる ----------------------------------------------------------
    def ask_close(self) -> None:
        busy = jobs.get_registry().busy_labels()
        if busy and not messagebox.askyesno(
                app_config.display_name(),
                f"{'、'.join(busy)}の途中です。中断して終了しますか？\n（取り込んだ途中のものは残りません）",
                parent=self.root, icon="warning"):
            return
        self.close("窓を閉じた" if not busy else f"窓を閉じた（{'、'.join(busy)}を中断）")

    def close(self, reason: str) -> None:
        try:
            event_log.flush(2.0)
        finally:
            self._on_close(reason)


class ErrorDialog:
    """思わぬエラーの知らせ。番号を大きく出し、「ログで見る」でなぜなぜシートへ。"""

    def __init__(self, window: MainWindow, event_id: str, message: str) -> None:
        top = tk.Toplevel(window.root)
        top.title("思わぬエラー")
        top.transient(window.root)
        top.configure(background=theme.SURFACE, padx=20, pady=16)
        tk.Label(top, text="思わぬエラーが起きました", font=window.fonts.big, foreground=theme.BAD,
                 background=theme.SURFACE).pack(anchor="w")
        tk.Label(top, text=f"エラー番号  {event_id}", font=window.fonts.value, background=theme.SURFACE) \
            .pack(anchor="w", pady=(8, 4))
        tk.Label(top, text=message.replace(f"（エラー番号 {event_id}）", ""), wraplength=460, justify="left",
                 background=theme.SURFACE).pack(anchor="w")
        row = tk.Frame(top, background=theme.SURFACE)
        row.pack(fill="x", pady=(14, 0))

        def go() -> None:
            top.destroy()
            window.goto_log(event_id)

        ttk.Button(row, text="ログで見る", command=go).pack(side="right")
        ttk.Button(row, text="閉じる", command=top.destroy).pack(side="right", padx=8)
        top.bind("<Escape>", lambda e: top.destroy())
        center_over(top, window.root)
        window.say(f"思わぬエラーが起きました（エラー番号 {event_id}）")
