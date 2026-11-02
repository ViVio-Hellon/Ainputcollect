"""ファイル・フォルダーを、ほかのアプリ（ブラウザー・エクスプローラー）で開く（VER2.6.1）

【ほかのアプリに見せるファイルは、ドキュメントに書く】（VER2.6.2）
印刷の紙・起動エラーの画面のように**ブラウザーで開くファイルは、AppData・TEMP には書かない**。
`documents_dir()`（Windows に聞いた本当のドキュメント。OneDrive へ移していてもそこ）の下に書く。
ドキュメントは、どの Python（python.org 版・Store 版・embeddable）でも移されないので、
Python の版・入れ方で印刷の仕組みが変わらない。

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


APP_FOLDER = "アイカス実績照会"
_DOCUMENTS_ID = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"     # FOLDERID_Documents


def _known_documents() -> Optional[Path]:
    """Windows に聞いたドキュメントの場所（SHGetKnownFolderPath。標準ライブラリの ctypes だけ）。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        guid = GUID()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(_DOCUMENTS_ID), ctypes.byref(guid))
        out = ctypes.c_wchar_p()
        ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
        try:
            return Path(out.value) if out.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:  # noqa: BLE001 - 聞けなければ USERPROFILE から
        return None


def documents_dir() -> Path:
    """ドキュメント（無ければ利用者のフォルダー）。"""
    known = _known_documents()
    if known is not None and known.is_dir():
        return known
    base = Path(os.environ.get("USERPROFILE") or Path.home())
    documents = base / "Documents"
    return documents if documents.is_dir() else base


def shared_dir() -> Path:
    """ほかのアプリに見せるファイルの置き場所（ドキュメント\\アイカス実績照会）。

    環境変数 AINPUT_SHARED_DIR で差し替えられる（試験用）。
    """
    override = os.environ.get("AINPUT_SHARED_DIR", "").strip()
    return Path(override) if override else documents_dir() / APP_FOLDER


def print_dir() -> Path:
    """印刷の紙の置き場所（ドキュメント\\アイカス実績照会\\印刷）。"""
    return shared_dir() / "印刷"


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
