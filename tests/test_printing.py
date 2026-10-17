"""印刷（VER2.1.0）── 紙（HTML）の中身・置き場所・断り"""
import os
import tempfile
import time
import unittest
from pathlib import Path

from app import actions
from app.services import printing, state
from app_core import jobs, ops
from tests._month import make_real_pattern


class 紙の組み立て(unittest.TestCase):
    def test_値の特殊文字は伏せる(self):
        text = printing.table(["名前"], [["<b>&担当"]])
        self.assertIn("&lt;b&gt;&amp;担当", text)
        self.assertNotIn("<b>&担当", text)

    def test_全部の列は区切って_決めた列はどの区切りにも出す(self):
        header = {"top": [{"text": "", "span": 30}], "names": [f"列{i}" for i in range(30)],
                  "letters": [f"L{i}" for i in range(30)]}
        rows = [[f"v{i}" for i in range(30)]]
        text = printing.split_table(header, rows, keep=[2, 28], per_page=10)
        self.assertEqual(text.count("<section class='chunk'>"), 3)          # 28列 ÷ 10
        self.assertEqual(text.count(">v2<"), 3, "ロットNO などはどの区切りにも出す")
        self.assertEqual(text.count(">v5<"), 1)
        self.assertIn("1 / 3", text)

    def test_紙は開くと印刷の窓を出し_帯と案内は紙に出ない(self):
        text = printing.page("題", "副題", "<p>中身</p>")
        self.assertIn("window.print()", text)
        self.assertIn("@media print { .bar, .hint { display: none !important; } }", text)
        self.assertIn("size: A4 landscape", text)
        self.assertIn("size: A4 portrait", printing.page("題", "", "", landscape=False))

    def test_紙の端から5mm以上内側_余白は紙の中で取る(self):
        # 印刷の窓で余白を「なし」にされても同じ位置に刷れるよう、@page の余白は 0 にして
        # 紙の中（.paper）で空ける（coil-packing-tools と同じ決まり）
        text = printing.page("題", "", "")
        self.assertIn("@page { size: A4 landscape; margin: 0; }", text)
        self.assertIn(f".paper {{ padding: {printing.MARGIN_MM:g}mm; box-decoration-break: clone;", text)
        self.assertGreaterEqual(printing.MARGIN_MM, printing.SAFE_MARGIN_MM)
        with self.assertRaises(ValueError):
            printing.page("題", "", "", margin_mm=4)

    def test_表が紙より広くなったら紙の幅まで縮める(self):
        text = printing.page("題", "", "")
        self.assertIn("var room = 283 * 96 / 25.4;", text)          # 297 − 6 × 2 − 2
        self.assertIn("var room = 196 * 96 / 25.4;", printing.page("題", "", "", landscape=False))


class 印刷の操作(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = make_real_pattern(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        cls.opened = []
        cls.original = actions.print_opener
        actions.print_opener = cls.opened.append

    @classmethod
    def tearDownClass(cls):
        actions.print_opener = cls.original
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()

    def load(self):
        if state.current() is None:
            actions.start_import("202610")
            for _ in range(200):
                if jobs.get_registry().running() is None:
                    break
                time.sleep(0.05)

    def test_取り込む前は断る(self):
        state.clear()
        with self.assertRaises(ops.Refused):
            actions.print_rows("cancels", "list")

    def test_一覧_詳細_表を作業フォルダーに書いて開く(self):
        self.load()
        for kind, mode, word in (("cancels", "list", "L7033R0"), ("cancels", "detail_all", "引当コード"),
                                 ("reasoned", "detail_one", "ｺﾝﾎﾟｳｶ"),
                                 ("cancels", "sheet", "1 / ")):
            path = actions.print_rows(kind, mode, 0)
            self.assertEqual(path.parent, actions.print_folder())
            self.assertEqual(self.opened[-1], path)
            self.assertIn(word, path.read_text(encoding="utf-8"), (kind, mode))

    def test_1件だけは選んでいないと断る(self):
        self.load()
        with self.assertRaises(ops.Refused):
            actions.print_rows("cancels", "detail_one", -1)

    def test_ロット履歴は登録の行を太字にして全部の列を区切る(self):
        self.load()
        text = actions.print_lot("L7033R0").read_text(encoding="utf-8")
        self.assertIn("class='parent block-start'", text)
        self.assertIn("登録 3回", text)
        with self.assertRaises(ops.Refused):
            actions.print_lot("NOTHING1")

    def test_なぜなぜシート(self):
        with self.assertRaises(ops.Failed) as caught:
            ops.perform("試し", lambda: 1 / 0, screen="ログ")
        text = actions.print_sheet(caught.exception.event_id).read_text(encoding="utf-8")
        self.assertIn("ZeroDivisionError", text)
        self.assertIn("なぜ5", text)

    def test_古い紙は片付ける(self):
        folder = actions.print_folder()
        folder.mkdir(parents=True, exist_ok=True)
        old = folder / "古い.html"
        old.write_text("x", encoding="utf-8")
        past = time.time() - (actions.PRINT_KEEP_DAYS + 1) * 86400
        os.utime(old, (past, past))
        self.load()
        actions.print_rows("cancels", "list")
        self.assertFalse(old.exists())


if __name__ == "__main__":
    unittest.main()
