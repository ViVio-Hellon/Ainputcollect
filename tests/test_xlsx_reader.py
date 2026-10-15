"""xlsx の読み取り（標準ライブラリだけ）"""
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.repositories.xlsx_reader import XlsxError, read_sheet, split_ref
from tests import _xlsx_factory as F


class 読み取り(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_固定長の文字列は数値にせずそのまま返す(self):
        path = F.write_day(self.dir, "20240701", [F.record(1, BP="00001", AO="  2.000")])
        sheet = read_sheet(path, F.SHEET)
        self.assertEqual(sheet.value(6, 68), "00001")
        self.assertEqual(sheet.value(6, 41), "  2.000")
        self.assertEqual(sheet.value(6, 2), "ﾄｳﾛｸ ")
        self.assertEqual(sheet.value(6, 109), 1)          # レコード番号だけ数値

    def test_ふりがなを文字に混ぜない(self):
        rows = F.sheet_rows([F.record(1, DA="ﾊﾔｼ")])
        rows[2] = ["担当者"]
        path = F.write_xlsx(self.dir / "a.xlsx", rows, phonetic={"担当者": "タントウシャ"})
        self.assertEqual(read_sheet(path, F.SHEET).value(2, 1), "担当者")

    def test_インライン文字列でも読める(self):
        path = F.write_day(self.dir, "20240701", [F.record(1)], shared=False)
        self.assertEqual(read_sheet(path, F.SHEET).value(6, 3), "L5250B0")

    def test_シート名で選ぶ_無ければNone(self):
        path = F.write_day(self.dir, "20240701", [F.record(1)], extra_sheets=("別のシート",))
        self.assertEqual(read_sheet(path, F.SHEET).value(6, 3), "L5250B0")
        self.assertIsNone(read_sheet(path, "ない"))

    def test_結合セルの範囲を返す(self):
        path = F.write_day(self.dir, "20240701", [F.record(1)])
        merges = read_sheet(path, F.SHEET).merges
        self.assertIn((4, 41, 4, 49), merges)            # 梱包実績情報 AO4:AW4

    def test_中身をbytesで渡しても読める(self):
        path = F.write_day(self.dir, "20240701", [F.record(1)])
        self.assertEqual(read_sheet(path.read_bytes(), F.SHEET).value(6, 4), "N460729")

    def test_壊れたファイルはXlsxError(self):
        bad = self.dir / "bad.xlsx"
        bad.write_bytes(b"PK\x03\x04 broken")
        with self.assertRaises(XlsxError):
            read_sheet(bad, F.SHEET)
        half = self.dir / "half.xlsx"
        full = F.write_day(self.dir, "20240702", [F.record(1)]).read_bytes()
        half.write_bytes(full[: len(full) // 2])
        with self.assertRaises(XlsxError):
            read_sheet(half, F.SHEET)

    def test_セル番地(self):
        self.assertEqual(split_ref("DE109"), (109, 109))
        self.assertEqual(split_ref("A1"), (1, 1))


if __name__ == "__main__":
    unittest.main()
