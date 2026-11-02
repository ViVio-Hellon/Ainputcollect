#!/usr/bin/env python3
"""Python 側の起動開始点（基盤仕様書 2.5）

業務の処理はここに書かない。VER2.0.0 から、ブラウザーではなく Python の窓（tkinter）を開く。

    Start.vbs（通常）/ start.bat（診断）
        └─ start_app.py            ← ここ
             ├─ 実行環境の確認      （Python の版・tkinter・ローカル領域に書けるか・設定）
             ├─ launch_guard        （多重起動の判定。動いていれば、その窓を前に出して終わる）
             └─ desktop.main        （窓を開いて、閉じるまで待つ）

使い方:

    python start_app.py            ふつうに起動する
    python start_app.py --check    環境の確認だけして終わる（診断用）
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

MIN_PYTHON = (3, 9)


class StartupError(RuntimeError):
    """利用者に見せる、次の行動が分かる形のエラー。"""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


# ------------------------------------------------------------------
# 1. 実行環境の確認
# ------------------------------------------------------------------
def check_python_version() -> None:
    if sys.version_info < MIN_PYTHON:
        raise StartupError(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 以上が必要です（いまは {sys.version.split()[0]}）",
            "新しい Python を入れてください。")


def point_pycache_to_local() -> None:
    """Python のキャッシュをローカル領域へ向ける（共有のアプリフォルダに __pycache__ を作らない）。"""
    from app_core import app_config
    try:
        folder = app_config.local_dir("pycache")
        folder.mkdir(parents=True, exist_ok=True)
        sys.pycache_prefix = str(folder)
    except OSError:
        sys.dont_write_bytecode = True


def check_local_area() -> Path:
    from app_core import app_config
    try:
        root = app_config.ensure_local_dirs()
        probe = app_config.local_dir("runtime") / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return root
    except OSError as exc:
        raise StartupError(f"ローカル領域に書き込めません: {app_config.local_root()}（{exc}）",
                           "このフォルダーの権限か、ディスクの空きを確かめてください。") from exc


def check_tkinter() -> None:
    """窓を出す部品（tkinter）があるか。Python の入れ方によっては抜けている。"""
    try:
        import tkinter  # noqa: F401
    except ImportError as exc:
        raise StartupError(f"tkinter（窓を出す部品）がありません: {exc}",
                           "Python を入れ直すとき「tcl/tk and IDLE」に印を付けてください。") from exc


def run_environment_checks() -> None:
    check_python_version()
    check_tkinter()
    point_pycache_to_local()
    check_local_area()


def describe_environment() -> str:
    from app_core import app_config
    from app import config as business
    lines = [app_config.describe(), "", business.describe()]
    lines.append(f"Python        : {sys.executable} ({sys.version.split()[0]})")
    return "\n".join(lines)


# ------------------------------------------------------------------
# 2. 起動
# ------------------------------------------------------------------
def log():
    from app_core.logging_utils import get_logger
    return get_logger("launcher")


# ------------------------------------------------------------------
# 起動・終了の記録（「接続できません」の後追いのため）
# ------------------------------------------------------------------
RUN_MARK = "前回の起動.json"


def _run_mark_path() -> Path:
    from app_core import app_config
    return app_config.local_dir("runtime") / RUN_MARK


def check_previous_run() -> str:
    """前回の起動が**正しく終わったか**。終わっていなければ、その様子を返す。

    起動のときに印を置き、ふつうに終わるときに「終わった」と書く。次の起動で
    「終わった」が無ければ、強制終了・PCの電源断・Python の異常終了のどれか。
    画面で「接続できません」と出たときに、アプリがなぜ居なかったかの手がかりになる。
    """
    import json
    try:
        mark = json.loads(_run_mark_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(mark, dict) or mark.get("ended"):
        return ""
    return (f"前回（{mark.get('started', '?')} に起動・PID {mark.get('pid', '?')}）は"
            "正しく終わっていませんでした（強制終了・PCの電源断・異常終了のどれか）")


def write_run_mark(*, ended: str = "") -> None:
    import json
    from datetime import datetime
    path = _run_mark_path()
    try:
        mark = json.loads(path.read_text(encoding="utf-8")) if ended else {}
    except (OSError, ValueError):
        mark = {}
    if not ended:
        mark = {"pid": os.getpid(), "started": datetime.now().strftime("%Y/%m/%d %H:%M:%S")}
    else:
        mark.update(ended=datetime.now().strftime("%Y/%m/%d %H:%M:%S"), reason=ended)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(mark, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def install_crash_hooks() -> None:
    """拾われなかった例外も出来事の記録へ。Python ごと落ちたときは faulthandler で残す。"""
    import faulthandler
    from app_core import app_config

    def thread_hook(args) -> None:
        if args.exc_type is SystemExit:
            return
        log().error("スレッド %s で拾われなかった例外",
                    getattr(args.thread, "name", "?"),
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    threading.excepthook = thread_hook
    try:
        folder = app_config.local_dir("logs")
        folder.mkdir(parents=True, exist_ok=True)
        # 開いたままにする（落ちる瞬間に書くため）。プロセスが終われば閉じる
        stream = open(folder / "異常終了の記録.txt", "a", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=stream)
    except (OSError, RuntimeError, ValueError):
        pass


def start() -> int:
    import launch_guard
    from app_core import app_config, control, event_log, logging_utils

    boot_at = time.monotonic()
    logging_utils.cleanup_old_logs()
    install_crash_hooks()
    log().info("起動を始めます（%s %s / %s）", app_config.display_name(),
               app_config.version_label(), APP_ROOT)

    # --- 多重起動の判定（ロックを取れるまで） ---
    for _ in range(3):
        if launch_guard.try_acquire():
            break
        result = launch_guard.check_existing()
        if not result.should_start:
            log().info("新しく起動しません: %s", result.reason)
            if not result.shown:
                raise StartupError(f"{result.reason}（pid {result.existing.pid if result.existing else '?'}）",
                                   "stop.bat（だめなら stop.bat --force）で止めてから、もう一度起動してください。")
            return 0
    else:
        raise StartupError("起動の準備ができませんでした（ロックを取れません）",
                           "stop.bat で止めてから、もう一度起動してください。")

    reason = ""
    try:
        control.clear()
        previous = check_previous_run()
        write_run_mark()
        try:
            import app
            app.connect_event_log()
        except Exception:  # noqa: BLE001 - 本体が欠けている。理由は窓に出す（desktop.main）
            log().exception("本体の準備に失敗しました（記録の置き場所をつなげません）")
        if previous:
            log().warning(previous)
        from desktop import main as desktop

        def ready() -> None:
            launch_guard.write_lock(launch_guard.build_lock_info(ready=True))
            log().info("窓を開きました（起動から %.2f秒）", time.monotonic() - boot_at)
            event_log.note(f"起動しました（{app_config.version_label()}・PID {os.getpid()}・"
                           f"{time.monotonic() - boot_at:.1f}秒）", label="アプリの起動")

        try:
            reason = desktop.run(on_ready=ready)
        except desktop.DesktopUnavailable as exc:
            raise StartupError(str(exc), "画面のある状態で起動してください。") from exc
    finally:
        launch_guard.remove_lock(only_pid=os.getpid())
        write_run_mark(ended=reason or "起動の途中で終わった")
        try:
            event_log.note(f"終了しました（{reason or '起動の途中で終わった'}）", label="アプリの終了")
            event_log.flush(3.0)
        except Exception:  # noqa: BLE001 - 記録で終わるのを妨げない
            pass
        log().info("終了しました（%s）", reason or "起動の途中で終わった")
    return 0


# ------------------------------------------------------------------
# 3. 失敗の伝え方
# ------------------------------------------------------------------
def report_failure(error: StartupError, *, open_browser: bool) -> None:
    """コンソールと、窓（出せなければブラウザー）の両方に出す（Start.vbs ではコンソールが見えないため）。"""
    print(f"\n[エラー] {error}", file=sys.stderr)
    if error.hint:
        print(error.hint, file=sys.stderr)
    try:
        from app_core import app_config
        # Store 版の Python は AppData の中身を別の場所へ移すので、人が開ける本当の場所を出す
        log_dir = os.path.realpath(str(app_config.local_dir("logs")))
    except Exception:  # noqa: BLE001
        log_dir = "（ローカル領域を特定できませんでした）"
    try:
        log().error("起動に失敗: %s / %s", error, error.hint)
    except Exception:  # noqa: BLE001
        pass
    if not open_browser:
        return
    if _message_box(str(error), error.hint, log_dir):
        return
    try:
        page = _write_error_page(str(error), error.hint, log_dir)
        webbrowser.open(Path(os.path.realpath(str(page))).as_uri())   # 本当の場所（Store 版の Python 対策）
    except Exception as exc:  # noqa: BLE001
        print(f"（エラー画面を出せませんでした: {exc}）", file=sys.stderr)


def _message_box(message: str, hint: str, log_dir: str) -> bool:
    """窓で知らせる。tkinter が無い・画面が無いときは False（ブラウザーで出す）。"""
    if os.environ.get("AINPUT_NO_DIALOG"):
        return False
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("アイカス実績照会 ── 起動できませんでした",
                             f"{message}\n\n{hint}\n\nログの場所: {log_dir}".strip(), parent=root)
        root.destroy()
        return True
    except Exception:  # noqa: BLE001 - 出せなければブラウザーへ
        return False


def _write_error_page(message: str, hint: str, log_dir: str) -> Path:
    import html
    import tempfile
    try:
        # ブラウザーで開くので AppData・TEMP には置かない（Store 版の Python だと見えなくなる）
        from app_core import shell_open
        target = shell_open.shared_dir() / "起動エラー.html"
        target.parent.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        target = home / "アイカス実績照会_起動エラー.html"
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            target = Path(tempfile.gettempdir()) / "ainput_起動エラー.html"
    hint_html = f'<div class="hint">{html.escape(hint)}</div>' if hint else ""
    target.write_text(f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><title>起動できませんでした</title>
<style>
 body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#eef1f5;color:#101720;
       font-family:"Yu Gothic UI","Meiryo UI",system-ui,sans-serif;line-height:1.7}}
 .box{{width:min(560px,calc(100vw - 48px));background:#fff;border:1px solid #c9d2dc;border-radius:6px;padding:32px}}
 h1{{margin:0 0 12px;font-size:19px;color:#b4232a}}
 .hint{{margin-top:16px;padding:14px;background:#fdeaea;border-left:4px solid #b4232a;white-space:pre-wrap}}
 code{{font-family:Consolas,monospace;font-size:13px;background:rgba(0,0,0,.06);padding:2px 5px;word-break:break-all}}
</style></head>
<body><main class="box">
<h1>起動できませんでした</h1>
<p>{html.escape(message)}</p>
{hint_html}
<p>ログの場所: <code>{html.escape(log_dir)}</code></p>
<p>コンソールで詳しく見るには <code>start.bat</code> を実行してください。</p>
</main></body></html>
""", encoding="utf-8")
    return target


# ------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------
def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="アイカス実績照会を起動する")
    # VER1 までの引数。窓の版では意味が無いが、渡されても起動できるように受けて捨てる
    parser.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--check", action="store_true", help="実行環境の確認だけして終わる（診断用）")
    args = parser.parse_args(argv)
    open_browser = True  # 起動に失敗したときだけ、理由をブラウザーで見せる（窓が出せないこともあるため）
    try:
        run_environment_checks()
    except StartupError as exc:
        report_failure(exc, open_browser=open_browser)
        return 1
    if args.check:
        print("実行環境の確認: 問題ありません\n")
        print(describe_environment())
        return 0
    try:
        return start()
    except StartupError as exc:
        report_failure(exc, open_browser=open_browser)
        return 1
    except KeyboardInterrupt:
        print("\n中断しました")
        return 0
    except Exception as exc:  # noqa: BLE001 - pythonw では黙って落ちると何も見えない。理由を出す
        try:
            log().exception("起動の途中で思わぬエラー")
        except Exception:  # noqa: BLE001
            pass
        report_failure(StartupError(f"起動の途中で思わぬエラーが起きました: {exc}",
                                    "アプリのフォルダーを置き直してから、もう一度起動してください。"),
                       open_browser=open_browser)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
