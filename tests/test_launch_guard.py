"""多重起動の防止と安全な停止"""
import json
import os
import subprocess
import sys
import unittest

import launch_guard
import process_manager


class 多重起動(unittest.TestCase):
    def setUp(self):
        launch_guard.remove_lock()

    def tearDown(self):
        launch_guard.remove_lock()

    def test_ロックは1つしか取れない(self):
        self.assertTrue(launch_guard.try_acquire())
        self.assertFalse(launch_guard.try_acquire())

    def test_居ないPIDのロックは掃除して起動してよい(self):
        launch_guard.lock_path().parent.mkdir(parents=True, exist_ok=True)
        info = launch_guard.build_lock_info(8733, "x")
        info.pid = 999_999_9
        launch_guard.write_lock(info)
        result = launch_guard.check_existing()
        self.assertTrue(result.should_start)
        self.assertIsNone(launch_guard.read_lock())

    def test_壊れたロックは無いものとして扱う(self):
        launch_guard.lock_path().parent.mkdir(parents=True, exist_ok=True)
        launch_guard.lock_path().write_text("{壊れている", encoding="utf-8")
        self.assertIsNone(launch_guard.read_lock())

    def test_自分のPIDのロックだけを消す(self):
        info = launch_guard.build_lock_info(8733, "x")
        info.pid = os.getpid() + 1
        launch_guard.write_lock(info)
        launch_guard.remove_lock(only_pid=os.getpid())
        self.assertIsNotNone(launch_guard.read_lock())

    def test_ロックに停止用の鍵と置き場所を書く(self):
        launch_guard.write_lock(launch_guard.build_lock_info(8733, "token-1"))
        raw = json.loads(launch_guard.lock_path().read_text(encoding="utf-8"))
        self.assertEqual(raw["token"], "token-1")
        self.assertEqual(raw["app_root"], str(launch_guard.APP_ROOT))


class 停止(unittest.TestCase):
    def setUp(self):
        launch_guard.remove_lock()

    def test_動いていなければ0で終わる(self):
        self.assertEqual(process_manager.main([]), 0)

    def test_別のプロセスのPIDは止めない(self):
        # ロックに残った PID が、使い回されて別のプロセスになっている場面。
        # そのプロセスのコマンドラインに置き場所と start_app.py の文字が入っていても止めない
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                                  str(launch_guard.APP_ROOT), "start_app.py"])
        try:
            info = launch_guard.build_lock_info(1, "x")
            info.pid = other.pid
            launch_guard.write_lock(info)
            result = process_manager.stop()
            self.assertFalse(result.stopped)
            self.assertIn("止めません", result.message)
            self.assertIsNone(other.poll())          # まだ動いている
        finally:
            other.kill()
            other.wait()
            launch_guard.remove_lock()


if __name__ == "__main__":
    unittest.main()
