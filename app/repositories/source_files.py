"""共有フォルダーの日次ファイルを、読むだけで扱う

- 対象は `<file_prefix><年月6桁>*.xlsx`（VBA の Dir と同じ）。並びはファイル名順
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


def list_month_files(folder: Path, prefix: str, yyyymm: str) -> list[Path]:
    """その年月のファイルを、ファイル名順に返す。"""
    head = f"{prefix}{yyyymm}".casefold()
    found = []
    with os.scandir(folder) as entries:
        for entry in entries:
            name = entry.name
            if name.startswith("~$"):
                continue
            if not name.casefold().startswith(head) or not name.casefold().endswith(".xlsx"):
                continue
            if entry.is_file():
                found.append(Path(entry.path))
    return sorted(found, key=lambda p: p.name)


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
    """月を替えたら、前の月の分を覚えておかない。"""
    _cache.forget_except({str(p) for p in keep})
