"""いまの Python 版の答えを「見本」として書き出す（Rust 移行 手順3。使い終わったら Python と一緒に取り除く）

    python tests/golden/make_golden.py <出力先>

作り物のデータだけを使う。出力先:
    fixtures/<場面>/*.xlsx      日次ファイル
    cases.json                  [{call, args, result | refused}]（関数・一覧の答え）
    files/<場面>/*              CSV と印刷の紙（全文）
日時（書き出した時刻・印刷の時刻）は 0 に置き換える。
"""
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = Path(sys.argv[1]).resolve()
TMP = Path(tempfile.mkdtemp())
os.environ.update({"AINPUT_LOCAL_DIR": str(TMP / "local"), "AINPUT_EXPORT_DIR": str(TMP / "export"),
                   "AINPUT_MASTER_DIR": str(TMP / "master"), "AINPUT_SHARED_DIR": str(TMP / "shared"),
                   "AINPUT_LOG_DIR": str(TMP / "logs"), "AINPUT_QUIET": "1", "COMPUTERNAME": "PC-TEST"})
sys.dont_write_bytecode = True

from app import actions, config                                             # noqa: E402
import app as app_pkg                                                       # noqa: E402
from app.models import columns as C                                         # noqa: E402
from app.repositories import csv_store, source_files, xlsx_reader           # noqa: E402
from app.services import (cancels, collect, detail, formats, lot_history, places, printing,  # noqa: E402
                          state, terminal_master, terminals)
from app_core import event_log, event_rules as rule, ops, text_input, user_settings  # noqa: E402
from desktop import calendar_picker, tab_import, widgets                    # noqa: E402
from tests import _xlsx_factory as F                                        # noqa: E402
from tests._month import make_month, make_real_pattern                      # noqa: E402
from tests.test_terminals import make_terminals                             # noqa: E402
from tools import compare_with_vba as cmp                                   # noqa: E402

CASES = []
FILES = OUT / "files"
FIX = OUT / "fixtures"
for folder in (FILES, FIX):
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)


def add(call, args, fn):
    try:
        CASES.append({"call": call, "args": args, "result": fn()})
    except (ops.Refused, collect.CollectError, lot_history.LotError, terminal_master.MasterError) as exc:
        CASES.append({"call": call, "args": args, "refused": str(exc), "code": exc.code,
                      "field": getattr(exc, "field", "")})


