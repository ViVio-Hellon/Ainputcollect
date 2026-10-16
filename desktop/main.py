"""窓を開いてから閉じるまで

- 窓を作る（Tk が使えなければ `DesktopUnavailable`。start_app がブラウザーで理由を出す）
- 0.5秒ごとに合図を見る（stop.bat の「止まって」・2回目の起動の「前に出て」）
- **本体を組み立てられなかったら**、窓に理由を出す。そのあいだも stop.bat で止まり、
  閉じれば終わる。誰も閉じなくても `FAILED_CLOSE_MS` で自分で終わる
  （Python が残ってアプリのフォルダーを消せなくなる、を起こさない）
"""
from __future__ import annotations

import signal
import tkinter as tk
from tkinter import ttk
from typing import Callable

from app_core import app_config, control, jobs, ops
from app_core.logging_utils import get_logger

from . import theme

log = get_logger("desktop.main")

POLL_MS = 500
FAILED_CLOSE_MS = 10 * 60 * 1000


class DesktopUnavailable(RuntimeError):
    """窓を出せない（tkinter が無い・画面が無い）。"""


def raise_window(root: tk.Tk) -> None:
    """最小化から戻して前に出す（2回目の起動のとき）。"""
    try:
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.after(400, lambda: root.attributes("-topmost", False))
        root.focus_force()
    except tk.TclError:
        pass


def run(*, on_ready: Callable[[], None] = lambda: None) -> str:
    """窓を出して、閉じるまで戻らない。終わった理由を返す。"""
    theme.set_dpi_awareness()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise DesktopUnavailable(f"窓を出せませんでした: {exc}") from exc
    root.title(f"{app_config.display_name()} {app_config.version_label()}")
    root.geometry("1280x820")
    fonts = theme.apply(root)
    state = {"reason": "", "signal": ""}

    def close(reason: str) -> None:
        if not state["reason"]:
            state["reason"] = reason
            log.info("窓を閉じます（%s）", reason)
        root.quit()

    def on_signal(signum, _frame) -> None:
        state["signal"] = f"シグナル {signum}"

    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, on_signal)
            except (ValueError, OSError):
                pass

    window = None
    try:
        from .window import MainWindow
        window = MainWindow(root, fonts, on_close=close)
    except Exception as exc:  # noqa: BLE001 - 理由を窓に出す
        failure = ops.unexpected(exc, label="本体の準備")
        _show_failure(root, fonts, exc, failure.event_id, close)
        root.after(FAILED_CLOSE_MS, lambda: close("起動に失敗した窓を自動で閉じた"))

    def poll() -> None:
        if state["signal"]:
            close(state["signal"])
            return
        for item in control.poll():
            kind = item.get("kind")
            nonce = str(item.get("nonce", ""))
            if kind == "show":
                raise_window(root)
                control.reply(nonce, shown=True)
            elif kind == "stop":
                busy = jobs.get_registry().busy_labels() if window is not None else []
                if busy and not item.get("force"):
                    control.reply(nonce, busy=True, running=busy)
                    continue
                control.reply(nonce, stopping=True)
                close("stop.bat" + ("（--force）" if item.get("force") else ""))
                return
        root.after(POLL_MS, poll)

    root.after(POLL_MS, poll)
    on_ready()
    try:
        root.mainloop()
    except KeyboardInterrupt:
        state["reason"] = state["reason"] or "Ctrl+C"
    try:
        root.destroy()
    except tk.TclError:
        pass
    return state["reason"] or "窓を閉じた"


def _show_failure(root: tk.Tk, fonts: theme.Fonts, exc: BaseException, event_id: str,
                  close: Callable[[str], None]) -> None:
    for child in root.winfo_children():
        child.destroy()
    root.geometry("820x340")
    from app_core import app_config as cfg
    box = ttk.Frame(root, padding=28)
    box.pack(fill="both", expand=True)
    ttk.Label(box, text="起動できませんでした", font=fonts.title, foreground=theme.BAD).pack(anchor="w")
    ttk.Label(box, text=f"本体の準備に失敗しました: {exc}", wraplength=900, justify="left") \
        .pack(anchor="w", pady=(12, 4))
    ttk.Label(box, text=f"エラー番号 {event_id}", font=fonts.value).pack(anchor="w", pady=4)
    ttk.Label(box, style="Warn.TLabel", wraplength=900, justify="left",
              text="アプリのフォルダーの一部が欠けているか、設定ファイルが壊れている可能性があります。"
                   "この窓を閉じてから、アプリのフォルダーを置き直してください。\n"
                   "この窓は stop.bat でも閉じます。閉じなくても10分で自動で閉じます。").pack(anchor="w", fill="x", pady=8)
    ttk.Label(box, text=f"ログ: {cfg.local_dir('logs')}", style="Muted.TLabel").pack(anchor="w")
    ttk.Button(box, text="閉じる", command=lambda: close("起動に失敗した窓を閉じた")).pack(anchor="e", pady=(16, 0))
    root.protocol("WM_DELETE_WINDOW", lambda: close("起動に失敗した窓を閉じた"))
