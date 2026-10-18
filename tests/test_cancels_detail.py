"""キャンセル一覧（VBA: 全シート処理・時間変換）と詳細30項目（VBA: ComboBox1_Change）"""
import tempfile
import unittest
from pathlib import Path

from app.services import cancels, collect, detail
from tests import _xlsx_factory as F
from tests._month import make_month, make_real_pattern
from tests.test_collect import settings_for


class キャンセル一覧(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = make_month(Path(tempfile.mkdtemp()))
        cls.settings = settings_for(folder)
        cls.result = collect.run("202407", settings=cls.settings)
        cls.list = cancels.extract(cls.result, cls.settings.cancel_text)

    def test_区分がｷｬﾝｾﾙの行と_その下のロットNO空欄の行を日次ファイルの順に集める(self):
        self.assertEqual([(r.lot, r.pack, r.packs) for r in self.list.rows],
                         [("A000001", 1, 2), ("A000001", 2, 2), ("C000003", 1, 1)])
        self.assertEqual([(r.sheet_name, r.row_no) for r in self.list.rows],
                         [("0240702_0000350", 6), ("0240702_0000350", 7), ("0240702_0000350", 10)])
        self.assertEqual(self.list.events, 2)

    def test_空欄のロットNOは上の行のもので埋め_日時と端末IDも上の行(self):
        row = self.list.rows[1]
        self.assertEqual(row.values[1], "A000001")
        self.assertEqual((row.date, row.time, row.terminal), ("2024/07/02", "00:03:50", "ID"))
        self.assertEqual(row.to_json()["pack_label"], "2/2")

    def test_B列からDD列までの107列(self):
        row = self.list.rows[0]
        self.assertEqual(len(row.values), 107)
        self.assertEqual(row.values[0], "ｷｬﾝｾﾙ")       # 格納の A列 = 元の B列
        self.assertEqual(row.values[1], "A000001")     # 格納の 2列目 = ロットNO（コンボの一覧）

    def test_年月日と時分秒は時間変換の形(self):
        row = self.list.rows[0].to_json()
        self.assertEqual((row["date"], row["time"]), ("2024/07/02", "00:03:50"))

    def test_見出しは2段で列ごとの項目名(self):
        header = self.list.header
        self.assertEqual(len(header.names), 107)
        self.assertEqual(header.names[:3], ["区分", "ロットNO", "検査NO"])
        self.assertEqual(sum(c["span"] for c in header.top), 107)
        self.assertIn({"text": "梱包実績情報", "span": 9}, header.top)

    def test_コンボの一覧は空と重なりを除く(self):
        self.assertEqual(self.list.lots(), ["A000001", "C000003"])


class ロットNOが空欄の行(unittest.TestCase):
    """空欄の行は上の行と同じロット。2行空欄なら上の上（いちばん近い、空欄でない行）。"""

    def extract(self, rows):
        folder = Path(tempfile.mkdtemp())
        F.write_day(folder, "20240702", rows)
        settings = settings_for(folder)
        return cancels.extract(collect.run("202407", settings=settings), settings.cancel_text)

    def test_2行空欄なら上の上のロットのキャンセル(self):
        found = self.extract([
            F.record(1, lot="B000001", date="0240702", time="0010000", CZ="HH"),
            F.continuation(2),
            F.record(3, kubun="ｷｬﾝｾﾙ", lot="A000001", date="0240702", time="0020000", CZ="ID"),
            F.continuation(4),
            F.continuation(5),
            F.record(6, lot="A000001", date="0240702", time="0030000", CZ="ID"),
            F.continuation(7),
        ])
        self.assertEqual([(r.row_no, r.lot, r.to_json()["pack_label"]) for r in found.rows],
                         [(8, "A000001", "1/3"), (9, "A000001", "2/3"), (10, "A000001", "3/3")])
        self.assertEqual({r.values[1] for r in found.rows}, {"A000001"})
        self.assertEqual({r.terminal for r in found.rows}, {"ID"})
        self.assertEqual(found.lots(), ["A000001"])

    def test_続きの行の詳細はロットごとの列を1行目から_梱包ごとの値はその行から(self):
        found = self.extract([
            F.record(1, kubun="ｷｬﾝｾﾙ", lot="A000001", kensa="K000001", date="0240702", time="0020000",
                     CZ="ID", DA="ｶﾘﾒｲ          ", DB="ｺﾝﾎﾟｳｶ        ", AO="  1.961"),
            F.continuation(2, AO="  1.954"),                       # 2梱包目
            F.continuation(3, CE="  1", CF="  5"),                 # 不良BOX だけの行（実データにもある）
        ])
        first, second, third = found.rows
        fields = {f["label"]: f["value"] for g in second.detail for f in g["fields"]}
        self.assertEqual((fields["時間"], fields["担当者"], fields["端末ID"], fields["キャンセル理由"], fields["検番"]),
                         ("2024/07/02", "ｶﾘﾒｲ", "ID", "ｺﾝﾎﾟｳｶ", "K000001"))
        self.assertEqual(fields["厚1"], "1.954")                   # その行の値
        self.assertEqual((second.values[0], second.values[2]), ("", ""))   # CSV は区分・検査NO を元のまま
        self.assertEqual(second.values[1], "A000001")             # ロットNO だけ埋める
        self.assertEqual((third.pack, third.packs, third.lot), (3, 3, "A000001"))

    def test_空欄は空白7文字でなくても同じ(self):
        found = self.extract([
            F.record(1, kubun="ｷｬﾝｾﾙ", lot="A000001", date="0240702", time="0020000"),
            F.continuation(2, C=""),
            F.continuation(3, C="   "),
        ])
        self.assertEqual([r.lot for r in found.rows], ["A000001"] * 3)

    def test_ロットが変われば続かない(self):
        found = self.extract([
            F.record(1, kubun="ｷｬﾝｾﾙ", lot="A000001", date="0240702", time="0020000"),
            F.record(2, lot="B000002", date="0240702", time="0030000"),
            F.continuation(3),
        ])
        self.assertEqual([(r.lot, r.packs) for r in found.rows], [("A000001", 1)])


class 詳細30項目(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = make_month(Path(tempfile.mkdtemp()))
        settings = settings_for(folder)
        cls.row = cancels.extract(collect.run("202407", settings=settings), settings.cancel_text).rows[0]
        cls.values = {f["label"]: f["value"] for g in cls.row.detail for f in g["fields"]}

    def test_30項目ある(self):
        self.assertEqual(len(detail.FIELDS), 30)
        self.assertEqual(len(self.values), 30)

    def test_VBAと同じ列から読む(self):
        v = self.values
        self.assertEqual(v["端末ID"], "ID")
        self.assertEqual(v["キャンセル理由"], "ｺﾝﾎﾟｳｶ")
        self.assertEqual(v["検番"], "K000001")
        self.assertEqual(v["引当"], "40628085")
        self.assertEqual(v["検査法"], "M-6")
        self.assertEqual(v["梱包コード"], "99999")
        self.assertEqual(v["時間"], "2024/07/02")

    def test_そのままの項目は元の書式で見せる(self):
        self.assertEqual(self.values["EXケース"], "00001")   # VBA（Excel）では 1 に見えていた
        self.assertEqual(self.values["梱包NO"], "1")
        self.assertEqual(self.values["風袋1"], "0")

    def test_厚は0_000_巾丈と重量は0_0_ゼロは空欄(self):
        v = self.values
        self.assertEqual((v["厚1"], v["厚2"], v["厚3"]), ("4.514", "4.517", ""))
        self.assertEqual((v["巾1"], v["巾2"], v["巾3"]), ("1060.0", "1060.0", ""))
        self.assertEqual((v["丈1"], v["丈2"], v["丈3"]), ("", "", ""))
        self.assertEqual(v["重量"], "2323.0")

    def test_外寸が空白なら空欄(self):
        self.assertEqual((self.values["外寸高さ"], self.values["外寸巾"], self.values["外寸丈"]), ("", "", ""))



class 実データと同じ並び(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings = settings_for(make_real_pattern(Path(tempfile.mkdtemp())))
        cls.result = collect.run("202610", settings=settings)
        cls.list = cancels.extract(cls.result, settings.cancel_text)

    def test_キャンセル行だけが一覧に入る_理由付きの登録し直しは入らない(self):
        # VBA と同じく、判定は B列が ｷｬﾝｾﾙ と一致するかだけ
        self.assertEqual([(r.lot, r.row_no) for r in self.list.rows], [("L7033R0", 7)])

    def test_詳細30項目(self):
        v = {f["label"]: f["value"] for g in self.list.rows[0].detail for f in g["fields"]}
        self.assertEqual((v["時間"], v["端末ID"], v["キャンセル理由"]), ("2026/10/01", "ID", "ｺﾝﾎﾟｳｶ"))
        self.assertEqual((v["検番"], v["引当"], v["検査法"], v["引当コード"]), ("N690996", "60918030", "S", "0"))
        self.assertEqual((v["梱包NO"], v["梱包コード"], v["数"], v["包み"], v["重量"]), ("1", "99999", "1", "0", "6574.0"))
        self.assertEqual((v["厚1"], v["巾1"], v["丈1"], v["厚2"], v["巾2"], v["丈2"]),
                         ("0.297", "1260.0", "", "0.302", "1260.0", ""))
        self.assertEqual((v["積み合せ"], v["EXケース"], v["外寸高さ"]), ("", "", ""))

    def test_末尾に空白の付いたｷｬﾝｾﾙは一致しない_VBAと同じ完全一致(self):
        row = self.result.days[0].sheet.rows[7]
        row[1] = "ｷｬﾝｾﾙ "
        try:
            self.assertEqual(cancels.extract(self.result, "ｷｬﾝｾﾙ").rows, [])
        finally:
            row[1] = "ｷｬﾝｾﾙ"


if __name__ == "__main__":
    unittest.main()
