#!/usr/bin/env python3
"""Python 側の起動開始点（基盤仕様書 2.5）

業務の処理はここに書かない。python-web-tools の start_app.py と同じ流れで、
Flask・waitress の確認だけを除いている（標準ライブラリだけで動くため）。

    Start.vbs（通常）/ start.bat（診断）
        └─ start_app.py            ← ここ
             ├─ 実行環境の確認      （Python の版・ローカル領域に書けるか・設定）
             ├─ launch_guard        （多重起動の判定・ポート選び）
             ├─ server              （待機画面で先に待ち受け → 本体へ引き継ぎ）
             └─ ブラウザーを開く

使い方:

    python start_app.py                ふつうに起動する
    python start_app.py --no-browser   ブラウザーを開かない（ランチャー・検証用）
    python start_app.py --check        環境の確認だけして終わる（診断用）
"""
from __future__ import annotations

import argparse
import os
import secrets
import signal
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
EXIT_WAIT_SEC = 6.0
# 本体を組み立てられなかったとき、待機画面で理由を出しておく長さ（秒）。
# そのあいだも stop.bat で止まる。過ぎたら自分で終わる（フォルダを掴んだまま残らない）
FAILED_WAIT_SEC = 120.0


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


def run_environment_checks() -> None:
    check_python_version()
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


def start(*, open_browser: bool = True) -> int:
    import launch_guard
    from app_core import app_config, idle_exit, jobs, logging_utils
    from server import AppServer, BootApp, Handover

    from app_core import event_log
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
            log().info("すでに起動しています。画面を開きます: %s（%s）", result.url, result.reason)
            if open_browser and result.url:
                webbrowser.open(result.url)
            return 0
    else:
        raise StartupError("起動の準備ができませんでした（ロックを取れません）",
                           "stop.bat で止めてから、もう一度起動してください。")

    port = launch_guard.pick_port()
    if port is None:
        launch_guard.remove_lock(only_pid=os.getpid())
        raise StartupError(f"使えるポートがありません（{app_config.port_candidates()}）",
                           "ほかのアプリが使っています。config/app.json の port を変えてください。")

    token = secrets.token_urlsafe(24)
    boot = BootApp(port, token)
    handover = Handover(boot)
    try:
        srv = AppServer(handover, app_config.host(), port)
    except OSError as exc:
        launch_guard.remove_lock(only_pid=os.getpid())
        raise StartupError(f"ポート {port} で待ち受けを始められません: {exc}",
                           "少し待ってからもう一度起動してください。") from exc
    thread = srv.run_in_background()
    launch_guard.write_lock(launch_guard.build_lock_info(port, token))
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        webbrowser.open(url)
    log().info("待機画面まで %.2f秒", time.monotonic() - boot_at)

    stop_event = threading.Event()

    stop_reason = {"text": ""}

    def request_stop(reason: str = "") -> None:
        if not stop_event.is_set():
            stop_reason["text"] = reason or "停止の要求"
            # **止めることを先に決める。** 記録が書けなくても（部品が欠けていても）止まる
            stop_event.set()
            try:
                log().info("終了します（%s）", stop_reason["text"])
                event_log.note(f"終了します（{stop_reason['text']}）", label="アプリの終了")
            except Exception:  # noqa: BLE001 - 記録で止まるのを妨げない
                pass

    def idle_stop() -> None:
        watch = idle_exit.get()
        why = watch.last_reason if watch is not None else ""
        request_stop(f"自動終了: {why or '画面が無くなった'}")

    # 本体を組み立てる前に、止める口を開けておく。組み立てに失敗して待機画面で理由を
    # 出しているあいだも、stop.bat（POST /api/shutdown）と終了のシグナルで止まれるように
    boot.on_shutdown = request_stop
    _install_signal_handlers(request_stop)
    previous = check_previous_run()
    write_run_mark()
    try:
        boot.mark_stage("画面を準備しています")
        import app
        registry = jobs.get_registry()
        webapp = app.create_app(token=token, port=port, on_shutdown=request_stop,
                                started_at=time.time())
        handover.install(webapp)
        idle_exit.install(idle_stop, registry.is_busy)
        log().info("準備ができました（起動から %.2f秒）", time.monotonic() - boot_at)
        if previous:
            log().warning(previous)
        event_log.note(f"起動しました（{app_config.version_label()}・ポート {port}・PID {os.getpid()}・"
                       f"{time.monotonic() - boot_at:.1f}秒）", label="アプリの起動")
    except Exception as exc:  # noqa: BLE001 - 理由を待機画面に出す
        log().exception("本体の準備に失敗しました")
        boot.mark_error(f"本体の準備に失敗しました: {exc}\nログ: {app_config.local_dir('logs')}")
        # 待機画面に理由が出るよう、しばらく待ち受けを残す（stop.bat が来たらすぐ止まる）
        stop_event.wait(FAILED_WAIT_SEC)
        srv.stop()
        thread.join(timeout=EXIT_WAIT_SEC)
        launch_guard.remove_lock(only_pid=os.getpid())
        write_run_mark(ended=stop_reason["text"] or "本体の準備に失敗した")
        log().info("終了しました（本体の準備に失敗したため）")
        if thread.is_alive():
            import logging
            logging.shutdown()
            os._exit(1)
        return 1

    try:
        while not stop_event.wait(0.5):
            if not thread.is_alive():
                break
    except KeyboardInterrupt:
        request_stop("Ctrl+C")
    finally:
        if not stop_reason["text"]:
            # 待ち受けのスレッドが先に止まった（思わぬ止まり方）
            log().warning("待ち受けが止まったので終了します")
        srv.stop()
        thread.join(timeout=EXIT_WAIT_SEC)
        launch_guard.remove_lock(only_pid=os.getpid())
        write_run_mark(ended=stop_reason["text"] or "待ち受けが止まった")
        event_log.flush(3.0)
        log().info("終了しました")
    if thread.is_alive():
        import logging
        logging.shutdown()
        os._exit(0)
    return 0


