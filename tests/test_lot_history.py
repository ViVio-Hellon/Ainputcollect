"""ロット履歴（VBA: 摘出）"""
import tempfile
import unittest
from pathlib import Path

from app.models import columns as C
from app.services import collect, lot_history
from tests import _xlsx_factory as F
from tests._month import make_month, make_real_pattern
from tests.test_collect import settings_for


class ロット履歴(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = make_month(Path(tempfile.mkdtemp()))
        cls.result = collect.run("202407", settings=settings_for(folder))

    def search(self, word):
        return lot_history.search(self.result, word)

    def test_見つかった行と続き行をまとめる(self):
        history = self.search("A000001")
        self.assertEqual(len(history.blocks), 3)
        self.assertEqual(history.row_count, 3 + 2 + 2)

    def test_登録ごとに日時の新しい順_続き行は親行の下から動かさない(self):
        # VBA は不良BOX1（84・85列）で並べていた。Q1 で日時の新しい順に直すと決めた
        rows = self.search("A000001").table()
        order = [(r["sheet"], r["row"]) for r in rows]
        self.assertEqual(order, [
            ("0240702_0000350", 8), ("0240702_0000350", 9),                      # 07/02 10:15 登録し直し
            ("0240702_0000350", 6), ("0240702_0000350", 7),                      # 07/02 00:03 キャンセル
            ("0240630_0080000", 6), ("0240630_0080000", 7), ("0240630_0080000", 8),  # 06/30 08:00 登録
        ])
        self.assertEqual([r["parent"] for r in rows], [True, False, True, False, True, False, False])

    def test_同じ日時は見つけた順のまま(self):
        folder = Path(tempfile.mkdtemp())
        F.write_day(folder, "20240701", [F.record(1, lot="S000001", kensa="FIRST"),
                                         F.record(2, lot="S000001", kensa="SECOND")])
        result = collect.run("202407", settings=settings_for(folder))
        rows = lot_history.search(result, "S000001").table()
        self.assertEqual([r["values"][3] for r in rows], ["FIRST", "SECOND"])

    def test_A_D列とAB_DD列の85列(self):
        history = self.search("A000001")
        self.assertEqual(len(history.header.names), 85)
        self.assertEqual(history.header.letters[:5], ["A", "B", "C", "D", "AB"])
        self.assertEqual(history.header.letters[-1], "DD")
        self.assertEqual(history.header.names[0], "SEQ")
        self.assertTrue(all(len(r["values"]) == 85 for r in history.table()))

    def test_年月日と時分秒_00時台も時刻_続き行は空欄(self):
        rows = self.search("A000001").table()
        cancel_row, cont = rows[2], rows[3]
        self.assertEqual(cancel_row["values"][-2:], ["2024.07.02", "00:03:50"])
        self.assertEqual(cont["values"][-2:], ["", ""])

    def test_大文字小文字と全角を区別しない(self):
        self.assertEqual(len(self.search("ａ０００００１").blocks), 3)
        self.assertEqual(len(self.search("a000001").blocks), 3)

    def test_セル全体で一致するものだけ(self):
        self.assertEqual(len(self.search("A00000").blocks), 0)

    def test_空の検索語は探さない(self):
        for word in ("", "  ", "--"):
            with self.subTest(word=word), self.assertRaises(lot_history.LotError) as ctx:
                self.search(word)
            self.assertEqual(ctx.exception.code, "lot_empty")

    def test_データなしの日のXにはVBAと同じく当たる(self):
        # VBA の Find は、全列が X の行（データなしの日）にも当たる。同じ動きを保つ
        self.assertEqual(len(self.search("X").blocks), 1)

    def test_続き行は空白7文字のあいだだけ(self):
        self.assertEqual(C.CONTINUATION_LOT, "       ")
        rows = self.search("B000002").table()
        self.assertEqual(len(rows), 1)



class 実データと同じ並び(unittest.TestCase):
    """20261001 の L7033R0: 登録 02:28:10 → キャンセル 02:31:53 → 登録し直し 02:32:11"""

    def test_新しい順_VBAは並べ替えが効かず古い順だった(self):
        result = collect.run("202610", settings=settings_for(make_real_pattern(Path(tempfile.mkdtemp()))))
        rows = lot_history.search(result, "L7033R0").table()
        self.assertEqual([(r["values"][1], r["values"][-1]) for r in rows],
                         [("ﾄｳﾛｸ", "02:32:11"), ("ｷｬﾝｾﾙ", "02:31:53"), ("ﾄｳﾛｸ", "02:28:10")])
        # VBA は不良BOX1（84・85列）で比べるが、3行とも空白なので入れ替えが起きず、
        # Find で見つけた順（古い順）のまま出ていた。Q1 で新しい順に直すと決めた
        self.assertTrue(all(r["parent"] for r in rows))


if __name__ == "__main__":
    unittest.main()
