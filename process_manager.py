#!/usr/bin/env python3
"""安全な停止（基盤仕様書 2.8。VER2.0.0 で窓の版に合わせて作り直した）

**このアプリだけを止める。** 同じPCで動く別の Python アプリは巻き添えにしない。

    1. まず窓に「止まって」と合図する（`app_core/control.py`。ファイルで渡す。ポートは使わない）。
       取込中なら窓が断る（戻り値 2）。--force なら中断して止まる。
       起動に失敗して理由を出している窓も、この合図で閉じる
    2. 窓が答えないときだけ、記録した PID を使う
    3. PID で止める前に、それが本当にこのアプリか（コマンドラインに「この置き場所の
       start_app.py」が入っているか、合図に答えたか）を確かめる
    4. python.exe をプロセス名で一括に止めることはしない
    5. **「止めました」と言う前に、プロセスが本当に居なくなったかを確かめる。** 居残っていれば
       そう言い、PID を出してロックを残す（Python が残ると、アプリのフォルダーを消せない）

使い方:

    python process_manager.py            止める
    python process_manager.py --force    取込中でも中断して止める
    python process_manager.py --status   動いているかを見るだけ

戻り値（stop.bat もそのまま返す。業務ツール統合ランチャーが読む）:

    0  止めた / もともと動いていない
    1  止められなかった（応答しない・このアプリか確かめられない・居残った）
    2  止めなかった（取込中。--force で止める）
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

# ログはファイルにだけ書く。stop.bat が 0 以外で終わると、ランチャーは出力の**はじめの2行**を
# 理由として見せるので、そこに止めなかった理由（下の print）より先にログの行を出さない
os.environ.setdefault("AINPUT_QUIET", "1")

import launch_guard  # noqa: E402
from app_core import control  # noqa: E402
from app_core.logging_utils import get_logger  # noqa: E402

log = get_logger("process_manager")

#: 窓が「止まって」に答えるまで待つ長さ（秒）。窓は0.5秒ごとに見に来る
REPLY_WAIT_SEC = 6.0
#: 答えてから居なくなるまで待つ長さ（秒）
GRACEFUL_WAIT_SEC = 15.0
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
    if info is None or not launch_guard.is_process_alive(info.pid):
        return None
    return {"pid": info.pid, "started": info.started_text, "version": info.version,
            "ready": info.ready, "app_root": info.app_root}


def stop(*, force: bool = False) -> StopResult:
    result = StopResult()
    info = launch_guard.read_lock()
    if info is None:
        result.stopped, result.method, result.message = True, "none", "起動していません"
        return result
    stale = launch_guard.lock_is_stale(info)
    if stale:
        launch_guard.remove_lock()
        log.info("残っていたロックを片付けました: %s", stale)
        result.stopped, result.method = True, "stale-lock"
        result.message = f"動いていませんでした（{stale}）。片付けました。Start.vbs で起動できます"
        return result

    nonce = control.request("stop", force=force)
    answer = control.wait_reply(nonce, REPLY_WAIT_SEC)
    if answer and answer.get("busy"):
        result.busy_jobs = list(answer.get("running") or ["(不明)"])
        result.message = (f"止めませんでした: {'、'.join(result.busy_jobs)}\n"
                          "    中断して止めるには --force を付けてください")
        return result
    if answer and answer.get("stopping") and _wait_pid_gone(info.pid, GRACEFUL_WAIT_SEC):
        launch_guard.remove_lock(only_pid=info.pid)
        result.stopped, result.method, result.message = True, "graceful", "正常に終了しました"
        return result
    log.info("窓が%sので、PID で止めます", "閉じきらない" if answer else "答えない")
    return _stop_by_pid(info, result, force=force, answered=answer is not None)


def _stop_by_pid(info, result: StopResult, *, force: bool, answered: bool = False) -> StopResult:
    if not launch_guard.is_process_alive(info.pid):
        launch_guard.remove_lock()
        result.stopped, result.method, result.message = True, "already-gone", "終了しました"
        return result
    # 合図に答えた ＝ このアプリ。答えなければコマンドラインで確かめる
    ours = None if answered else launch_guard.runs_our_start_app(info)
    if not answered and ours is False:
        # その番号は別のプログラム（PC の再起動で使い回された）。止めずに、残ったロックだけ片付ける
        launch_guard.remove_lock()
        log.info("ロックの pid %s は別のプログラムでした。ロックを片付けました", info.pid)
        result.stopped, result.method = True, "stale-lock"
        result.message = (f"動いていませんでした（pid {info.pid} は別のプログラムに使い回されていた）。"
                          "片付けました。Start.vbs で起動できます")
        return result
    if not answered and ours is not True and launch_guard.is_lock_owner(info) is not True:
        result.message = (f"pid {info.pid} がこのアプリか確かめられないので止めません。\n"
                          f"    手動で確認してください（ロック: {launch_guard.lock_path()}）")
        return result
    try:
        os.kill(info.pid, signal.SIGTERM)   # Windows ではこれで終わらせる（TerminateProcess）
    except OSError as exc:
        result.message = f"停止できませんでした（pid {info.pid}）: {exc}"
        return result
    if _wait_pid_gone(info.pid, FORCE_WAIT_SEC):
        launch_guard.remove_lock()
        result.stopped, result.method, result.message = True, "sigterm", "終了しました"
        return result
    if not force:
        result.message = (f"終了要求に応じません（pid {info.pid}）。"
                          "強制的に止めるには --force を付けてください")
        return result
    problem = _kill_hard(info.pid)
    if problem:
        result.message = f"強制終了できませんでした（pid {info.pid}）: {problem}"
        return result
    if not _wait_pid_gone(info.pid, FORCE_WAIT_SEC):
        # **確かめずに「止めました」と言わない。** ロックも残す（次の起動が気づけるように）
        result.message = (f"強制終了を送りましたが、まだ残っています（pid {info.pid}）。\n"
                          "    タスクマネージャーの「詳細」で、この PID の python / pythonw を終了してください")
        return result
    launch_guard.remove_lock()
    result.stopped, result.method, result.message = True, "kill", "強制終了しました"
    return result


def kill_stuck(info) -> bool:
    """起動のとき: 前のアプリが**本当に残っていて**答えないなら終わらせる。終わったら True。

    本人と確かめられたとき（起動時刻か、この置き場所の start_app.py かが合う）だけ。関係のない
    プログラムは終わらせない。
    """
    if launch_guard.is_lock_owner(info) is not True and launch_guard.runs_our_start_app(info) is not True:
        return False
    try:
        os.kill(info.pid, signal.SIGTERM)
    except OSError:
        pass
    if _wait_pid_gone(info.pid, FORCE_WAIT_SEC):
        return True
    _kill_hard(info.pid)
    return _wait_pid_gone(info.pid, FORCE_WAIT_SEC)


def _kill_hard(pid: int) -> str:
    """強制終了。Windows は子プロセスごと止める。失敗の理由を返す。"""
    if os.name == "nt":
        try:
            done = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                                  text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)
        if done.returncode != 0 and launch_guard.is_process_alive(pid):
            return (done.stderr or done.stdout).strip() or f"taskkill の戻り値 {done.returncode}"
        return ""
    try:
        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except ProcessLookupError:
        return ""
    except OSError as exc:
        return str(exc)
    return ""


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
        info = status()
        if info is None:
            print("[--] アイカス実績照会: 起動していません")
        else:
            print(f"[稼働] アイカス実績照会: pid={info['pid']} 版={info['version']} "
                  f"窓={'あり' if info['ready'] else '準備中'} 起動={info['started']}")
        return 0
    result = stop(force=args.force)
    print(result)
    if result.stopped:
        return 0
    return 2 if result.busy_jobs else 1


if __name__ == "__main__":
    raise SystemExit(main())
