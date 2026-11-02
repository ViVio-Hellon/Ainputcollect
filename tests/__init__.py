"""試験の前に、本番のローカル領域と設定を汚さないよう向き先を一時フォルダーへ替える。

流し方（リポジトリの直下で）:

    python -m unittest discover -s tests -t . -v
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="ainput-test-"))
os.environ["AINPUT_LOCAL_DIR"] = str(TMP / "local")
os.environ["AINPUT_EXPORT_DIR"] = str(TMP / "export")
os.environ["AINPUT_MASTER_DIR"] = str(TMP / "master")
os.environ["AINPUT_SHARED_DIR"] = str(TMP / "shared")      # 印刷の紙・起動エラーの画面（本物のドキュメントを汚さない）      # アプリの config/端末IDマスタ.csv を書き換えない
os.environ["AINPUT_QUIET"] = "1"
os.environ.pop("AINPUT_SOURCE_DIR", None)
sys.dont_write_bytecode = True
