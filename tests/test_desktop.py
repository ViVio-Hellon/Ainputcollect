"""窓（tkinter）── タブを実際に動かして確かめる（画面のある試験機だけで流す）"""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests._display import HAS_DISPLAY, WHY_NOT

if HAS_DISPLAY:
    import tkinter as tk
    from tkinter import messagebox, ttk

from app.services import state
from app_core import jobs
from tests._month import make_month


@unittest.skipUnless(HAS_DISPLAY, WHY_NOT)
class 窓(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = make_month(Path(tempfile.mkdtemp()))
        os.environ["AINPUT_SOURCE_DIR"] = str(cls.folder)
        jobs.reset_registry(jobs.JobRegistry(store_path=Path(tempfile.mkdtemp()) / "jobs.json"))
        state.clear()
        cls.said = []
        cls.patches = [mock.patch.object(messagebox, name, lambda *a, **kw: cls.said.append(a))
                       for name in ("showinfo", "showwarning", "showerror")]
        cls.patches.append(mock.patch.object(messagebox, "askyesno", lambda *a, **kw: True))
        for p in cls.patches:
            p.start()
        import app
        app.connect_event_log()
        from desktop import theme
        from desktop.window import MainWindow
        cls.root = tk.Tk()
        cls.closed = []
        cls.w = MainWindow(cls.root, theme.apply(cls.root), on_close=cls.closed.append)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()
        for p in cls.patches:
            p.stop()
        os.environ.pop("AINPUT_SOURCE_DIR", None)
        state.clear()

    def pump(self, until=lambda: False, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return until()

    def tab_text(self, tab):
        return self.w.notebook.tab(tab.frame, "text")

    def import_month(self, yyyymm="202407"):
        self.w.tab_import.start(yyyymm)
        self.assertTrue(self.pump(lambda: jobs.get_registry().running() is None and not self.w.tab_import._watching))

    def test_1_取り込む前(self):
        self.assertEqual(self.w.view.chips, ["まだ取り込んでいません"])
        self.assertEqual(self.tab_text(self.w.tab_cancels), "キャンセル一覧")
        self.assertIn("まだ取り込んでいません", self.w.tab_cancels.empty.cget("text"))

    def test_2_年月の形が違えば断りを窓に出す(self):
        self.w.tab_import.start("2024")
        self.assertIn("6桁", self.w.tab_import.result.cget("text"))
        self.assertEqual(str(self.w.tab_import.result.cget("style")), "Bad.TLabel")

    def test_3_取り込むと全部のタブが描き直される(self):
        self.import_month()
        self.assertTrue(self.w.view.loaded)
        self.assertIn("2024年07月分", self.w.view.chips)
        self.assertEqual(self.tab_text(self.w.tab_cancels), "キャンセル一覧 (2)")
        self.assertEqual(self.tab_text(self.w.tab_reasoned), "理由付き登録 (0)")
        self.assertEqual(self.w.tab_import.days.row_count(), 3)
        self.assertIn("完了", self.w.tab_import.result.cget("text"))

    def test_4_キャンセル一覧_ロットで選ぶと詳細30項目(self):
        self.import_month()
        tab = self.w.tab_cancels
        tab.find("ａ０００００１")                       # 全角でも半角大文字にして探す
        self.assertEqual(tab.lot.get(), "A000001")
        self.assertEqual(tab.table.selected(), 0)
        self.assertIn("00:03:50", tab.detail.where.cget("text"))
        tab.find("ZZZ")
        self.assertIn("ありません", tab.detail.note.cget("text"))
        tab.open_sheet()
        tops = [c for c in self.root.winfo_children() if isinstance(c, tk.Toplevel)]
        self.assertTrue(any("格納シートと同じ表" in t.title() for t in tops))
        for t in tops:
            t.destroy()

    def test_5_ロット履歴(self):
        self.import_month()
        tab = self.w.tab_lot
        tab.no.set("a000001")
        tab.search()
        from app import actions
        expected = actions.lot("A000001").to_json()
        self.assertEqual(tab.table.row_count(), expected["count"])
        self.assertIn(f"登録 {expected['blocks']}回", tab.summary.cget("text"))
        tab.search("NOTHING1")
        self.assertIn("見つかりません", tab.empty.cget("text"))

    def test_6_思わぬエラーは番号の窓を出し_ログで見られる(self):
        ok, failure = self.w.do("試しの操作", lambda: 1 / 0)
        self.assertFalse(ok)
        dialogs = [c for c in self.root.winfo_children() if isinstance(c, tk.Toplevel) and c.title() == "思わぬエラー"]
        self.assertTrue(dialogs)
        for d in dialogs:
            d.destroy()
        self.w.goto_log(failure.event_id)
        self.assertTrue(self.pump(lambda: any(isinstance(c, tk.Toplevel) and c.title().startswith("なぜなぜ")
                                              for c in self.root.winfo_children())))
        self.w.tab_logs.load()
        self.assertTrue(self.pump(lambda: self.w.tab_logs.loaded and not self.w.tab_logs.loading))
        self.assertIn(failure.event_id, [r["id"] for r in self.w.tab_logs.rows])

    def test_7_設定を確かめる(self):
        self.w.show_tab(self.w.tab_settings)
        self.w.tab_settings.check()
        self.assertTrue(self.pump(lambda: not self.w.tab_settings._busy))
        self.assertTrue(self.w.tab_settings.checks["source_dir"].cget("text"))

    def test_9_印刷は選んでから印刷の窓を開く(self):
        from app import actions
        self.import_month()
        opened = []
        with mock.patch.object(actions, "print_opener", opened.append):
            tab = self.w.tab_cancels
            tab.table.select(0, notify=True)
            tab.print_dialog()
            dialogs = [c for c in self.root.winfo_children() if isinstance(c, tk.Toplevel) and "印刷" in c.title()]
            self.assertTrue(dialogs)
            def buttons(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from buttons(child)
            [go] = [b for b in buttons(dialogs[0]) if isinstance(b, ttk.Button) and b.cget("text") == "印刷する"]
            go.invoke()
            self.root.update()
            self.assertEqual(len(opened), 1)
            self.assertIn("詳細", opened[0].name)
            self.w.tab_lot.search("A000001")
            self.w.tab_lot.print()
            self.assertIn("ロット履歴_A000001", opened[-1].name)

    def test_a_カレンダーで期間を選んで取り込む(self):
        from datetime import date
        tab = self.w.tab_import
        self.w.show_tab(tab)
        self.pump(lambda: bool(tab.dates), timeout=5)
        self.assertIn(date(2024, 7, 2), tab.dates)              # 元フォルダの日付を裏で読む
        tab.set_span(date(2024, 7, 2), date(2024, 7, 31))
        tab.start_field.open()
        popup = tab.start_field.popup
        self.assertEqual(popup.caption.cget("text"), "2024年7月（ファイル 3件）")
        cell = popup.cells[popup.cell_days.index(date(2024, 7, 2))]
        self.assertEqual(str(cell.cget("background")), "#0b6d86")   # 選んでいる日は塗る
        popup.move_month(-1)
        self.assertTrue(popup.caption.cget("text").startswith("2024年6月"))
        popup.move_month(1)
        popup.set_cursor(date(2024, 7, 1))
        popup.top.event_generate("<Return>")
        self.root.update()
        self.assertFalse(popup.top.winfo_exists())
        self.assertEqual(tab.start_field.text(), "2024/07/01")
        tab.end_field.open()
        end_popup = tab.end_field.popup
        end_popup.pick(date(2024, 7, 2))
        self.assertEqual(tab.end_field.text(), "2024/07/02")
        self.assertIn("2日間・ファイル 2件", tab.span_info.cget("text"))
        tab.start_selected()
        self.assertTrue(self.pump(lambda: jobs.get_registry().running() is None and not tab._watching))
        self.assertEqual(self.w.view.span_label, "2024/07/01〜2024/07/02")
        self.assertEqual(tab.days.row_count(), 2)

    def test_b_終了日より後の開始日を選ぶと終了日を合わせる_長すぎる期間は断る(self):
        from datetime import date
        tab = self.w.tab_import
        tab.set_span(date(2024, 7, 1), date(2024, 7, 5))
        tab.start_field.set(date(2024, 7, 20), notify=True)
        self.assertEqual(tab.end_field.text(), "2024/07/20")
        tab.quick("whole_month")
        self.assertEqual((tab.start_field.text(), tab.end_field.text()), ("2024/07/01", "2024/07/31"))
        tab.set_span(date(2024, 1, 1), date(2024, 4, 1))
        self.assertIn("日を超えています", tab.span_info.cget("text"))
        tab.start_selected()
        self.assertIn("期間が長すぎます", tab.result.cget("text"))
        tab.end_field.var.set("2024/99/01")
        tab.start_selected()
        self.assertIn("終了日の形が正しくありません", tab.result.cget("text"))

    def test_c_ログの期間もカレンダー(self):
        from datetime import date
        tab = self.w.tab_logs
        tab.end.set(date(2026, 10, 18))
        tab.start.open()
        tab.start.popup.pick(date(2026, 10, 1))
        self.assertEqual(tab.filters()["start"], "2026-10-01")
        self.assertTrue(self.pump(lambda: not tab.loading))

    def test_d_端末IDで分ける(self):
        self.import_month()
        w = self.w
        tab = w.tab_terminals
        self.assertEqual(self.tab_text(tab), "端末ごと (2)")
        self.assertEqual([t.terminal for t in tab.items], ["ID", "（空白）"])
        self.assertEqual(tab.table.row_count(), 3)                  # 2台 ＋ 合計
        self.assertEqual(w.filter_strip.winfo_manager(), "pack")      # 取り込んだら絞り込みの帯が出る
        try:
            tab.table.select(0)
            tab.pick()                                              # 「この端末で絞り込む」
            self.assertEqual(w.terminal, "ID")
            self.assertTrue(w.terminal_box.get().startswith("ID"))
            self.assertEqual(self.tab_text(w.tab_cancels), "キャンセル一覧 (1)")
            self.assertIn("端末ID ID", w.tab_cancels.count.cget("text"))
            self.assertEqual(self.tab_text(w.tab_reasoned), "理由付き登録 (0)")
            self.assertIn("全部の端末なら 0件", w.tab_reasoned.empty.cget("text"))
            w.tab_lot.search("C000003")                             # 端末ID 空白のロット
            self.assertIn("端末ID ID では見つかりません", w.tab_lot.empty.cget("text"))
            w.tab_lot.search("A000001")
            self.assertIn("端末ID ID だけ", w.tab_lot.summary.cget("text"))
            self.import_month()                                     # 取り込み直しても絞り込みは残る
            self.assertEqual(w.terminal, "ID")
            tab.pick(len(tab.items))                                # 合計の行 = 全部の端末
            self.assertEqual(w.terminal, "")
            self.assertEqual(self.tab_text(w.tab_cancels), "キャンセル一覧 (2)")
        finally:
            w.set_terminal("")

    def test_e_格納シートと同じ表は列を区切って軽く見せる(self):
        self.import_month()
        tab = self.w.tab_cancels
        tab.open_sheet()
        table = tab.sheet_table
        self.assertEqual(len(table.tree["columns"]), 3 + 12)       # ロットNO・年月日・時分秒 ＋ 12列
        self.assertEqual(len(table.pages), 9)                        # 104列を12列ずつ
        first = table.tree.heading("c0", "text")
        self.assertIn("ロットNO", first)
        table.show_page(1)
        self.assertIn("ロットNO", table.tree.heading("c0", "text"))  # 決まった列は残る
        self.assertEqual(table.row_count(), 3)
        table.find_text.set("端末ID")
        table.find()
        headings = [table.tree.heading(c, "text") for c in table.tree["columns"]]
        self.assertTrue(any("端末ID" in h for h in headings))
        table.winfo_toplevel().destroy()
        lot = self.w.tab_lot
        lot.search("A000001")
        self.assertEqual(len(lot.table.tree["columns"]), 5 + 12)    # SEQ・区分・ロットNO・日時 ＋ 12列

    def test_f_端末IDマスタを設定で直すと端末ごとがライン名になる(self):
        self.import_month()
        page = self.w.tab_settings.master_page
        self.w.tab_settings.show_master()
        self.assertTrue(self.pump(lambda: page.loaded and not page.busy))
        self.assertEqual(page.table.row_count(), 10)                 # アプリに入れてある最初のマスタ
        self.assertIn("ID", page.unknown)                             # 取り込んだデータにあってマスタに無い
        page.id_var.set("ｉｄ")
        page.name_var.set("試しのライン")
        page.put()
        self.assertTrue(page.dirty)
        self.assertEqual(page.table.row_count(), 11)
        page.save()
        self.assertTrue(self.pump(lambda: not page.busy and not page.dirty))
        self.assertEqual([t.name for t in self.w.tab_terminals.items][0], "試しのライン")
        self.assertEqual(self.w.tab_terminals.table.tree.item("0", "values")[:2], ("試しのライン", "ID"))
        self.w.set_terminal("ID")
        try:
            self.assertIn("端末ID ID（試しのライン）", self.w.terminal_note.cget("text"))
        finally:
            self.w.set_terminal("")
        page.id_var.set("ID")
        page.remove()
        page.save()
        self.assertTrue(self.pump(lambda: not page.busy and not page.dirty))
        self.assertEqual([t.name for t in self.w.tab_terminals.items][0], "ID")

    def test_g_格納シート全部の行を端末IDで絞る(self):
        self.import_month()
        w = self.w
        tab = w.tab_sheet
        self.assertTrue(tab.dirty)                                   # 開くまで作らない
        w.show_tab(tab)
        self.root.update()
        self.assertFalse(tab.dirty)
        self.assertEqual(tab.table.row_count(), 9)                   # 7月分の全部の行（X 行を除く）
        self.assertEqual(self.tab_text(tab), "格納シート（全部） (9)")
        self.assertIn("ﾄｳﾛｸ", tab.count.cget("text"))
        self.assertIn("端末（ライン）", tab.table.tree.heading("c0", "text"))
        try:
            w.set_terminal("ID")
            self.assertEqual(tab.table.row_count(), 2)              # ID のキャンセルとその続きの行
            self.assertIn("端末ID ID", tab.count.cget("text"))
            values = [tab.table.tree.item(i, "values")[0] for i in tab.table.tree.get_children()]
            self.assertEqual(set(values), {"ID"})
        finally:
            w.set_terminal("")
        self.assertEqual(tab.table.row_count(), 9)
        w.show_tab(w.tab_terminals)
        w.tab_terminals.table.select(0)
        w.tab_terminals.show_sheet()
        self.root.update()
        try:
            self.assertEqual(w.terminal, "ID")
            self.assertEqual(w.current_screen(), "格納シート")
            self.assertEqual(tab.table.row_count(), 2)
        finally:
            w.set_terminal("")

    def test_8_取込中に閉じようとしたら確かめる(self):
        with mock.patch.object(jobs.JobRegistry, "busy_labels", lambda self: ["2024年07月分の取込"]):
            with mock.patch.object(messagebox, "askyesno", lambda *a, **kw: False):
                self.w.ask_close()
        self.assertEqual(self.closed, [], "いいえ なら閉じない")


if __name__ == "__main__":
    unittest.main()
