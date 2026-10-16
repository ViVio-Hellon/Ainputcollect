"""集約（VBA: 集約 ＋ 取込みコピー ＋ シート削除）

年月6桁を受け取り、その月の日次ファイルから「Aインプットログ」を読んで、日ごとに並べる。

VBA との違い（決めたこと）:
- **AllReports.xlsx は作らない（Q5）。** 共有サーバー上でファイルを消して作り直さないので、
  複数のPCが同時に取り込んでも消し合わない。日次ファイルは読むだけ
- **年月の入力をやめたら、何もしない（Q3）。** VBA は前回の AllReports.xlsx を取り込んでいた
- 年月は「数字6桁・月は01〜12」で確かめる（VBA は6文字かつ IsNumeric。通らない値は
  どちらにしても該当ファイルなしになるので、結果は変わらない）
- 読めないファイルがあれば、取込全体を止めてファイル名を出す（Q9。VBA と同じく止める）。
  そのとき、前に取り込んだ月はそのまま残す

同じにしたこと:
- 対象は**ファイル名の日付**で選ぶ（Q4）。202407 = 20240701〜20240731 のファイル
  = 生産日 06/30 07時ごろ 〜 07/30 07時ごろ。実際の期間は画面に出す
- シート名は 6行目の 年月日 & "_" & 時分秒（例 0240630_0070605）。DC6 が X か空なら
  「Aインプットログ」のまま（2枚目からは Excel と同じく (2)、(3)…）
- 「Aインプットログ」シートが無いファイルは飛ばす（VBA の If SheetExists）
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app import config
from app.models import columns as C
from app.repositories import source_files
from app.repositories.source_files import SourceError, Stamp
from app.repositories.xlsx_reader import Sheet
from app.services import formats

Progress = Callable[..., None]


class CollectError(Exception):
    """取込を止める理由。メッセージはそのまま画面に出す。"""

    def __init__(self, message: str, code: str = "collect") -> None:
        super().__init__(message)
        self.code = code


_MONTH = re.compile(r"^[0-9]{6}$")
_FULLWIDTH_DIGITS = {0xFF10 + i: ord("0") + i for i in range(10)}


def validate_month(text: object) -> str:
    """年月6桁（例 202401）を確かめる。だめなら CollectError。"""
    value = str(text or "").strip().translate(_FULLWIDTH_DIGITS)
    if not value:
        raise CollectError("年月を入力してください（例: 202401）。", "month_empty")
    if not _MONTH.match(value) or not (1 <= int(value[4:]) <= 12):
        raise CollectError("入力形式が正しくありません。6桁の数字（例: 202401）を入力してください。",
                           "month_format")
    return value


@dataclass
class DaySheet:
    """日次ファイル1つ（VBA の日別シート1枚）。"""

    file_name: str
    path: str
    stamp: Stamp
    sheet_name: str
    has_sheet: bool
    sheet: Optional[Sheet]
    last_row: int                    # DE列で決めた最終行（データが無ければ 5）
    registrations: int = 0           # 区分 ﾄｳﾛｸ の行
    continuations: int = 0           # 続き行
    cancels: int = 0                 # 区分 ｷｬﾝｾﾙ の行
    reasoned: int = 0                # 区分 ﾄｳﾛｸ で理由が入っている行（理由付き登録）
    first_at: str = ""               # いちばん早い記録（2024/06/30 07:06:05）
    last_at: str = ""

    def rows(self) -> range:
        return range(C.DATA_START_ROW, self.last_row + 1)

    def value(self, row: int, col: int):
        return self.sheet.value(row, col) if self.sheet is not None else None


@dataclass
class CollectResult:
    yyyymm: str
    source_dir: str
    days: list[DaySheet] = field(default_factory=list)
    loaded_at: float = 0.0

    @property
    def files(self) -> int:
        return len(self.days)

    @property
    def period(self) -> tuple[str, str]:
        firsts = [d.first_at for d in self.days if d.first_at]
        lasts = [d.last_at for d in self.days if d.last_at]
        return (min(firsts) if firsts else "", max(lasts) if lasts else "")

    def header_sheet(self) -> Optional[DaySheet]:
        """見出しを写す元（VBA: 除外シート以外の最初のシート）。"""
        for day in self.days:
            if day.sheet is not None:
                return day
        return None


def last_data_row(sheet: Sheet) -> int:
    """DE列（レコード番号）の最終行。VBA: Cells(Rows.Count, 109).End(xlUp).Row"""
    last = 0
    for row_no, values in sheet.rows.items():
        if len(values) >= C.COL_RECORD:
            value = values[C.COL_RECORD - 1]
            if value is not None and value != "" and row_no > last:
                last = row_no
    return max(last, C.HEADER_ROW) if last else C.HEADER_ROW


def _sheet_title(sheet: Sheet, used: dict[str, int], base_name: str) -> str:
    """VBA: If DC6 <> "X" And DC6 <> "" Then ActiveSheet.Name = DC6 & "_" & DD6"""
    dc6 = sheet.value(C.DATA_START_ROW, C.COL_DATE)
    dd6 = sheet.value(C.DATA_START_ROW, C.COL_TIME)
    if dc6 not in ("X", "", None):
        name = f"{dc6}_{'' if dd6 is None else dd6}"
    else:
        name = base_name
    count = used.get(name, 0) + 1
    used[name] = count
    return name if count == 1 else f"{name} ({count})"


def _stamp_text(date_value, time_value) -> str:
    date_text = formats.store_date(date_value)
    time_text = formats.store_time(time_value)
    if "/" not in date_text or ":" not in time_text:
        return ""
    return f"{date_text} {time_text}"


def summarize_day(day: DaySheet, cancel_text: str) -> None:
    times = []
    for row in day.rows():
        kubun = day.value(row, C.COL_KUBUN)
        lot = day.value(row, C.COL_LOT)
        if lot == C.CONTINUATION_LOT:
            day.continuations += 1
        elif formats.raw_text(kubun) == "ﾄｳﾛｸ":
            day.registrations += 1
            if formats.raw_text(day.value(row, C.COL_REASON)).strip():
                day.reasoned += 1
        if kubun == cancel_text:
            day.cancels += 1
        stamp = _stamp_text(day.value(row, C.COL_DATE), day.value(row, C.COL_TIME))
        if stamp:
            times.append(stamp)
    if times:
        day.first_at, day.last_at = min(times), max(times)


def run(yyyymm: str, progress: Optional[Progress] = None, *,
        settings: Optional[config.Settings] = None,
        sleep: Callable[[float], None] = time.sleep) -> CollectResult:
    """その月の日次ファイルを読む。止めるときは CollectError。"""
    progress = progress or (lambda *_a, **_k: None)
    yyyymm = validate_month(yyyymm)
    settings = settings or config.load()
    folder = settings.source_dir
    progress(2, "元フォルダを確かめています")
    if not folder.is_dir():
        raise CollectError(f"ソースフォルダが見つかりません。\n{folder}", "source_missing")
    try:
        paths = source_files.list_month_files(folder, settings.file_prefix, yyyymm)
    except OSError as exc:
        raise CollectError(f"ソースフォルダを読めません（{exc}）。\n{folder}", "source_unreadable") from exc
    if not paths:
        raise CollectError("指定された年月のファイルが見つかりません。\n"
                           f"{folder}\\{settings.file_prefix}{yyyymm}*.xlsx", "no_files")

    result = CollectResult(yyyymm=yyyymm, source_dir=str(folder))
    used_names: dict[str, int] = {}
    total = len(paths)
    for index, path in enumerate(paths, start=1):
        progress(5 + int(90 * (index - 1) / total), f"{index} / {total} 件目を処理しています…")
        try:
            sheet, stamp = source_files.read_day_sheet(path, settings.sheet_name, sleep=sleep)
        except SourceError as exc:
            raise CollectError(f"{exc}\n取込を止めました。前に取り込んだ内容はそのまま残っています。",
                               "file_unreadable") from exc
        title = _sheet_title(sheet, used_names, settings.sheet_name) if sheet else ""
        day = DaySheet(file_name=path.name, path=str(path), stamp=stamp, sheet_name=title,
                       has_sheet=sheet is not None, sheet=sheet,
                       last_row=last_data_row(sheet) if sheet else C.HEADER_ROW)
        if sheet is not None:
            summarize_day(day, settings.cancel_text)
        result.days.append(day)
    source_files.forget_other_files(paths)
    result.loaded_at = time.time()
    progress(100, "取込が終わりました")
    return result


def changed_files(result: CollectResult, settings: Optional[config.Settings] = None) -> list[str]:
    """取り込んだあとで、元フォルダのファイルが増えた・変わった・消えたもの（画面で知らせる）。"""
    settings = settings or config.load()
    folder = Path(result.source_dir)
    try:
        paths = source_files.list_month_files(folder, settings.file_prefix, result.yyyymm)
    except OSError:
        return []
    known = {d.file_name: d.stamp for d in result.days}
    changed = []
    for path in paths:
        stamp = source_files.stamp_of(path)
        if path.name not in known:
            changed.append(f"{path.name}（新しいファイル）")
        elif stamp is not None and stamp != known[path.name]:
            changed.append(f"{path.name}（更新）")
    names = {p.name for p in paths}
    for name in known:
        if name not in names:
            changed.append(f"{name}（見つからない）")
    return changed
