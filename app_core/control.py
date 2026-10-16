"""動いている窓への合図（ファイルで渡す。ポートを使わない）

    stop.bat（process_manager）  → 「止まって」（取込中なら断ってよい。--force なら中断して止まる）
    2回目の起動（launch_guard）  → 「前に出て」（窓を最小化から戻して前に出す）

`%LOCALAPPDATA%\\AinputCollect\\runtime\\control\\` に合図を1件1ファイルで置き、窓が
0.5秒ごとに見に来て、答えを同じフォルダーに置く。ブラウザー版の `/api/shutdown` に代わるもの。

- 書きかけを読まないよう、一時ファイルに書いてから名前を変える
- 古い合図（`MAX_AGE_SEC` より前）は捨てる（前の起動で残ったものに反応しない）
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from . import app_config

MAX_AGE_SEC = 60.0
REQ = "req_"
REP = "rep_"


def folder() -> Path:
    return app_config.local_dir("runtime") / "control"


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _take(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        path.unlink()
    except OSError:
        pass
    return data if isinstance(data, dict) else None


def request(kind: str, **data) -> str:
    """合図を置く。答えを待つための番号を返す。"""
    nonce = secrets.token_hex(6)
    _write(folder() / f"{REQ}{nonce}.json", {"kind": kind, "nonce": nonce, "at": time.time(), **data})
    return nonce


def poll() -> list[dict]:
    """（窓の側）届いている合図を取り出す。古いものは捨てる。"""
    try:
        paths = sorted(folder().glob(f"{REQ}*.json"))
    except OSError:
        return []
    out = []
    now = time.time()
    for path in paths:
        item = _take(path)
        if item and now - float(item.get("at", 0) or 0) <= MAX_AGE_SEC:
            out.append(item)
    return out


def reply(nonce: str, **data) -> None:
    """（窓の側）答えを置く。"""
    try:
        _write(folder() / f"{REP}{nonce}.json", {"nonce": nonce, "at": time.time(), **data})
    except OSError:
        pass


def wait_reply(nonce: str, timeout: float) -> Optional[dict]:
    """（送った側）答えを待つ。来なければ None（窓が固まっている・まだ準備中・居ない）。"""
    path = folder() / f"{REP}{nonce}.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            item = _take(path)
            if item is not None:
                return item
        time.sleep(0.1)
    # 答えが来なかった合図は片付ける（あとで窓が拾って勝手に止まらないように）
    try:
        (folder() / f"{REQ}{nonce}.json").unlink()
    except OSError:
        pass
    return None


def clear() -> None:
    """（起動のとき）前の起動で残った合図と答えを捨てる。"""
    try:
        for path in folder().glob("*.json*"):
            try:
                path.unlink()
            except OSError:
                pass
    except OSError:
        pass
