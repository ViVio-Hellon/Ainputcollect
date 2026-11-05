"""多重起動の防止（基盤仕様書 2.4。VER2.0.0 で窓の版に合わせて作り直した）

起動ごとに**ロックファイル**（PID・置き場所・版）を書き、次の起動はそれを見て決める。
ポートは使わない（窓の版にはサーバーが無い）。

    生きている同じアプリが居る → 新しく起動せず、その窓に「前に出て」と合図する
    死んだロックが残っている   → 消して続ける
    PID が別のプロセスに使い回されている → 消して続ける

「同じアプリか」は、PID のコマンドラインに「この置き場所の start_app.py」が入っているか、
または「前に出て」の合図に答えたかで決める。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from app_core import app_config, control  # noqa: E402
from app_core.logging_utils import get_logger  # noqa: E402

log = get_logger("launch_guard")

LOCK_NAME = "app.lock"
#: 窓ができるまで待つ長さ（秒）。起動の途中に2回目が押されたとき
STARTING_WAIT_SEC = 20.0
#: 「前に出て」の答えを待つ長さ（秒）
SHOW_WAIT_SEC = 5.0


@dataclass
class LockInfo:
    """`runtime/app.lock` の中身。"""

    app_id: str
    pid: int
    started_at: float
    python: str = ""
    app_root: str = ""
    version: str = ""
    ready: bool = False          # 窓ができたら True
    #: そのプロセスが起動した時刻（OS に聞いた値。VER2.6.3）。PID は使い回されるので、番号と時刻の両方で照合する
    proc_started: float = 0.0

    @property
    def started_text(self) -> str:
        return time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(self.started_at))


def lock_path() -> Path:
    return app_config.local_dir("runtime") / LOCK_NAME


def build_lock_info(*, ready: bool = False) -> LockInfo:
    return LockInfo(app_id=app_config.app_id(), pid=os.getpid(), started_at=time.time(),
                    python=sys.executable, app_root=str(APP_ROOT), version=app_config.version(), ready=ready,
                    proc_started=process_start_time(os.getpid()) or 0.0)


# ------------------------------------------------------------------
# ロックファイル
# ------------------------------------------------------------------
def write_lock(info: LockInfo) -> Path:
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(info), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    log.info("ロックを書きました: %s (pid=%s ready=%s)", path, info.pid, info.ready)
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
    """**割り込まれない形で**ロックを取る（`O_CREAT | O_EXCL`）。同時に2つ起動されても2つ目は失敗する。"""
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    except OSError as exc:
        log.warning("ロックを作れませんでした (%s): %s", path, exc)
        return True  # 守りは弱まるが、動かないよりはよい
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump(asdict(build_lock_info()), fp, ensure_ascii=False, indent=2)
    log.info("ロックを取りました: %s (pid=%s 起動中)", path, os.getpid())
    return True


# ------------------------------------------------------------------
# プロセス
# ------------------------------------------------------------------
def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
                                 capture_output=True, text=True, timeout=5, creationflags=_no_window())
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


#: 起動時刻の照合の許し幅（秒）
START_TOLERANCE_SEC = 2.0


def process_start_time(pid: int) -> Optional[float]:
    """そのPIDのプロセスが起動した時刻（エポック秒）。分からなければ None。標準ライブラリだけ。"""
    if pid <= 0:
        return None
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
            finally:
                kernel32.CloseHandle(handle)
            created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            return created / 10_000_000 - 11_644_473_600          # 1601年からの100ns → エポック秒
        except Exception:  # noqa: BLE001 - 分からなければ None
            return None
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        ticks = int(fields[19])                                       # 22番目: starttime（起動からの tick）
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                return int(line.split()[1]) + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None
    return None


def is_lock_owner(info: LockInfo) -> Optional[bool]:
    """ロックの PID のプロセスが、**ロックを書いた本人か**（起動時刻で照合）。

    - ロックに起動時刻（proc_started）があれば、PID の今のプロセスの起動時刻と合うときだけ本人
    - 前の版が書いたロック（起動時刻なし）は、**ロックを書いた時刻より後に起動したプロセスは本人ではない**
    - 起動時刻を聞けなければ None（分からない）
    PC を再起動すると、Windows は同じ番号を別のプログラムに使い回すので、番号だけでは決められない。
    """
    created = process_start_time(info.pid)
    if created is None:
        return None
    if info.proc_started:
        return abs(created - info.proc_started) <= START_TOLERANCE_SEC
    return created <= info.started_at + START_TOLERANCE_SEC


def lock_is_stale(info: LockInfo) -> Optional[str]:
    """ロックが残りものなら、その理由。本人が動いている（かもしれない）なら None。"""
    if not is_process_alive(info.pid):
        return f"pid {info.pid} は不在"
    if is_lock_owner(info) is False:
        return f"pid {info.pid} は別のプログラムに使い回されていた（起動時刻が合わない）"
    return None


def process_command_line(pid: int) -> str:
    """そのPIDが何を実行しているか（照合に使う）。取れなければ空文字。"""
    if pid <= 0:
        return ""
    if os.name == "nt":
        commands = (
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/format:list"],
        )
        for command in commands:
            try:
                out = subprocess.run(command, capture_output=True, text=True, timeout=8,
                                     creationflags=_no_window())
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


def runs_our_start_app(info: LockInfo) -> Optional[bool]:
    """そのPIDが「この置き場所の start_app.py」を実行しているか。読めなければ None。

    置き場所とファイル名を別々に見ると、それを文字として含むだけの別のプロセス
    （たとえばコマンドを打ったシェル）を取り違えるので、つなげて照合する。
    """
    cmdline = process_command_line(info.pid)
    if not cmdline:
        return None
    root = (info.app_root or str(APP_ROOT)).replace("\\", "/").rstrip("/")
    normalized = cmdline.replace("\\", "/")
    if os.name == "nt":
        root, normalized = root.lower(), normalized.lower()
    return bool(root) and f"{root}/start_app.py" in normalized


# ------------------------------------------------------------------
# 前に出す
# ------------------------------------------------------------------
def allow_foreground(pid: int) -> None:
    """Windows は、前に出す権利を持つのは利用者が操作したプロセスだけ。それを動いている窓へ譲る。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
    except Exception:  # noqa: BLE001 - 前に出ないだけ
        pass


