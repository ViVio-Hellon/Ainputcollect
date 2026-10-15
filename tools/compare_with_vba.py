#!/usr/bin/env python3
"""VBA（アイカス実績.xlsm）の結果と Python 版の結果を1セルずつ比べる（検証計画 T7）

VBA 側で `tools/比較用CSV出力.bas` のマクロを実行して書き出した CSV を渡す。

    python tools/compare_with_vba.py --month 202407 --kakuno 比較用_格納.csv
    python tools/compare_with_vba.py --month 202407 --tekishutsu 比較用_摘出.csv --lot H6082A0
    （--source で日次ファイルの置き場所を指定できる。省略すると config/ainput.json のもの）

比べ方:
- 数値として読める値は数値として比べる（VBA ではセルに書いた時点で Excel が '00001' を 1、
  '1250.00' を 1250 に変えている。Python 版は元の書式のまま見せる: Q10）
- 時刻は 7:06:05 と 07:06:05 を同じとみなす
- 格納は行の順番まで比べる。摘出は並べ替えを直した（Q1）ので、行の集まりとして比べる
- 摘出で VBA が直していなかった表示（00時台の時刻 350・続き行の「20  .  .  」）は、
  直したあとの値と同じとみなし、件数を数えて知らせる（Q2）

戻り値: 0 = 一致 / 1 = 違いあり / 2 = 使い方の誤り
"""
from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)$")
_TIME = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})$")
DATA_START = 2          # CSV の3行目から（0始まりで2）


def canon(text: str) -> str:
    """比べるための形にそろえる。"""
    s = (text or "").strip()
    if _NUMBER.match(s):
        try:
            return format(Decimal(s).normalize(), "f")
        except InvalidOperation:
            return s
    m = _TIME.match(s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}:{m.group(3)}"
    return s


def canon_history(text: str, col_name: str, fixes: collections.Counter) -> str:
    """摘出の年月日・時分秒で、VBA が直していなかった表示をそろえる（Q2）。"""
    s = (text or "").strip()
    if col_name == "時分秒":
        if s.replace(":", "").strip() == "":
            if text.strip():
                fixes["続き行の時分秒（  :  :  ）"] += 1
            return ""
        if s.isdigit() and len(s) <= 4:
            fixes["00時台の時刻（数値のまま）"] += 1
            six = f"{int(s):06d}"
            return f"{six[:2]}:{six[2:4]}:{six[4:]}"
    if col_name == "年月日" and s.replace(".", "").replace("20", "", 1).strip() == "" and s:
        fixes["続き行の年月日（20  .  .  ）"] += 1
        return ""
    return canon(s)


def read_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit(f"{path} の文字コードが読めません")
    return list(csv.reader(text.splitlines()))


def load_month(month: str, source: Optional[str]):
    from app import config
    from app.services import collect
    settings = config.load()
    if source:
        settings = config.Settings(source_dir=Path(source), file_prefix=settings.file_prefix,
                                   sheet_name=settings.sheet_name, cancel_text=settings.cancel_text,
                                   export_dir=settings.export_dir)
    return collect.run(month, settings=settings), settings


def compare_kakuno(vba_rows: list[list[str]], py_rows: list[list[str]]) -> list[str]:
    problems = []
    vba = [r for r in vba_rows[DATA_START:] if any(c.strip() for c in r)]
    if len(vba) != len(py_rows):
        problems.append(f"行の数が違います: VBA {len(vba)}行 / Python {len(py_rows)}行")
    for i, (a, b) in enumerate(zip(vba, py_rows), start=DATA_START + 1):
        width = max(len(a), len(b))
        a = a + [""] * (width - len(a))
        b = b + [""] * (width - len(b))
        for col, (x, y) in enumerate(zip(a, b), start=1):
            if canon(x) != canon(y):
                problems.append(f"格納 {i}行目 {col}列目: VBA {x!r} / Python {y!r}")
    return problems


def compare_tekishutsu(vba_rows: list[list[str]], py_rows: list[list[str]],
                       names: list[str]) -> tuple[list[str], collections.Counter]:
    fixes: collections.Counter = collections.Counter()

    def key(row: list[str]) -> tuple:
        row = row + [""] * (len(names) - len(row))
        return tuple(canon_history(v, names[i], fixes) for i, v in enumerate(row[:len(names)]))

    vba = collections.Counter(key(r) for r in vba_rows[DATA_START:] if any(c.strip() for c in r))
    py = collections.Counter(key(r) for r in py_rows)
    problems = []
    for row, count in (vba - py).items():
        problems.append(f"VBA にだけある行（{count}）: {' | '.join(row[:6])} …")
    for row, count in (py - vba).items():
        problems.append(f"Python にだけある行（{count}）: {' | '.join(row[:6])} …")
    return problems, fixes


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="VBA の結果と Python 版の結果を比べる")
    parser.add_argument("--month", required=True, help="年月6桁（VBA で取り込んだのと同じ月）")
    parser.add_argument("--source", help="日次ファイルの置き場所（省略時は config/ainput.json）")
    parser.add_argument("--kakuno", help="VBA の 比較用_格納.csv")
    parser.add_argument("--tekishutsu", help="VBA の 比較用_摘出.csv")
    parser.add_argument("--lot", help="摘出したロットNO")
    args = parser.parse_args(argv)
    if not args.kakuno and not args.tekishutsu:
        parser.error("--kakuno か --tekishutsu のどちらかを指定してください")
    if args.tekishutsu and not args.lot:
        parser.error("--tekishutsu には --lot が要ります")

    from app.services import cancels, lot_history
    result, settings = load_month(args.month, args.source)
    problems: list[str] = []
    if args.kakuno:
        listed = cancels.extract(result, settings.cancel_text)
        found = compare_kakuno(read_csv(Path(args.kakuno)), [r.values for r in listed.rows])
        print(f"格納: VBA と Python を比べました（Python {len(listed.rows)}行）。違い {len(found)}件")
        problems += found
    if args.tekishutsu:
        history = lot_history.search(result, args.lot)
        found, fixes = compare_tekishutsu(read_csv(Path(args.tekishutsu)),
                                          [r["values"] for r in history.table()], history.header.names)
        print(f"摘出（{history.keyword}）: 行の集まりとして比べました（Python {history.row_count}行）。違い {len(found)}件")
        for label, count in fixes.items():
            print(f"  VBA が直していなかった表示をそろえて比べたもの: {label} {count}件")
        print("  並びは比べていません（Python は日時の新しい順に直した: Q1）")
        problems += found
    for line in problems[:200]:
        print("  " + line)
    if len(problems) > 200:
        print(f"  ほか {len(problems) - 200}件")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
