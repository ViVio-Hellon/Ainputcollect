"""画面の API と、起動確認・停止の約束（ランチャー連携）"""
import os
import tempfile
import time
import unittest
from pathlib import Path

import app as app_module
from app.services import state
from app_core import app_config, jobs
from app_core.web import call
from tests._month import make_month

PORT = 8799
TOKEN = "test-token"


class APIの約束(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = make_month(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        cls.stopped = []
        cls.web = app_module.create_app(token=TOKEN, port=PORT, on_shutdown=cls.stopped.append,
                                        started_at=time.time())

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()

    def req(self, method, path, body=None, query="", token=TOKEN, **kw):
        return call(self.web, method, path, port=PORT, token=token, body=body, query=query, **kw)

    def wait_job(self):
        for _ in range(200):
            if jobs.get_registry().running() is None:
                return
            time.sleep(0.05)
        self.fail("取込が終わりません")

    def test_health_は鍵なしで答え_ランチャーが見る値を返す(self):
        res = self.req("GET", "/api/health", token="")
        self.assertEqual(res.status, 200)
        data = res.json()
        self.assertEqual(data["app_id"], app_config.app_id())
        self.assertTrue(data["ready"])
        for key in ("display_name", "app_root", "version", "pid", "port"):
            self.assertIn(key, data)

    def test_鍵が無いAPIは断る_画面に読み込み直しを促す(self):
        res = self.req("GET", "/api/state", token="")
        self.assertEqual(res.status, 403)
        self.assertTrue(res.json()["reload"])

    def test_宛先が127以外なら断る(self):
        res = call(self.web, "GET", "/api/health", port=PORT, headers={"Host": "evil.example:8799"})
        self.assertEqual(res.status, 403)

    def test_別のサイトからのPOSTは断る(self):
        res = self.req("POST", "/api/collect", {"yyyymm": "202407"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(res.status, 403)

    def test_年月が正しくなければ400で項目を指す(self):
        res = self.req("POST", "/api/collect", {"yyyymm": "2024"})
        self.assertEqual(res.status, 400)
        self.assertEqual(res.json()["error"]["field"], "yyyymm")

    def test_取込_一覧_詳細_ロット履歴_CSV(self):
        res = self.req("POST", "/api/collect", {"yyyymm": "202407"})
        self.assertEqual(res.status, 202)
        self.wait_job()
        last = jobs.get_registry().recent()[0]
        self.assertTrue(last.ok, last.summary)

        s = self.req("GET", "/api/state").json()
        self.assertEqual((s["yyyymm"], s["files"], s["cancel_count"]), ("202407", 3, 2))
        self.assertEqual(s["period"]["first"], "2024/06/30 08:00:00")

        c = self.req("GET", "/api/cancels").json()
        self.assertEqual(c["count"], 2)
        self.assertEqual(c["lots"], ["A000001", "C000003"])
        self.assertEqual(len(c["rows"][0]["detail"]), 6)

        lot = self.req("GET", "/api/lot", query="no=a000001").json()
        self.assertEqual((lot["keyword"], lot["blocks"], lot["count"]), ("A000001", 3, 7))

        empty = self.req("GET", "/api/lot", query="no=")
        self.assertEqual(empty.status, 400)

        saved = self.req("POST", "/api/export", {"kind": "lot", "no": "A000001"}).json()
        text = Path(saved["path"]).read_text(encoding="utf-8-sig")
        lines = text.splitlines()
        self.assertEqual(len(lines), 2 + 7)              # 見出し2段 ＋ 7行
        self.assertIn('"=""00001"""', lines[2 + 4])      # 先頭0のコードは ="00001"

        saved = self.req("POST", "/api/export", {"kind": "cancels"}).json()
        self.assertEqual(saved["rows"], 2)

    def test_取り込む前はロット履歴を断る(self):
        state.clear()
        res = self.req("GET", "/api/lot", query="no=A000001")
        self.assertEqual(res.status, 409)

    def test_ファイルの無い月は失敗として結果に理由を残す(self):
        res = self.req("POST", "/api/collect", {"yyyymm": "202405"})
        self.assertEqual(res.status, 202)
        self.wait_job()
        last = jobs.get_registry().recent()[0]
        self.assertFalse(last.ok)
        self.assertIn("見つかりません", last.summary)

    def test_取込中の停止は409で断り_理由をrunningに入れる(self):
        registry = jobs.get_registry()
        release = __import__("threading").Event()
        registry.start("collect", "試験の取込", lambda progress: release.wait(5))
        try:
            res = self.req("POST", "/api/shutdown", {"force": False})
            self.assertEqual(res.status, 409)
            self.assertEqual(res.json()["running"], ["試験の取込"])
            busy = self.req("POST", "/api/collect", {"yyyymm": "202407"})
            self.assertEqual(busy.status, 409)
        finally:
            release.set()
            self.wait_job()

    def test_停止を受け付けたら止める(self):
        res = self.req("POST", "/api/shutdown", {"reason": "試験"})
        self.assertEqual(res.json(), {"stopped": True})
        time.sleep(0.6)
        self.assertEqual(self.stopped[-1], "試験")

    def test_心拍は本文の鍵でも受け取る_sendBeacon(self):
        res = call(self.web, "POST", "/api/alive", port=PORT, body={"screen": "x", "leaving": True, "token": TOKEN})
        self.assertEqual(res.status, 200)

    def test_画面に鍵を埋め込む(self):
        res = self.req("GET", "/", token="")
        self.assertEqual(res.status, 200)
        page = res.body.decode("utf-8")
        self.assertIn('"token": "test-token"', page)
        self.assertNotIn("{{display_name}}", page)

    def test_静的ファイルはフォルダの外を返さない(self):
        self.assertEqual(self.req("GET", "/static/js/app.js", token="").status, 200)
        self.assertIn(self.req("GET", "/static/../__init__.py", token="").status, (403, 404))


if __name__ == "__main__":
    unittest.main()
