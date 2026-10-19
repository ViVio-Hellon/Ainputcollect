"""端末IDマスタ（端末ID → ライン名。VER2.4.0）"""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from app import actions
from app.services import state, terminal_master as M
from app_core import jobs, ops
from tests.test_terminals import make_terminals

FIRST = {"I6": "L-1", "F8": "HVC", "IA": "ﾗﾍﾞﾙ発行東", "HJ": "ﾗﾍﾞﾙ発行西", "IB": "小板", "HI": "大板",
         "FI": "LVC", "DI": "機側", "JA": "NS1", "WE": "ｺｲﾙﾗｲﾝ"}


class マスタのファイル(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / M.FILE_NAME

    def test_アプリに入れてある最初のマスタは10台(self):
        self.assertEqual(M.load(M.bundled_path()).entries, FIRST)

    def test_置き場所に無ければ最初のマスタを見せ_保存すると作る(self):
        master = M.load(self.path)
        self.assertEqual((master.exists, master.entries), (False, FIRST))
        rows = [{"id": k, "name": v} for k, v in master.entries.items()] + [{"id": "ｈｈ", "name": " 仮ライン "}]
        saved = M.save(rows, expected_stamp=master.stamp, path=self.path)
        self.assertTrue(saved.exists)
        self.assertEqual(saved.entries["HH"], "仮ライン")
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))                  # Excel で開ける UTF-8（BOM付き）
        self.assertIn("端末ID,ライン名\r\nI6,L-1\r\n", raw.decode("utf-8-sig"))

    def test_Excelで保存したShift_JISも読める(self):
        self.path.write_bytes("端末ID,ライン名\r\nI6,L-1\r\nIA,ﾗﾍﾞﾙ発行東\r\n\r\n".encode("cp932"))
        self.assertEqual(M.load(self.path).entries, {"I6": "L-1", "IA": "ﾗﾍﾞﾙ発行東"})

    def test_確かめ(self):
        for rows, code in (([{"id": "", "name": "A"}], "id_empty"), ([{"id": "I6", "name": ""}], "name_empty"),
                           ([{"id": "I6", "name": "A"}, {"id": "ｉ６", "name": "B"}], "duplicate"),
                           ([{"id": "I,6", "name": "A"}], "id_format")):
            with self.subTest(code=code):
                with self.assertRaises(M.MasterError) as ctx:
                    M.validate(rows)
                self.assertEqual(ctx.exception.code, code)
        self.assertEqual(M.validate([{"id": " x1 ", "name": "A"}, {"id": "", "name": ""}]), {"X1": "A"})

    def test_ほかの端末が変えていたら保存しない(self):
        first = M.save([{"id": "I6", "name": "L-1"}], expected_stamp="", path=self.path)
        time.sleep(0.01)
        M.save([{"id": "I6", "name": "L-2"}], expected_stamp=first.stamp, path=self.path)   # ほかの端末
        with self.assertRaises(M.MasterError) as ctx:
            M.save([{"id": "I6", "name": "L-3"}], expected_stamp=first.stamp, path=self.path)
        self.assertEqual(ctx.exception.code, "changed")
        self.assertEqual(M.load(self.path).entries, {"I6": "L-2"})

    def test_読めないファイルでも止めずに理由を返す(self):
        self.path.write_bytes(b"\xff\xfe\x00bad\x81")
        master = M.load(self.path)
        self.assertEqual(master.entries, {})
        self.assertIn("読めませんでした", master.error)


class ライン名に置き換える(unittest.TestCase):
    def setUp(self):
        self.master_dir = Path(tempfile.mkdtemp())
        self.saved = os.environ.get("AINPUT_MASTER_DIR")
        os.environ["AINPUT_MASTER_DIR"] = str(self.master_dir)
        os.environ["AINPUT_SOURCE_DIR"] = str(make_terminals(Path(tempfile.mkdtemp())))
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        actions.start_import("202407")
        for _ in range(500):
            if jobs.get_registry().running() is None:
                break
            time.sleep(0.01)
        M.save([{"id": "HH", "name": "大板"}], expected_stamp="", path=self.master_dir / M.FILE_NAME)

    def tearDown(self):
        os.environ["AINPUT_MASTER_DIR"] = self.saved or ""
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()
        shutil.rmtree(self.master_dir, ignore_errors=True)

    def test_一致すればライン名_無ければ端末IDのまま(self):
        items = actions.terminal_view()
        self.assertEqual([(t.terminal, t.line, t.name) for t in items],
                         [("HH", "大板", "大板"), ("ID", "", "ID"), ("（空白）", "", "（空白）")])

    def test_マスタを直せば取り込み直さなくても変わる(self):
        view = actions.master_view()
        self.assertEqual(view["unknown"], ["ID"])                 # 取り込んだデータにあってマスタに無い
        actions.save_master([*view["entries"], {"id": "ID", "name": "L-1"}], view["stamp"])
        self.assertEqual([t.name for t in actions.terminal_view()], ["大板", "L-1", "（空白）"])
        self.assertEqual(actions.master_view()["unknown"], [])

    def test_古い印で保存すると断る(self):
        view = actions.master_view()
        actions.save_master(view["entries"] + [{"id": "ID", "name": "A"}], view["stamp"])
        with self.assertRaises(ops.Refused) as ctx:
            actions.save_master(view["entries"], view["stamp"])
        self.assertEqual(ctx.exception.code, "changed")

    def test_CSVと印刷にライン名(self):
        path, rows = actions.export("terminals")
        text = path.read_text(encoding="utf-8-sig")
        self.assertIn("ライン,端末ID,ﾄｳﾛｸ", text)
        self.assertIn("大板,HH,1,2,1,0,1,", text)
        path, _rows = actions.export("cancels", terminal="HH")
        self.assertIn("_端末ID-HH_大板_", path.name)
        from unittest import mock
        opened = []
        with mock.patch.object(actions, "print_opener", opened.append):
            actions.print_rows("cancels", "list", terminal="HH")
        self.assertIn("端末 HH（大板）", opened[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
