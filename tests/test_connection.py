"""「取込」だけ通らない件（VER1.2.2）── 新しい道・届いたかの確認・通信の確認"""
import os
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

import app as app_module
from app.services import state
from app_core import event_log, jobs
from app_core.web import call
from tests._month import make_month

PORT = 8793
TOKEN = "conn-token"


class 通信(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = make_month(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        cls.web = app_module.create_app(token=TOKEN, port=PORT, started_at=time.time())

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()

    def req(self, method, path, body=None, headers=None, query=""):
        return call(self.web, method, path, port=PORT, token=TOKEN, body=body, headers=headers, query=query)

    def wait_job(self):
        for _ in range(200):
            if jobs.get_registry().running() is None:
                return
            time.sleep(0.05)

    def test_取込の道に_collect_という言葉を使わない(self):
        js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn('"/api/month/load"', js)
        self.assertNotIn("/api/collect", js)

    def test_新しい道で取り込める_前の道も残す(self):
        res = self.req("POST", "/api/month/load", {"yyyymm": "202407"})
        self.assertEqual(res.status, 202)
        self.wait_job()
        self.assertTrue(self.req("GET", "/api/state").json()["loaded"])
        self.assertEqual(self.req("POST", "/api/collect", {"yyyymm": "2024"}).status, 400)

    def test_届いた要求は番号で確かめられる(self):
        self.req("POST", "/api/month/load", {"yyyymm": ""}, headers={"X-Req": "tab1-abc"})
        seen = self.req("GET", "/api/seen", query="id=tab1-abc").json()
        self.assertTrue(seen["seen"])
        self.assertEqual(seen["status"], 400)
        self.assertEqual(seen["action"], "POST /api/month/load")
        self.assertFalse(self.req("GET", "/api/seen", query="id=来ていない").json()["seen"])

    def test_通信の確認の試し打ちは記録に残さず_結果を1件で残す(self):
        event_log.flush()
        before = len(event_log.load(date.today() - timedelta(days=1), date.today()))
        self.req("POST", "/api/month/load", {"yyyymm": ""}, headers={"X-Diag": "1"})
        res = self.req("POST", "/api/diag", {"checks": [
            {"name": "取込（いまの道）", "ok": True, "detail": "届いた（400）"},
            {"name": "取込（前の道 /api/collect）", "ok": False, "detail": "Failed to fetch"}],
            "agent": "試験"})
        self.assertIn("1件が届きませんでした", res.json()["message"])
        event_log.flush()
        after = event_log.load(date.today() - timedelta(days=1), date.today())
        self.assertEqual(len(after) - before, 1, "試し打ちの断り（400）は残さない")
        self.assertEqual(after[-1]["kind"], "warn")
        self.assertIn("NG 取込（前の道 /api/collect）", after[-1]["trace"])


if __name__ == "__main__":
    unittest.main()
