"""値の見せ方（VBA の Format・時間変換と同じ結果を出す）

**決めたこと（Q10）: 画面の値は元の書式に合わせる。** VBA ではセルに書き込んだ時点で
Excel が '00001' を 1、'1250.00' を 1250 に変えていたが、ここでは元の文字のまま見せる
（固定長の詰め物の空白だけを取る）。

ただし、VBA のコードが**明示的に**書式を付けていたところ（詳細30項目の Format、
時間変換）は、そのまま再現する。
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_NUMBER = re.compile(r"^\s*[-+]?(\d+\.?\d*|\.\d+)\s*$")


def raw_text(value: Any) -> str:
    """元の値を文字にする（固定長の空白は取る）。None は空文字。"""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def vba_format(value: Any, pattern: str) -> str:
    """VBA の `Format(値, "0.0")` / `Format(値, "0.000")` と同じ結果。

    - 数値として読めれば、その桁で四捨五入する（0.5 は切り上げ。Format の丸め方）
    - 数値として読めない値（空白だけなど）は、そのまま返す（Format の動き）。見せるときに空白は取る
    """
    if value is None:
        return ""
    text = str(value)
    if not _NUMBER.match(text):
        return text.strip()
    digits = len(pattern.split(".", 1)[1]) if "." in pattern else 0
    try:
        number = Decimal(text.strip())
    except InvalidOperation:
        return text.strip()
    quantum = Decimal(1).scaleb(-digits)
    result = number.quantize(quantum, rounding=ROUND_HALF_UP)
    if result == 0:
        result = abs(result)  # "-0.0" にしない
    return format(result, "f")


def blank_if_zero(text: str, pattern: str) -> str:
    """厚・巾・丈は、Format の結果が "0.000" / "0.0" なら空欄にする（VBA の If 文）。"""
    return "" if text == vba_format(0, pattern) else text


def _digits(value: Any) -> str:
    """数字だけでできていれば、その数字。でなければ空文字。"""
    text = raw_text(value)
    return text if text.isdigit() else ""


def store_date(value: Any) -> str:
    """格納の年月日（VBA 時間変換）: '0240630' → '2024/06/30'。

    VBA は Format(値, "000000") で6桁にしてから "20" を前に付ける。
    "000000" のときと数字でないときは、元の値のまま。
    """
    digits = _digits(value)
    if not digits:
        return raw_text(value)
    six = f"{int(digits):06d}"[-6:]
    if six == "000000":
        return raw_text(value)
    return f"20{six[0:2]}/{six[2:4]}/{six[4:6]}"


def store_time(value: Any) -> str:
    """格納の時分秒（VBA 時間変換）: '0070605' → '07:06:05'。"""
    digits = _digits(value)
    if not digits:
        return raw_text(value)
    six = f"{int(digits):06d}"[-6:]
    if six == "000000":
        return raw_text(value)
    return f"{six[0:2]}:{six[2:4]}:{six[4:6]}"


def history_date(value: Any) -> str:
    """ロット履歴（摘出）の年月日: '0240630' → '2024.06.30'。続き行（空白）は空欄（Q2）。"""
    digits = _digits(value)
    if not digits:
        return ""
    six = f"{int(digits):06d}"[-6:]
    return f"20{six[0:2]}.{six[2:4]}.{six[4:6]}"


def history_time(value: Any) -> str:
    """ロット履歴（摘出）の時分秒: '0000350' → '00:03:50'。

    VBA は 00時台（数値にすると4桁以下）を変換していなかった（Q2 で直すと決めた）。
    続き行（空白）は空欄。
    """
    digits = _digits(value)
    if not digits:
        return ""
    six = f"{int(digits):06d}"[-6:]
    return f"{six[0:2]}:{six[2:4]}:{six[4:6]}"


def sort_number(value: Any) -> int:
    """並べ替え用の数（VBA 日時比較: 数値として読めれば CLng、読めなければ 0）。"""
    text = raw_text(value)
    try:
        return int(Decimal(text)) if text and _NUMBER.match(text) else 0
    except InvalidOperation:
        return 0
