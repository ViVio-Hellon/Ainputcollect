"""試験用の「Aインプット履歴一覧_YYYYMMDD.xlsx」を標準ライブラリだけで作る

実データには担当者名が入るのでリポジトリに置けない。ここで同じ形（109列・3段の見出し・
固定長の文字列・続き行・データなしの日）のファイルを作って試験に使う。
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

from app.models import columns as C

SHEET = "Aインプットログ"


def _col_letter(col: int) -> str:
    return C.letter(col)


def blank_row() -> list:
    """続き行・未使用の列は固定長の空白（実データと同じく空白の文字列）。"""
    return ["   "] * (C.TOTAL_COLUMNS - 1) + [None]


def record(record_no: int, *, kubun: str = "ﾄｳﾛｸ ", lot: str = "L5250B0", kensa: str = "N460729",
           date: str = "0240630", time: str = "0070605", seq: str = "  1", **cols: str) -> list:
    """親行（登録・キャンセル）。`cols` は {列記号: 値}（例 AO="  1.961"）。"""
    row = blank_row()
    row[C.COL_SEQ - 1] = seq
    row[C.COL_KUBUN - 1] = kubun
    row[C.COL_LOT - 1] = lot
    row[C.COL_KENSA - 1] = kensa
    row[C.COL_DATE - 1] = date
    row[C.COL_TIME - 1] = time
    row[C.COL_RECORD - 1] = record_no
    _apply(row, cols)
    return row


def continuation(record_no: int, **cols: str) -> list:
    """続き行（同じロットの2梱包目以降）。"""
    row = blank_row()
    row[C.COL_SEQ - 1] = "   "
    row[C.COL_KUBUN - 1] = "     "
    row[C.COL_LOT - 1] = C.CONTINUATION_LOT
    row[C.COL_KENSA - 1] = "       "
    row[C.COL_DATE - 1] = "       "
    row[C.COL_TIME - 1] = "       "
    row[C.COL_RECORD - 1] = record_no
    _apply(row, cols)
    return row


def x_row(record_no: int = 9) -> list:
    """データなしの日（6行目の全列が X）。"""
    return ["X"] * (C.TOTAL_COLUMNS - 1) + [record_no]


def _apply(row: list, cols: dict) -> None:
    letters = {C.letter(c): c for c in range(1, C.TOTAL_COLUMNS + 1)}
    for key, value in cols.items():
        row[letters[key] - 1] = value


def sheet_rows(data_rows: list[list], *, created: str = "2024/07/01 07:18:47") -> dict[int, list]:
    rows: dict[int, list] = {
        1: ["Aインプット履歴一覧", None, None, None, None, created],
        3: [None] * 34 + ["梱包情報"] + [None] * 47 + ["不良情報"],
        C.HEADER_TOP_ROW: list(C.REFERENCE_TOP),
        C.HEADER_ROW: list(C.REFERENCE_NAMES),
    }
    for i, values in enumerate(data_rows):
        rows[C.DATA_START_ROW + i] = values
    # 実データと同じく、最後の行の次に AJ列だけ空白1文字の行がある
    tail = [None] * 35 + [" "]
    rows[C.DATA_START_ROW + len(data_rows)] = tail
    return rows


def header_merges() -> list[str]:
    merges = ["A1:E1", "F1:K1", "AI3:CD3", "CE3:CY3"]
    merges += [f"{C.letter(a)}4:{C.letter(b)}4" for a, b in C.REFERENCE_TOP_MERGES]
    return merges


def write_xlsx(path: Path, rows: dict[int, list], *, sheet_name: str = SHEET,
               merges: Optional[list[str]] = None, shared: bool = True,
               phonetic: Optional[dict[str, str]] = None,
               extra_sheets: tuple[str, ...] = ()) -> Path:
    """xlsx を書く。`phonetic` は {文字: ふりがな}（共有文字列に rPh を付ける）。"""
    phonetic = phonetic or {}
    strings: list[str] = []
    index: dict[str, int] = {}

    def cell(ref: str, value) -> str:
        if value is None:
            return ""
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return f'<c r="{ref}"><v>{value}</v></c>'
        text = str(value)
        if shared:
            if text not in index:
                index[text] = len(strings)
                strings.append(text)
            return f'<c r="{ref}" t="s"><v>{index[text]}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'

    body = []
    for row_no in sorted(rows):
        cells = "".join(cell(f"{_col_letter(i + 1)}{row_no}", v) for i, v in enumerate(rows[row_no]))
        body.append(f'<row r="{row_no}">{cells}</row>')
    merge_xml = ""
    merges = header_merges() if merges is None else merges
    if merges:
        merge_xml = f'<mergeCells count="{len(merges)}">' + "".join(
            f'<mergeCell ref="{m}"/>' for m in merges) + "</mergeCells>"
    main_ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sheet_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet {main_ns}>'
                 f'<sheetData>{"".join(body)}</sheetData>{merge_xml}</worksheet>')
    names = list(extra_sheets) + [sheet_name]
    book = ("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
            f'<workbook {main_ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
            + "</sheets></workbook>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                      for i in range(len(names)))
            + f'<Relationship Id="rId{len(names) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>")
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     "</Types>")
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                 "</Relationships>")

    def si(text: str) -> str:
        ruby = phonetic.get(text)
        extra = f'<rPh sb="0" eb="{len(text)}"><t>{escape(ruby)}</t></rPh>' if ruby else ""
        return f'<si><t xml:space="preserve">{escape(text)}</t>{extra}</si>'

    shared_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst {main_ns} count="{len(strings)}" uniqueCount="{len(strings)}">'
                  + "".join(si(s) for s in strings) + "</sst>")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", book)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        empty = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet {main_ns}><sheetData/></worksheet>'
        for i, _name in enumerate(names[:-1]):
            zf.writestr(f"xl/worksheets/sheet{i + 1}.xml", empty)
        zf.writestr(f"xl/worksheets/sheet{len(names)}.xml", sheet_xml)
        zf.writestr("xl/sharedStrings.xml", shared_xml)
    return path


def write_day(folder: Path, yyyymmdd: str, data_rows: list[list], *, created: str = "", **kwargs) -> Path:
    rows = sheet_rows(data_rows, created=created) if created else sheet_rows(data_rows)
    return write_xlsx(Path(folder) / f"Aインプット履歴一覧_{yyyymmdd}.xlsx", rows, **kwargs)
