"""ファイル・フォルダーを、ほかのアプリ（ブラウザー・エクスプローラー）で開く（VER2.6.1）

【Microsoft Store 版の Python のとき】
Store 版の Python は、`%LOCALAPPDATA%`・`%APPDATA%`・TEMP への書き込みを、Windows が黙って
自分専用の場所（`%LOCALAPPDATA%\\Packages\\PythonSoftwareFoundation.Python.3.x_…\\LocalCache\\…`）へ移す。
Python から見ると書いた場所にあるが、**ほかのアプリ（Edge・エクスプローラー）からは見えない**。
そのまま渡すと、ブラウザーは「ファイルが見つかりません」になる（印刷の紙がこれだった）。

そこで、ほかのアプリに渡す前に `os.path.realpath()` で**本当の置き場所**に直す
（Windows の GetFinalPathNameByHandle。移されていなければ同じパスのまま）。
"""
from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path
from typing import Callable, Optional

#: 試験で差し替える（Windows 以外には os.startfile が無い）
_startfile: Optional[Callable[[str], None]] = getattr(os, "startfile", None)


def is_store_python() -> bool:
    """Microsoft Store 版の Python か（AppData への書き込みが別の場所へ移される）。"""
    places = (sys.executable or "", sys.prefix or "", getattr(sys, "base_prefix", "") or "")
    return any("PythonSoftwareFoundation.Python" in p or "\\WindowsApps\\" in p for p in places)


def real_path(path: Path) -> Path:
    """ほかのアプリから見える、本当の置き場所。分からなければそのまま。"""
    try:
        resolved = Path(os.path.realpath(str(path)))
    except (OSError, ValueError):
        return Path(path)
    text = str(resolved)
    if text.startswith("\\\\?\\") and not text.startswith("\\\\?\\UNC\\"):
        resolved = Path(text[4:])          # \\?\C:\… → C:\…（ブラウザーが読める形）
    return resolved


def can_open() -> bool:
    return _startfile is not None


def open_file(path: Path) -> Path:
    """ファイルを既定のアプリで開く（.html なら既定のブラウザー）。開いた本当の場所を返す。"""
    real = real_path(path)
    if _startfile is not None:
        _startfile(str(real))
    else:
        webbrowser.open(real.as_uri())
    return real


def open_folder(folder: Path) -> Path:
    """フォルダーをエクスプローラーで開く（Windows だけ）。開いた本当の場所を返す。"""
    real = real_path(folder)
    if _startfile is None:
        raise OSError("このPCではフォルダーを開けません")
    _startfile(str(real))
    return real
