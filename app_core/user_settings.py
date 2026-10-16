"""この端末・この利用者だけの設定（「設定」の画面で変える値）

    %LOCALAPPDATA%\\AinputCollect\\settings.json

アプリのフォルダー（`config/*.json`）は共有に置かれて全端末が同じものを読むので、
画面から書き換えると**全部の端末が変わってしまう**（書けないことも多い）。
画面で変える値は、ここ（ユーザー別ローカル領域）に置く。

壊れていても例外にせず「何も決めていない」として読む（理由は `problem()` で返す）。
書くときは一時ファイルに書いてから置き換える（書きかけで壊れたファイルを残さない）。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from . import app_config

FILE_NAME = "settings.json"

_lock = threading.Lock()
_problem = ""


def path() -> Path:
    return app_config.local_root() / FILE_NAME


def load() -> dict[str, Any]:
    """決めてある値（文字だけ）。ファイルが無ければ空。"""
    global _problem
    _problem = ""
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _problem = f"この端末の設定（{path()}）を読めませんでした: {exc} — 既定値で動いています"
        return {}
    if not isinstance(raw, dict):
        _problem = f"この端末の設定（{path()}）の形が違います — 既定値で動いています"
        return {}
    return {k: v for k, v in raw.items() if isinstance(v, str)}


def problem() -> str:
    return _problem


def save(values: dict[str, str]) -> Path:
    """値を書く。空の値は「決めていない（既定に従う）」として消す。"""
    target = path()
    with _lock:
        current = load()
        for key, value in values.items():
            value = str(value or "").strip()
            if value:
                current[key] = value
            else:
                current.pop(key, None)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    return target
