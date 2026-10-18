"""実データでの確認（手元に置いたときだけ流れる）

実データは担当者名を含むのでリポジトリに入れない。確かめるときは置き場所を指定する:

    AINPUT_SAMPLE_DIR=C:\\samples python -m unittest tests.test_real_samples -v

2024/06/30〜08/03 の10ファイルと、2026/10/01・10/14 の2ファイル（キャンセル行を含む）で
数を固定してある。実データには担当者名が入るので、ここには書かない。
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

    def test_理由付き登録_キャンセルは取り込んだ月に無い(self):
        from app.services import cancels
        rows = cancels.extract_reasoned(self.july, self.settings.register_text,
                                        cancels.extract(self.july, self.settings.cancel_text)).rows
        self.assertEqual([(r.lot, r.time, r.after_cancel) for r in rows],
                         [("N615A52", "00:03:50", ""), ("N615B51", "00:08:05", "")])

    def test_ロットNO空欄の行_実データの登録をキャンセルに見立てて抜き出す(self):
        """実データにある2〜12行のロット（登録）を、そのままキャンセルに見立てる（手元で書き換えるだけ）。

        続きの行がどれも同じロットのキャンセルとして入り、ロットごとの列（時間・担当者・端末ID・理由・検番）は
        1行目のもの、梱包ごとの値（厚・巾・丈・重量）はその行のものになることを確かめる。
        """
        import copy
        from app.models import columns as C
        from app.services import cancels, detail
        result = copy.deepcopy(self.july)
        expected = []                                  # (ファイル, 1行目, 行の数)
        for day in result.days:
            if day.sheet is None:
                continue
            rows = list(day.rows())
            for i, row in enumerate(rows):
                if C.is_blank_lot(day.value(row, C.COL_LOT)):
                    continue
                size = 1
                while i + size < len(rows) and C.is_blank_lot(day.value(rows[i + size], C.COL_LOT)):
                    size += 1
                if size > 1:
                    day.sheet.rows[row][C.COL_KUBUN - 1] = self.settings.cancel_text
                    expected.append((day.file_name, row, size))
        self.assertEqual(len(expected), 157)                   # 7月分の2行以上のロット
        found = cancels.extract(result, self.settings.cancel_text)
        self.assertEqual(found.events, len(expected))
        self.assertEqual(len(found.rows), sum(size for _f, _r, size in expected))
        by_first = {}
        for row in found.rows:
            if row.is_first:
                by_first[(row.file_name, row.row_no)] = row
        sheets = {d.file_name: d for d in result.days}
        for file_name, first_row, size in expected:
            first = by_first[(file_name, first_row)]
            group = [r for r in found.rows if r.file_name == file_name and first_row <= r.row_no < first_row + size]
            self.assertEqual([(r.pack, r.packs) for r in group], [(n, size) for n in range(1, size + 1)])
            self.assertEqual({r.lot for r in group}, {first.lot})
            first_fields = {f["label"]: f["value"] for g in first.detail for f in g["fields"]}
            for r in group[1:]:
                fields = {f["label"]: f["value"] for g in r.detail for f in g["fields"]}
                for label in ("時間", "担当者", "端末ID", "キャンセル理由", "検番"):
                    self.assertEqual(fields[label], first_fields[label], (file_name, r.row_no, label))
                self.assertEqual(fields["厚1"], detail.show(detail.FIELDS[[f.label for f in detail.FIELDS].index("厚1")],
                                                            sheets[file_name].value(r.row_no, 41)))
                self.assertEqual(r.values[1], first.lot)       # CSV でもロットNO は埋まる
                self.assertEqual(r.values[0], "")              # 区分は元のまま（空欄）
            # ロット履歴でも同じ行がまとまる
            history = lot_history.search(result, first.lot)
            block = [b for b in history.blocks if b.day.file_name == file_name and b.start_row == first_row]
            self.assertEqual(len(block[0].rows), size)

    def test_00時台の時刻(self):
        rows = lot_history.search(self.july, "N615A52").table()
        self.assertEqual(rows[0]["values"][-2:], ["2024.07.02", "00:03:50"])



HAS_2026 = SAMPLE_DIR and all((Path(SAMPLE_DIR) / f"Aインプット履歴一覧_{d}.xlsx").is_file()
                              for d in ("20261001", "20261014"))


@unittest.skipUnless(HAS_2026, "2026/10 の実データが無いので流さない")
class 実データ_キャンセルあり(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = settings_for(Path(SAMPLE_DIR))
        cls.october = collect.run("202610", settings=cls.settings)

    def test_件数とシート名(self):
        days = self.october.days
        self.assertEqual([d.sheet_name for d in days], ["0260930_0072114", "0261013_0071342"])
        self.assertEqual([(d.registrations, d.continuations, d.cancels) for d in days],
                         [(79, 102, 1), (65, 69, 0)])

    def test_キャンセル一覧と詳細(self):
        from app.services import cancels
        rows = cancels.extract(self.october, self.settings.cancel_text).rows
        self.assertEqual([(r.lot, r.row_no) for r in rows], [("L7033R0", 176)])
        row = rows[0].to_json()
        self.assertEqual((row["date"], row["time"]), ("2026/10/01", "02:31:53"))
        v = {f["label"]: f["value"] for g in rows[0].detail for f in g["fields"]}
        self.assertEqual((v["検番"], v["引当"], v["重量"], v["厚1"], v["厚2"], v["巾2"]),
                         ("N690996", "60918030", "6574.0", "0.297", "0.302", "1260.0"))
        self.assertTrue(v["担当者"])

    def test_理由付き登録はキャンセルの直後の登録し直し(self):
        from app.services import cancels
        cancel_list = cancels.extract(self.october, self.settings.cancel_text)
        rows = cancels.extract_reasoned(self.october, self.settings.register_text, cancel_list).rows
        self.assertEqual([(r.lot, r.time, r.after_cancel) for r in rows],
                         [("L7033R0", "02:32:11", "2026/10/01 02:31:53")])

    def test_ロット履歴は新しい順(self):
        rows = lot_history.search(self.october, "L7033R0").table()
        self.assertEqual([r["values"][-1] for r in rows], ["02:32:11", "02:31:53", "02:28:10"])


if __name__ == "__main__":
    unittest.main()
