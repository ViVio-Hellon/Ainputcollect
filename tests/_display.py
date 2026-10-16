"""窓（tkinter）を使う試験の前提。画面が無い試験機では流さない。

試験機（Linux）では Xvfb を立てて DISPLAY を渡す。日本語の文字が出るよう、
IPA ゴシックなどを X のフォントの道に入れておく（README の「試験」）。
"""
import os

try:
    import tkinter  # noqa: F401
    HAS_TK = True
except ImportError:
    HAS_TK = False

HAS_DISPLAY = HAS_TK and (os.name == "nt" or bool(os.environ.get("DISPLAY")))
WHY_NOT = "tkinter か画面（DISPLAY）が無いので流さない"
