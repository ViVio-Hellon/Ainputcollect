"""集約（VBA: 集約・取込みコピー）"""
import os
import tempfile
import unittest
from pathlib import Path

from app import config
from app.repositories import source_files
from app.services import collect
from tests import _xlsx_factory as F
from tests._month import make_month


def settings_for(folder: Path) -> config.Settings:
    base = config.load()
    return config.Settings(source_dir=folder, file_prefix=base.file_prefix, sheet_name=base.sheet_name,
                           cancel_text=base.cancel_text, export_dir=Path(tempfile.mkdtemp()))


class 年月の確認(unittest.TestCase):
    def test_6桁の年月だけ通す(self):
        self.assertEqual(collect.validate_month(" 202407 "), "202407")
        self.assertEqual(collect.validate_month("２０２４０７"), "202407")   # 全角の数字は半角にして受ける
        for bad in ("", "2024", "2024-7", "202413", "202400", "abcdef", "2024.1", "-20240", "٢٠٢٤٠٧"):
            with self.subTest(bad=bad), self.assertRaises(collect.CollectError):
                collect.validate_month(bad)

    def test_空ならやめる(self):
        with self.assertRaises(collect.CollectError) as ctx:
            collect.validate_month(None)
        self.assertEqual(ctx.exception.code, "month_empty")


class 集約(unittest.TestCase):
    def setUp(self):
        self.folder = make_month(Path(tempfile.mkdtemp()))
        self.settings = settings_for(self.folder)

    def test_ファイル名の日付でその月のファイルだけを名前順に読む(self):
        result = collect.run("202407", settings=self.settings)
        self.assertEqual([d.file_name for d in result.days],
                         ["Aインプット履歴一覧_20240701.xlsx", "Aインプット履歴一覧_20240702.xlsx",
                          "Aインプット履歴一覧_20240703.xlsx"])

    def test_シート名は6行目の年月日_時分秒_データなしの日はそのまま(self):
        result = collect.run("202407", settings=self.settings)
        self.assertEqual([d.sheet_name for d in result.days],
                         ["0240630_0080000", "0240702_0000350", "Aインプットログ"])

    def test_最終行はレコード番号の列で決める(self):
        result = collect.run("202407", settings=self.settings)
        self.assertEqual([d.last_row for d in result.days], [9, 10, 6])

    def test_日ごとの件数と期間(self):
        day1, day2, day3 = collect.run("202407", settings=self.settings).days
        self.assertEqual((day1.registrations, day1.continuations, day1.cancels), (2, 2, 0))
        self.assertEqual((day2.registrations, day2.continuations, day2.cancels), (1, 2, 2))
        self.assertEqual((day3.registrations, day3.cancels), (0, 0))
        self.assertEqual(day2.first_at, "2024/07/02 00:03:50")

    def test_ファイルが無い月は止める(self):
        with self.assertRaises(collect.CollectError) as ctx:
            collect.run("202405", settings=self.settings)
        self.assertEqual(ctx.exception.code, "no_files")
        self.assertIn("指定された期間（2024年05月分）のファイルが見つかりません", str(ctx.exception))

    def test_元フォルダが無ければ止める(self):
        missing = settings_for(self.folder / "ない")
        with self.assertRaises(collect.CollectError) as ctx:
            collect.run("202407", settings=missing)
        self.assertEqual(ctx.exception.code, "source_missing")

    def test_シートが無いファイルは飛ばす(self):
        F.write_xlsx(self.folder / "Aインプット履歴一覧_20240705.xlsx", F.sheet_rows([F.record(1)]),
                     sheet_name="別の名前")
        result = collect.run("202407", settings=self.settings)
        last = result.days[-1]
        self.assertFalse(last.has_sheet)
        self.assertEqual(last.sheet_name, "")

    def test_読めないファイルがあれば止めてファイル名を出す(self):
        (self.folder / "Aインプット履歴一覧_20240706.xlsx").write_bytes(b"PK\x03\x04 broken")
        waits = []
        with self.assertRaises(collect.CollectError) as ctx:
            collect.run("202407", settings=self.settings, sleep=waits.append)
        self.assertEqual(ctx.exception.code, "file_unreadable")
        self.assertIn("Aインプット履歴一覧_20240706.xlsx", str(ctx.exception))
        self.assertEqual(waits, [1.0, 2.0, 4.0])          # 3回読み直してからあきらめる

    def test_書き込み途中で一度読めなくても読み直せば通る(self):
        target = self.folder / "Aインプット履歴一覧_20240707.xlsx"
        good = F.write_day(Path(tempfile.mkdtemp()), "20240707", [F.record(1, lot="D000004", date="0240706")]).read_bytes()
        target.write_bytes(good[:100])

        def finish_writing(_sec):
            target.write_bytes(good)
            os.utime(target, ns=(1, 1_000_000_000))

        result = collect.run("202407", settings=self.settings, sleep=finish_writing)
        self.assertEqual(result.days[-1].sheet_name, "0240706_0070605")

    def test_同じ名前は2つ目から番号を付ける(self):
        F.write_day(self.folder, "20240708", [F.x_row()])
        names = [d.sheet_name for d in collect.run("202407", settings=self.settings).days]
        self.assertEqual(names[-1], "Aインプットログ (2)")

    def test_取り込んだあとに変わったファイルを知らせる(self):
        result = collect.run("202407", settings=self.settings)
        self.assertEqual(collect.changed_files(result, self.settings), [])
        F.write_day(self.folder, "20240709", [F.record(1, date="0240708")])
        self.assertEqual(collect.changed_files(result, self.settings),
                         ["Aインプット履歴一覧_20240709.xlsx（新しいファイル）"])

    def test_同じファイルは読み直さずに使い回す(self):
        collect.run("202407", settings=self.settings)
        path = self.folder / "Aインプット履歴一覧_20240701.xlsx"
        stamp = source_files.stamp_of(path)
        hit, sheet = source_files._cache.get(path, stamp)
        self.assertTrue(hit)
        self.assertIsNotNone(sheet)


if __name__ == "__main__":
    unittest.main()
