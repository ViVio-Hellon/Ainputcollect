"""窓の骨組み ── 上の帯（取り込んである月）・タブ・知らせ・操作の包み"""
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
    """窓1つ。タブは取込・キャンセル一覧・理由付き登録・ロット履歴・設定・ログ。"""

    def __init__(self, root: tk.Tk, fonts: theme.Fonts, *, on_close: Callable[[str], None]) -> None:
        self.root = root
        self.fonts = fonts
        self._on_close = on_close
        self.background = Background(root)
        self.view: Optional[actions.StateView] = None
        root.title(self.title())
        root.minsize(960, 640)
        root.report_callback_exception = self._callback_error
        root.protocol("WM_DELETE_WINDOW", self.ask_close)

        self._build_bar()
        self.stale = ttk.Frame(root, style="TFrame")
        self.stale_text = ttk.Label(self.stale, text="", style="Warn.TLabel")
        self.stale_text.pack(side="left", fill="x", expand=True)
        ttk.Button(self.stale, text="取り込み直す", command=self.recollect).pack(side="right", padx=8)

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(8, 4))
        from .tab_import import ImportTab
        from .tab_logs import LogsTab
        from .tab_lot import LotTab
        from .tab_rows import RowsTab
        from .tab_settings import SettingsTab
        self.tab_import = ImportTab(self)
        self.tab_cancels = RowsTab(self, "cancels")
        self.tab_reasoned = RowsTab(self, "reasoned")
        self.tab_lot = LotTab(self)
        self.tab_settings = SettingsTab(self)
        self.tab_logs = LogsTab(self)
        self.tabs = [self.tab_import, self.tab_cancels, self.tab_reasoned, self.tab_lot,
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
