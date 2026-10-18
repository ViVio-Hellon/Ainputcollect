"""共有フォルダーの日次ファイルを、読むだけで扱う

- 対象は `<file_prefix><年月日8桁>*.xlsx` のうち、ファイル名の日付が指定の期間に入るもの
  （VBA の Dir `<file_prefix><年月6桁>*.xlsx` を、月の途中から・月をまたいでも選べるように広げた）。並びはファイル名順
  （共有サーバーの NTFS で Dir が返す順と同じ）。Excel のロックファイル（`~$`）は対象にしない
- **ファイルは中身をまとめて読み込んで、すぐ閉じる。** 開いたままにしない
  （python-web-tools の source_db と同じ考え方。上流が差し替えられなくなるのを防ぐ）
- 読む前後で大きさ・更新日時が変わっていたら、書き込みの途中とみなして読み直す。
  xlsx として読めないときも読み直す（NIS が毎朝 07:13〜07:18 ごろに書くため）。3回だめならあきらめる
- (大きさ, 更新日時) が前と同じなら、前に読んだ結果を使い回す
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from app_core.logging_utils import get_logger

from .xlsx_reader import Sheet, XlsxError, read_sheet

log = get_logger("source_files")

RETRY_WAITS_SEC = (1.0, 2.0, 4.0)


class SourceError(Exception):
    """元ファイルを読めない。メッセージはそのまま画面に出す。"""


@dataclass(frozen=True)
class Stamp:
    size: int
    mtime_ns: int


def stamp_of(path: Path) -> Optional[Stamp]:
    try:
        st = path.stat()
    except OSError:
        return None
    return Stamp(st.st_size, st.st_mtime_ns)


def file_date(name: str, prefix: str) -> Optional[date]:
    """ファイル名の日付（`<prefix>20240701….xlsx` → 2024-07-01）。対象外の名前なら None。"""
    if name.startswith("~$") or not name.casefold().endswith(".xlsx"):
        return None
    if not name.casefold().startswith(prefix.casefold()):
        return None
    digits = name[len(prefix):len(prefix) + 8]
    if len(digits) != 8 or not (digits.isascii() and digits.isdigit()):
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
    except ValueError:
        return None


def list_dated_files(folder: Path, prefix: str) -> list[tuple[date, Path]]:
    """元フォルダの日次ファイルを (ファイル名の日付, パス) で、ファイル名順に返す。"""
    found = []
    with os.scandir(folder) as entries:
        for entry in entries:
            day = file_date(entry.name, prefix)
            if day is not None and entry.is_file():
                found.append((day, Path(entry.path)))
    return sorted(found, key=lambda item: item[1].name)


def list_period_files(folder: Path, prefix: str, start: date, end: date) -> list[Path]:
    """ファイル名の日付が start〜end（両端を含む）のファイルを、ファイル名順に返す。"""
    return [path for day, path in list_dated_files(folder, prefix) if start <= day <= end]


class SheetCache:
    """読んだシートを (パス, 大きさ, 更新日時) で覚えておく。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, tuple[Stamp, Optional[Sheet]]] = {}

    def get(self, path: Path, stamp: Stamp) -> tuple[bool, Optional[Sheet]]:
        with self._lock:
            hit = self._items.get(str(path))
        if hit is not None and hit[0] == stamp:
            return True, hit[1]
        return False, None

    def put(self, path: Path, stamp: Stamp, sheet: Optional[Sheet]) -> None:
        with self._lock:
            self._items[str(path)] = (stamp, sheet)

    def forget_except(self, keep: set[str]) -> None:
        with self._lock:
            for key in list(self._items):
                if key not in keep:
                    del self._items[key]


_cache = SheetCache()


def read_day_sheet(path: Path, sheet_name: str, *,
                   sleep: Callable[[float], None] = time.sleep,
                   cache: Optional[SheetCache] = None) -> tuple[Optional[Sheet], Stamp]:
    """日次ファイルから1枚読む。シートが無ければ (None, stamp)。読めなければ SourceError。"""
    cache = cache or _cache
    last_error = ""
    for attempt, wait in enumerate((0.0,) + RETRY_WAITS_SEC):
        if wait:
            sleep(wait)
        before = stamp_of(path)
        if before is None:
            last_error = "ファイルが見つかりません"
            continue
        hit, sheet = cache.get(path, before)
        if hit:
            return sheet, before
        try:
            data = path.read_bytes()
        except OSError as exc:
            last_error = f"開けません（{exc.strerror or exc}）"
            continue
        after = stamp_of(path)
        if after != before or len(data) != before.size:
            last_error = "読んでいる間に書き換わりました（作成の途中かもしれません）"
            log.info("%s が読んでいる間に変わりました（%d回目）", path.name, attempt + 1)
            continue
        try:
            sheet = read_sheet(data, sheet_name)
        except XlsxError as exc:
            last_error = str(exc)
            log.info("%s を xlsx として読めませんでした（%d回目）: %s", path.name, attempt + 1, exc)
            continue
        cache.put(path, before, sheet)
        return sheet, before
    raise SourceError(f"{path.name} を読めませんでした: {last_error}（{len(RETRY_WAITS_SEC) + 1}回試しました）")


def forget_other_files(keep: list[Path]) -> None:
    """期間を替えたら、前の期間の分を覚えておかない。"""
    _cache.forget_except({str(p) for p in keep})
