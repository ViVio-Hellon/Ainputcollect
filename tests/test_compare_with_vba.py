"""VBA との比較スクリプト（tools/compare_with_vba.py）"""
import collections
import unittest

from tools import compare_with_vba as cmp


class 比べ方(unittest.TestCase):
    def test_Excelが数値にした値は数値として比べる(self):
        self.assertEqual(cmp.canon("1"), cmp.canon("00001"))
        self.assertEqual(cmp.canon("1250"), cmp.canon("1250.00"))
        self.assertEqual(cmp.canon("7:06:05"), cmp.canon("07:06:05"))
        self.assertNotEqual(cmp.canon("L-2"), cmp.canon("L-3"))

    def test_格納は順番まで比べる(self):
        vba = [["見出し"], ["項目"], ["ｷｬﾝｾﾙ", "A000001", "1"], ["ｷｬﾝｾﾙ", "C000003", "2"]]
        self.assertEqual(cmp.compare_kakuno(vba, [["ｷｬﾝｾﾙ", "A000001", "00001"], ["ｷｬﾝｾﾙ", "C000003", "2"]]), [])
        found = cmp.compare_kakuno(vba, [["ｷｬﾝｾﾙ", "C000003", "2"], ["ｷｬﾝｾﾙ", "A000001", "1"]])
        self.assertTrue(found)

    def test_摘出は集まりとして比べ_VBAが直していない表示をそろえる(self):
        names = ["SEQ", "区分", "年月日", "時分秒"]
        vba = [["", "", "", ""], ["SEQ", "区分", "年月日", "時分秒"],
               ["3", "ﾄｳﾛｸ", "2024.06.30", "350"], ["", "", "20  .  .  ", "  :  :  "]]
        py = [["", "", "", ""], ["3", "ﾄｳﾛｸ", "2024.06.30", "00:03:50"]]
        problems, fixes = cmp.compare_tekishutsu(vba, py, names)
        self.assertEqual(problems, [])
        self.assertEqual(fixes["00時台の時刻（数値のまま）"], 1)
        self.assertEqual(fixes["続き行の年月日（20  .  .  ）"], 1)

    def test_違う行を数える(self):
        names = ["SEQ", "区分"]
        problems, _ = cmp.compare_tekishutsu([[], [], ["1", "ﾄｳﾛｸ"]], [["2", "ﾄｳﾛｸ"]], names)
        self.assertEqual(len(problems), 2)
        self.assertIsInstance(_, collections.Counter)


if __name__ == "__main__":
    unittest.main()
