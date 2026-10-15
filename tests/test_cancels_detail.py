"""キャンセル一覧（VBA: 全シート処理・時間変換）と詳細30項目（VBA: ComboBox1_Change）"""
import tempfile
import unittest
from pathlib import Path

from app.services import cancels, collect, detail
from tests._month import make_month, make_real_pattern
from tests.test_collect import settings_for


class キャンセル一覧(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = make_month(Path(tempfile.mkdtemp()))
        cls.settings = settings_for(folder)
        cls.result = collect.run("202407", settings=cls.settings)
        cls.list = cancels.extract(cls.result, cls.settings.cancel_text)

    def test_区分がｷｬﾝｾﾙの行だけを日次ファイルの順に集める(self):
        self.assertEqual([r.lot for r in self.list.rows], ["A000001", "C000003"])
        self.assertEqual([(r.sheet_name, r.row_no) for r in self.list.rows],
                         [("0240702_0000350", 6), ("0240702_0000350", 10)])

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