def _install_signal_handlers(request_stop) -> None:
    def handler(signum, _frame):
        request_stop(f"シグナル {signum}")
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):
            pass


# ------------------------------------------------------------------
# 3. 失敗の伝え方
# ------------------------------------------------------------------
def report_failure(error: StartupError, *, open_browser: bool) -> None:
    """コンソールとブラウザーの両方に出す（Start.vbs ではコンソールが見えないため）。"""
    print(f"\n[エラー] {error}", file=sys.stderr)
    if error.hint:
        print(error.hint, file=sys.stderr)
    try:
        from app_core import app_config
        log_dir = str(app_config.local_dir("logs"))
    except Exception:  # noqa: BLE001
        log_dir = "（ローカル領域を特定できませんでした）"
    try:
        log().error("起動に失敗: %s / %s", error, error.hint)
    except Exception:  # noqa: BLE001
        pass
    if not open_browser:
        return
    try:
        webbrowser.open(_write_error_page(str(error), error.hint, log_dir).as_uri())
    except Exception as exc:  # noqa: BLE001
        print(f"（エラー画面を出せませんでした: {exc}）", file=sys.stderr)


def _write_error_page(message: str, hint: str, log_dir: str) -> Path:
    import html
    import tempfile
    try:
        from app_core import app_config
        target = app_config.local_dir("work") / "起動エラー.html"
        target.parent.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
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
    parser.add_argument("--no-browser", action="store_true",
                        help="ブラウザーを開かない（ランチャーが自分の画面を開くとき・検証用）")
    parser.add_argument("--check", action="store_true", help="実行環境の確認だけして終わる（診断用）")
    args = parser.parse_args(argv)
    open_browser = not args.no_browser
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
        return start(open_browser=open_browser)
    except StartupError as exc:
        report_failure(exc, open_browser=open_browser)
        return 1
    except KeyboardInterrupt:
        print("\n中断しました")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
