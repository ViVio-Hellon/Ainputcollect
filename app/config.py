"""業務の設定（VBA 標準モジュールの定数 PATH_SOURCE_DIR などの置き場所）

`config/ainput.json` から読む。アプリという入れ物の値（ID・ポート）は
`app_core/app_config.py` が持ち、こちらは業務の値だけを持つ。

| キー | VBA の定数・値 | 意味 |
| --- | --- | --- |
| source_dir | PATH_SOURCE_DIR | 日次ファイルの置き場所（共有。読むだけ） |
| file_prefix | "Aインプット履歴一覧_" | 対象ファイル名の頭（後ろに年月6桁と *.xlsx） |
| sheet_name | "Aインプットログ" | 読むシート |
| cancel_text | "ｷｬﾝｾﾙ" | 区分（B列）がこれと一致する行をキャンセルとして集める |
| export_dir | （なし） | CSV の保存先。空ならドキュメントの下の「アイカス実績照会」 |

VBA の PATH_DEST_FILE（AllReports.xlsx）と WORKBOOK_NAME は使わない（集約ファイルを作らないため）。
環境変数 AINPUT_SOURCE_DIR / AINPUT_EXPORT_DIR で差し替えられる（試験・並行運用用）。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app_core import app_config

CONFIG_PATH = Path(os.environ.get(
    "AINPUT_BUSINESS_CONFIG", str(app_config.APP_ROOT / "config" / "ainput.json")))

_DEFAULTS: dict[str, Any] = {
    "source_dir": r"\\Nlmfanago02d\日軽稲沢\Aインプット実績",
    "file_prefix": "Aインプット履歴一覧_",
    "sheet_name": "Aインプットログ",
    "cancel_text": "ｷｬﾝｾﾙ",
    "export_dir": "",
}


@dataclass(frozen=True)
class Settings:
    source_dir: Path
    file_prefix: str
    sheet_name: str
    cancel_text: str
    export_dir: Path
    load_error: str = ""


def _resolve_dir(text: str) -> Path:
    """引用符を取り、~ と %VAR% を展開する。相対パスはアプリのフォルダからたどる。"""
    text = os.path.expandvars(os.path.expanduser(text.strip().strip('"')))
    path = Path(text)
    return path if path.is_absolute() or text.startswith("\\\\") else app_config.APP_ROOT / path


def default_export_dir() -> Path:
    """CSV の既定の保存先。利用者が見つけやすいドキュメントの下に置く。"""
    base = Path(os.environ.get("USERPROFILE") or Path.home())
    documents = base / "Documents"
    return (documents if documents.is_dir() else base) / "アイカス実績照会"


def load() -> Settings:
    """毎回読む（ファイルを直したら、再起動しなくても次の取込から効く）。"""
    values = dict(_DEFAULTS)
    error = ""
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            values.update({k: v for k, v in raw.items() if k in _DEFAULTS and isinstance(v, str)})
        else:
            error = f"{CONFIG_PATH} のいちばん外側が {{ }} ではありません"
    except FileNotFoundError:
        error = f"業務の設定ファイルがありません: {CONFIG_PATH}"
    except (OSError, ValueError) as exc:
        error = f"業務の設定ファイルを読めませんでした（{CONFIG_PATH}）: {exc}"
    source = os.environ.get("AINPUT_SOURCE_DIR") or values["source_dir"]
    export = os.environ.get("AINPUT_EXPORT_DIR") or values["export_dir"]
    return Settings(
        source_dir=_resolve_dir(source),
        file_prefix=values["file_prefix"],
        sheet_name=values["sheet_name"],
        cancel_text=values["cancel_text"],
        export_dir=_resolve_dir(export) if export.strip() else default_export_dir(),
        load_error=error,
    )


def describe() -> str:
    s = load()
    lines = [
        f"元フォルダ    : {s.source_dir}",
        f"対象ファイル  : {s.file_prefix}YYYYMM*.xlsx / シート「{s.sheet_name}」",
        f"CSV の保存先  : {s.export_dir}",
    ]
    if s.load_error:
        lines.append(f"【注意】{s.load_error} — 既定値で動いています")
    return "\n".join(lines)
