"""キャンセル一覧（VBA: 全シート処理 ＋ 時間変換 ＋ 格納シート）

- 日次ファイルの順に、6行目〜DE列の最終行で、**B列が ｷｬﾝｾﾙ と一致する行**を集める
- 写すのは B〜DD列（2〜108列 = 格納の A〜DC列）。見出しは最初のファイルの4〜5行目
- 年月日 → 2024/06/30、時分秒 → 07:06:05（VBA の時間変換）
- ほかの値は元の書式のまま（Q10）
- 1行ごとに詳細30項目を付ける（VBA: コンボで選んだときに表示していたもの）

VBA のコンボは格納の2列目（ロットNO）の一覧で、同じロットが2回キャンセルされると2つ並ぶ。
ここでも行ごとに選べる（どの行かは日付と時刻で分かる）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.models import columns as C
from app.services import detail, formats, headers
from app.services.collect import CollectResult

STORE_COLUMNS = list(range(C.STORE_FIRST, C.STORE_LAST + 1))   # 107列


def cell_text(col: int, value) -> str:
    if col == C.COL_DATE:
        return formats.store_date(value)
    if col == C.COL_TIME:
        return formats.store_time(value)
    return formats.raw_text(value)


@dataclass
class CancelRow:
    index: int
    sheet_name: str
    file_name: str
    row_no: int
    lot: str
    values: list[str]
    detail: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"index": self.index, "sheet": self.sheet_name, "file": self.file_name,
                "row": self.row_no, "lot": self.lot, "values": self.values,
                "date": self.values[STORE_COLUMNS.index(C.COL_DATE)],
                "time": self.values[STORE_COLUMNS.index(C.COL_TIME)],
                "detail": self.detail}


@dataclass
class CancelList:
    header: headers.Header
    rows: list[CancelRow]

    def lots(self) -> list[str]:
        """コンボの一覧（VBA: 格納2列目。空のものは入れない）。重なりは1つにまとめる。"""
        seen: list[str] = []
        for row in self.rows:
            if row.lot and row.lot not in seen:
                seen.append(row.lot)
        return seen

    def to_json(self) -> dict:
        return {"header": self.header.to_json(), "rows": [r.to_json() for r in self.rows],
                "lots": self.lots(), "count": len(self.rows)}


def extract(result: CollectResult, cancel_text: str) -> CancelList:
    first = result.header_sheet()
    header = headers.build(first.sheet if first else None, STORE_COLUMNS)
    rows: list[CancelRow] = []
    for day in result.days:
        if day.sheet is None:
            continue
        for row_no in day.rows():
            if day.value(row_no, C.COL_KUBUN) != cancel_text:
                continue

            def value_of(col: int, _row=row_no, _day=day):
                return _day.value(_row, col)

            rows.append(CancelRow(
                index=len(rows), sheet_name=day.sheet_name, file_name=day.file_name,
                row_no=row_no, lot=formats.raw_text(value_of(C.COL_LOT)),
                values=[cell_text(col, value_of(col)) for col in STORE_COLUMNS],
                detail=detail.build(value_of)))
    return CancelList(header=header, rows=rows)
