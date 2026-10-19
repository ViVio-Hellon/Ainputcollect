"""端末IDマスタ（端末ID → ライン名。VER2.4.0）

置き場所は「設定」の「端末IDマスタの置き場所」（`config.Settings.master_dir`）。その中の
`端末IDマスタ.csv` 1つ。既定はアプリの `config` フォルダー（最初の10台を入れてある）。
共有フォルダーを指せば、全部の端末で同じマスタを使える。

- CSV は「端末ID,ライン名」の2列。1行目は見出し。UTF-8（BOM付き）で書く。Excel で直して
  「CSV（コンマ区切り）」で保存したもの（Shift_JIS）も読める
- 端末ID は前後の空白を除き、全角の英数字は半角の大文字にそろえる（`i6`・`Ｉ６` → `I6`）
- 置き場所にまだファイルが無いときは、アプリに入れてある `config/端末IDマスタ.csv` の中身を見せる
  （保存すると置き場所に作る）
- 保存は一時ファイルに書いてから入れ替える。**読んでから保存までに、ほかの端末がファイルを変えていたら
  保存しない**（上書きして、ほかの端末の変更を消さないため）
"""
from __future__ import annotations

import csv
import io
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app import config
from app_core import app_config
from app_core.text_input import _to_halfwidth_upper

FILE_NAME = "端末IDマスタ.csv"
HEADER = ["端末ID", "ライン名"]
MAX_ID = 10
MAX_NAME = 30


class MasterError(Exception):
    def __init__(self, message: str, code: str = "master") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Master:
    path: Path
    entries: dict = field(default_factory=dict)    # 端末ID → ライン名（並びはファイルの順）
    stamp: str = ""                                # 読んだときのファイルの (大きさ, 更新日時)。無ければ ""
    exists: bool = False                           # 置き場所にファイルがあるか
    error: str = ""                                # 読めなかった理由（読めないときは空のマスタ）

    def line_of(self, terminal: str) -> str:
        return self.entries.get(terminal, "")

    def to_json(self) -> dict:
        return {"path": str(self.path), "entries": [{"id": k, "name": v} for k, v in self.entries.items()],
                "stamp": self.stamp, "exists": self.exists, "error": self.error}


def normalize_id(text: object) -> str:
    """前後の空白を除き、全角の英数字を半角の大文字に（X を × にはしない）。"""
    return "".join(_to_halfwidth_upper(ch) for ch in str(text or "").strip())


def bundled_path() -> Path:
    return app_config.APP_ROOT / "config" / FILE_NAME


def path_of(settings: Optional[config.Settings] = None) -> Path:
    return (settings or config.load()).master_dir / FILE_NAME


def _stamp(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return ""
    return f"{st.st_size}:{st.st_mtime_ns}"


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise MasterError("文字コードが UTF-8 でも Shift_JIS でもありません。", "encoding")


def parse(text: str) -> dict:
    entries: dict = {}
    for i, row in enumerate(csv.reader(io.StringIO(text))):
        if not row or not any(c.strip() for c in row):
            continue
        key = normalize_id(row[0])
        if i == 0 and key in ("端末ID", "端末ＩＤ"):
            continue
        if key:
            entries[key] = (row[1] if len(row) > 1 else "").strip()
    return entries


_cache_lock = threading.Lock()
_cache: dict = {}


def load(path: Optional[Path] = None) -> Master:
    """マスタを読む。読めなくても例外にせず、`error` に理由を入れて空のマスタを返す（画面を止めない）。"""
    path = path or path_of()
    stamp = _stamp(path)
    with _cache_lock:
        hit = _cache.get(str(path))
    if hit is not None and stamp and hit.stamp == stamp:
        return Master(path, dict(hit.entries), hit.stamp, True)
    master = Master(path)
    source = path if stamp else bundled_path()
    try:
        master.entries = parse(_decode(source.read_bytes()))
    except FileNotFoundError:
        master.entries = {}
    except (OSError, MasterError, csv.Error) as exc:
        master.error = f"{source} を読めませんでした（{exc}）"
    master.exists, master.stamp = bool(stamp), stamp
    if stamp and not master.error:
        with _cache_lock:
            _cache[str(path)] = Master(path, dict(master.entries), stamp, True)
    return master


def validate(rows: list) -> dict:
    """[{id, name}] を確かめて {端末ID: ライン名} にする。だめなら MasterError。"""
    entries: dict = {}
    for n, row in enumerate(rows, start=1):
        key = normalize_id(row.get("id"))
        name = str(row.get("name") or "").strip()
        if not key and not name:
            continue
        if not key:
            raise MasterError(f"{n}行目: 端末ID を入れてください。", "id_empty")
        if not name:
            raise MasterError(f"端末ID {key}: ライン名を入れてください。", "name_empty")
        if len(key) > MAX_ID or "," in key or '"' in key:
            raise MasterError(f"端末ID {key}: {MAX_ID}文字までの英数字にしてください。", "id_format")
        if len(name) > MAX_NAME:
            raise MasterError(f"端末ID {key}: ライン名は{MAX_NAME}文字までにしてください。", "name_long")
        if key in entries:
            raise MasterError(f"端末ID {key} が2つあります。1つにしてください。", "duplicate")
        entries[key] = name
    return entries


def save(rows: list, *, expected_stamp: str, path: Optional[Path] = None) -> Master:
    """保存する。読んだあとでほかの端末が変えていたら MasterError（code="changed"）。"""
    path = path or path_of()
    entries = validate(rows)
    now = _stamp(path)
    if now != (expected_stamp or ""):
        raise MasterError("読んだあとで、ほかの端末が端末IDマスタを変えました。"
                          "「読み直す」で今の中身を見てから、もう一度変えてください。", "changed")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(HEADER)
    writer.writerows(entries.items())
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(buffer.getvalue().encode("utf-8-sig"))
        os.replace(temp, path)
    except OSError as exc:
        try:
            temp.unlink()
        except OSError:
            pass
        raise MasterError(f"{path} に保存できませんでした（{exc.strerror or exc}）。"
                          "Excel で開いたままにしていないか、書き込めるフォルダーかを確かめてください。",
                          "save_failed") from exc
    return load(path)
