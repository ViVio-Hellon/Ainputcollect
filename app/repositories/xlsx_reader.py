"""標準ライブラリ（zipfile / xml.etree）だけで .xlsx を読む

python-web-tools の `vendor/accdb_converter/xlsx_reader.py` をもとに、このツール向けに直した。

- **ふりがなを混ぜない**: 共有文字列の `<rPh>`（IME で打った日本語セルのふりがな）を連結しない。
  `<si>` 直下の `<t>` と、書式で分かれた `<r>/<t>` だけを拾う
- **シート名で選ぶ**: 「Aインプットログ」だけを読む
- **セルの生の値を保つ**: 文字列は文字列のまま（'00001' や '  2.000' を数値にしない）。
  数値型のセル（レコード番号）だけが int / float になる
- **1行目を見出しにしない**: 行番号・列番号は Excel と同じ1始まりで返す
- 結合セルの範囲も返す（見出しの表示に使う）

数式は再計算しない（キャッシュ値をそのまま読む）。日付型のセルは無い前提で、来ても数値のまま返す。
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_REF = re.compile(r"^([A-Z]+)(\d+)$")


class XlsxError(Exception):
    """xlsx として読めない。メッセージはそのまま画面に出せる形にする。"""


@dataclass
class Sheet:
    name: str
    # 行番号 → その行の値（並びの0番目が A列）。空の行は入らない
    rows: dict[int, list] = field(default_factory=dict)
    # 結合セル (開始行, 開始列, 終了行, 終了列)
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)

    def value(self, row: int, col: int) -> Any:
        values = self.rows.get(row)
        if values is None or col < 1 or col > len(values):
            return None
        return values[col - 1]

    @property
    def max_row(self) -> int:
        return max(self.rows) if self.rows else 0


def split_ref(ref: str) -> tuple[int, int]:
    """'BD56' → (56, 56列目)。"""
    match = _REF.match(ref or "")
    if not match:
        raise ValueError(f"セル番地として読めません: {ref!r}")
    col = 0
    for ch in match.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(match.group(2)), col


def _text_of(container: ET.Element) -> str:
    """`<si>` や `<is>` の文字。ふりがな（rPh）は入れない。"""
    parts = []
    for child in container:
        if child.tag == _NS + "t":
            parts.append(child.text or "")
        elif child.tag == _NS + "r":
            for t in child.findall(_NS + "t"):
                parts.append(t.text or "")
    return "".join(parts)


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    strings: list[str] = []
    with zf.open("xl/sharedStrings.xml") as fp:
        for _event, elem in ET.iterparse(fp, events=("end",)):
            if elem.tag == _NS + "si":
                strings.append(_text_of(elem))
                elem.clear()
    return strings


def sheet_names(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """[(シート名, zip の中のパス)] を workbook.xml の並び順で返す。"""
    try:
        with zf.open("xl/_rels/workbook.xml.rels") as fp:
            rels = ET.parse(fp).getroot()
        with zf.open("xl/workbook.xml") as fp:
            book = ET.parse(fp).getroot()
    except KeyError as exc:
        raise XlsxError(f"xlsx の中身が足りません（{exc}）") from exc
    targets = {}
    for rel in rels.findall(_NS_PKG_REL + "Relationship"):
        target = rel.get("Target") or ""
        if target.startswith("/"):
            target = target.lstrip("/")
        elif not target.startswith("xl/"):
            target = "xl/" + target
        targets[rel.get("Id")] = target.replace("xl/worksheets/../", "xl/")
    found = []
    sheets = book.find(_NS + "sheets")
    for sheet in (sheets if sheets is not None else []):
        path = targets.get(sheet.get(_NS_REL + "id"))
        if path and path in zf.namelist():
            found.append((sheet.get("name") or "", path))
    return found


def _cell_value(cell: ET.Element, strings: list[str]) -> Any:
    kind = cell.get("t")
    if kind == "inlineStr":
        inline = cell.find(_NS + "is")
        return _text_of(inline) if inline is not None else None
    v = cell.find(_NS + "v")
    if v is None or v.text is None:
        return None
    raw = v.text
    if kind == "s":
        try:
            return strings[int(raw)]
        except (ValueError, IndexError):
            return raw
    if kind in ("str", "e", "d"):
        return raw
    if kind == "b":
        return raw not in ("0", "", "false", "FALSE")
    try:
        number = float(raw)
    except ValueError:
        return raw
    return int(number) if number.is_integer() and abs(number) < 2 ** 53 else number


def _read_sheet(zf: zipfile.ZipFile, name: str, part: str, strings: list[str]) -> Sheet:
    sheet = Sheet(name=name)
    with zf.open(part) as fp:
        for _event, elem in ET.iterparse(fp, events=("end",)):
            if elem.tag == _NS + "row":
                values: list = []
                row_no = int(elem.get("r") or 0)
                for cell in elem.findall(_NS + "c"):
                    ref = cell.get("r")
                    if ref:
                        row_no, col = split_ref(ref)
                    else:
                        col = len(values) + 1
                    while len(values) < col - 1:
                        values.append(None)
                    values.append(_cell_value(cell, strings))
                if row_no and any(v is not None for v in values):
                    sheet.rows[row_no] = values
                elem.clear()
            elif elem.tag == _NS + "mergeCell":
                ref = elem.get("ref") or ""
                if ":" in ref:
                    (r1, c1), (r2, c2) = (split_ref(x) for x in ref.split(":", 1))
                    sheet.merges.append((r1, c1, r2, c2))
    return sheet


def read_sheet(source: Union[str, Path, bytes], sheet_name: str) -> Optional[Sheet]:
    """1枚のシートを読む。そのシートが無ければ None（VBA の SheetExists = False と同じ扱い）。

    `source` はファイルのパスか、読み込んだ中身（bytes）。
    """
    try:
        handle = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
        with zipfile.ZipFile(handle) as zf:
            if "xl/workbook.xml" not in zf.namelist():
                raise XlsxError("xlsx として読めません（xl/workbook.xml がありません）")
            for name, part in sheet_names(zf):
                if name == sheet_name:
                    return _read_sheet(zf, name, part, _shared_strings(zf))
            return None
    except zipfile.BadZipFile as exc:
        raise XlsxError(f"xlsx として読めません（書き込み途中か、壊れています）: {exc}") from exc
    except ET.ParseError as exc:
        raise XlsxError(f"xlsx の中身を読めません: {exc}") from exc
