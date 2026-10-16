"""多重起動の防止とインスタンス管理（基盤仕様書 2.4）

python-web-tools の `launch_guard.py` から、モード（現場/資材）とデスクトップ版の扱いを
除いて持ってきた。起動ごとに**ロックファイル**（PID・ポート・停止用の鍵）を書き、
次の起動はそれを見て決める。

    生きている同じアプリが居る → 新しく起動せず、ブラウザーだけ開く
    死んだロックが残っている   → 消して続ける
    違う版が動いている         → 古いほうに止まってもらい、新しい版で立て直す

「生きているか」は2段で見る: PID のプロセスが居るか、そのポートの `/api/health` が
同じ `app_id` を返すか（PID は使い回され、別のアプリが同じポートで答えることもある）。

このモジュールは Web の土台に依存しない。サーバーが立たない状況でも動く。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from app_core import app_config  # noqa: E402
from app_core.logging_utils import get_logger  # noqa: E402

log = get_logger("launch_guard")

HEALTH_TIMEOUT_SEC = 1.5
LOCK_NAME = "app.lock"
STARTING_PORT = 0
STARTING_WAIT_SEC = 20.0
REPLACE_WAIT_SEC = 10.0


@dataclass
class LockInfo:
    """`runtime/app.lock` の中身。"""

    app_id: str
    pid: int
    port: int
    url: str
    started_at: float
    python: str = ""
    app_root: str = ""
    # 停止用の鍵。stop.bat が「正常終了を頼む」ために要る。ロックは利用者ごとの
    # ローカル領域にあり、読める相手はそもそもプロセスを直接止められる
    token: str = ""

    @property
    def started_text(self) -> str:
        return time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(self.started_at))


def lock_path() -> Path:
    return app_config.local_dir("runtime") / LOCK_NAME


# ------------------------------------------------------------------
# ロックファイル
# ------------------------------------------------------------------
def write_lock(info: LockInfo) -> Path:
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(info), ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    log.info("ロックを書きました: %s (pid=%s port=%s)", path, info.pid, info.port)
    return path


def read_lock() -> Optional[LockInfo]:
    """壊れていれば None。読めないことを理由に起動を止めない。"""
    path = lock_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return LockInfo(**{k: raw[k] for k in LockInfo.__dataclass_fields__ if k in raw})
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001 - 壊れたロックは無視する
        log.warning("ロックを読めませんでした (%s): %s", path, exc)
        return None


def remove_lock(*, only_pid: Optional[int] = None) -> None:
    """ロックを消す。`only_pid` を渡すと、そのPIDが書いたロックだけを消す。"""
    if only_pid is not None:
        info = read_lock()
        if info is not None and info.pid != only_pid:
            return
    try:
        lock_path().unlink()
        log.info("ロックを消しました")
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("ロックを消せませんでした: %s", exc)


def try_acquire() -> bool:
    """**割り込まれない形で**ロックを取る。取れたら True。

    あるかどうかを見てから作るのではなく、`O_CREAT | O_EXCL` で作れたかどうかで決める。
    同時に2つ起動されても、2つ目は必ず失敗する。この時点ではポートが無いので port=0。
    """
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    info = LockInfo(app_id=app_config.app_id(), pid=os.getpid(), port=STARTING_PORT,
                    url="", started_at=time.time(), python=sys.executable,
                    app_root=str(APP_ROOT))
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    except OSError as exc:
        log.warning("ロックを作れませんでした (%s): %s", path, exc)
        return True  # 守りは弱まるが、動かないよりはよい
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump(asdict(info), fp, ensure_ascii=False, indent=2)
    log.info("ロックを取りました: %s (pid=%s 起動中)", path, info.pid)
    return True


# ------------------------------------------------------------------
# プロセスの生死
# ------------------------------------------------------------------
def is_process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("tasklist を実行できませんでした: %s", exc)
            return True  # 分からないときは「生きている」に倒す
        return f'"{pid}"' in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def process_command_line(pid: int) -> str:
    """そのPIDが何を実行しているか（停止前の照合に使う）。取れなければ空文字。"""
    if pid <= 0:
        return ""
    if os.name == "nt":
        commands = (
            ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/format:list"],
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
        )
        for command in commands:
            try:
                out = subprocess.run(command, capture_output=True, text=True, timeout=8,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.SubprocessError):
                continue
            text = out.stdout.strip()
            if command[0] == "wmic":
                for line in text.splitlines():
                    if line.startswith("CommandLine="):
                        return line.split("=", 1)[1].strip()
            elif text:
                return text
        return ""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        return raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return ""


# ------------------------------------------------------------------
# 起動確認API
# ------------------------------------------------------------------
# 自分自身（127.0.0.1）への通信にプロキシを通さない。社内PCのプロキシ設定に
# 127.0.0.1 の除外が無いと、自分自身への通信までプロキシへ送られて失敗する
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def local_request(url: str, *, timeout: float, data: Optional[bytes] = None,
                  method: Optional[str] = None, headers: Optional[dict] = None):
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    return _LOCAL_OPENER.open(request, timeout=timeout)


def probe_health(port: int, *, timeout: float = HEALTH_TIMEOUT_SEC) -> Optional[dict]:
    try:
        with local_request(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as res:
            return json.loads(res.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def is_our_app(health: Optional[dict]) -> bool:
    return bool(health) and health.get("app_id") == app_config.app_id()


# ------------------------------------------------------------------
# 既存インスタンスの判定
# ------------------------------------------------------------------
@dataclass
class GuardResult:
    should_start: bool
    url: str = ""
    existing: Optional[LockInfo] = None
    reason: str = ""
    stale_version: str = ""


def check_existing() -> GuardResult:
    """すでに同じアプリが動いていないか調べる。版が違えば合流しない。"""
    info = read_lock()
    if info is None:
        return GuardResult(True, reason="ロックなし")
    if not is_process_alive(info.pid):
        log.info("死んだロックを掃除します (pid=%s は不在)", info.pid)
        remove_lock()
        return GuardResult(True, reason=f"pid {info.pid} は不在")
    if info.port == STARTING_PORT:
        return _wait_for_starting(info)
    health = probe_health(info.port)
    if not is_our_app(health):
        log.info("pid=%s は生きているが port %s は自分ではない", info.pid, info.port)
        remove_lock()
        return GuardResult(True, reason="ロックのプロセスは別物だった")
    running = str((health or {}).get("version", ""))
    mine = app_config.version()
    if running and running != mine:
        return _replace_stale(info, running, mine)
    log.info("すでに起動しています (pid=%s port=%s)", info.pid, info.port)
    return GuardResult(False, url=info.url, existing=info, reason="同じアプリが起動中")


def _wait_for_starting(info: LockInfo) -> GuardResult:
    """1つ目がまだ立ち上がっている途中。待ってから合流する。"""
    log.info("1つ目が起動中です (pid=%s)。ポートが決まるのを待ちます", info.pid)
    deadline = time.monotonic() + STARTING_WAIT_SEC
    while time.monotonic() < deadline:
        time.sleep(0.3)
        now = read_lock()
        if now is None:
            return GuardResult(True, reason="起動中だったロックが消えました")
        if now.port != STARTING_PORT:
            return GuardResult(False, url=now.url, existing=now, reason="起動中だった1つ目に合流します")
        if not is_process_alive(now.pid):
            remove_lock()
            return GuardResult(True, reason="起動中のプロセスが居なくなりました")
    log.warning("1つ目が %.0f秒 で立ち上がりませんでした。掃除して起動します", STARTING_WAIT_SEC)
    remove_lock()
    return GuardResult(True, reason="起動中のまま応答がないので引き継ぎます")


def _replace_stale(info: LockInfo, running: str, mine: str) -> GuardResult:
    """動いているのが違う版。止まってもらってから立て直す（取込中なら合流する）。"""
    log.warning("動いているのは別の版です（動作中=%s / ファイル=%s）", running, mine)
    if not request_shutdown(info.port, info.token):
        return GuardResult(False, url=info.url, existing=info, stale_version=running,
                           reason=f"別の版（{running}）が動いていますが止められません")
    deadline = time.monotonic() + REPLACE_WAIT_SEC
    while time.monotonic() < deadline:
        if probe_health(info.port, timeout=0.3) is None:
            remove_lock()
            return GuardResult(True, stale_version=running, reason=f"別の版（{running}）を終わらせました")
        time.sleep(0.2)
    return GuardResult(False, url=info.url, existing=info, stale_version=running,
                       reason=f"別の版（{running}）が動いています")


def request_shutdown(port: int, token: str) -> bool:
    """`POST /api/shutdown` を送る（force なし。取込中なら 409 で断られる）。"""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Tool-Token"] = token
    try:
        with local_request(f"http://127.0.0.1:{port}/api/shutdown", timeout=5,
                           data=json.dumps({"force": False}).encode("utf-8"),
                           method="POST", headers=headers) as res:
            return bool(json.loads(res.read().decode("utf-8")).get("stopped"))
    except urllib.error.HTTPError as exc:
        log.info("停止要求が %s で断られました", exc.code)
        return False
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log.info("停止要求を送れませんでした: %s", exc)
        return False


# ------------------------------------------------------------------
# ポート
# ------------------------------------------------------------------
def is_port_free(port: int) -> bool:
    """そのポートで待ち受けを始められるか。server.py の待ち受けと同じ付け方で試す
    （Windows は SO_EXCLUSIVEADDRUSE。Linux などは TIME_WAIT だけ越える SO_REUSEADDR）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif os.name == "posix":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((app_config.host(), port))
        except OSError:
            return False
    return True


def pick_port() -> Optional[int]:
    for port in app_config.port_candidates():
        if is_port_free(port):
            return port
        log.info("ポート %s は使用中です", port)
    return None


def build_lock_info(port: int, token: str = "") -> LockInfo:
    return LockInfo(app_id=app_config.app_id(), pid=os.getpid(), port=port,
                    url=f"http://127.0.0.1:{port}/", started_at=time.time(),
                    python=sys.executable, app_root=str(APP_ROOT), token=token)
