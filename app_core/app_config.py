"""アプリ固有値の唯一の出どころ（`config/app.json` の読み取り）

基盤仕様書 5.2 がアプリごとに決める値（アプリID・表示名・版・
ローカル保存フォルダー名・監視レベル）を、ここ1か所に集める。
起動基盤（start_app / launch_guard / process_manager）はここだけを見る。
VER2.0.0 から窓（tkinter）の版なので、ポートは持たない。
業務の設定（元フォルダ・シート名など）は `app/config.py` が持つ。

python-web-tools の `packaging_tool/app_config.py` から、モード（現場/資材）の
扱いを除いて持ってきた。設定ファイルが壊れていても例外にせず既定値で動き、
理由を残す（起動して画面に理由を出すほうが、起動しないより調べやすい）。

【ローカル領域】（基盤仕様書 2.7 / 4.6）

    %LOCALAPPDATA%\\AinputCollect\\
      runtime\\  … 起動中のPID（app.lock）・窓への合図（control\\）・前回の起動
      logs\\     … 日ごとのログ・エラー記録
      pycache\\  … Python のキャッシュ
      cache\\    … 進捗の記録（jobs.json）など再取得できるもの
      work\\     … 起動エラーの画面など一時ファイル
      backup\\   … 利用者ごとのバックアップ（いまは使わない）
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Optional

# このファイルの1つ上がアプリ本体のルート（基盤仕様書のいう ApplicationRoot）
APP_ROOT = Path(__file__).resolve().parent.parent

# 試験のときに本番の設定を書き換えずに試せるよう、環境変数で差し替えられる
CONFIG_PATH = Path(os.environ.get(
    "AINPUT_APP_CONFIG", str(APP_ROOT / "config" / "app.json")))

_FALLBACK: dict[str, Any] = {
    "app_id": "nlm.ainput-collect",
    "display_name": "アイカス実績照会",
    "version": "0.0.0",
    "monitor_level": 1,
    "local_dir_name": "AinputCollect",
    "log_name": "AinputCollect",
    "monitoring": {"job_poll_ms": 300},
}

_cache: Optional[dict[str, Any]] = None
_load_error = ""


def load(*, force: bool = False) -> dict[str, Any]:
    """`config/app.json` を読む。壊れていても例外を投げず既定値へ落とす。"""
    global _cache, _load_error
    if _cache is not None and not force:
        return _cache
    _load_error = ""
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("いちばん外側が { } ではありません")
        _cache = _merge(_FALLBACK, raw)
    except FileNotFoundError:
        _load_error = f"設定ファイルがありません: {CONFIG_PATH}"
        _cache = _copy(_FALLBACK)
    except Exception as exc:  # noqa: BLE001 - 理由を残して既定値で続ける
        _load_error = f"設定ファイルを読めませんでした（{CONFIG_PATH}）: {exc}"
        _cache = _copy(_FALLBACK)
    return _cache


def load_error() -> str:
    """既定値へ落ちた理由。正常なら空文字。"""
    load()
    return _load_error


def _copy(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _copy(v) for k, v in value.items()}
    return value


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """既定値に設定ファイルの値をかぶせる（書き忘れたキーは既定値で埋まる）。"""
    result = _copy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = _copy(value)
    return result


# ------------------------------------------------------------------
# アプリの識別
# ------------------------------------------------------------------
def app_id() -> str:
    """ロック（app.lock）で照合する識別子（基盤仕様書 2.3）。"""
    return str(load()["app_id"])


def display_name() -> str:
    return str(load()["display_name"])


_LOG_NAME_UNSAFE = re.compile(r'[\\/:*?"<>|\s]')


def log_name() -> str:
    """ログの置き場所で使うツール名（フォルダー名・ファイル名の頭）。共有のログの置き場所には
    ほかのツールも書くので、どのツールのファイルか名前で分かるようにする（VER2.6.0）。"""
    name = str(load().get("log_name") or load().get("local_dir_name") or "AinputCollect")
    return _LOG_NAME_UNSAFE.sub("_", name).strip("._") or "AinputCollect"


# 版は「メジャー.マイナー.パッチ」の数字3つだけ（python-web-tools と同じ決まり）
_VERSION_FORM = re.compile(r"^\d+\.\d+\.\d+$")
VERSION_PREFIX = "VER"


def version() -> str:
    return str(load()["version"])


def version_label() -> str:
    return f"{VERSION_PREFIX}{version()}"


def version_problem() -> str:
    text = version()
    if _VERSION_FORM.match(text):
        return ""
    return (f"版の書き方が違います: {text!r}。config/app.json の version は"
            "「1.0.0」のように数字3つで書いてください。")


def monitor_level() -> int:
    """基盤仕様書 3章の監視レベル。このツールは1（通常の操作アプリ）。"""
    return int(load()["monitor_level"])


# ------------------------------------------------------------------
# 窓
# ------------------------------------------------------------------
def job_poll_ms() -> int:
    return int(load()["monitoring"]["job_poll_ms"])


# ------------------------------------------------------------------
# ユーザー別ローカル領域（基盤仕様書 2.7 / 4.6）
# ------------------------------------------------------------------
LOCAL_SUBDIRS = ("runtime", "logs", "pycache", "cache", "work", "backup")


def local_root() -> Path:
    """`%LOCALAPPDATA%\\<local_dir_name>`。環境変数 AINPUT_LOCAL_DIR で丸ごと差し替えられる。"""
    override = os.environ.get("AINPUT_LOCAL_DIR", "").strip()
    if override:
        return Path(override)
    name = str(load()["local_dir_name"])
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / name
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / name
    return Path.home() / ".local" / "share" / name


def local_dir(name: str) -> Path:
    if name not in LOCAL_SUBDIRS:
        raise ValueError(f"未知のローカル領域: {name!r}（使えるのは {', '.join(LOCAL_SUBDIRS)}）")
    return local_root() / name


def ensure_local_dirs() -> Path:
    root = local_root()
    for name in LOCAL_SUBDIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def describe() -> str:
    """診断用の1枚。start.bat とログの先頭に出す（基盤仕様書 2.6）。"""
    lines = [
        f"アプリID      : {app_id()}",
        f"表示名        : {display_name()}",
        f"バージョン    : {version()}",
        f"監視レベル    : {monitor_level()}",
        f"設定ファイル  : {CONFIG_PATH}",
        f"アプリ本体    : {APP_ROOT}",
        f"ローカル領域  : {local_root()}",
        f"Python        : {sys.executable}（{sys.version.split()[0]}）",
    ]
    from . import shell_open
    if shell_open.is_store_python():
        real = shell_open.real_path(local_root()) if local_root().exists() else local_root()
        lines.append("【注意】Microsoft Store 版の Python です。AppData に書いたものは Windows が別の場所へ移します"
                     f"（本当の場所: {real}）。ブラウザー・エクスプローラーにはこちらを渡します")
    if _load_error:
        lines.append(f"【注意】{_load_error} — 既定値で動いています")
    problem = version_problem()
    if problem:
        lines.append(f"【注意】{problem}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(describe())
