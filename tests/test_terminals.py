"""端末IDごとに分ける（VER2.3.0。VBA には無い）"""
import os
import tempfile
import time
import unittest
from pathlib import Path

from app import actions
from app.services import collect, state, terminals
from app_core import jobs, ops
from tests import _xlsx_factory as F
from tests.test_collect import settings_for


def make_terminals(folder: Path) -> Path:
    """2日分。端末 HH・ID・空白。続き行は端末ID が空白（上の行の端末に数える）。"""
    folder = Path(folder)
    F.write_day(folder, "20240701", [
        F.record(1, lot="A000001", date="0240630", time="0080000", CZ="HH"),
        F.continuation(2),
        F.continuation(3),
        F.record(4, lot="B000002", date="0240630", time="0090000", CZ="ID"),
        F.record(5, kubun="ｷｬﾝｾﾙ", lot="A000001", date="0240630", time="0100000", CZ="HH", DB="ｺﾝﾎﾟｳｶ"),
        F.record(6, lot="A000001", date="0240630", time="0110000", CZ="ID", DB="ｺﾝﾎﾟｳｶ"),   # 理由付き登録
        F.continuation(7),
    ])
    F.write_day(folder, "20240702", [
        F.record(8, kubun="ｷｬﾝｾﾙ", lot="B000002", date="0240702", time="0010000", CZ="ID"),
        F.record(9, lot="C000003", date="0240702", time="0020000"),                         # 端末ID 空白
    ])
    F.write_day(folder, "20240703", [F.x_row()])
    return folder


class 端末IDごとの件数(unittest.TestCase):
    def setUp(self):
        self.folder = make_terminals(Path(tempfile.mkdtemp()))
        self.result = collect.run("202407", settings=settings_for(self.folder))

    def test_続き行は上の行の端末に数え_空白の登録は空白として数える(self):
        items = {t.terminal: t for t in terminals.summarize(self.result, "ｷｬﾝｾﾙ")}
        self.assertEqual(list(items), ["HH", "ID", "（空白）"])
        hh, idt, blank = items["HH"], items["ID"], items["（空白）"]
        self.assertEqual((hh.registrations, hh.continuations, hh.cancels, hh.reasoned, hh.days), (1, 2, 1, 0, 1))
        self.assertEqual((idt.registrations, idt.continuations, idt.cancels, idt.reasoned, idt.days), (2, 1, 1, 1, 2))
        self.assertEqual((blank.registrations, blank.days), (1, 1))
        self.assertEqual((hh.first_at, hh.last_at), ("2024/06/30 08:00:00", "2024/06/30 10:00:00"))

    def test_合計は日ごとの内訳と同じ(self):
        items = terminals.summarize(self.result, "ｷｬﾝｾﾙ")
        days = self.result.days
        self.assertEqual(sum(t.registrations for t in items), sum(d.registrations for d in days))
        self.assertEqual(sum(t.continuations for t in items), sum(d.continuations for d in days))
        self.assertEqual(sum(t.cancels for t in items), sum(d.cancels for d in days))
        self.assertEqual(sum(t.reasoned for t in items), sum(d.reasoned for d in days))


