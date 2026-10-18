"""集約（VBA: 集約 ＋ 取込みコピー ＋ シート削除）

期間（開始日〜終了日。カレンダーで選ぶ）を受け取り、ファイル名の日付がその期間に入る日次ファイルから
「Aインプットログ」を読んで、日ごとに並べる。年月6桁（その月の全部）も受ける。

VBA との違い（決めたこと）:
- **AllReports.xlsx は作らない（Q5）。** 共有サーバー上でファイルを消して作り直さないので、
  複数のPCが同時に取り込んでも消し合わない。日次ファイルは読むだけ
- **年月の入力をやめたら、何もしない（Q3）。** VBA は前回の AllReports.xlsx を取り込んでいた
- 年月は「数字6桁・月は01〜12」で確かめる（VBA は6文字かつ IsNumeric。通らない値は
  どちらにしても該当ファイルなしになるので、結果は変わらない）
- **期間で選べる（VER2.2.0）。** VBA は年月6桁＝1か月分しか選べなかった。月の途中から・
  月をまたいでも選べる。長すぎると読むのに時間とメモリがかかるので、最長 MAX_DAYS 日まで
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

import calendar
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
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
_DAY = re.compile(r"^([0-9]{4})[/\-.年]?([0-9]{1,2})[/\-.月]?([0-9]{1,2})日?$")

MAX_DAYS = 62          # 一度に取り込める日数（2か月ぶん）


def validate_month(text: object) -> str:
    """年月6桁（例 202401）を確かめる。だめなら CollectError。"""
    value = str(text or "").strip().translate(_FULLWIDTH_DIGITS)
    if not value:
        raise CollectError("年月を入力してください（例: 202401）。", "month_empty")
    if not _MONTH.match(value) or not (1 <= int(value[4:]) <= 12):
        raise CollectError("入力形式が正しくありません。6桁の数字（例: 202401）を入力してください。",
                           "month_format")
    return value


@dataclass(frozen=True)
class Span:
    """取り込む期間（ファイル名の日付。両端を含む）。"""

    start: date
    end: date

    @classmethod
    def month(cls, yyyymm: str) -> "Span":
        year, month = int(yyyymm[:4]), int(yyyymm[4:])
        return cls(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def is_month(self) -> bool:
        """ちょうど1か月の全部（1日〜月末）か。"""
        return (self.start.day == 1 and (self.start.year, self.start.month) == (self.end.year, self.end.month)
                and self.end.day == calendar.monthrange(self.end.year, self.end.month)[1])

    @property
    def label(self) -> str:
        """画面・印刷に出す名前（2024年07月分 / 2024/07/01〜2024/07/15 / 2024/07/01）。"""
        if self.is_month:
            return f"{self.start:%Y}年{self.start:%m}月分"
        if self.start == self.end:
            return f"{self.start:%Y/%m/%d}"
        return f"{self.start:%Y/%m/%d}〜{self.end:%Y/%m/%d}"

    @property
    def key(self) -> str:
        """ファイル名に付ける印（202407 / 20240701-20240715 / 20240701）。"""
        if self.is_month:
            return f"{self.start:%Y%m}"
        if self.start == self.end:
            return f"{self.start:%Y%m%d}"
        return f"{self.start:%Y%m%d}-{self.end:%Y%m%d}"

    def pattern(self, prefix: str) -> str:
        """どのファイルを探したか（断りの文に出す）。"""
        if self.start == self.end:
            return f"{prefix}{self.start:%Y%m%d}*.xlsx"
        return f"{prefix}{self.start:%Y%m%d}*.xlsx 〜 {prefix}{self.end:%Y%m%d}*.xlsx"


def parse_day(text: object) -> Optional[date]:
    """日付の文字（2024/07/01・2024-07-01・20240701・２０２４年７月１日）を日付にする。だめなら None。"""
    value = str(text or "").strip().translate(_FULLWIDTH_DIGITS).replace("／", "/").replace("－", "-")
    value = value.replace(" ", "")
    found = _DAY.match(value)
    if not found:
        return None
    try:
        return date(int(found.group(1)), int(found.group(2)), int(found.group(3)))
    except ValueError:
        return None


def validate_span(start_text: object, end_text: object) -> Span:
    """開始日・終了日を確かめる。だめなら CollectError。"""
    names = (("開始日", start_text, "start"), ("終了日", end_text, "end"))
    days = []
    for name, text, code in names:
        if not str(text or "").strip():
            raise CollectError(f"{name}を選んでください（カレンダーのボタンで選べます）。", f"{code}_empty")
        day = parse_day(text)
        if day is None:
            raise CollectError(f"{name}の形が正しくありません。カレンダーで選ぶか、2024/07/01 の形で入れてください。",
                               f"{code}_format")
        days.append(day)
    start, end = days
    if start > end:
        raise CollectError(f"開始日（{start:%Y/%m/%d}）が終了日（{end:%Y/%m/%d}）より後になっています。",
                           "span_order")
    span = Span(start, end)
    if span.days > MAX_DAYS:
        raise CollectError(f"期間が長すぎます（{span.days}日）。一度に取り込めるのは {MAX_DAYS}日までです。"
                           f"\n{start:%Y/%m/%d} からなら {start + timedelta(days=MAX_DAYS - 1):%Y/%m/%d} までにしてください。",
                           "span_too_long")
    return span


def to_span(value: object, end: object = None) -> Span:
    """Span・年月6桁・(開始日, 終了日) のどれでも Span にする。"""
    if isinstance(value, Span):
        return value
    if end is None:
        return Span.month(validate_month(value))
    return validate_span(value, end)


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
    span: Span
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


def run(span: object, progress: Optional[Progress] = None, *,
        settings: Optional[config.Settings] = None,
        sleep: Callable[[float], None] = time.sleep) -> CollectResult:
    """期間（Span か年月6桁）の日次ファイルを読む。止めるときは CollectError。"""
    progress = progress or (lambda *_a, **_k: None)
    span = to_span(span)
    settings = settings or config.load()
    folder = settings.source_dir
    progress(2, "元フォルダを確かめています")
    if not folder.is_dir():
        raise CollectError(f"ソースフォルダが見つかりません。\n{folder}", "source_missing")
    try:
        paths = source_files.list_period_files(folder, settings.file_prefix, span.start, span.end)
    except OSError as exc:
        raise CollectError(f"ソースフォルダを読めません（{exc}）。\n{folder}", "source_unreadable") from exc
    if not paths:
        raise CollectError(f"指定された期間（{span.label}）のファイルが見つかりません。\n"
                           f"{folder}\\{span.pattern(settings.file_prefix)}", "no_files")

    result = CollectResult(span=span, source_dir=str(folder))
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
        paths = source_files.list_period_files(folder, settings.file_prefix, result.span.start, result.span.end)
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
