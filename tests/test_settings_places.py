"""置き場所の設定 ── 確かめる・保存する・既定に戻す・フォルダーを選ぶ"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import app as app_module
from app import config
from app.services import places
from app_core import event_log, user_settings
from app_core.web import call
from tests._month import make_month

PORT = 8797
TOKEN = "set-token"


class 置き場所(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_env = {k: os.environ.pop(k, None) for k in ("AINPUT_SOURCE_DIR", "AINPUT_EXPORT_DIR", "AINPUT_LOG_DIR")}
        cls.web = app_module.create_app(token=TOKEN, port=PORT, started_at=time.time())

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

    def req(self, method, path, body=None):
        return call(self.web, method, path, port=PORT, token=TOKEN, body=body)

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
        res = self.req("POST", "/api/settings/check", {"values": {
            "source_dir": str(self.source), "export_dir": str(self.work / "まだ無い"), "log_dir": "相対パス"}})
        checks = {c["key"]: c for c in res.json()["checks"]}
        self.assertEqual(checks["source_dir"]["level"], "ok")
        self.assertIn("件", checks["source_dir"]["text"])
        self.assertEqual(checks["export_dir"]["level"], "warn")
        self.assertFalse((self.work / "まだ無い").exists(), "確かめるだけでは作らない")
        self.assertEqual(checks["log_dir"]["level"], "bad")

    def test_保存すると作って書けるか試し_出来事に残す(self):
        log_dir = self.work / "ログ"
        res = self.req("POST", "/api/settings", {"values": {
            "source_dir": f'"{self.source}"', "log_dir": str(log_dir)}})
        self.assertEqual(res.status, 200, res.body)
        self.assertTrue(log_dir.is_dir())
        stored = json.loads(user_settings.path().read_text(encoding="utf-8"))
        self.assertEqual(stored["source_dir"], str(self.source), "引用符は取って残す")
        self.assertEqual(config.load().log_dir, log_dir)
        self.assertEqual(event_log.configured_dir(), log_dir)
        event_log.flush()
        self.assertTrue(list(log_dir.glob("出来事_*.jsonl")), "変えたことが新しい先に残る")

    def test_元フォルダが見つからないときは断り_それでも保存を選べる(self):
        body = {"values": {"source_dir": str(self.work / "無い")}}
        res = self.req("POST", "/api/settings", body)
        self.assertEqual(res.status, 422)
        self.assertTrue(res.json()["can_force"])
        res = self.req("POST", "/api/settings", {**body, "force": True})
        self.assertEqual(res.status, 200)
        self.assertEqual(config.load().source_dir, self.work / "無い")

    def test_元フォルダの中へは書かせない(self):
        user_settings.save({"source_dir": str(self.source)})
        res = self.req("POST", "/api/settings", {"values": {"export_dir": str(self.source / "csv")}})
        self.assertEqual(res.status, 422)
        self.assertFalse(res.json()["can_force"])
        self.assertFalse((self.source / "csv").exists())

    def test_既定に戻す(self):
        user_settings.save({"log_dir": str(self.work)})
        res = self.req("POST", "/api/settings", {"reset": True})
        self.assertEqual(res.status, 200)
        self.assertEqual(config.load().origins["log_dir"], "default")

    def test_設定ファイルが壊れていても既定で動き_理由を出す(self):
        user_settings.path().parent.mkdir(parents=True, exist_ok=True)
        user_settings.path().write_text("{こわれ", encoding="utf-8")
        s = config.load()
        self.assertEqual(s.origins["log_dir"], "default")
        self.assertIn("読めませんでした", s.load_error)

    def test_フォルダーを選ぶ(self):
        original = places.dialog_runner
        places.dialog_runner = lambda initial, title: str(self.work)
        try:
            res = self.req("POST", "/api/settings/browse", {"key": "log_dir"})
            self.assertEqual(res.json(), {"path": str(self.work), "cancelled": False})
            places.dialog_runner = lambda initial, title: ""
            self.assertTrue(self.req("POST", "/api/settings/browse", {"key": "log_dir"}).json()["cancelled"])
        finally:
            places.dialog_runner = original

    def test_GETは3つの置き場所と出どころを返す(self):
        data = self.req("GET", "/api/settings").json()
        self.assertEqual([p["key"] for p in data["places"]], ["source_dir", "export_dir", "log_dir"])
        self.assertTrue(data["file"].endswith("settings.json"))


if __name__ == "__main__":
    unittest.main()
