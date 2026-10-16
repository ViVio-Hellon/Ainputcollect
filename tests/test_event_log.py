"""出来事の記録（ログ）── 番号・残すもの・経過・なぜなぜ・CSV・書けないときの逃げ先"""
import json
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import app as app_module
from app_core import event_log, jobs
from app_core import event_rules as rule
from app_core.web import call
from tests._month import make_month

PORT = 8798
TOKEN = "log-token"


class 決まり(unittest.TestCase):
    def test_番号は種類_月日_時分と見間違えない3文字(self):
        at = datetime(2026, 10, 16, 12, 53)
        event_id = rule.new_id(rule.KIND_ERROR, at)
        self.assertRegex(event_id, r"^E1016-1253-[234679ACDEFGHJKMNPQRTUVWXYZ]{3}$")
        self.assertTrue(rule.new_id(rule.KIND_CLIENT, at).startswith("C"))

    def test_残す要求_残さない要求(self):
        self.assertTrue(rule.should_record("POST", "/api/collect", 202))
        self.assertTrue(rule.should_record("GET", "/", 200))
        self.assertTrue(rule.should_record("GET", "/api/lot", 200))
        self.assertTrue(rule.should_record("GET", "/api/state", 500))
        self.assertTrue(rule.should_record("POST", "/api/collect", 409))
        for method, path in (("GET", "/api/health"), ("POST", "/api/alive"), ("GET", "/api/jobs"),
                             ("GET", "/api/state"), ("GET", "/static/js/app.js"),
                             ("GET", "/api/log/events")):
            self.assertFalse(rule.should_record(method, path, 200), path)
        # 閉じた古い画面の心拍が断られただけのものは残さない
        self.assertFalse(rule.should_record("POST", "/api/alive", 403))

    def test_入力の要約は鍵を伏せる(self):
        out = rule.summarize_input({"yyyymm": "202407", "token": "abc", "values": {"log_dir": ""}})
        self.assertEqual(out, {"yyyymm": "202407", "token": "***"})

    def test_経過は同じタブと_タブの無い出来事を時刻順に拾う(self):
        base = datetime(2026, 10, 16, 10, 0)
        recs = [
            rule.make(rule.KIND_INFO, at=base, terminal="PC1", message="起動"),
            rule.make(rule.KIND_OP, at=base + timedelta(minutes=1), terminal="PC1", tab="a", action="POST /api/collect"),
            rule.make(rule.KIND_OP, at=base + timedelta(minutes=2), terminal="PC1", tab="b", action="POST /api/export"),
            rule.make(rule.KIND_INFO, at=base + timedelta(minutes=3), terminal="PC1", message="終了します（自動終了）"),
            rule.make(rule.KIND_OP, at=base + timedelta(minutes=3), terminal="PC2", tab="a", action="GET /"),
        ]
        target = rule.make(rule.KIND_CLIENT, at=base + timedelta(minutes=4), terminal="PC1", tab="a",
                           message="繋がりません")
        steps = rule.timeline(recs + [target], target)
        self.assertEqual([s.get("message") or s.get("label") for s in steps],
                         ["起動", "取込を始める", "終了します（自動終了）", "繋がりません"])

    def test_決まり文句のエラーは一覧で例外を出す(self):
        rec = rule.make(rule.KIND_ERROR, at=datetime.now(), message=rule.user_message("E1016-1253-AAA"),
                        cause="KeyError: 'x'")
        self.assertEqual(rule.list_row(rec)["message"], "KeyError: 'x'")


