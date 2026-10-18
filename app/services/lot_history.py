"""ロット履歴（VBA: 摘出）

指定したロットNOを、取り込んだ全部の日次ファイルの C列から探し、見つかった行と、
その下に続く「C列が空白7文字」の行（同じロットの2梱包目以降）をまとめて並べる。

VBA と同じにしたこと:
- C列を**セル全体の一致**で探す（Find の LookAt:=xlWhole）。大文字小文字は区別しない
- 探す範囲は 6行目〜DE列の最終行
- 続き行は「C列 = 空白7文字」が続くあいだ
- 見せる列は A〜D と AB〜DD の85列（VBA は E〜AA を削除していた）
- 年月日は 2024.06.30、時分秒は 07:06:05 の形

決めて変えたこと:
- **並べ替え（Q1）**: VBA はコメントでは「年月日・時分秒の新しい順」だが、実際には
  不良 BOX:1 の枚数・高さ（84・85列）で並べていた。ここでは**登録ごと（親行＋続き行）に、
  親行の年月日・時分秒の新しい順**に並べる。同じ日時のものは見つけた順のまま。
  続き行は親行のすぐ下から動かさない（VBA の交換ソートは親行を続き行の後ろへ回すことがあった）
- **時刻（Q2）**: 00時台も 00:03:50 と見せる（VBA は 350 のままだった）。続き行の年月日・時分秒は空欄
  （VBA は「20  .  .  」「  :  :  」になっていた）
- **空の検索語（Q11）**: 探さずに「ロットNOを入力してください」と返す
- 先頭の列（A列）の見出しを「SEQ」と出す（VBA は B列から見出しを貼っていたので空欄だった）
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.models import columns as C
from app.services import formats, headers, terminals
from app.services.collect import CollectResult, DaySheet
from app_core.text_input import to_narrow_alnum

HISTORY_COLUMNS = C.extract_columns()   # 85列


class LotError(Exception):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def normalize_keyword(text: object) -> str:
    """入力を半角大文字の英数字に揃える（VBA: KeyPress で 0-9 A-Z 以外を打たせない）。"""
    return to_narrow_alnum(str(text or ""))


@dataclass
class Block:
    """1回の登録（見つかった親行＋続き行）。"""

    day: DaySheet
    start_row: int
    rows: list[int]
    order: int
    date_key: int = 0
    time_key: int = 0
    terminal: str = ""        # 見つかった行（親行）の端末ID


@dataclass
class LotHistory:
    keyword: str
    header: headers.Header
    blocks: list[Block] = field(default_factory=list)

    #: 絞り込んだ端末ID（"" は全部）と、絞る前の登録の数
    terminal: str = ""
    all_blocks: int = 0

    def only(self, terminal: str) -> "LotHistory":
        """その端末IDの登録（親行＋続き行）だけ。"""
        if not terminal:
            return self
        return LotHistory(keyword=self.keyword, header=self.header,
                          blocks=[b for b in self.blocks if b.terminal == terminal],
                          terminal=terminal, all_blocks=len(self.blocks))

    @property
    def row_count(self) -> int:
        return sum(len(b.rows) for b in self.blocks)

    def table(self) -> list[dict]:
        out = []
        for number, block in enumerate(self.blocks, start=1):
            for row_no in block.rows:
                out.append({
                    "block": number, "parent": row_no == block.start_row, "terminal": block.terminal,
                    "sheet": block.day.sheet_name, "file": block.day.file_name, "row": row_no,
                    "values": [cell_text(col, block.day.value(row_no, col)) for col in HISTORY_COLUMNS],
                })
        return out

    def to_json(self) -> dict:
        return {"keyword": self.keyword, "header": self.header.to_json(), "rows": self.table(),
                "blocks": len(self.blocks), "count": self.row_count, "terminal": self.terminal,
                "all_blocks": self.all_blocks if self.terminal else len(self.blocks)}


def cell_text(col: int, value) -> str:
    if col == C.COL_DATE:
        return formats.history_date(value)
    if col == C.COL_TIME:
        return formats.history_time(value)
    return formats.raw_text(value)


def continuation_rows(day: DaySheet, start_row: int) -> list[int]:
    """VBA 空白行カウント: 次の行の C列が空欄のあいだ数える（空欄の行は上の行と同じロット）。"""
    rows = []
    row = start_row + 1
    while row <= day.last_row and C.is_blank_lot(day.value(row, C.COL_LOT)):
        rows.append(row)
        row += 1
    return rows


def search(result: CollectResult, keyword: object) -> LotHistory:
    word = normalize_keyword(keyword)
    if not word:
        raise LotError("ロットNOを入力してください。", "lot_empty")
    first = result.header_sheet()
    history = LotHistory(keyword=word, header=headers.build(first.sheet if first else None,
                                                            HISTORY_COLUMNS))
    order = 0
    for day in result.days:
        if day.sheet is None:
            continue
        for row_no in day.rows():
            value = day.value(row_no, C.COL_LOT)
            if value is None or str(value).upper() != word:
                continue
            block = Block(day=day, start_row=row_no, rows=[row_no] + continuation_rows(day, row_no),
                          order=order,
                          date_key=formats.sort_number(day.value(row_no, C.COL_DATE)),
                          time_key=formats.sort_number(day.value(row_no, C.COL_TIME)),
                          terminal=terminals.key_of(day.value(row_no, C.COL_TERMINAL)))
            history.blocks.append(block)
            order += 1
    # 新しい順。同じ日時は見つけた順（安定な並べ替え）
    history.blocks.sort(key=lambda b: (-b.date_key, -b.time_key, b.order))
    return history
