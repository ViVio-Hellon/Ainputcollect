"""起動ファイル（Start.vbs / start.bat / stop.bat）の文字コードと約束"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class 起動ファイル(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_bytes()

    def test_CP932とCRLFで保存してある(self):
        for name in ("Start.vbs", "start.bat", "stop.bat"):
            with self.subTest(name=name):
                data = self.read(name)
                text = data.decode("cp932")                       # CP932 で読める
                self.assertNotIn(b"\n", data.replace(b"\r\n", b""))  # 改行はすべて CRLF
                self.assertFalse(data.startswith(b"\xef\xbb\xbf"))   # BOM なし
                self.assertTrue(text)

    def test_batはchcpより前がASCIIだけ(self):
        for name in ("start.bat", "stop.bat"):
            with self.subTest(name=name):
                data = self.read(name)
                head = data[: data.index(b"chcp 932")]
                self.assertTrue(all(b < 0x80 for b in head))

    def test_Startvbsは引数を渡さない(self):
        # ランチャー連携の約束（python-web-tools docs/ランチャー連携.md）
        text = self.read("Start.vbs").decode("cp932")
        self.assertNotIn("WScript.Arguments", text)
        self.assertIn("pythonw", text)

    def test_batは絶対パスでPythonを呼ぶ(self):
        # 停止前の照合（コマンドラインにアプリの置き場所が入っているか）に使う
        self.assertIn('python "%~dp0start_app.py"', self.read("start.bat").decode("cp932"))
        self.assertIn('python "%~dp0process_manager.py"', self.read("stop.bat").decode("cp932"))

    def test_stopbatは戻り値をそのまま返す(self):
        self.assertIn("exit /b %RC%", self.read("stop.bat").decode("cp932"))


if __name__ == "__main__":
    unittest.main()
