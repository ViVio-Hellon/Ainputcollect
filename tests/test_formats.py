"""値の見せ方（VBA の Format・時間変換と同じ結果）"""
import unittest

from app.services import formats as f


class Format互換(unittest.TestCase):
    def test_桁をそろえる(self):
        self.assertEqual(f.vba_format("1249.500", "0.0"), "1249.5")
        self.assertEqual(f.vba_format(" 2380", "0.0"), "2380.0")
        self.assertEqual(f.vba_format("  1.961", "0.000"), "1.961")
        self.assertEqual(f.vba_format("  2", "0.000"), "2.000")

    def test_半分は切り上げる(self):
        self.assertEqual(f.vba_format("864.25", "0.0"), "864.3")
        self.assertEqual(f.vba_format("2.675", "0.00"), "2.68")
        self.assertEqual(f.vba_format("0.0005", "0.000"), "0.001")

    def test_数値でない値はそのまま(self):
        self.assertEqual(f.vba_format("    ", "0.0"), "")
        self.assertEqual(f.vba_format("X", "0.0"), "X")
        self.assertEqual(f.vba_format(None, "0.0"), "")

    def test_ゼロは空欄(self):
        self.assertEqual(f.blank_if_zero(f.vba_format("  0.000", "0.000"), "0.000"), "")
        self.assertEqual(f.blank_if_zero(f.vba_format("   0.0", "0.0"), "0.0"), "")
        self.assertEqual(f.blank_if_zero(f.vba_format("0.04", "0.0"), "0.0"), "")   # 丸めて0なら空欄（VBAと同じ）
        self.assertEqual(f.blank_if_zero(f.vba_format("0.05", "0.0"), "0.0"), "0.1")

    def test_元の書式のまま(self):
        self.assertEqual(f.raw_text("00001"), "00001")
        self.assertEqual(f.raw_text("  0"), "0")
        self.assertEqual(f.raw_text("1250.00"), "1250.00")
        self.assertEqual(f.raw_text(None), "")


class 時間変換(unittest.TestCase):
    def test_格納の年月日と時分秒(self):
        self.assertEqual(f.store_date("0240630"), "2024/06/30")
        self.assertEqual(f.store_time("0070605"), "07:06:05")
        self.assertEqual(f.store_time("0000350"), "00:03:50")
        self.assertEqual(f.store_time("0001417"), "00:14:17")

    def test_格納_数字でなければ元のまま(self):
        self.assertEqual(f.store_date("X"), "X")
        self.assertEqual(f.store_date("0000000"), "0000000")

    def test_ロット履歴の年月日と時分秒(self):
        self.assertEqual(f.history_date("0240630"), "2024.06.30")
        self.assertEqual(f.history_time("0134153"), "13:41:53")

    def test_ロット履歴_00時台も時刻にする(self):
        # VBA は 350 のままだった（Q2 で直すと決めた）
        self.assertEqual(f.history_time("0000350"), "00:03:50")

    def test_ロット履歴_続き行は空欄(self):
        self.assertEqual(f.history_date("       "), "")
        self.assertEqual(f.history_time("       "), "")

    def test_並べ替え用の数(self):
        self.assertEqual(f.sort_number("0240630"), 240630)
        self.assertEqual(f.sort_number("       "), 0)
        self.assertEqual(f.sort_number("X"), 0)


if __name__ == "__main__":
    unittest.main()