class 書く読む(unittest.TestCase):
    def setUp(self):
        self.want = Path(tempfile.mkdtemp()) / "共有"
        self.local = Path(tempfile.mkdtemp()) / "手元"
        self._override = event_log._override["dir"]
        event_log._override["dir"] = None
        event_log.set_dir_provider(lambda: self.want)
        self._default = event_log.default_dir
        event_log.default_dir = lambda: self.local
        event_log.reset()

    def tearDown(self):
        event_log.default_dir = self._default
        event_log.set_dir_provider(None)
        event_log._override["dir"] = self._override
        event_log.reset()

    def test_設定の先へ端末ごと日ごとのファイルで書く(self):
        rec = event_log.note("起動しました", label="アプリの起動")
        event_log.flush()
        files = list(self.want.glob("出来事_*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertIn(event_log._safe(event_log.terminal_name()), files[0].name)
        found, _ = event_log.find(rec["id"])
        self.assertEqual(found["message"], "起動しました")

    def test_書けないときは手元へ逃げて_一覧には両方並ぶ(self):
        self.want.parent.mkdir(parents=True, exist_ok=True)
        self.want.write_text("フォルダーではない", encoding="utf-8")
        rec = event_log.note("共有に届かない")
        event_log.flush()
        self.assertTrue(list(self.local.glob("出来事_*.jsonl")))
        self.assertIn("書けません", event_log.status()["fallback"])
        found, _ = event_log.find(rec["id"])
        self.assertIsNotNone(found)

    def test_なぜなぜは新しいものが勝ち_済ませていないエラーを数える(self):
        err = event_log.record(rule.make(rule.KIND_ERROR, at=datetime.now(),
                                         terminal=event_log.terminal_name(), message="x"))
        event_log.flush()
        self.assertEqual(event_log.open_errors(), 1)
        event_log.save_analysis(err["id"], {"whys": ["a"], "status": "doing"})
        time.sleep(1.1)
        event_log.save_analysis(err["id"], {"whys": ["a", "b"], "status": "done"})
        note = event_log.analyses()[err["id"]]
        self.assertEqual(note["status"], "done")
        self.assertEqual(note["whys"][:2], ["a", "b"])
        self.assertEqual(event_log.open_errors(), 0)

    def test_CSVはログの置き場所の書き出しへ(self):
        rec = event_log.note("書き出す")
        event_log.flush()
        path = event_log.export_csv([rec], {})
        self.assertEqual(path.parent, self.want / "書き出し")
        text = path.read_text(encoding="utf-8-sig")
        self.assertTrue(text.startswith("番号,日時,種類"))
        self.assertIn(rec["id"], text)

    def test_古いものは自分の端末のぶんだけ消す(self):
        self.want.mkdir(parents=True)
        mine = event_log._safe(event_log.terminal_name())
        old = self.want / f"出来事_2020-01-01_{mine}.jsonl"
        other = self.want / "出来事_2020-01-01_ほかの端末.jsonl"
        for p in (old, other):
            p.write_text("{}\n", encoding="utf-8")
        self.assertEqual(event_log.purge(today=date(2026, 10, 16)), 1)
        self.assertFalse(old.exists())
        self.assertTrue(other.exists())

    def test_番号から日付を引く(self):
        self.assertEqual(event_log.date_from_id("E1016-1253-AAA", today=date(2026, 10, 16)), date(2026, 10, 16))
        self.assertEqual(event_log.date_from_id("E1231-0000-AAA", today=date(2026, 1, 2)), date(2025, 12, 31))
        self.assertIsNone(event_log.date_from_id("あいう"))


class 要求から拾う(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logdir = Path(tempfile.mkdtemp())
        cls.folder = make_month(Path(tempfile.mkdtemp()))
        import os
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        os.environ["AINPUT_LOG_DIR"] = str(cls.logdir)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        cls.web = app_module.create_app(token=TOKEN, port=PORT, started_at=time.time())
        event_log.reset()

    @classmethod
    def tearDownClass(cls):
        import os
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        os.environ.pop("AINPUT_LOG_DIR", None)
        event_log.set_dir_provider(None)
        event_log.reset()

    def req(self, method, path, body=None, **kw):
        headers = {"X-Screen": "%E5%8F%96%E8%BE%BC", "X-Tab": "tab1"}
        return call(self.web, method, path, port=PORT, token=TOKEN, body=body, headers=headers, **kw)

    def records(self):
        """この試験のログの置き場所に書いたものだけ（ほかの試験が手元の logs に書いたものを混ぜない）。"""
        event_log.flush()
        return event_log._read_lines(sorted(self.logdir.glob("出来事_*.jsonl")))

    def test_断りは画面に出した文言ごと_画面とタブ付きで残る(self):
        res = self.req("POST", "/api/collect", {"yyyymm": "2024"})
        self.assertEqual(res.status, 400)
        refused = [r for r in self.records() if r["kind"] == "refused" and r["action"] == "POST /api/collect"]
        self.assertTrue(refused)
        last = refused[-1]
        self.assertEqual(last["screen"], "取込")
        self.assertEqual(last["tab"], "tab1")
        self.assertEqual(last["message"], res.json()["error"]["message"])
        self.assertEqual(last["input"], {"yyyymm": "2024"})

    def test_思わぬエラーは番号を返し_記録に例外とコードの場所が残る(self):
        @self.web.route("GET", "/api/boom")
        def boom(_request):
            raise ValueError("こわれた")
        res = self.req("GET", "/api/boom")
        self.assertEqual(res.status, 500)
        event_id = res.json()["event_id"]
        self.assertIn(event_id, res.json()["error"]["message"])
        res = self.req("GET", f"/api/log/event/{event_id}")
        self.assertEqual(res.status, 200)
        sheet = res.json()["sheet"]
        cause = {c["label"]: c["value"] for c in sheet["cause"]}
        self.assertEqual(cause["例外"], "ValueError: こわれた")
        self.assertIn("tests/test_event_log.py", cause["コードの場所"])

    def test_取込の結果がタブの経過に並ぶ(self):
        self.req("POST", "/api/collect", {"yyyymm": "202407"})
        for _ in range(200):
            if jobs.get_registry().running() is None:
                break
            time.sleep(0.05)
        done = [r for r in self.records() if r.get("label") == "2024年07月分の取込が終わりました"]
        self.assertTrue(done)
        self.assertEqual(done[-1]["tab"], "tab1")

    def test_あとから届いた画面のエラーは起きた時刻で残る(self):
        at = (datetime.now() - timedelta(minutes=5)).replace(microsecond=0)
        res = self.req("POST", "/api/log/client", {"kind": "アプリに繋がらない", "label": "取込",
                                                   "message": "繋がりませんでした", "at": at.isoformat()})
        event_id = res.json()["id"]
        self.assertTrue(event_id.startswith("C"))
        found, _ = event_log.find(event_id)
        self.assertEqual(rule.parse_at(found["at"]).replace(microsecond=0), at)
        self.assertIn("あとから届いた", found["late"])

    def test_一覧_なぜなぜ_CSV(self):
        res = self.req("POST", "/api/log/client", {"message": "画面で落ちた"})
        event_id = res.json()["id"]
        data = self.req("GET", "/api/log/events", query="scope=errors").json()
        self.assertIn(event_id, [r["id"] for r in data["rows"]])
        self.assertEqual(data["status"]["dir"], str(self.logdir))
        res = self.req("POST", f"/api/log/event/{event_id}/analysis",
                       {"whys": ["1", "2"], "measure": "直す", "status": "done", "by": "試験"})
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json()["sheet"]["analysis"]["status"], "done")
        res = self.req("POST", "/api/log/csv", {"scope": "errors"})
        self.assertEqual(res.status, 200)
        self.assertTrue(Path(res.json()["path"]).is_file())
        self.assertEqual(Path(res.json()["path"]).parent, self.logdir / "書き出し")

    def test_無い番号は404(self):
        self.assertEqual(self.req("GET", "/api/log/event/E0101-0000-AAA").status, 404)


if __name__ == "__main__":
    unittest.main()
