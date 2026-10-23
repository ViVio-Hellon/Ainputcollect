"""出来事の記録（ログ）── 番号・残すもの・経過・なぜなぜ・CSV・書けないときの逃げ先"""
import json
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import app as app_module
from app import actions
from app_core import event_log, jobs, ops
from app_core import event_rules as rule
from tests._month import make_month


class 決まり(unittest.TestCase):
    def test_番号は種類_月日_時分と見間違えない3文字(self):
        at = datetime(2026, 10, 16, 12, 53)
        event_id = rule.new_id(rule.KIND_ERROR, at)
        self.assertRegex(event_id, r"^E1016-1253-[234679ACDEFGHJKMNPQRTUVWXYZ]{3}$")
        self.assertTrue(rule.new_id(rule.KIND_CLIENT, at).startswith("C"))

    def test_入力の要約は鍵を伏せる(self):
        out = rule.summarize_input({"yyyymm": "202407", "token": "abc", "values": {"log_dir": ""}})
        self.assertEqual(out, {"yyyymm": "202407", "token": "***"})

    def test_経過は同じタブと_タブの無い出来事を時刻順に拾う(self):
        base = datetime(2026, 10, 16, 10, 0)
        recs = [
            rule.make(rule.KIND_INFO, at=base, terminal="PC1", message="起動"),
            rule.make(rule.KIND_OP, at=base + timedelta(minutes=1), terminal="PC1", tab="a", action="取込を始める"),
            rule.make(rule.KIND_OP, at=base + timedelta(minutes=2), terminal="PC1", tab="b", action="CSVに保存"),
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
        files = list((self.want / "AinputCollect").glob("AinputCollect_出来事_*.jsonl"))
        self.assertEqual(len(files), 1)                                  # ツール名のフォルダー・ツール名の頭
        self.assertIn(event_log._safe(event_log.terminal_name()), files[0].name)
        self.assertEqual(list(self.want.glob("*.jsonl")), [], "置き場所の直下には書かない")
        found, _ = event_log.find(rec["id"])
        self.assertEqual(found["message"], "起動しました")
        self.assertEqual(found["app"], "AinputCollect")

    def test_書けないときは手元へ逃げて_一覧には両方並ぶ(self):
        self.want.parent.mkdir(parents=True, exist_ok=True)
        self.want.write_text("フォルダーではない", encoding="utf-8")
        rec = event_log.note("共有に届かない")
        event_log.flush()
        self.assertTrue(list((self.local / "AinputCollect").glob("AinputCollect_出来事_*.jsonl")))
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
        self.assertEqual(path.parent, self.want / "AinputCollect" / "書き出し")
        self.assertTrue(path.name.startswith("AinputCollect_エラー一覧_"))
        text = path.read_text(encoding="utf-8-sig")
        self.assertTrue(text.startswith("番号,日時,種類"))
        self.assertIn(rec["id"], text)

    def test_古いものは自分の端末のぶんだけ消す_共有の直下はほかのツールかもしれないので消さない(self):
        folder = self.want / "AinputCollect"
        folder.mkdir(parents=True)
        mine = event_log._safe(event_log.terminal_name())
        old = folder / f"AinputCollect_出来事_2020-01-01_{mine}.jsonl"
        moved = folder / f"出来事_2020-01-02_{mine}.jsonl"                 # 前の版の名前のまま移したもの
        other = folder / "AinputCollect_出来事_2020-01-01_ほかの端末.jsonl"
        root = self.want / f"出来事_2020-01-01_{mine}.jsonl"                # 直下（ほかのツールかもしれない）
        for p in (old, moved, other, root):
            p.write_text("{}\n", encoding="utf-8")
        self.assertEqual(event_log.purge(today=date(2026, 10, 16)), 2)
        self.assertFalse(old.exists())
        self.assertFalse(moved.exists())
        self.assertTrue(other.exists())
        self.assertTrue(root.exists())

    def test_前の版のファイル_手元の直下とフォルダーへ移したものは読み_共有の直下は読まない(self):
        today = date.today()
        mine = event_log._safe(event_log.terminal_name())
        line = '{{"id": "{id}", "at": "{at}T10:00:00.000", "kind": "info", "message": "{m}"}}\n'
        (self.local).mkdir(parents=True)
        (self.local / f"出来事_{today}_{mine}.jsonl").write_text(
            line.format(id="I0000-0000-AAA", at=today, m="手元の直下"), encoding="utf-8")
        (self.want / "AinputCollect").mkdir(parents=True)
        (self.want / "AinputCollect" / f"出来事_{today}_{mine}.jsonl").write_text(
            line.format(id="I0000-0000-BBB", at=today, m="移したもの"), encoding="utf-8")
        (self.want / f"出来事_{today}_{mine}.jsonl").write_text(
            line.format(id="I0000-0000-CCC", at=today, m="共有の直下"), encoding="utf-8")
        messages = {r["message"] for r in event_log.load(today, today)}
        self.assertEqual(messages, {"手元の直下", "移したもの"})

    def test_ツール名は設定から(self):
        from app_core import app_config
        self.assertEqual(app_config.log_name(), "AinputCollect")
        self.assertEqual(event_log.event_name(date(2026, 10, 23), "NLM-NGY-240638"),
                         "AinputCollect_出来事_2026-10-23_NLM-NGY-240638.jsonl")

    def test_番号から日付を引く(self):
        self.assertEqual(event_log.date_from_id("E1016-1253-AAA", today=date(2026, 10, 16)), date(2026, 10, 16))
        self.assertEqual(event_log.date_from_id("E1231-0000-AAA", today=date(2026, 1, 2)), date(2025, 12, 31))
        self.assertIsNone(event_log.date_from_id("あいう"))


class 操作から拾う(unittest.TestCase):
    """窓のボタン1つぶん（ops.perform）が、操作・断り・エラーとして残る。"""

    @classmethod
    def setUpClass(cls):
        import os
        cls.logdir = Path(tempfile.mkdtemp())
        cls.folder = make_month(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        os.environ["AINPUT_LOG_DIR"] = str(cls.logdir)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        app_module.connect_event_log()
        event_log.reset()

    @classmethod
    def tearDownClass(cls):
        import os
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        os.environ.pop("AINPUT_LOG_DIR", None)
        event_log.set_dir_provider(None)
        event_log.reset()

    def records(self):
        """この試験のログの置き場所に書いたものだけ（ほかの試験が手元の logs に書いたものを混ぜない）。"""
        event_log.flush()
        return event_log._read_lines(sorted((self.logdir / "AinputCollect").glob("AinputCollect_出来事_*.jsonl")))

    def test_断りは窓に出した文言ごと_画面と窓の番号付きで残る(self):
        with self.assertRaises(ops.Refused) as caught:
            ops.perform("取込を始める（2024）", lambda: actions.start_import("2024"), screen="取込",
                        input={"yyyymm": "2024"})
        refused = [r for r in self.records() if r["kind"] == "refused" and r["label"] == "取込を始める（2024）"]
        self.assertTrue(refused)
        last = refused[-1]
        self.assertEqual(last["screen"], "取込")
        self.assertEqual(last["tab"], ops.WINDOW_TAB)
        self.assertEqual(last["message"], str(caught.exception))
        self.assertEqual(last["input"], {"yyyymm": "2024"})

    def test_思わぬエラーは番号を付けて_例外とコードの場所とその前にしたことが残る(self):
        def broken():
            raise ValueError("こわれた")
        ops.remember("タブ: 設定")
        with self.assertRaises(ops.Failed) as caught:
            ops.perform("試しの操作", broken, screen="設定")
        event_id = caught.exception.event_id
        self.assertIn(event_id, str(caught.exception))
        sheet = actions.log_sheet(event_id)
        cause = {c["label"]: c["value"] for c in sheet["cause"]}
        self.assertEqual(cause["例外"], "ValueError: こわれた")
        self.assertIn("tests/test_event_log.py", cause["コードの場所"])
        self.assertTrue(any("タブ: 設定" in c for c in sheet["crumbs"]))

    def test_取込の結果が窓の経過に並ぶ(self):
        ops.perform("取込を始める（202407）", lambda: actions.start_import("202407"), screen="取込")
        for _ in range(200):
            if jobs.get_registry().running() is None:
                break
            time.sleep(0.05)
        done = [r for r in self.records() if r.get("label") == "2024年07月分の取込が終わりました"]
        self.assertTrue(done)
        self.assertEqual(done[-1]["tab"], ops.WINDOW_TAB)
        self.assertEqual(done[-1]["screen"], "取込")

    def test_一覧_なぜなぜ_CSV(self):
        with self.assertRaises(ops.Failed) as caught:
            ops.perform("試し", lambda: 1 / 0, screen="ログ")
        event_id = caught.exception.event_id
        data = actions.log_list(scope="errors")
        self.assertIn(event_id, [r["id"] for r in data["rows"]])
        self.assertEqual(data["status"]["dir"], str(self.logdir))
        sheet = actions.save_analysis(event_id, {"whys": ["1", "2"], "measure": "直す", "status": "done",
                                                 "by": "試験"})
        self.assertEqual(sheet["analysis"]["status"], "done")
        path, rows = actions.export_log_csv(scope="errors")
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.logdir / "AinputCollect" / "書き出し")
        self.assertGreaterEqual(rows, 1)

    def test_無い番号は断る(self):
        with self.assertRaises(ops.Refused):
            actions.log_sheet("E0101-0000-AAA")


if __name__ == "__main__":
    unittest.main()