def ask_to_show(info: LockInfo) -> bool:
    """動いている窓に「前に出て」と合図する。答えたら True（＝このアプリが生きて応答している）。"""
    allow_foreground(info.pid)
    nonce = control.request("show")
    return control.wait_reply(nonce, SHOW_WAIT_SEC) is not None


@dataclass
class GuardResult:
    should_start: bool
    existing: Optional[LockInfo] = None
    reason: str = ""
    shown: bool = False


def check_existing() -> GuardResult:
    info = read_lock()
    if info is None:
        return GuardResult(True, reason="ロックなし")
    stale = lock_is_stale(info)
    if stale:
        remove_lock()
        log.info("残っていたロックを片付けました: %s", stale)
        return GuardResult(True, reason=stale)
    ours = runs_our_start_app(info)
    if ours is False:
        remove_lock()
        return GuardResult(True, reason="ロックの PID は別のプロセスに使い回されていた")
    if not info.ready:
        deadline = time.monotonic() + STARTING_WAIT_SEC
        while time.monotonic() < deadline:
            time.sleep(0.3)
            now = read_lock()
            if now is None or lock_is_stale(now):
                remove_lock()
                return GuardResult(True, reason="起動中だったものが居なくなった")
            if now.ready:
                info = now
                break
    if ask_to_show(info):
        return GuardResult(False, existing=info, reason="同じアプリが起動中。その窓を前に出した", shown=True)
    if ours is None and is_lock_owner(info) is not True:
        # 照合もできず、合図にも答えない ＝ このアプリだと言える手がかりが無い。使い回しとみなす
        remove_lock()
        return GuardResult(True, reason="ロックの PID が答えない（このアプリか確かめられない）")
    # 本当に前のアプリが残っていて、答えない（固まっている）。終わらせてから起動し直す（VER2.6.3）
    from process_manager import kill_stuck
    if kill_stuck(info):
        remove_lock()
        log.warning("前のアプリ（pid %s）が %s 秒たっても答えないので、終わらせて起動し直します",
                    info.pid, SHOW_WAIT_SEC)
        return GuardResult(True, reason=f"答えない前のアプリ（pid {info.pid}）を終わらせた")
    return GuardResult(False, existing=info,
                       reason=f"同じアプリ（pid {info.pid}）が動いていますが応答せず、終わらせることもできませんでした")
