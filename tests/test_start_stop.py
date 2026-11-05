"""起動・多重起動・停止（VER2.0.0。ポートを使わない窓の版）

- 多重起動はロックファイルで防ぎ、動いている窓には「前に出て」と合図する
- stop.bat は窓に「止まって」と合図する。取込中なら断られる（戻り値 2）。--force で止まる
- 窓が答えないときだけ PID を使い、**居なくなったのを確かめてから**「止めました」と言う
- 起動に失敗して理由を出している窓も stop.bat で閉じ、アプリのフォルダーを消せる
  （all-tools で起きた「Python が残ってフォルダを消せない」を起こさない）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import launch_guard
import process_manager
from app_core import control
from tests._display import HAS_DISPLAY, WHY_NOT

ROOT = Path(__file__).resolve().parent.parent

# 窓の代わり: 合図を見て、言われたとおりに答える小さなプロセス
FAKE_WINDOW = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from app_core import control
    busy = sys.argv[2] == "busy"
    end = time.time() + 30
    while time.time() < end:
        for r in control.poll():
            if r["kind"] == "show":
                control.reply(r["nonce"], shown=True)
            elif r["kind"] == "stop":
                if busy and not r.get("force"):
                    control.reply(r["nonce"], busy=True, running=["2024年07月分の取込"])
                    continue
                control.reply(r["nonce"], stopping=True)
                sys.exit(0)
        time.sleep(0.1)
""")


def start_reaped(args, **kw) -> subprocess.Popen:
    """子プロセスを起動し、終わったらすぐ引き取る（引き取らないとゾンビの PID が「居る」に見える）。"""
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    threading.Thread(target=proc.wait, daemon=True).start()
    return proc


def wait_gone(proc: subprocess.Popen, timeout: float = 10) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            return True
        time.sleep(0.1)
    return False


class ロック(unittest.TestCase):
    def setUp(self):
        launch_guard.remove_lock()
        control.clear()

    tearDown = setUp

    def test_ロックは1つしか取れない(self):
        self.assertTrue(launch_guard.try_acquire())
        self.assertFalse(launch_guard.try_acquire())

    def test_居ないPIDのロックは掃除して起動してよい(self):
        info = launch_guard.build_lock_info(ready=True)
        info.pid = 999_999_9
        launch_guard.write_lock(info)
        self.assertTrue(launch_guard.check_existing().should_start)
        self.assertIsNone(launch_guard.read_lock())

    def test_壊れたロックは無いものとして扱う(self):
        launch_guard.lock_path().parent.mkdir(parents=True, exist_ok=True)
        launch_guard.lock_path().write_text("{壊れている", encoding="utf-8")
        self.assertIsNone(launch_guard.read_lock())

    def test_自分のPIDのロックだけを消す(self):
        info = launch_guard.build_lock_info()
        info.pid = os.getpid() + 1
        launch_guard.write_lock(info)
        launch_guard.remove_lock(only_pid=os.getpid())
        self.assertIsNotNone(launch_guard.read_lock())


class 合図(unittest.TestCase):
    def setUp(self):
        control.clear()

    def test_合図を置いて_取り出して_答える(self):
        nonce = control.request("stop", force=True)
        got = control.poll()
        self.assertEqual([(g["kind"], g["force"]) for g in got], [("stop", True)])
        self.assertEqual(control.poll(), [], "取り出したら消える")
        control.reply(nonce, stopping=True)
        self.assertTrue(control.wait_reply(nonce, 1)["stopping"])

    def test_古い合図は捨てる(self):
        nonce = control.request("stop")
        path = control.folder() / f"{control.REQ}{nonce}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["at"] -= control.MAX_AGE_SEC + 5
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(control.poll(), [])

    def test_答えが来なければ合図を片付ける(self):
        nonce = control.request("stop")
        self.assertIsNone(control.wait_reply(nonce, 0.3))
        self.assertEqual(control.poll(), [], "あとで窓が拾って勝手に止まらない")


