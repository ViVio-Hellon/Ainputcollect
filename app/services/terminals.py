"""端末IDごとに分ける（VER2.3.0。VBA には無い）

端末ID は日次ファイルの CZ列（104列。`ID`・`I6`・`HH` などの2文字）。

- **続き行（2梱包目以降）は端末ID が空白**なので、すぐ上の登録・キャンセルの行の端末ID とみなす
  （同じ日次ファイルの中で。ロット履歴の「登録ごと」と同じまとまり）
- 端末ID が空白の登録の行は「（空白）」という端末として数える
- `X` の行（データなしの日の印）は数えない
- 絞り込みの値 `""` は「全部の端末」
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from app.models import columns as C
from app.services import formats
from app.services.collect import CollectResult, DaySheet

ALL = ""                 # 絞り込みなし
BLANK = "（空白）"        # 端末ID が空白の登録


def key_of(value) -> str:
    """セルの値 → 端末ID（前後の空白を除く。空なら「（空白）」）。"""
    text = formats.raw_text(value).strip()
    return text or BLANK


def matches(terminal: str, wanted: str) -> bool:
    return not wanted or terminal == wanted


def label(terminal: str, line: str = "") -> str:
    """「端末 I6（L-1）」。ライン名は端末IDマスタから（無ければ端末IDだけ）。"""
    if not terminal:
        return "全部の端末"
    return f"端末 {terminal}（{line}）" if line else f"端末 {terminal}"


def display(terminal: str, line: str = "") -> str:
    """一覧に出す名前: ライン名（マスタに無ければ端末IDのまま）。"""
    return line or terminal


def day_rows(day: DaySheet) -> Iterator[tuple[int, str, bool]]:
    """(行, 端末ID, 続き行か)。続き行は上の行の端末ID。X の行・端末の分からない続き行は出さない。"""
    current = ""
    for row in day.rows():
        lot = day.value(row, C.COL_LOT)
        if C.is_blank_lot(lot):
            if current:
                yield row, current, True
            continue
        if formats.raw_text(day.value(row, C.COL_KUBUN)).strip() in ("X", ""):
            current = ""
            continue
        current = key_of(day.value(row, C.COL_TERMINAL))
        yield row, current, False


@dataclass
class TerminalSummary:
    terminal: str
    registrations: int = 0       # 区分 ﾄｳﾛｸ の行
    continuations: int = 0       # 続き行（2梱包目以降）
    cancels: int = 0             # 区分 ｷｬﾝｾﾙ の行
    reasoned: int = 0            # 理由付き登録
    days: int = 0                # 記録のあった日次ファイルの数
    first_at: str = ""
    last_at: str = ""
    line: str = ""               # 端末IDマスタのライン名（無ければ空）

    @property
    def name(self) -> str:
        return display(self.terminal, self.line)

    @property
    def rows(self) -> int:
        return self.registrations + self.continuations + self.cancels

    def to_json(self) -> dict:
        return {"terminal": self.terminal, "line": self.line, "name": self.name,
                "registrations": self.registrations,
                "continuations": self.continuations, "cancels": self.cancels, "reasoned": self.reasoned,
                "days": self.days, "first_at": self.first_at, "last_at": self.last_at, "rows": self.rows}


def _stamp(day: DaySheet, row: int) -> str:
    date_text = formats.store_date(day.value(row, C.COL_DATE))
    time_text = formats.store_time(day.value(row, C.COL_TIME))
    if "/" not in date_text or ":" not in time_text:
        return ""
    return f"{date_text} {time_text}"


def summarize(result: CollectResult, cancel_text: str, register_text: str = "ﾄｳﾛｸ") -> list[TerminalSummary]:
    """端末IDごとの件数。並びは端末ID の順（「（空白）」は最後）。"""
    found: dict[str, TerminalSummary] = {}
    for day in result.days:
        if day.sheet is None:
            continue
        seen_today: set[str] = set()
        for row, terminal, continued in day_rows(day):
            item = found.setdefault(terminal, TerminalSummary(terminal))
            if terminal not in seen_today:
                seen_today.add(terminal)
                item.days += 1
            if continued:
                item.continuations += 1
                continue
            kubun = day.value(row, C.COL_KUBUN)
            if formats.raw_text(kubun).strip() == register_text:
                item.registrations += 1
                if formats.raw_text(day.value(row, C.COL_REASON)).strip():
                    item.reasoned += 1
            if kubun == cancel_text:
                item.cancels += 1
            stamp = _stamp(day, row)
            if stamp:
                item.first_at = min(item.first_at, stamp) if item.first_at else stamp
                item.last_at = max(item.last_at, stamp)
    return sorted(found.values(), key=lambda t: (t.terminal == BLANK, t.terminal))
