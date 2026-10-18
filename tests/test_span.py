"""期間で取り込む（VER2.2.0。VBA は年月6桁＝1か月分だけ）"""
import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from app import actions
from app.repositories import source_files
from app.services import collect, state
from app.services.collect import Span
from app_core import jobs, ops
from tests import _xlsx_factory as F
from tests._month import make_month
from tests.test_collect import settings_for


class 期間の確認(unittest.TestCase):
    def test_日付の書き方はいろいろ受ける(self):
        for text in ("2024/07/01", "2024-07-01", "20240701", "2024/7/1", "２０２４／０７／０１", "2024年7月1日",
                     " 2024.07.01 "):
            with self.subTest(text=text):
                self.assertEqual(collect.parse_day(text), date(2024, 7, 1))
        for bad in ("", "2024/02/30", "2024/13/01", "07/01", "abc", "2024070"):
            with self.subTest(bad=bad):
                self.assertIsNone(collect.parse_day(bad))

    def test_開始日と終了日を確かめる(self):
        span = collect.validate_span("2024/07/25", "2024/08/05")
        self.assertEqual((span.start, span.end, span.days), (date(2024, 7, 25), date(2024, 8, 5), 12))
        cases = (("", "2024/07/01", "start_empty"), ("2024/07/01", "", "end_empty"),
                 ("2024/02/30", "2024/03/01", "start_format"), ("2024/07/01", "x", "end_format"),
                 ("2024/07/10", "2024/07/01", "span_order"),
                 ("2024/01/01", "2024/03/03", "span_too_long"))
        for start, end, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(collect.CollectError) as ctx:
                    collect.validate_span(start, end)
                self.assertEqual(ctx.exception.code, code)
        self.assertEqual(collect.validate_span("2024/01/01", "2024/03/02").days, collect.MAX_DAYS)   # うるう年

    def test_名前と印(self):
        self.assertEqual(Span.month("202402"), Span(date(2024, 2, 1), date(2024, 2, 29)))
        whole = Span.month("202407")
        self.assertEqual((whole.label, whole.key, whole.is_month), ("2024年07月分", "202407", True))
        part = Span(date(2024, 7, 1), date(2024, 7, 15))
        self.assertEqual((part.label, part.key, part.is_month), ("2024/07/01〜2024/07/15", "20240701-20240715", False))
        one = Span(date(2024, 7, 2), date(2024, 7, 2))
        self.assertEqual((one.label, one.key), ("2024/07/02", "20240702"))
        across = Span(date(2024, 7, 1), date(2024, 8, 31))
        self.assertFalse(across.is_month)

    def test_ファイル名の日付(self):
        prefix = "Aインプット履歴一覧_"
        self.assertEqual(source_files.file_date(f"{prefix}20240701.xlsx", prefix), date(2024, 7, 1))
        self.assertEqual(source_files.file_date(f"{prefix}20240701_2.XLSX", prefix), date(2024, 7, 1))
        for bad in (f"~${prefix}20240701.xlsx", f"{prefix}202407.xlsx", f"{prefix}20240732.xlsx",
                    f"{prefix}20240701.xls", "別の名前_20240701.xlsx", f"{prefix}２０２４０７０１.xlsx"):
            with self.subTest(bad=bad):
                self.assertIsNone(source_files.file_date(bad, prefix))


class 期間で取り込む(unittest.TestCase):
    def setUp(self):
        self.folder = make_month(Path(tempfile.mkdtemp()))
        F.write_day(self.folder, "20240630", [F.record(1, lot="Y000001", date="0240629", time="0080000")])
        self.settings = settings_for(self.folder)

    def names(self, result):
        return [d.file_name[-13:-5] for d in result.days]

    def test_月の途中だけ(self):
        result = collect.run(Span(date(2024, 7, 2), date(2024, 7, 3)), settings=self.settings)
        self.assertEqual(self.names(result), ["20240702", "20240703"])
        self.assertEqual(result.span.label, "2024/07/02〜2024/07/03")

    def test_月をまたぐ(self):
        result = collect.run(collect.validate_span("2024/06/30", "2024/08/01"), settings=self.settings)
        self.assertEqual(self.names(result), ["20240630", "20240701", "20240702", "20240703", "20240801"])

    def test_年月6桁ならその月の全部_前と同じ(self):
        result = collect.run("202407", settings=self.settings)
        self.assertEqual(self.names(result), ["20240701", "20240702", "20240703"])
        self.assertEqual(result.span, Span.month("202407"))

    def test_ファイルが無い期間は止めて探した名前を出す(self):
        with self.assertRaises(collect.CollectError) as ctx:
            collect.run(Span(date(2024, 7, 10), date(2024, 7, 20)), settings=self.settings)
        self.assertEqual(ctx.exception.code, "no_files")
        self.assertIn("2024/07/10〜2024/07/20", str(ctx.exception))
        self.assertIn("Aインプット履歴一覧_20240710*.xlsx 〜 Aインプット履歴一覧_20240720*.xlsx", str(ctx.exception))

    def test_変わったファイルは期間の中だけ見る(self):
        result = collect.run(Span(date(2024, 7, 1), date(2024, 7, 2)), settings=self.settings)
        F.write_day(self.folder, "20240705", [F.record(1)])          # 期間の外
        self.assertEqual(collect.changed_files(result, self.settings), [])
        F.write_day(self.folder, "20240702", [F.record(1)])          # 期間の中を書き換え
        self.assertEqual(collect.changed_files(result, self.settings), ["Aインプット履歴一覧_20240702.xlsx（更新）"])


class 操作(unittest.TestCase):
    def setUp(self):
        self.folder = make_month(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(self.folder)
        os.environ["AINPUT_EXPORT_DIR"] = tempfile.mkdtemp()
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()

    def tearDown(self):
        for key in ("AINPUT_SOURCE_DIR", "AINPUT_EXPORT_DIR"):
            os.environ.pop(key, None)
        state.clear()

    def wait(self):
        for _ in range(500):
            if jobs.get_registry().running() is None:
                return
            time.sleep(0.01)

    def test_期間で取り込むと名前と保存の名前に期間が入る(self):
        job = actions.start_import("2024/07/02", "2024/07/03")
        self.assertEqual(job.label, "2024/07/02〜2024/07/03の取込")
        self.wait()
        view = actions.state_view()
        self.assertEqual(view.span_label, "2024/07/02〜2024/07/03")
        self.assertEqual(view.chips[0], "2024/07/02〜2024/07/03")
        self.assertEqual(view.files, 2)
        path, rows = actions.export("cancels")
        self.assertEqual(path.name.split("_")[1], "20240702-20240703")
        self.assertEqual(rows, 3)            # キャンセル2回。A000001 は2梱包目の行（ロットNO 空欄）も入る

    def test_断りはどの欄かを返す(self):
        with self.assertRaises(ops.Refused) as ctx:
            actions.start_import("2024/07/01", "")
        self.assertEqual((ctx.exception.code, ctx.exception.field), ("end_empty", "end"))
        with self.assertRaises(ops.Refused) as ctx:
            actions.start_import("2024")
        self.assertEqual(ctx.exception.field, "yyyymm")

    def test_カレンダーの印はファイル名の日付(self):
        self.assertEqual(actions.file_dates(), {date(2024, 7, 1), date(2024, 7, 2), date(2024, 7, 3),
                                                date(2024, 8, 1)})


if __name__ == "__main__":
    unittest.main()
