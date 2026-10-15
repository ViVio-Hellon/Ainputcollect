"""CSV の保存（画面からの「CSVに保存」）

**ブラウザーのダウンロードは使わない**（現場の決まり。python-web-tools と同じ）。
サーバー側で決まったフォルダーへ書き、書いた場所を画面に返す。

python-web-tools の order_export.py と同じ決まり:
- 文字コードは UTF-8（BOM付き）。Excel でそのまま開ける
- 先頭が0の数字（例 EXケース 00001）は ="00001" の形で書き、Excel で開いても0が消えないようにする
- ファイル名に出した日時を入れて、前に出したものを上書きしない
- 一時ファイルに書いてから名前を変える（書きかけのファイルを残さない）

見出しは VBA のシートと同じ2段（4行目・5行目）を書く。
"""
from __future__ import annotations

import csv
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

CSV_ENCODING = "utf-8-sig"
_LEADING_ZERO = re.compile(r"^0\d+$")
_UNSAFE = re.compile(r'[\\/:*?"<>|]')


class ExportError(Exception):
    pass


def excel_safe(value: str) -> str:
    if _LEADING_ZERO.match(value):
        return f'="{value}"'
    return value


def header_rows(header: dict) -> list[list[str]]:
    top: list[str] = []
    for cell in header["top"]:
        top.append(cell["text"])
        top.extend([""] * (int(cell["span"]) - 1))
    return [top, list(header["names"])]


def write(folder: Path, base_name: str, header: dict, rows: list[list[str]],
          *, now: Optional[datetime] = None) -> Path:
    now = now or datetime.now()
    safe = _UNSAFE.sub("_", base_name)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExportError(f"{folder} を作れませんでした（{exc.strerror or exc}）。"
                          "config/ainput.json の export_dir を確かめてください。") from exc
    target = folder / f"{safe}_{now:%Y%m%d-%H%M%S}.csv"
    number = 2
    while target.exists():
        target = folder / f"{safe}_{now:%Y%m%d-%H%M%S}_{number}.csv"
        number += 1
    temp = target.with_suffix(".csv.tmp")
    try:
        with temp.open("w", encoding=CSV_ENCODING, newline="") as fh:
            writer = csv.writer(fh)
            writer.writerows(header_rows(header))
            for row in rows:
                writer.writerow([excel_safe(v) for v in row])
        os.replace(temp, target)
    except OSError as exc:
        try:
            temp.unlink()
        except OSError:
            pass
        raise ExportError(f"{folder} に書き出せませんでした（{exc.strerror or exc}）。"
                          "ファイルを開いたままにしていないか、書き込めるフォルダーかを確かめてください。") from exc
    return target
