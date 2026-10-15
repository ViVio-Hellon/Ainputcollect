"""実データでの確認（手元に置いたときだけ流れる）

実データは担当者名を含むのでリポジトリに入れない。確かめるときは置き場所を指定する:

    AINPUT_SAMPLE_DIR=C:\\samples python -m unittest tests.test_real_samples -v

2024/06/30〜08/03 の10ファイル（受け取ったサンプル）で数を固定してある。
"""
import os
import unittest
from pathlib import Path

from app.services import collect, lot_history
from tests.test_collect import settings_for

SAMPLE_DIR = os.environ.get("AINPUT_SAMPLE_DIR", "")


@unittest.skipUnless(SAMPLE_DIR and Path(SAMPLE_DIR).is_dir(), "AINPUT_SAMPLE_DIR が無いので流さない")
class 実データ(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = settings_for(Path(SAMPLE_DIR))
        cls.july = collect.run("202407", settings=cls.settings)

    def test_7月分は6ファイル_シート名はVBAと同じ(self):
        self.assertEqual([d.sheet_name for d in self.july.days],
                         ["0240630_0070605", "0240701_0073334", "0240702_0071536", "0240703_0072700",
                          "Aインプットログ", "Aインプットログ (2)"])

    def test_件数(self):
        days = self.july.days
        self.assertEqual(sum(d.registrations for d in days), 263)
        self.assertEqual(sum(d.continuations for d in days), 374)
        self.assertEqual(sum(d.cancels for d in days), 0)
        self.assertEqual(self.july.period, ("2024/06/30 07:06:05", "2024/07/04 06:31:35"))

    def test_ロット履歴_6梱包のロット(self):
        history = lot_history.search(self.july, "H6082A0")
        rows = history.table()
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["values"][-2:], ["2024.06.30", "08:13:09"])

    def test_00時台の時刻(self):
        rows = lot_history.search(self.july, "N615A52").table()
        self.assertEqual(rows[0]["values"][-2:], ["2024.07.02", "00:03:50"])


if __name__ == "__main__":
    unittest.main()
