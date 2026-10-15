"""詳細30項目（VBA: ALoad.ComboBox1_Change）

VBA は格納シートの `ListIndex + 3` 行目から読んでいた。格納の列は元の列 − 1 なので、
ここでは元の日次ファイルの列番号で書く（対応は docs の表 4.4）。

書式は VBA のとおり:
- 厚は Format(値, "0.000")、巾・丈・外寸・重量は Format(値, "0.0")
- 厚・巾・丈は、結果が "0.000" / "0.0" なら空欄
- それ以外は「そのまま」。決めたこと（Q10）により元の書式で見せる（例 EXケース '00001'）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.models import columns as C
from app.services import formats


@dataclass(frozen=True)
class Field:
    label: str
    control: str      # VBA のコントロール名
    col: int          # 元の日次ファイルの列番号
    style: str = ""   # "" そのまま / "0.0" / "0.000" / "0.0z"・"0.000z"（ゼロは空欄）/ "date"


# 画面の並び（まとまりごと）。項目と書式は VBA の ComboBox1_Change と同じ
GROUPS: list[tuple[str, list[Field]]] = [
    ("記録", [
        Field("時間", "Tim", C.COL_DATE, "date"),
        Field("担当者", "AK", 105),
        Field("端末ID", "PC", 104),
        Field("キャンセル理由", "RYU", 106),
    ]),
    ("ロット・引当", [
        Field("検番", "Ken", C.COL_KENSA),
        Field("引当", "Hik", 29),
        Field("検査法", "KenH", 36),
        Field("引当コード", "Hiko", 38),
    ]),
    ("梱包", [
        Field("梱包NO", "KoNO", 37),
        Field("梱包コード", "Cod", 67),
        Field("数", "SS", 39),
        Field("包み", "SS1", 51),
        Field("重量", "Wei", 56, "0.0"),
        Field("積み合せ", "Tum", 74),
        Field("EXケース", "EXC", 68),
    ]),
    ("風袋", [
        Field("風袋1", "EX1", 69),
        Field("風袋2", "EX2", 70),
        Field("風袋3", "EX3", 71),
    ]),
    ("厚・巾・丈", [
        Field("厚1", "A1", 41, "0.000z"), Field("巾1", "H1", 42, "0.0z"), Field("丈1", "T1", 43, "0.0z"),
        Field("厚2", "A2", 44, "0.000z"), Field("巾2", "H2", 45, "0.0z"), Field("丈2", "T2", 46, "0.0z"),
        Field("厚3", "A3", 47, "0.000z"), Field("巾3", "H3", 48, "0.0z"), Field("丈3", "T3", 49, "0.0z"),
    ]),
    ("梱包外寸", [
        Field("外寸高さ", "GA", 80, "0.0"),
        Field("外寸巾", "GH", 81, "0.0"),
        Field("外寸丈", "GT", 82, "0.0"),
    ]),
]

FIELDS: list[Field] = [f for _group, fields in GROUPS for f in fields]


def show(field: Field, value: Any) -> str:
    style = field.style
    if style == "date":
        return formats.store_date(value)
    if style.endswith("z"):
        pattern = style[:-1]
        return formats.blank_if_zero(formats.vba_format(value, pattern), pattern)
    if style:
        return formats.vba_format(value, style)
    return formats.raw_text(value)


def build(value_of: Callable[[int], Any]) -> list[dict]:
    """`value_of(列番号)` で元の値を引き、まとまりごとの30項目を返す。"""
    return [{"group": group,
             "fields": [{"label": f.label, "control": f.control, "letter": C.letter(f.col),
                         "value": show(f, value_of(f.col))} for f in fields]}
            for group, fields in GROUPS]
