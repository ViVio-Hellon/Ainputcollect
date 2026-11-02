"""ほかのアプリで開く（VER2.6.1）── Store 版の Python で「ファイルが見つかりません」になった件

Store 版の Python は AppData への書き込みを Windows が別の場所へ移す（Python からは書いた場所に見える）。
試験機ではシンボリックリンクで「書いた場所 ≠ 本当の場所」を作り、ブラウザーに本当の場所が渡ることを確かめる。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import actions
from app_core import shell_open


def redirected() -> tuple[Path, Path]:
    """(Python が書いたつもりの場所, 本当の場所)。"""
    base = Path(tempfile.mkdtemp())
    real = base / "Packages" / "LocalCache" / "Local" / "AinputCollect"
    real.mkdir(parents=True)
    seen = base / "Local" / "AinputCollect"
    seen.parent.mkdir(parents=True)
    os.symlink(real, seen, target_is_directory=True)
    return seen, real


@unittest.skipUnless(hasattr(os, "symlink") and os.name != "nt", "シンボリックリンクで移しを真似る")
class 本当の場所を渡す(unittest.TestCase):
    def setUp(self):
        self.seen, self.real = redirected()
        self.opened = []
        self.patch = mock.patch.object(shell_open, "_startfile", self.opened.append)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_印刷の紙はブラウザーに本当の場所を渡す(self):
        with mock.patch.object(actions, "print_folder", lambda: self.seen / "work" / "印刷"), \
                mock.patch.object(actions, "print_opener", actions._open_for_print):
            path = actions._write_print("キャンセル一覧_202610_端末ID-I6_L-1_一覧", "<html>紙</html>")
        self.assertEqual(len(self.opened), 1)
        given = Path(self.opened[0])
        self.assertTrue(str(given).startswith(str(self.real)), given)       # 書いたつもりの場所ではない
        self.assertTrue(given.is_file())
        self.assertEqual(path, given)                                         # 窓の知らせにも本当の場所

    def test_フォルダーも本当の場所を開く(self):
        os.environ["AINPUT_EXPORT_DIR"], before = str(self.seen / "CSV"), os.environ.get("AINPUT_EXPORT_DIR")
        try:
            folder = actions.open_folder("export")
        finally:
            os.environ["AINPUT_EXPORT_DIR"] = before or ""
        self.assertEqual(Path(self.opened[0]), self.real / "CSV")
        self.assertEqual(folder, self.real / "CSV")

    def test_移されていなければ同じ場所(self):
        plain = Path(tempfile.mkdtemp()) / "a.html"
        plain.write_text("x", encoding="utf-8")
        self.assertEqual(shell_open.open_file(plain), plain.resolve())


class 印刷の紙の置き場所(unittest.TestCase):
    """Python の版・入れ方で変わらないよう、ブラウザーで開くファイルは AppData・TEMP に置かない（VER2.6.2）。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "Documents").mkdir()
        self.env = mock.patch.dict(os.environ, {
            "USERPROFILE": str(self.home), "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
            "APPDATA": str(self.home / "AppData" / "Roaming"), "TEMP": str(self.home / "AppData" / "Local" / "Temp")})
        self.env.start()
        self.shared = os.environ.pop("AINPUT_SHARED_DIR", None)

    def tearDown(self):
        self.env.stop()
        if self.shared is not None:
            os.environ["AINPUT_SHARED_DIR"] = self.shared

    def test_ドキュメントの下_AppDataとTEMPの外(self):
        with mock.patch.object(shell_open, "_known_documents", lambda: None):
            folder = actions.print_folder()
        self.assertEqual(folder, self.home / "Documents" / "アイカス実績照会" / "印刷")
        for key in ("LOCALAPPDATA", "APPDATA", "TEMP"):
            self.assertFalse(str(folder).startswith(os.environ[key]), key)

    def test_OneDriveへ移したドキュメントならそこ(self):
        moved = self.home / "OneDrive" / "ドキュメント"
        moved.mkdir(parents=True)
        with mock.patch.object(shell_open, "_known_documents", lambda: moved):
            self.assertEqual(actions.print_folder(), moved / "アイカス実績照会" / "印刷")
            from app import config
            self.assertEqual(config.default_export_dir(), moved / "アイカス実績照会")

    def test_起動エラーの画面も同じ所(self):
        import start_app
        with mock.patch.object(shell_open, "_known_documents", lambda: None):
            page = start_app._write_error_page("試し", "", "logs")
        self.assertEqual(page, self.home / "Documents" / "アイカス実績照会" / "起動エラー.html")
        self.assertTrue(page.is_file())


class Store版の見分け(unittest.TestCase):
    def test_WindowsAppsの下ならStore版(self):
        store = r"C:\Users\u\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe"
        with mock.patch.object(sys, "executable", store):
            self.assertTrue(shell_open.is_store_python())
        with mock.patch.object(sys, "executable", r"C:\Python312\python.exe"), \
                mock.patch.object(sys, "prefix", r"C:\Python312"), mock.patch.object(sys, "base_prefix", r"C:\Python312"):
            self.assertFalse(shell_open.is_store_python())

    def test_長いパスの印を取る(self):
        with mock.patch.object(os.path, "realpath", lambda p: "\\\\?\\C:\\Users\\u\\a.html"):
            self.assertEqual(str(shell_open.real_path(Path("x"))).replace("/", "\\"), "C:\\Users\\u\\a.html")


if __name__ == "__main__":
    unittest.main()
