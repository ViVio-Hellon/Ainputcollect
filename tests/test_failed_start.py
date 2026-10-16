"""起動に失敗して待機画面で止まっているときも、stop.bat で止まる

all-tools で起きたこと: 本体を組み立てられない（フォルダの一部が欠けた・設定が壊れた）と、
Python は待機画面で理由を出したまま残る。その待機画面が止める合図に答えず、stop.bat は
確かめずに「止めました」と出し、Python が残ってアプリのフォルダを消せなかった。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import launch_guard
import process_manager
from server import BootApp
from app_core.web import call

ROOT = Path(__file__).resolve().parent.parent


class 待機画面の停止(unittest.TestCase):
    def setUp(self):
        self.boot = BootApp(8795, "tok")
        self.asked = []

    def post(self, token="tok"):
        return call(self.boot, "POST", "/api/shutdown", port=8795, token=token, body={})

    def test_鍵が無ければ断る(self):
        self.boot.on_shutdown = self.asked.append
        self.assertEqual(self.post(token="").status, 403)
        self.assertEqual(self.post(token="違う").status, 403)
        self.assertEqual(self.asked, [])

    def test_止める口ができる前は503(self):
        self.assertEqual(self.post().status, 503)

    def test_鍵が合えば止める(self):
        self.boot.on_shutdown = self.asked.append
        self.boot.mark_error("本体の準備に失敗しました")
        res = self.post()
        self.assertEqual(res.status, 200)
        self.assertTrue(res.json()["stopped"])
        time.sleep(0.4)
        self.assertEqual(len(self.asked), 1)


class 止まったか確かめる(unittest.TestCase):
    """PID で止めたときに、居なくなったのを確かめてから「止めました」と言う。"""

    def setUp(self):
        launch_guard.remove_lock()
        self.info = launch_guard.build_lock_info(8794, "tok")
        self.info.pid = 4242
        launch_guard.write_lock(self.info)

    def tearDown(self):
        launch_guard.remove_lock()

    def run_stop(self, *, alive_after_kill: bool, force: bool = True):
        alive = {"value": True}

        def fake_alive(pid):
            return alive["value"]

        def fake_kill(pid, sig):
            alive["value"] = alive_after_kill and True
        with mock.patch.object(launch_guard, "is_process_alive", fake_alive), \
                mock.patch.object(process_manager, "_looks_like_our_process", lambda *a: True), \
                mock.patch.object(process_manager.os, "kill", lambda pid, sig: None), \
                mock.patch.object(process_manager, "_kill_hard", lambda pid: fake_kill(pid, 9) or ""), \
                mock.patch.object(process_manager, "FORCE_WAIT_SEC", 0.3):
            return process_manager._stop_by_pid(launch_guard.read_lock(), process_manager.StopResult(),
                                                force=force)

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

    def test_アプリ自身が同じPIDと置き場所を答えたら_このアプリとみなす(self):
        health = {"app_id": "nlm.ainput-collect", "pid": 4242, "app_root": str(launch_guard.APP_ROOT)}
        with mock.patch.object(launch_guard, "process_command_line", lambda pid: ""):
            self.assertTrue(process_manager._looks_like_our_process(self.info, health))
            self.assertFalse(process_manager._looks_like_our_process(self.info, {**health, "pid": 1}))
            self.assertFalse(process_manager._looks_like_our_process(self.info, {**health, "app_root": "/別"}))
            self.assertFalse(process_manager._looks_like_our_process(self.info, None))


@unittest.skipIf(os.name == "nt", "POSIX の試験機で通しで確かめる")
class 通しで確かめる(unittest.TestCase):
    """アプリをコピーして app/services を消し（all-tools と同じ欠け方）、起動して stop で止める。"""

    def test_欠けたフォルダで起動しても_stopで止まりフォルダを消せる(self):
        work = Path(tempfile.mkdtemp(prefix="ainput-broken-"))
        app_dir = work / "app_copy"
        shutil.copytree(ROOT, app_dir, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        shutil.rmtree(app_dir / "app" / "services")
        config = json.loads((ROOT / "config" / "app.json").read_text(encoding="utf-8"))
        config["server"]["port"] = 8781
        (work / "app.json").write_text(json.dumps(config), encoding="utf-8")
        env = {**os.environ, "AINPUT_LOCAL_DIR": str(work / "local"), "AINPUT_APP_CONFIG": str(work / "app.json"),
               "AINPUT_QUIET": "1"}
        proc = subprocess.Popen([sys.executable, str(app_dir / "start_app.py"), "--no-browser"], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # 本番では stop.bat は起動した親ではない。この試験では親なので、終わったら
        # すぐ引き取る（引き取らないと「居ない」はずの PID がゾンビとして見え続ける）
        import threading
        threading.Thread(target=proc.wait, daemon=True).start()
        try:
            lock = work / "local" / "runtime" / "app.lock"
            health = None
            for _ in range(100):
                if lock.exists():
                    port = json.loads(lock.read_text(encoding="utf-8")).get("port")
                    health = launch_guard.probe_health(port, timeout=0.5) if port else None
                    if health and health.get("startup_error"):
                        break
                time.sleep(0.1)
            self.assertIsNotNone(health)
            self.assertFalse(health["ready"])
            self.assertIn("services", health["startup_error"])

            stop = subprocess.run([sys.executable, str(app_dir / "process_manager.py")], env=env,
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(stop.returncode, 0, stop.stdout + stop.stderr)
            self.assertIn("終了しました", stop.stdout)
            for _ in range(50):                         # 本当に居なくなった
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
            self.assertIsNotNone(proc.returncode)
            self.assertFalse(lock.exists())
            shutil.rmtree(app_dir)                      # フォルダを消せる
            self.assertFalse(app_dir.exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
