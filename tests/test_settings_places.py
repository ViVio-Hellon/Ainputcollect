"""置き場所の設定 ── 確かめる・保存する・既定に戻す（窓の「設定」が呼ぶ app/actions.py）"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import app as app_module
from app import actions, config
from app_core import event_log, ops, user_settings
from tests._month import make_month


class 置き場所(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_env = {k: os.environ.pop(k, None) for k in ("AINPUT_SOURCE_DIR", "AINPUT_EXPORT_DIR", "AINPUT_LOG_DIR")}
        app_module.connect_event_log()

    @classmethod
    def tearDownClass(cls):
        for key, value in cls.saved_env.items():
            if value is not None:
                os.environ[key] = value
        event_log.set_dir_provider(None)

    def setUp(self):
        try:
            user_settings.path().unlink()
        except FileNotFoundError:
            pass
        self.source = make_month(Path(tempfile.mkdtemp()))
        self.work = Path(tempfile.mkdtemp())

    def tearDown(self):
        try:
            user_settings.path().unlink()
        except FileNotFoundError:
            pass

    def test_決めていなければ既定_決めたらこの端末の設定が勝つ(self):
        s = config.load()
        self.assertEqual(s.origins["log_dir"], "default")
        self.assertEqual(s.log_dir, config.default_log_dir())
        user_settings.save({"log_dir": str(self.work / "log")})
        s = config.load()
        self.assertEqual(s.origins["log_dir"], "user")
        self.assertEqual(s.log_dir, self.work / "log")

    def test_環境変数はこの端末の設定より強い(self):
        user_settings.save({"export_dir": str(self.work / "a")})
        os.environ["AINPUT_EXPORT_DIR"] = str(self.work / "b")
        try:
            s = config.load()
            self.assertEqual(s.export_dir, self.work / "b")
            self.assertEqual(s.origins["export_dir"], "env")
        finally:
            os.environ.pop("AINPUT_EXPORT_DIR")

    def test_確かめる_元フォルダの件数と_無い保存先(self):
        found = actions.check_places({
            "source_dir": str(self.source), "export_dir": str(self.work / "まだ無い"), "log_dir": "相対パス"})
        checks = {c.key: c for c in found}
        self.assertEqual(checks["source_dir"].level, "ok")
        self.assertIn("件", checks["source_dir"].text)
        self.assertEqual(checks["export_dir"].level, "warn")
        self.assertFalse((self.work / "まだ無い").exists(), "確かめるだけでは作らない")
        self.assertEqual(checks["log_dir"].level, "bad")

    def test_保存すると作って書けるか試し_出来事に残す(self):
        log_dir = self.work / "ログ"
        result = actions.save_places({"source_dir": f'"{self.source}"', "log_dir": str(log_dir)})
        self.assertIn("保存しました", result["message"])
        self.assertTrue(log_dir.is_dir())
        stored = json.loads(user_settings.path().read_text(encoding="utf-8"))
        self.assertEqual(stored["source_dir"], str(self.source), "引用符は取って残す")
        self.assertEqual(config.load().log_dir, log_dir)
        self.assertEqual(event_log.configured_dir(), log_dir)
        event_log.flush()
        self.assertTrue(list((log_dir / "AinputCollect").glob("AinputCollect_出来事_*.jsonl")), "変えたことが新しい先に残る")

    def test_元フォルダが見つからないときは断り_それでも保存を選べる(self):
        values = {"source_dir": str(self.work / "無い")}
        with self.assertRaises(ops.Refused) as caught:
            actions.save_places(values)
        self.assertTrue(caught.exception.extra["can_force"])
        actions.save_places(values, force=True)
        self.assertEqual(config.load().source_dir, self.work / "無い")

    def test_元フォルダの中へは書かせない(self):
        user_settings.save({"source_dir": str(self.source)})
        with self.assertRaises(ops.Refused) as caught:
            actions.save_places({"export_dir": str(self.source / "csv")})
        self.assertFalse(caught.exception.extra["can_force"])
        self.assertFalse((self.source / "csv").exists())

    def test_既定に戻す(self):
        user_settings.save({"log_dir": str(self.work)})
        actions.save_places(reset=True)
        self.assertEqual(config.load().origins["log_dir"], "default")

    def test_設定ファイルが壊れていても既定で動き_理由を出す(self):
        user_settings.path().parent.mkdir(parents=True, exist_ok=True)
        user_settings.path().write_text("{こわれ", encoding="utf-8")
        s = config.load()
        self.assertEqual(s.origins["log_dir"], "default")
        self.assertIn("読めませんでした", s.load_error)

    def test_4つの置き場所と出どころを返す(self):
        data = actions.settings_view()
        self.assertEqual([p["key"] for p in data["places"]], ["source_dir", "export_dir", "log_dir", "master_dir"])
        self.assertTrue(data["file"].endswith("settings.json"))


if __name__ == "__main__":
    unittest.main()