class 端末IDで絞る(unittest.TestCase):
    def setUp(self):
        self.folder = make_terminals(Path(tempfile.mkdtemp()))
        self.export = Path(tempfile.mkdtemp())
        os.environ["AINPUT_SOURCE_DIR"] = str(self.folder)
        os.environ["AINPUT_EXPORT_DIR"] = str(self.export)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        actions.start_import("202407")
        for _ in range(500):
            if jobs.get_registry().running() is None:
                break
            time.sleep(0.01)

    def tearDown(self):
        for key in ("AINPUT_SOURCE_DIR", "AINPUT_EXPORT_DIR"):
            os.environ.pop(key, None)
        state.clear()

    def test_一覧を絞る(self):
        self.assertEqual([r.terminal for r in actions.rows_view("cancels").rows], ["HH", "ID"])
        only = actions.rows_view("cancels", "ID")
        self.assertEqual([(r.lot, r.index) for r in only.rows], [("B000002", 1)])   # 元の index のまま
        self.assertEqual(only.to_json()["rows"][0]["terminal"], "ID")
        self.assertEqual(len(actions.rows_view("reasoned", "HH").rows), 0)
        self.assertEqual([r.pack for r in actions.rows_view("reasoned", "ID").rows], [1, 2])   # 2梱包目も ID
        self.assertEqual(len(actions.state_view().terminals), 3)

    def test_ロット履歴は登録ごとに絞る(self):
        every = actions.lot("A000001").to_json()
        self.assertEqual(every["blocks"], 3)
        hh = actions.lot("A000001", "HH").to_json()
        self.assertEqual((hh["blocks"], hh["count"], hh["all_blocks"]), (2, 4, 3))   # 登録＋続き行2・キャンセル
        self.assertEqual({r["terminal"] for r in hh["rows"]}, {"HH"})
        self.assertEqual(actions.lot("A000001", "ZZ").to_json()["blocks"], 0)

    def test_端末ごとにCSVを分けて保存(self):
        written = actions.export_by_terminal("cancels")
        self.assertEqual([(t, n) for t, _p, n in written], [("HH", 1), ("ID", 1)])
        self.assertTrue(written[0][1].name.startswith("キャンセル一覧_202407_端末ID-HH_"))
        path, rows = actions.export("cancels", terminal="ID")
        self.assertIn("_端末ID-ID_", path.name)
        path, rows = actions.export("terminals")
        self.assertEqual(rows, 3)
        text = path.read_text(encoding="utf-8-sig")
        self.assertIn("端末ID,ﾄｳﾛｸ,続き行,ｷｬﾝｾﾙ,理由付き登録,日数,最初の記録,最後の記録", text)
        self.assertIn("HH,1,2,1,0,1,", text)

    def test_格納シートは区分に関係なく全部の行_端末IDで絞れる(self):
        every = actions.rows_view("all")
        self.assertEqual([(r.row_no, r.lot, r.kind, r.terminal) for r in every.rows], [
            (6, "A000001", "register", "HH"), (7, "A000001", "continued", "HH"), (8, "A000001", "continued", "HH"),
            (9, "B000002", "register", "ID"), (10, "A000001", "cancel", "HH"), (11, "A000001", "reasoned", "ID"),
            (12, "A000001", "continued", "ID"), (6, "B000002", "cancel", "ID"), (7, "C000003", "register", "（空白）")])
        hh = actions.rows_view("all", "HH")
        self.assertEqual([r.row_no for r in hh.rows], [6, 7, 8, 10])          # 続きの行も1行目の端末で入る
        self.assertEqual({r.values[1] for r in hh.rows}, {"A000001"})          # ロットNO 空欄は埋める
        path, rows = actions.export("all", terminal="HH")
        self.assertEqual(rows, 4)
        self.assertTrue(path.name.startswith("格納シート_202407_端末ID-HH_"))
        written = actions.export_by_terminal("all")
        self.assertEqual([(t, n) for t, _p, n in written], [("HH", 4), ("ID", 4), ("（空白）", 1)])
        with self.assertRaises(ops.Refused):
            actions.print_rows("all", "list")
        opened = []
        from unittest import mock
        with mock.patch.object(actions, "print_opener", opened.append):
            actions.print_rows("all", "sheet", terminal="HH")
        self.assertTrue(opened[0].name.startswith("格納シート_202407_端末ID-HH"))

    def test_印刷に端末IDが入る(self):
        opened = []
        from unittest import mock
        with mock.patch.object(actions, "print_opener", opened.append):
            actions.print_rows("cancels", "list", terminal="HH")
            actions.print_terminals()
            actions.print_lot("A000001", "HH")
        names = [p.name for p in opened]
        self.assertTrue(names[0].startswith("キャンセル一覧_202407_端末ID-HH_一覧"))
        self.assertIn("端末 HH", opened[0].read_text(encoding="utf-8"))
        self.assertTrue(names[1].startswith("端末IDごと_202407"))
        self.assertIn("合計", opened[1].read_text(encoding="utf-8"))
        self.assertTrue(names[2].startswith("ロット履歴_A000001_端末ID-HH"))


if __name__ == "__main__":
    unittest.main()
