#!/usr/bin/env python3
"""安全な停止（基盤仕様書 2.8）

python-web-tools の `process_manager.py` から、モードとデスクトップ版の扱いを除いて
持ってきた。**このアプリだけを止める。** 同じPCで動く別の Python アプリは巻き添えにしない。

    1. まずアプリ自身へ正常終了を頼む（POST /api/shutdown）
    2. 応答しないときだけ、記録したPIDを使う
    3. 止める前に、そのPIDが本当にこのアプリか（コマンドラインに置き場所が入っているか）を確かめる
    4. python.exe をプロセス名で一括に止めることはしない

使い方:

    python process_manager.py            止める
    python process_manager.py --force    取込中でも中断して止める
    python process_manager.py --status   動いているかを見るだけ

戻り値（stop.bat もそのまま返す。業務ツール統合ランチャーが読む）:

    0  止めた / もともと動いていない
    1  止められなかった（応答しない・このアプリか確かめられない）
    2  止めなかった（取込中。--force で止める）
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

# ログはファイルにだけ書く。stop.bat が 0 以外で終わると、ランチャーは出力の**はじめの2行**を
# 理由として見せるので、そこに止めなかった理由（下の print）より先にログの行を出さない
os.environ.setdefault("AINPUT_QUIET", "1")

import launch_guard  # noqa: E402
from app_core.logging_utils import get_logger  # noqa: E402

log = get_logger("process_manager")

GRACEFUL_WAIT_SEC = 8.0
FORCE_WAIT_SEC = 5.0


class StopResult:
    def __init__(self) -> None:
        self.stopped = False
        self.method = ""
        self.message = ""
        self.busy_jobs: list[str] = []

    def __str__(self) -> str:
        mark = "済" if self.stopped else "--"
        return f"[{mark}] アイカス実績照会: {self.message}"


def status() -> Optional[dict]:
    info = launch_guard.read_lock()
    if info is None:
        return None
    health = launch_guard.probe_health(info.port)
    if not launch_guard.is_our_app(health):
        return None
    health["_lock"] = {"pid": info.pid, "port": info.port, "started": info.started_text,
                       "app_root": info.app_root}
    return health


def stop(*, force: bool = False) -> StopResult:
    result = StopResult()
    info = launch_guard.read_lock()
    if info is None:
        result.stopped, result.method, result.message = True, "none", "起動していません"
        return result
    health = launch_guard.probe_health(info.port)
    if not launch_guard.is_our_app(health):
        if launch_guard.is_process_alive(info.pid):
            return _stop_by_pid(info, result, force=force)
        launch_guard.remove_lock()
        result.stopped, result.method = True, "stale-lock"
        result.message = "動いていませんでした（残っていたロックを片付けました）"
        return result

    asked = _request_shutdown(info.port, info.token, force=force)
    if asked.get("busy"):
        result.busy_jobs = asked.get("running", [])
        result.message = (f"止めませんでした: {'、'.join(result.busy_jobs)}\n"
                          "    中断して止めるには --force を付けてください")
        return result
    if asked.get("ok") and _wait_gone(info.port, GRACEFUL_WAIT_SEC):
        launch_guard.remove_lock()
        result.stopped, result.method, result.message = True, "graceful", "正常に終了しました"
        return result
    return _stop_by_pid(info, result, force=force)


def _request_shutdown(port: int, token: str, *, force: bool) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Tool-Token"] = token
    try:
        with launch_guard.local_request(f"http://127.0.0.1:{port}/api/shutdown", timeout=5,
                                        data=json.dumps({"force": force}).encode("utf-8"),
                                        method="POST", headers=headers) as res:
            return {"ok": bool(json.loads(res.read().decode("utf-8")).get("stopped"))}
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                payload = {}
            return {"ok": False, "busy": True, "running": payload.get("running", ["(不明)"])}
        log.info("停止要求は %s で断られました。PIDで止めます", exc.code)
        return {"ok": False}
    except (urllib.error.URLError, OSError) as exc:
        log.info("停止要求を送れませんでした (%s)。PIDで止めます", exc)
        return {"ok": False}


def _stop_by_pid(info, result: StopResult, *, force: bool) -> StopResult:
    if not launch_guard.is_process_alive(info.pid):
        launch_guard.remove_lock()
        result.stopped, result.method, result.message = True, "already-gone", "すでに終了していました"
        return result
    if not _looks_like_our_process(info):
        result.message = (f"pid {info.pid} はこのアプリではないようなので止めません。\n"
                          f"    手動で確認してください（ロック: {launch_guard.lock_path()}）")
        return result
    try:
        os.kill(info.pid, signal.SIGTERM)
    except OSError as exc:
        result.message = f"停止できませんでした: {exc}"
        return result
    if _wait_pid_gone(info.pid, FORCE_WAIT_SEC):
        launch_guard.remove_lock()
        result.stopped, result.method, result.message = True, "sigterm", "終了しました"
        return result
    if not force:
        result.message = "終了要求に応じません。強制的に止めるには --force を付けてください"
        return result
    try:
        os.kill(info.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except OSError as exc:
        result.message = f"強制終了できませんでした: {exc}"
        return result
    launch_guard.remove_lock()
    result.stopped, result.method, result.message = True, "sigkill", "強制終了しました"
    return result


def _looks_like_our_process(info) -> bool:
    """コマンドラインが「このアプリの start_app.py」を実行しているか。取れなければ止めない。

    Start.vbs と start.bat は start_app.py を絶対パスで渡すので、置き場所ごと照合できる。
    置き場所とファイル名を別々に見ると、それを文字として含むだけの別のプロセス
    （たとえばコマンドを打ったシェル）を取り違える。
    """
    cmdline = launch_guard.process_command_line(info.pid)
    if not cmdline:
        return False
    root = (info.app_root or str(APP_ROOT)).replace("\\", "/").rstrip("/")
    normalized = cmdline.replace("\\", "/")
    if os.name == "nt":
        root, normalized = root.lower(), normalized.lower()
    return bool(root) and f"{root}/start_app.py" in normalized


def _wait_gone(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if launch_guard.probe_health(port, timeout=0.3) is None:
            return True
        time.sleep(0.2)
    return False


def _wait_pid_gone(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not launch_guard.is_process_alive(pid):
            return True
        time.sleep(0.2)
    return False


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="アイカス実績照会を安全に停止する")
    parser.add_argument("--force", action="store_true", help="取込中でも中断して止める")
    parser.add_argument("--status", action="store_true", help="動いているかを見るだけ")
    parser.add_argument("--all", action="store_true", help=argparse.SUPPRESS)  # ランチャー互換
    args = parser.parse_args(argv)
    if args.status:
        health = status()
        if health is None:
            print("[--] アイカス実績照会: 起動していません")
        else:
            lock = health["_lock"]
            print(f"[稼働] アイカス実績照会: pid={lock['pid']} port={lock['port']} "
                  f"ready={health.get('ready')} 起動={lock['started']}")
        return 0
    result = stop(force=args.force)
    print(result)
    if result.stopped:
        return 0
    return 2 if result.busy_jobs else 1


if __name__ == "__main__":
    raise SystemExit(main())
