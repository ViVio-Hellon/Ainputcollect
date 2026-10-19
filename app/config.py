"""業務の設定（VBA 標準モジュールの定数 PATH_SOURCE_DIR などの置き場所）

`config/ainput.json` から読む。アプリという入れ物の値（ID・版）は
`app_core/app_config.py` が持ち、こちらは業務の値だけを持つ。

| キー | VBA の定数・値 | 意味 |
| --- | --- | --- |
| source_dir | PATH_SOURCE_DIR | 日次ファイルの置き場所（共有。読むだけ） |
| file_prefix | "Aインプット履歴一覧_" | 対象ファイル名の頭（後ろに年月日8桁と *.xlsx） |
| sheet_name | "Aインプットログ" | 読むシート |
| cancel_text | "ｷｬﾝｾﾙ" | 区分（B列）がこれと一致する行をキャンセルとして集める |
| register_text | "ﾄｳﾛｸ" | 区分（B列）がこれ（後ろの空白は除く）で理由（DB列）が入った行を「理由付き登録」に集める（Q16） |
| export_dir | （なし） | CSV の保存先。空ならドキュメントの下の「アイカス実績照会」 |
| log_dir | （なし） | 出来事の記録（ログ）の置き場所。空ならこの端末の `%LOCALAPPDATA%\\AinputCollect\\logs` |
| master_dir | （なし） | 端末IDマスタ（端末IDマスタ.csv）の置き場所。空ならアプリの `config` フォルダー（VER2.4.0） |

VBA の PATH_DEST_FILE（AllReports.xlsx）と WORKBOOK_NAME は使わない（集約ファイルを作らないため）。

【置き場所の決まり方】（元フォルダ・CSV の保存先・ログの置き場所・端末IDマスタの置き場所の4つ）

    1. 環境変数 AINPUT_SOURCE_DIR / AINPUT_EXPORT_DIR / AINPUT_LOG_DIR / AINPUT_MASTER_DIR（試験・並行運用用）
    2. 「設定」の画面で決めた値（この端末・この利用者だけ。`app_core/user_settings.py`）
    3. config/ainput.json の値（全端末の既定）
    4. このファイルの既定値
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app_core import app_config, user_settings

CONFIG_PATH = Path(os.environ.get(
    "AINPUT_BUSINESS_CONFIG", str(app_config.APP_ROOT / "config" / "ainput.json")))

_DEFAULTS: dict[str, Any] = {
    "source_dir": r"\\Nlmfanago02d\日軽稲沢\Aインプット実績",
    "file_prefix": "Aインプット履歴一覧_",
    "sheet_name": "Aインプットログ",
    "cancel_text": "ｷｬﾝｾﾙ",
    "register_text": "ﾄｳﾛｸ",
    "export_dir": "",
    "log_dir": "",
    "master_dir": "",
}

#: 画面で変えられる置き場所と、その呼び名・差し替える環境変数
PLACES = {
    "source_dir": ("元フォルダ（日次ファイルの置き場所）", "AINPUT_SOURCE_DIR"),
    "export_dir": ("CSV の保存先", "AINPUT_EXPORT_DIR"),
    "log_dir": ("ログの置き場所", "AINPUT_LOG_DIR"),
    "master_dir": ("端末IDマスタの置き場所", "AINPUT_MASTER_DIR"),
}
ORIGIN_LABELS = {"env": "環境変数", "user": "この端末の設定",
                 "file": "config/ainput.json", "default": "既定"}


@dataclass(frozen=True)
class Settings:
    source_dir: Path
    file_prefix: str
    sheet_name: str
    cancel_text: str
    export_dir: Path
    register_text: str = "ﾄｳﾛｸ"
    log_dir: Path = Path()
    master_dir: Path = Path()
    load_error: str = ""
    #: それぞれの置き場所がどこで決まったか（env / user / file / default）
    origins: dict = field(default_factory=dict)
    #: 「設定」で決めていなかったら使う先（画面の「既定」に出す）
    defaults: dict = field(default_factory=dict)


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


def default_log_dir() -> Path:
    return app_config.local_dir("logs")


def default_master_dir() -> Path:
    """端末IDマスタの既定の置き場所（アプリの config。最初の10台はここに入れてある）。"""
    return app_config.APP_ROOT / "config"


def _builtin_default(key: str) -> Path:
    if key == "export_dir":
        return default_export_dir()
    if key == "log_dir":
        return default_log_dir()
    if key == "master_dir":
        return default_master_dir()
    return _resolve_dir(_DEFAULTS[key])


def resolve(text: str, key: str) -> Path:
    """画面で入れた値を、実際に使うパスにする（空なら既定）。"""
    return _resolve_dir(text) if str(text or "").strip() else _builtin_default(key)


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
    file_values = dict(values)
    user = user_settings.load()
    if user_settings.problem() and not error:
        error = user_settings.problem()
    places: dict[str, Path] = {}
    origins: dict[str, str] = {}
    defaults: dict[str, str] = {}
    for key, (_label, env) in PLACES.items():
        from_file = str(file_values.get(key) or "").strip()
        base = _resolve_dir(from_file) if from_file else _builtin_default(key)
        defaults[key] = str(base)
        if os.environ.get(env, "").strip():
            places[key], origins[key] = _resolve_dir(os.environ[env]), "env"
        elif str(user.get(key) or "").strip():
            places[key], origins[key] = _resolve_dir(user[key]), "user"
        else:
            places[key], origins[key] = base, "file" if from_file else "default"
    return Settings(
        source_dir=places["source_dir"],
        file_prefix=values["file_prefix"],
        sheet_name=values["sheet_name"],
        cancel_text=values["cancel_text"],
        register_text=values["register_text"],
        export_dir=places["export_dir"],
        log_dir=places["log_dir"],
        master_dir=places["master_dir"],
        load_error=error,
        origins=origins,
        defaults=defaults,
    )


def describe() -> str:
    s = load()
    lines = [
        f"元フォルダ    : {s.source_dir}",
        f"対象ファイル  : {s.file_prefix}YYYYMM*.xlsx / シート「{s.sheet_name}」",
        f"CSV の保存先  : {s.export_dir}",
        f"ログの置き場所: {s.log_dir}",
        f"端末IDマスタ  : {s.master_dir}",
        f"この端末の設定: {user_settings.path()}",
    ]
    if s.load_error:
        lines.append(f"【注意】{s.load_error} — 既定値で動いています")
    return "\n".join(lines)
