"""理由付き登録（Q16）── キャンセルではない登録で、理由が入っている行を別の一覧に出す"""
import os
import tempfile
import time
import unittest
from pathlib import Path

import app as app_module
from app import config
from app.services import cancels, collect, state
from app_core import jobs
from app_core.web import call
from tests import _xlsx_factory as F
from tests._month import make_month, make_real_pattern

PORT = 8796
TOKEN = "reason-token"


def settings_for(folder: Path) -> config.Settings:
    base = config.load()
    return config.Settings(source_dir=folder, file_prefix=base.file_prefix, sheet_name=base.sheet_name,
                           cancel_text=base.cancel_text, export_dir=Path(tempfile.mkdtemp()),
                           register_text=base.register_text)


class 抜き出し(unittest.TestCase):
    def test_キャンセルの直後に理由付きで登録し直した行(self):
        folder = make_real_pattern(Path(tempfile.mkdtemp()))
        result = collect.run("202610", settings=settings_for(folder))
        cancel_list = cancels.extract(result, "ｷｬﾝｾﾙ")
        reasoned = cancels.extract_reasoned(result, "ﾄｳﾛｸ", cancel_list)
        self.assertEqual([(r.lot, r.time) for r in cancel_list.rows], [("L7033R0", "02:31:53")])
        self.assertEqual([(r.lot, r.time) for r in reasoned.rows], [("L7033R0", "02:32:11")],
                         "理由の無い最初の登録とキャンセル行は入らない")
        row = reasoned.rows[0].to_json()
        self.assertEqual(row["reason"], "ｺﾝﾎﾟｳｶ")
        self.assertEqual(row["after_cancel"], "2026/10/01 02:31:53")
        labels = [f["label"] for g in row["detail"] for f in g["fields"]]
        self.assertIn("理由", labels)
        self.assertNotIn("キャンセル理由", labels, "キャンセルではないので呼び名を変える")
        self.assertEqual(len(row["values"]), 107)
        self.assertEqual(result.days[0].reasoned, 1)

    def test_キャンセルが取り込んだ月に無ければ直前のキャンセルは空(self):
        folder = Path(tempfile.mkdtemp())
        F.write_day(folder, "20240702", [
            F.record(1, lot="N615A52", date="0240702", time="0000350", DB="ｺﾝﾎﾟｳｶ        "),
            F.continuation(2, DB="ｺﾝﾎﾟｳｶ        "),                   # 続き行は登録ではない
            F.record(3, lot="N615B51", date="0240702", time="0000805", DB="              "),  # 空白だけ
            F.record(4, kubun="ｷｬﾝｾﾙ", lot="N615A52", date="0240702", time="0010000", DB="ｺﾝﾎﾟｳｶ"),  # あと
        ])
        F.write_day(folder, "20240703", [F.x_row()])               # データなしの日の X 行
        result = collect.run("202407", settings=settings_for(folder))
        reasoned = cancels.extract_reasoned(result, "ﾄｳﾛｸ", cancels.extract(result, "ｷｬﾝｾﾙ"))
        self.assertEqual([r.lot for r in reasoned.rows], ["N615A52"])
        self.assertEqual(reasoned.rows[0].after_cancel, "", "あとのキャンセルは直前ではない")

    def test_キャンセル一覧は今までどおり(self):
        folder = make_month(Path(tempfile.mkdtemp()))
        result = collect.run("202407", settings=settings_for(folder))
        self.assertEqual(len(cancels.extract(result, "ｷｬﾝｾﾙ").rows), 2)
        self.assertEqual(cancels.extract_reasoned(result).rows, [])


class 画面のAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = make_real_pattern(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        cls.web = app_module.create_app(token=TOKEN, port=PORT, started_at=time.time())

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()

    def req(self, method, path, body=None):
        return call(self.web, method, path, port=PORT, token=TOKEN, body=body)

    def test_取込前は空_取り込むと一覧とCSV(self):
        self.assertFalse(self.req("GET", "/api/reasoned").json()["loaded"])
        self.assertEqual(self.req("POST", "/api/collect", {"yyyymm": "202610"}).status, 202)
        for _ in range(200):
            if jobs.get_registry().running() is None:
                break
            time.sleep(0.05)
        data = self.req("GET", "/api/reasoned").json()
        self.assertEqual((data["loaded"], data["count"], data["lots"]), (True, 1, ["L7033R0"]))
        s = self.req("GET", "/api/state").json()
        self.assertEqual((s["cancel_count"], s["reasoned_count"]), (1, 1))
        self.assertEqual(s["days"][0]["reasoned"], 1)
        self.assertIn("理由付き登録 1件", jobs.get_registry().recent()[0].summary)
        saved = self.req("POST", "/api/export", {"kind": "reasoned"}).json()
        path = Path(saved["path"])
        self.assertTrue(path.name.startswith("理由付き登録_202610"))
        self.assertEqual(saved["rows"], 1)
        self.assertIn("L7033R0", path.read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