def typed(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return {"b": v}
    if isinstance(v, int):
        return {"i": str(v)}
    if isinstance(v, float):
        return {"f": repr(v)}
    return {"s": v}


def untyped(v):
    return v


# ---------------------------------------------------------------- 値の見せ方
VALUES = [None, "", "   ", "00001", "  1.961", "1249.5", "   0.0", "-0.04", "+1.5", "0.0005", "0.00049", "2.5", "1.005",
          ".5", "5.", "-.05", "1e5", "abc", "ﾄｳﾛｸ ", "0240630", "0070605", "0000350", "000000", "0000000", "240630",
          "X", "　全角　", "１２３", "12345678901234567890", "0.0", "99999.95", "-1.25", "1,234", "3 4", "\t7\t", "0.05",
          0, 1, 350, 240630, 70605, -5, 0.5, 1.25, 2.0, 1e16, 1e-5, 123456.789, 1e22, True, False]
for v in VALUES:
    t = typed(v)
    add("raw_text", [t], lambda: formats.raw_text(v))
    for p in ("0.0", "0.000", "0"):
        add("vba_format", [t, p], lambda: formats.vba_format(v, p))
        add("blank_if_zero", [t, p], lambda: formats.blank_if_zero(formats.vba_format(v, p), p))
    for name in ("store_date", "store_time", "history_date", "history_time"):
        add(name, [t], lambda: getattr(formats, name)(v))
    add("sort_number", [t], lambda: str(formats.sort_number(v)))
    add("is_blank_lot", [t], lambda: C.is_blank_lot(v))
    add("terminal_key", [t], lambda: terminals.key_of(v))
for text in ("ｒ４０８５ｑ０", "r-4085 q0", "", "あいう", "a000001", "Ｉ６", " x1 ", "x×X", "ﾛｯﾄ1"):
    add("to_narrow_alnum", [text], lambda: text_input.to_narrow_alnum(text))
    add("normalize_id", [text], lambda: terminal_master.normalize_id(text))
    add("to_digits", [text], lambda: tab_import.to_digits(text))
DATES = ["2024/07/01", "2024-7-1", "20240701", "２０２４年７月１日", "2024.07.01", "2024/2/30", "", "2024", "202407",
         "2024/07", "2024/0701", " 2024 / 07 / 01 ", "2024／07／01", "2024－07－01", "24/07/01", "2024年7月1", "abc",
         "2024/13/01", "0000/01/01", "2024011", "202411"]
for text in DATES:
    add("parse_day", [text], lambda: (lambda d: d.isoformat() if d else None)(collect.parse_day(text)))
    add("validate_month", [text], lambda: collect.validate_month(text))
for a, b in (("2024/07/01", "2024/07/31"), ("2024/07/02", "2024/07/02"), ("2024/07/02", "2024/08/01"), ("", "2024/07/01"),
             ("2024/07/01", ""), ("x", "2024/07/01"), ("2024/07/01", "x"), ("2024/08/01", "2024/07/01"),
             ("2024/07/01", "2024/08/31"), ("2024/07/01", "2024/09/01"), ("2024/02/01", "2024/02/29"), ("202407", None),
             ("202402", None), ("2024", None), ("", None)):
    def span():
        s = collect.to_span(a, b)
        return {"start": s.start.isoformat(), "end": s.end.isoformat(), "days": s.days, "label": s.label, "key": s.key,
                "pattern": s.pattern("頭_"), "is_month": s.is_month}
    add("span", [a, b], span)
P = "Aインプット履歴一覧_"
for name in (P + "20240701.xlsx", P + "20240701_x.XLSX", "~$" + P + "20240701.xlsx", P + "20240732.xlsx", P + "2024.xlsx",
             "aインプット履歴一覧_20240701.xlsx", P + "２０２４０７０１.xlsx", P + "20240701.xls", "ほか_20240701.xlsx"):
    add("file_date", [name, P], lambda: (lambda d: d.isoformat() if d else None)(source_files.file_date(name, P)))
for col in (1, 26, 27, 52, 53, 108, 109, 702, 703):
    add("letter", [col], lambda: C.letter(col))
for ref in ("A1", "DE109", "AA10"):
    add("split_ref", [ref], lambda: list(xlsx_reader.split_ref(ref)))
for text in ("0", "00001", "01a", "１", "０１", "0.1", "00", "", "=1", 'a"b', "a,b", "a\nb"):
    add("excel_safe", [text], lambda: csv_store.excel_safe(text))
    def one_csv():
        import csv
        b = io.StringIO(); csv.writer(b).writerow([text, "x"]); return b.getvalue()
    add("csv_line", [[text, "x"]], one_csv)
for text in ('"C:\\a b"', "  x  ", '""', "\\\\s\\d\\", ' " x " '):
    add("clean_place", [text], lambda: places.clean(text))
for y, m in ((2024, 2), (2024, 7), (2026, 12), (2023, 1)):
    add("month_cells", [y, m], lambda: [d.isoformat() for d in calendar_picker.month_cells(y, m)])
for d, n in ((dt.date(2024, 3, 31), -1), (dt.date(2024, 1, 31), 1), (dt.date(2024, 1, 15), -12), (dt.date(2024, 12, 1), 1)):
    add("add_months", [d.isoformat(), n], lambda: calendar_picker.add_months(d, n).isoformat())
for text in ("1", "00001", "1250.00", "7:06:05", "07:06:05", "L-2", " 0.50 ", "-0", "1e3", "100", ".5", "0.000"):
    add("canon", [text], lambda: cmp.canon(text))
for text, name in (("350", "時分秒"), ("  :  :  ", "時分秒"), ("20  .  .  ", "年月日"), ("2024.06.30", "年月日"), ("7:06:05", "時分秒"),
                   ("", "時分秒"), ("20", "年月日"), ("12345", "時分秒")):
    import collections
    def history():
        c = collections.Counter(); r = cmp.canon_history(text, name, c); return [r, dict(c)]
    add("canon_history", [text, name], history)

# ---------------------------------------------------------------- xlsx の読み取り
special = FIX / "special"
special.mkdir(parents=True)
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def raw_xlsx(name, sheet, sst=None, book=None, rels=None, extra=()):
    with zipfile.ZipFile(special / name, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", book or f'<workbook {NS} {R}><sheets><sheet name="Aインプットログ" sheetId="1" r:id="rId1"/></sheets></workbook>')
        if rels != "":
            zf.writestr("xl/_rels/workbook.xml.rels", rels or '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
        if sst:
            zf.writestr("xl/sharedStrings.xml", sst)
        for n, t in extra:
            zf.writestr(n, t)


raw_xlsx("types.xlsx", f'''<?xml version="1.0" encoding="UTF-8"?>
<worksheet {NS}><sheetData>
<row r="1"><c r="A1"><v>1</v></c><c r="B1"><v>1.0</v></c><c r="C1"><v>1.25</v></c><c r="D1"><v>1E+16</v></c><c r="E1" t="n"><v>1e-7</v></c><c r="F1"><v>abc</v></c><c r="G1"><v> 12 </v></c><c r="H1"><v>1_000</v></c><c r="I1"><v>-0</v></c><c r="J1"><v>9007199254740993</v></c><c r="K1"><v>inf</v></c></row>
<row r="2"><c r="A2" t="b"><v>1</v></c><c r="B2" t="b"><v>0</v></c><c r="C2" t="str"><v>計算 &amp; &lt;値&gt;</v></c><c r="D2" t="e"><v>#N/A</v></c><c r="E2" t="d"><v>2024-07-01</v></c><c r="F2" t="s"><v>0</v></c><c r="G2" t="s"><v>99</v></c><c r="H2" t="s"><v>x</v></c><c r="I2" t="s"><v>-1</v></c></row>
<row r="4"><c r="C4" t="s"><v>1</v></c><c r="F4" t="inlineStr"><is><r><t>太</t></r><r><t> 字 </t></r><rPh><t>フト</t></rPh></is></c><c r="G4" t="inlineStr"/><c r="H4"><f>A1</f><v>3</v></c><c r="I4"><f>A1</f></c><c r="J4"><v></v></c></row>
<row r="5"><c><v>5</v></c><c><v>6</v></c></row>
<row r="6"></row>
<row><c r="B9"><v>7</v></c></row>
<row r="10"><c r="C10"><v>3</v></c><c r="A10"><v>1</v></c></row>
<row r="11"><c r="A11" t="str"><v>改
行&#13;&#10;あり&#x3042;</v></c><c r="B11" t="str"><v><![CDATA[<x>]]></v></c></row>
</sheetData><mergeCells><mergeCell ref="A4:C4"/><mergeCell ref="D5"/><mergeCell ref="AO4:AW4"/></mergeCells></worksheet>''',
         sst=f'<sst {NS}><si><t xml:space="preserve"> 先頭 </t><rPh sb="0" eb="1"><t>ｾﾝﾄｳ</t></rPh></si><si><r><rPr><b/></rPr><t>書</t></r><r><t>式</t></r></si><si/></sst>')
raw_xlsx("prefixed.xlsx", '<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><x:sheetData><x:row r="1"><x:c r="A1"><x:v>5</x:v></x:c></x:row></x:sheetData></x:worksheet>')
raw_xlsx("no_rels.xlsx", f"<worksheet {NS}/>", rels="")
raw_xlsx("bad_xml.xlsx", "<worksheet><a></worksheet>")
raw_xlsx("abs_target.xlsx", f'<worksheet {NS}><sheetData><row r="1"><c r="A1"><v>8</v></c></row></sheetData></worksheet>',
         rels='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="/xl/worksheets/sheet1.xml"/></Relationships>')
raw_xlsx("other_sheet.xlsx", f"<worksheet {NS}/>", book=f'<workbook {NS} {R}><sheets><sheet name="別" sheetId="1" r:id="rId1"/><sheet name="Aインプットログ" sheetId="2" r:id="rId9"/></sheets></workbook>')
(special / "not_zip.xlsx").write_bytes(b"PK\x03\x04 broken")
(special / "empty.xlsx").write_bytes(b"")
with zipfile.ZipFile(special / "no_book.xlsx", "w") as zf:
    zf.writestr("a.txt", "x")


def dump_sheet(path):
    try:
        s = xlsx_reader.read_sheet(path, F.SHEET)
    except xlsx_reader.XlsxError as exc:
        return {"error": str(exc).split("（")[0].split(":")[0]}
    if s is None:
        return None
    return {"rows": {str(k): [typed(v) for v in vs] for k, vs in sorted(s.rows.items())},
            "merges": [list(m) for m in s.merges]}


for path in sorted(special.glob("*.xlsx")):
    add("read_sheet", [path.name], lambda: dump_sheet(path))

# ---------------------------------------------------------------- 場面（日次ファイルのまとまり）
make_month(FIX / "month")
make_real_pattern(FIX / "real")
make_terminals(FIX / "terminals")

odd = FIX / "odd"
F.write_day(odd, "20240701", [
    F.continuation(1, AO="  1.1"),                                       # 先頭が空欄
    F.record(2, kubun="ｷｬﾝｾﾙ", lot="   ", date="0240701", time="0010203", CZ="ID"),   # ロットNO 空欄のキャンセル
    F.continuation(3, AO="  1.2"),
    F.record(4, kubun="ｷｬﾝｾﾙ ", lot="A000001", date="0240701", time="0010204", CZ="I6"),   # 後ろに空白 = 一致しない
    F.record(5, kubun="ｷｬﾝｾﾙ", lot="<b>&'\"", date="0240701", time="0010205", CZ="I6", DA="ｶﾘ<ﾒｲ>&", DB="a,b"),
    F.continuation(6, CE="  1", CF="  5"),
    F.record(7, lot="a000001", date="0240701", time="0010206", CZ="  ", DB="ﾘﾕｳ"),
    F.record(8, lot="A000001", date="0240701", time="0010206", CZ="F8", DB="ﾘﾕｳ"),
    F.continuation(9, C=None), F.continuation(10, C=""),
    F.record(11, kubun="ﾍﾝｺｳ", lot="A000001", date="0240701", time="0010206", CZ="F8"),
    F.x_row(12), F.continuation(13),
    F.record(14, lot=12345, kensa=678.5, date=240701, time=350, seq=7, CZ=9, AO=1.2345, BD=2380, BP=1),
])
F.write_xlsx(odd / f"{P}20240702.xlsx", F.sheet_rows([F.record(1)]), sheet_name="別の名前")
F.write_day(odd, "20240703", [F.record(1, lot="B000001", date="0240701", time="0010203")])       # シート名が重なる
F.write_xlsx(odd / f"{P}20240704.xlsx", {6: F.record(1, lot="B000002")}, merges=[])               # 見出しなし
F.write_day(odd, "20240705", [])
F.write_xlsx(odd / f"{P}20240706.xlsx", F.sheet_rows([F.x_row()]))

rng = random.Random(20240701)
fuzz = FIX / "fuzz"
NUMS = ["   ", "  0.000", " 1.961", "1249.5", "00001", "  0", "-0.04", "12.3456", "0.0", "99999", "a b", "ﾒﾓ", None, 5, 2.5, 0, "1,5", "0012"]
LOTS = ["A000001", "B000002", "C000003", "D4", "a000001", "E-5"]
for day in range(1, 13):
    rows, n = [], 1
    d = dt.date(2024, 7, 20) + dt.timedelta(days=day)
    for _ in range(rng.randint(0, 14)):
        cols = {C.letter(c): rng.choice(NUMS) for c in rng.sample(range(5, 104), 30)}
        rows.append(F.record(n, kubun=rng.choice(["ﾄｳﾛｸ ", "ﾄｳﾛｸ ", "ﾄｳﾛｸ ", "ｷｬﾝｾﾙ", "X", "ﾍﾝｺｳ "]), lot=rng.choice(LOTS),
                             kensa=f"N{rng.randint(0, 999999):06d}", date=f"0{d - dt.timedelta(days=rng.randint(0, 1)):%y%m%d}",
                             time=f"0{rng.randint(0, 23):02d}{rng.randint(0, 59):02d}{rng.choice([0, 30]):02d}",
                             CZ=rng.choice(["ID", "I6", "HH", "F8", "  "]), DA=rng.choice(["ｶﾘﾒｲ ｱ ", "   "]),
                             DB=rng.choice(["     ", "     ", "ｺﾝﾎﾟｳｶ   ", "ﾃｲｾｲ"]), **cols))
        n += 1
        for _ in range(rng.choice([0, 0, 1, 2, 4])):
            rows.append(F.continuation(n, **{C.letter(c): rng.choice(NUMS) for c in rng.sample(range(29, 104), 25)}))
            n += 1
    F.write_day(fuzz, f"{d:%Y%m%d}", rows, shared=bool(day % 2))

# 端末IDマスタ
(TMP / "master").mkdir(parents=True)
shutil.copy(ROOT / "config" / "端末IDマスタ.csv", TMP / "master" / "端末IDマスタ.csv")
app_pkg.connect_event_log()

STAMP = re.compile(r"_\d{8}-\d{6}(_\d+)?(?=\.)")
PRINTED = re.compile(r"印刷 \d{4}/\d\d/\d\d \d\d:\d\d")
opened = []
actions.print_opener = opened.append


def keep_file(scene, path, full):
    raw = Path(path).read_bytes()
    raw = PRINTED.sub("印刷 0000/00/00 00:00", raw.decode("utf-8")).encode("utf-8")
    name = STAMP.sub("_STAMP", Path(path).name)
    if full:
        (FILES / scene).mkdir(parents=True, exist_ok=True)
        (FILES / scene / name).write_bytes(raw)
    return {"name": name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def state_json():
    v = actions.state_view()
    return {"loaded": v.loaded, "span_label": v.span_label, "files": v.files, "period": list(v.period),
            "cancel_count": v.cancel_count, "reasoned_count": v.reasoned_count,
            "days": [vars(d) for d in v.days], "changed": v.changed, "terminals": [t.to_json() for t in v.terminals],
            "chips": v.chips[:-1] if v.loaded else v.chips}


def digest(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "size": len(text.encode("utf-8"))}


SCENES = [("month", "202407", None), ("month", "2024/07/02", "2024/08/01"), ("real", "202610", None), ("terminals", "202407", None),
          ("odd", "2024/07/01", "2024/07/06"), ("fuzz", "2024/07/21", "2024/08/02"), ("month", "2024/05/01", "2024/05/02")]
for scene, start, end in SCENES:
    os.environ["AINPUT_SOURCE_DIR"] = str(FIX / scene)
    full = scene != "fuzz"
    tag = {"scene": scene, "start": start, "end": end}
    state.clear()
    try:
        state.set_result(collect.run(collect.to_span(start, end)))
    except collect.CollectError as exc:
        CASES.append({"call": "load", "args": tag, "refused": str(exc).replace(str(FIX / scene), "<元>"), "code": exc.code})
        continue
    where = f"{scene}_{actions.state.current().span.key}"
    pack = (lambda v: v) if full else digest
    CASES.append({"call": "load", "args": tag, "result": state_json()})
    keys = [""] + [t.terminal for t in actions.terminal_view()] + ["ZZ"]
    lots = sorted({r.lot for r in actions.rows_view("all").rows if r.lot}) + ["NOTHING1", ""]
    for kind in ("cancels", "reasoned", "all"):
        for t in keys:
            add("rows", [kind, t], lambda: pack(actions.rows_view(kind, t).to_json()))
            add("export", [kind, "", t], lambda: (lambda r: [keep_file(where, r[0], full), r[1]])(actions.export(kind, terminal=t)))
            for mode in ("list", "detail_one", "detail_all", "sheet", "zzz"):
                def pr():
                    return keep_file(where, actions.print_rows(kind, mode, 0, t), full)
                add("print_rows", [kind, mode, 0, t], pr)
        add("print_rows", [kind, "detail_one", -1, ""], lambda: keep_file(where, actions.print_rows(kind, "detail_one", -1), full))
        def split():
            import time
            return [[t, keep_file(where, p, full), n] for t, p, n in actions.export_by_terminal(kind)]
        add("export_by_terminal", [kind], split)
    for no in lots:
        for t in ("", keys[1] if len(keys) > 2 else "", "ZZ"):
            add("lot", [no, t], lambda: pack(actions.lot(no, t).to_json()))
        add("export", ["lot", no, ""], lambda: (lambda r: [keep_file(where, r[0], full), r[1]])(actions.export("lot", no)))
        add("print_lot", [no, ""], lambda: keep_file(where, actions.print_lot(no), full))
    add("print_lot", [lots[0], keys[1]], lambda: keep_file(where, actions.print_lot(lots[0], keys[1]), full))
    add("export", ["terminals", "", ""], lambda: (lambda r: [keep_file(where, r[0], full), r[1]])(actions.export("terminals")))
    add("export", ["zzz", "", ""], lambda: actions.export("zzz"))
    add("print_terminals", [], lambda: keep_file(where, actions.print_terminals(), full))
    add("master_unknown", [], lambda: actions.master_view()["unknown"])
state.clear()
for call, fn in (("export", lambda: actions.export("cancels")), ("print_rows", lambda: actions.print_rows("cancels", "list")),
                 ("export_by_terminal", lambda: actions.export_by_terminal("cancels")), ("print_terminals", actions.print_terminals),
                 ("lot", lambda: actions.lot("A000001"))):
    add("before_" + call, [], fn)

# ---------------------------------------------------------------- 端末IDマスタ
for text in ("端末ID,ライン名\r\nI6,L-1\r\n", "ｉ６,L-1\nI6,あと\n\n, \nHH\n", '"I6","a ""b"", c"\n', "I6, 名前 ,余り\n", "", "\n端末ID,x\nA,B\n", 'A,"x\ny"\nB,"q"z\n'):
    add("master_parse", [text], lambda: [[k, v] for k, v in terminal_master.parse(text).items()])
for rows in ([{"id": "ｉ６", "name": " L-1 "}, {"id": "", "name": ""}], [{"id": "", "name": "a"}], [{"id": "a", "name": ""}],
             [{"id": "I6", "name": "a"}, {"id": "i6", "name": "b"}], [{"id": "ABCDEFGHIJK", "name": "a"}], [{"id": "A,B", "name": "a"}],
             [{"id": "A", "name": "あ" * 31}], [{"id": "A", "name": 'x,"y"'}]):
    def save():
        p = TMP / "m1" / "端末IDマスタ.csv"
        if p.exists():
            p.unlink()
        terminal_master.save(rows, expected_stamp="", path=p)
        return p.read_bytes().hex()
    add("master_save", [rows], save)

# ---------------------------------------------------------------- 出来事の決まり
for data in ({"yyyymm": "2024"}, {"values": {"a": "", "b": " x  y ", "token": "z", "password": ""}, "force": False, "reset": None},
             {"list": [1, 2, {"x": 1.5}], "long": "あ" * 130, "many": list(range(20)), "空": []},
             {"a": {"b": {"c": {"d": {"e": 1}}}}}, {f"k{i}": i for i in range(45)}, {"合言葉": "x"}, {}):
    add("summarize_input", [data], lambda: rule.summarize_input(data))
BASE = {"terminal": "PC-TEST", "version": "2.6.3", "tab": "窓1", "screen": "取込"}


def rec(kind, at, id_, **kw):
    return rule.make(kind, at=dt.datetime.fromisoformat(at), id=id_, **{**BASE, **kw})


RECORDS = [
    rec("info", "2026-10-16T12:00:00", "I1016-1200-AAA", message="起動しました", label="アプリの起動"),
    rec("op", "2026-10-16T12:40:01.250", "O1016-1240-AAA", label="取込を始める（202407）", action="取込を始める（202407）", input={"yyyymm": "202407"}, ms=12),
    rec("refused", "2026-10-16T12:41:00", "R1016-1241-AAA", label="印刷", message="0件です。", ms=3),
    rec("warn", "2026-10-16T12:42:00", "W1016-1242-AAA", message="進捗の保存に失敗", logger="ainput.jobs", where="app_core/jobs.py:1 (x)", tab="", count="前の1分に同じものがほか 2 件"),
    rec("error", "2026-10-16T12:53:01", "E1016-1253-7KX", label="取込", message=rule.user_message("E1016-1253-7KX"), cause="ZeroDivisionError: division by zero",
        where="app/actions.py:10 (f)", month="2024年07月分", trace="Traceback\n <b>", crumbs=["12:52:59 タブ: 取込"], input={"a": "1", "b": "x,y"}, ms=7, request="abc123"),
    rec("op", "2026-10-16T12:54:00", "O1016-1254-BBB", label="別の窓", tab="窓2"),
    rec("info", "2026-10-16T12:55:00", "I1016-1255-CCC", message="終了しました"),
    rec("client", "2026-10-16T12:56:00", "C1016-1256-DDD", message="画面のエラー", terminal="PC-2", late="遅れて届いた", status=500),
    rec("error", "2026-10-16T13:20:00", "E1016-1320-EEE", message="長い" * 300, cause="x" * 200),
]
NOTE = {"id": "E1016-1253-7KX", **rule.clean_analysis({"whys": [" 一 ", "二"], "measure": "直す", "status": "doing", "by": "試験"}), "at": "2026-10-16T14:00:00", "terminal": "PC-TEST"}
CASES.append({"call": "RECORDS", "args": [], "result": RECORDS})
CASES.append({"call": "NOTE", "args": [], "result": NOTE})
for scope in ("errors", "problems", "all", "zzz"):
    for terminal, text in (("", ""), ("PC-2", ""), ("", "zero"), ("", "印刷")):
        add("event_select", [scope, terminal, text], lambda: [r["id"] for r in rule.select(RECORDS, scope=scope, terminal=terminal, text=text)])
for i, r in enumerate(RECORDS):
    add("event_row", [i], lambda: rule.list_row(r, NOTE if r["id"] == NOTE["id"] else None))
    add("event_csv", [i], lambda: rule.csv_row(r, NOTE if r["id"] == NOTE["id"] else None))
    add("event_sheet", [i], lambda: rule.sheet(r, rule.timeline(RECORDS, r), NOTE if r["id"] == NOTE["id"] else None))
    add("event_paper", [i], lambda: printing.why_sheet(rule.sheet(r, rule.timeline(RECORDS, r), NOTE if r["id"] == NOTE["id"] else None)))
for r in RECORDS:
    pass
CASES.append({"call": "RECORDS_JSONL", "args": [], "result": "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in RECORDS)})
for body in ({}, {"whys": ["a"] * 7, "status": "zzz", "by": "x" * 50}, {"whys": None, "measure": " y " * 300, "status": "done"}):
    add("clean_analysis", [body], lambda: rule.clean_analysis(body))
for a, today in (("E1016-1253-AAA", "2026-10-16"), ("E1231-0000-AAA", "2026-01-02"), ("あいう", "2026-01-02"), ("E1399-0000-A", "2026-01-02")):
    add("date_from_id", [a, today], lambda: (lambda d: d.isoformat() if d else None)(event_log.date_from_id(a, today=dt.date.fromisoformat(today))))
p = event_log.export_csv(RECORDS, {NOTE["id"]: NOTE})
(FILES / "log").mkdir()
(FILES / "log" / "エラー一覧.csv").write_bytes(p.read_bytes())

# ---------------------------------------------------------------- 広い表・見出し
for cols in (cancels.STORE_COLUMNS, lot_history.HISTORY_COLUMNS):
    from app.services import headers
    h = headers.build(None, cols).to_json()
    add("header_reference", [cols[0]], lambda: h)
    add("sheet_columns", [cols[0]], lambda: [list(c) for c in widgets.sheet_columns(h)])

# ---------------------------------------------------------------- 設定
for text in ("C:\\a", "\\\\s\\d", "a\\b", "/x/y/", "%NOPE%\\x", "~x", "D:x"):
    add("looks_absolute", [text], lambda: places._looks_absolute(text))
user_settings.save({"log_dir": "/x/ログ", "export_dir": ""})
add("settings_bytes", [], lambda: user_settings.path().read_bytes().decode("utf-8"))

(OUT / "cases.json").write_text("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in CASES) + "\n]\n", encoding="utf-8")
event_log.flush()
print(len(CASES), "件", sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) // 1024, "KB")
