"""2段の見出し（VBA: 4〜5行目をコピーして貼る）

上の段は結合セルを横につなげて見せる（Excel で見ていたのと同じ並び）。
見出しは取り込んだ最初の日次ファイルから読む。読めないときはサンプルと同じ見出しを使う。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.models import columns as C
from app.repositories.xlsx_reader import Sheet
from app.services.formats import raw_text


@dataclass
class Header:
    top: list[dict]       # [{"text": "梱包実績情報", "span": 9}, ...]
    names: list[str]      # 項目名（列ごと）
    letters: list[str]    # 元の列記号（列ごと）

    def to_json(self) -> dict:
        return {"top": self.top, "names": self.names, "letters": self.letters}


def build(sheet: Optional[Sheet], cols: list[int]) -> Header:
    if sheet is not None:
        top_values = [sheet.value(C.HEADER_TOP_ROW, c) for c in range(1, C.TOTAL_COLUMNS + 1)]
        name_values = [sheet.value(C.HEADER_ROW, c) for c in range(1, C.TOTAL_COLUMNS + 1)]
        merges = [(c1, c2) for (r1, c1, r2, c2) in sheet.merges
                  if r1 == C.HEADER_TOP_ROW and r2 == C.HEADER_TOP_ROW]
    else:
        top_values, name_values = C.REFERENCE_TOP, C.REFERENCE_NAMES
        merges = list(C.REFERENCE_TOP_MERGES)
    start_of = {c1: c2 for c1, c2 in merges}
    top: list[dict] = []
    selected = set(cols)
    i = 0
    while i < len(cols):
        col = cols[i]
        span = 1
        if col in start_of:
            end = start_of[col]
            while i + span < len(cols) and cols[i + span] == col + span and col + span <= end \
                    and cols[i + span] in selected:
                span += 1
        top.append({"text": raw_text(top_values[col - 1]), "span": span})
        i += span
    names = [raw_text(name_values[c - 1]) for c in cols]
    return Header(top=top, names=names, letters=[C.letter(c) for c in cols])