class 合図で止める(unittest.TestCase):
    def setUp(self):
        launch_guard.remove_lock()
        control.clear()

    def tearDown(self):
        launch_guard.remove_lock()

    def fake(self, mode: str) -> subprocess.Popen:
        proc = start_reaped([sys.executable, "-c", FAKE_WINDOW, str(ROOT), mode])
        info = launch_guard.build_lock_info(ready=True)
        info.pid = proc.pid
        info.proc_started = launch_guard.process_start_time(proc.pid) or 0.0   # その窓が書いたロック
        launch_guard.write_lock(info)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def test_止まってと言えば止まり_居なくなってから止めましたと言う(self):
        proc = self.fake("idle")
        result = process_manager.stop()
        self.assertTrue(result.stopped, result.message)
        self.assertEqual(result.method, "graceful")
        self.assertTrue(wait_gone(proc))
        self.assertIsNone(launch_guard.read_lock())

    def test_取込中は断られて戻り値2_forceなら止まる(self):
        proc = self.fake("busy")
        with mock.patch("sys.stdout"):
            self.assertEqual(process_manager.main([]), 2)
        self.assertIsNone(proc.poll(), "まだ動いている")
        result = process_manager.stop(force=True)
        self.assertTrue(result.stopped, result.message)
        self.assertTrue(wait_gone(proc))

    def test_2回目の起動は前に出てと合図して起動しない(self):
        # コマンドラインを読めない端末（PowerShell が使えない など）でも、合図に答えれば同じアプリ
        self.fake("idle")
        with mock.patch.object(launch_guard, "runs_our_start_app", lambda info: None):
            result = launch_guard.check_existing()
        self.assertFalse(result.should_start)
        self.assertTrue(result.shown)

    def test_コマンドラインが別のものならロックを片付けて起動する(self):
        self.fake("idle")
        self.assertTrue(launch_guard.check_existing().should_start)
        self.assertIsNone(launch_guard.read_lock())

    def test_答えない別のプロセスのPIDは止めない(self):
        # ロックに残った PID が、使い回されて別のプロセスになっている場面。
        # コマンドラインに置き場所と start_app.py の文字が別々に入っていても、このアプリではない
        other = start_reaped([sys.executable, "-c", "import time; time.sleep(30)", str(ROOT), "start_app.py"])
        self.addCleanup(other.kill)
        info = launch_guard.build_lock_info(ready=True)
        info.pid = other.pid
        info.proc_started = launch_guard.process_start_time(other.pid) or 0.0
        launch_guard.write_lock(info)
        # 起動時刻を聞けない端末でも（コマンドラインで別のものと分かれば）止めずにロックだけ片付ける
        with mock.patch.object(process_manager, "REPLY_WAIT_SEC", 0.5), \
                mock.patch.object(launch_guard, "process_start_time", lambda pid: None):
            result = process_manager.stop(force=True)
        self.assertTrue(result.stopped, result.message)
        self.assertIn("片付けました", result.message)
        self.assertIsNone(launch_guard.read_lock())
        self.assertIsNone(other.poll(), "関係のないプログラムは止めない")

    def test_起動時刻もコマンドラインも分からなければ止めない(self):
        other = start_reaped([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(other.kill)
        info = launch_guard.build_lock_info(ready=True)
        info.pid = other.pid
        launch_guard.write_lock(info)
        with mock.patch.object(process_manager, "REPLY_WAIT_SEC", 0.5), \
                mock.patch.object(launch_guard, "process_start_time", lambda pid: None), \
                mock.patch.object(launch_guard, "runs_our_start_app", lambda info: None):
            result = process_manager.stop(force=True)
        self.assertFalse(result.stopped)
        self.assertIn("確かめられない", result.message)
        self.assertIsNone(other.poll())


class 使い回された番号(unittest.TestCase):
    """PC を再起動すると、Windows は同じ番号（PID）を別のプログラムに使い回す（VER2.6.3）。

    ロックが残ったまま再起動し、その番号を関係のないプログラムが持っていても、
    「起動中」と取り違えず、残ったロックを片付けて起動できる。stop.bat も片付ける。
    """

    def setUp(self):
        launch_guard.remove_lock()
        control.clear()
        # 再起動のあとに起動した、関係のないプログラム
        self.other = start_reaped([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(self.other.kill)
        time.sleep(0.2)

    def tearDown(self):
        launch_guard.remove_lock()

    def write(self, *, proc_started: float, started_at: float) -> None:
        info = launch_guard.build_lock_info(ready=True)
        info.pid, info.proc_started, info.started_at = self.other.pid, proc_started, started_at
        launch_guard.write_lock(info)

    def test_前の版のロック_書いた時刻より後に起動したプロセスは本人ではない(self):
        self.write(proc_started=0.0, started_at=time.time() - 3600)      # 1時間前に書いたロック（起動時刻なし）
        self.assertFalse(launch_guard.is_lock_owner(launch_guard.read_lock()))
        result = launch_guard.check_existing()
        self.assertTrue(result.should_start, result.reason)
        self.assertIn("使い回され", result.reason)
        self.assertIsNone(launch_guard.read_lock())
        self.assertIsNone(self.other.poll(), "関係のないプログラムは終わらせない")

    def test_起動時刻が合わなければ本人ではない(self):
        self.write(proc_started=time.time() - 7200, started_at=time.time() - 7200)
        self.assertFalse(launch_guard.is_lock_owner(launch_guard.read_lock()))

    def test_stopも片付けて_起動できますと言う(self):
        self.write(proc_started=0.0, started_at=time.time() - 3600)
        result = process_manager.stop()
        self.assertTrue(result.stopped)
        self.assertEqual(result.method, "stale-lock")
        self.assertIn("片付けました。Start.vbs で起動できます", result.message)
        self.assertIsNone(launch_guard.read_lock())
        self.assertIsNone(self.other.poll())

    def test_自分が書いたロックは本人(self):
        info = launch_guard.build_lock_info(ready=True)
        self.assertGreater(info.proc_started, 0)
        self.assertTrue(launch_guard.is_lock_owner(info))
        self.assertIsNone(launch_guard.lock_is_stale(info))

    def test_本当に残った前のアプリが答えなければ終わらせて起動し直す(self):
        info = launch_guard.build_lock_info(ready=True)
        info.pid = self.other.pid
        info.proc_started = launch_guard.process_start_time(self.other.pid) or 0.0   # 本人が書いたロック
        launch_guard.write_lock(info)
        # コマンドラインを読めない端末（PowerShell が使えない など）。本人かどうかは起動時刻で決まる
        with mock.patch.object(launch_guard, "SHOW_WAIT_SEC", 0.5), \
                mock.patch.object(process_manager, "FORCE_WAIT_SEC", 3.0), \
                mock.patch.object(launch_guard, "runs_our_start_app", lambda info: None):
            result = launch_guard.check_existing()
        self.assertTrue(result.should_start, result.reason)
        self.assertTrue(wait_gone(self.other), "答えない前のアプリは終わらせた")
        self.assertIsNone(launch_guard.read_lock())


class 確かめずに言わない(unittest.TestCase):
    """PID で止めたときに、居なくなったのを確かめてから「止めました」と言う。"""

    def setUp(self):
        launch_guard.remove_lock()
        info = launch_guard.build_lock_info(ready=True)
        info.pid = 4242
        launch_guard.write_lock(info)

    def tearDown(self):
        launch_guard.remove_lock()

    def run_stop(self, *, alive_after_kill: bool):
        alive = {"value": True}

        def kill_hard(_pid):
            alive["value"] = alive_after_kill
            return ""
        with mock.patch.object(launch_guard, "is_process_alive", lambda pid: alive["value"]), \
                mock.patch.object(process_manager.os, "kill", lambda pid, sig: None), \
                mock.patch.object(process_manager, "_kill_hard", kill_hard), \
                mock.patch.object(process_manager, "FORCE_WAIT_SEC", 0.3):
            return process_manager._stop_by_pid(launch_guard.read_lock(), process_manager.StopResult(),
                                                force=True, answered=True)

    def test_強制終了しても残っていれば_止めたと言わずロックも残す(self):
        result = self.run_stop(alive_after_kill=True)
        self.assertFalse(result.stopped)
        self.assertIn("まだ残っています", result.message)
        self.assertIn("4242", result.message)
        self.assertIsNotNone(launch_guard.read_lock())

    def test_居なくなったのを確かめてから強制終了しましたと言う(self):
        result = self.run_stop(alive_after_kill=False)
        self.assertTrue(result.stopped)
        self.assertEqual(result.message, "強制終了しました")
        self.assertIsNone(launch_guard.read_lock())


@unittest.skipUnless(HAS_DISPLAY and os.name != "nt", WHY_NOT)
class 本物の窓で(unittest.TestCase):
    """アプリをコピーして実際に起動し、2回目の起動・stop・欠けたフォルダを確かめる。"""

    def launch(self, app_dir: Path, work: Path) -> tuple[subprocess.Popen, dict]:
        env = {**os.environ, "AINPUT_LOCAL_DIR": str(work / "local"), "AINPUT_QUIET": "1",
               "AINPUT_NO_DIALOG": "1", "AINPUT_SOURCE_DIR": str(work)}
        proc = start_reaped([sys.executable, str(app_dir / "start_app.py")], env=env)
        lock = work / "local" / "runtime" / "app.lock"
        for _ in range(100):
            if lock.exists() and json.loads(lock.read_text(encoding="utf-8")).get("ready"):
                break
            time.sleep(0.1)
        else:
            proc.kill()
            self.fail("窓が開きません")
        return proc, env

    def copy_app(self, *, broken: bool) -> tuple[Path, Path]:
        work = Path(tempfile.mkdtemp(prefix="ainput-window-"))
        self.addCleanup(shutil.rmtree, work, True)
        app_dir = work / "app_copy"
        shutil.copytree(ROOT, app_dir, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        if broken:
            shutil.rmtree(app_dir / "app" / "services")
        return app_dir, work

    def stop(self, app_dir: Path, env: dict) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(app_dir / "process_manager.py")], env=env,
                              capture_output=True, text=True, timeout=60)

    def test_2回目の起動は前の窓に任せ_stopで閉じる(self):
        app_dir, work = self.copy_app(broken=False)
        proc, env = self.launch(app_dir, work)
        second = subprocess.run([sys.executable, str(app_dir / "start_app.py")], env=env, timeout=60,
                                capture_output=True, text=True)
        self.assertEqual(second.returncode, 0)
        self.assertIsNone(proc.poll(), "1つ目はそのまま")
        stop = self.stop(app_dir, env)
        self.assertEqual(stop.returncode, 0, stop.stdout)
        self.assertIn("正常に終了しました", stop.stdout)
        self.assertTrue(wait_gone(proc))
        mark = json.loads((work / "local" / "runtime" / "前回の起動.json").read_text(encoding="utf-8"))
        self.assertEqual(mark["reason"], "stop.bat")

    def test_欠けたフォルダで起動しても_理由の窓が出て_stopで閉じてフォルダを消せる(self):
        app_dir, work = self.copy_app(broken=True)
        proc, env = self.launch(app_dir, work)
        self.assertIsNone(proc.poll(), "理由の窓を出して待っている")
        stop = self.stop(app_dir, env)
        self.assertEqual(stop.returncode, 0, stop.stdout)
        self.assertTrue(wait_gone(proc))
        self.assertFalse((work / "local" / "runtime" / "app.lock").exists())
        shutil.rmtree(app_dir)
        self.assertFalse(app_dir.exists())


if __name__ == "__main__":
    unittest.main()
