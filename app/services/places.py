"""置き場所（元フォルダ・CSV の保存先・ログの置き場所）を確かめる・選ぶ

「設定」の画面から使う。**保存する前に**、その場所が使えるかを確かめて、
使えないなら理由を言う（打ち間違いを黙って保存すると、次の取込で初めて気づく）。

    元フォルダ       … 在るか・対象のファイルが何件あるか（読むだけ。書き込まない）
    CSV の保存先     … 書けるか（無ければ保存のときに作る）
    ログの置き場所   … 書けるか（同上）

共有フォルダーに届かないとき、Windows は1つの問い合わせに数十秒かかることがある。
画面を待たせないよう、確かめるのは `CHECK_TIMEOUT_SEC` 秒までにする。

元フォルダには**書き込まない**決まりなので、CSV の保存先・ログの置き場所に
元フォルダ（とその中）は選べない。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from app import config

CHECK_TIMEOUT_SEC = 8.0
BROWSE_TIMEOUT_SEC = 600

OK, WARN, BAD = "ok", "warn", "bad"


class PlaceError(Exception):
    """置き場所を使えない・選べない。メッセージはそのまま画面に出す。"""

    def __init__(self, message: str, code: str = "place") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Check:
    key: str
    label: str
    input: str           # 入れた値（空なら既定）
    path: str            # 実際に使う場所
    level: str           # ok / warn / bad
    text: str            # 画面に出す一言
    is_default: bool = False

    def to_json(self) -> dict:
        return asdict(self)


def _within(seconds: float, work: Callable[[], object]) -> tuple[bool, object]:
    """`work` を別スレッドで走らせ、`seconds` 秒で見切る（共有に届かないとき用）。"""
    box: dict = {}

    def run() -> None:
        try:
            box["value"] = work()
        except BaseException as exc:  # noqa: BLE001 - 呼んだ側で理由にする
            box["error"] = exc

    thread = threading.Thread(target=run, name="place-check", daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        return False, None
    if "error" in box:
        raise box["error"]
    return True, box.get("value")


def clean(text: object) -> str:
    """エクスプローラーの「パスのコピー」は引用符付きなので取る。"""
    return str(text or "").strip().strip('"').strip()


def _looks_absolute(text: str) -> bool:
    return text.startswith("\\\\") or bool(re.match(r"^[A-Za-z]:[\\/]", text)) \
        or os.path.isabs(text) or text.startswith(("%", "~"))


def _inside(child: Path, parent: Path) -> bool:
    a = os.path.normcase(os.path.normpath(str(child)))
    b = os.path.normcase(os.path.normpath(str(parent)))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def check(key: str, text: object, *, settings: Optional[config.Settings] = None,
          prepare: bool = False, source_dir: Optional[Path] = None) -> Check:
    """1つの置き場所を確かめる。`prepare` なら書く先を作って書けるか試す（保存のとき）。

    `source_dir` は書く先と比べる元フォルダ（いっしょに変えるときは新しいほう）。
    """
    if key not in config.PLACES:
        raise PlaceError(f"知らない置き場所です: {key}", "key")
    settings = settings or config.load()
    label = config.PLACES[key][0]
    raw = clean(text)
    if raw and not _looks_absolute(raw):
        return Check(key, label, raw, raw, BAD,
                     "フルパスで入れてください（例 C:\\データ\\… / \\\\サーバー\\共有\\…）")
    path = config.resolve(raw, key)
    is_default = not raw
    result = Check(key, label, raw, str(path), OK, "", is_default)
    if key == "source_dir":
        return _check_source(result, path, settings)
    if _inside(path, source_dir or settings.source_dir):
        result.level, result.text = BAD, "元フォルダ（とその中）には書き込みません。別の場所を選んでください。"
        return result
    return _check_writable(result, path, prepare=prepare)


def _check_source(result: Check, path: Path, settings: config.Settings) -> Check:
    prefix = settings.file_prefix

    def look() -> tuple[bool, int, str]:
        if not path.is_dir():
            return False, 0, ""
        names = sorted(e.name for e in os.scandir(path)
                       if e.name.startswith(prefix) and e.name.lower().endswith(".xlsx")
                       and not e.name.startswith("~$"))
        return True, len(names), names[-1] if names else ""

    try:
        done, value = _within(CHECK_TIMEOUT_SEC, look)
    except OSError as exc:
        result.level, result.text = BAD, f"開けません（{exc}）"
        return result
    if not done:
        result.level = WARN
        result.text = (f"{CHECK_TIMEOUT_SEC:.0f}秒たっても応答がありません。共有フォルダーに"
                       "届いていないかもしれません（ネットワーク・名前を確かめてください）。")
        return result
    exists, count, latest = value  # type: ignore[misc]
    if not exists:
        result.level = BAD
        result.text = "見つかりません。名前の打ち間違いか、共有フォルダーに届いていません。"
    elif count == 0:
        result.level = WARN
        result.text = f"フォルダーはありますが、{prefix}YYYYMMDD.xlsx が1つもありません。"
    else:
        result.text = f"見つかりました。対象のファイル {count}件（いちばん新しいもの: {latest}）"
    return result


def _check_writable(result: Check, path: Path, *, prepare: bool) -> Check:
    def look() -> str:
        if path.is_dir():
            if prepare:
                probe = path / f".書き込み確認_{uuid.uuid4().hex[:6]}"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
            return "dir"
        if path.exists():
            return "file"
        if prepare:
            path.mkdir(parents=True, exist_ok=True)
            return "made"
        return "missing"

    try:
        done, value = _within(CHECK_TIMEOUT_SEC, look)
    except OSError as exc:
        result.level, result.text = BAD, f"書けません（{exc}）"
        return result
    if not done:
        result.level = WARN if not prepare else BAD
        result.text = f"{CHECK_TIMEOUT_SEC:.0f}秒たっても応答がありません（共有フォルダーに届いていないかもしれません）。"
        return result
    if value == "file":
        result.level, result.text = BAD, "同じ名前のファイルがあります。フォルダーを指してください。"
    elif value == "missing":
        result.level, result.text = WARN, "まだありません。保存すると作ります。"
    elif value == "made":
        result.text = "フォルダーを作りました。"
    else:
        result.text = "書けます。" if prepare else "あります。"
    return result


def check_all(values: dict, *, prepare: bool = False) -> list[Check]:
    settings = config.load()
    source = config.resolve(clean(values.get("source_dir", "")), "source_dir") \
        if "source_dir" in values else settings.source_dir
    return [check(key, values.get(key, ""), settings=settings, prepare=prepare, source_dir=source)
            for key in config.PLACES]


# ------------------------------------------------------------------
# フォルダーを選ぶ画面（tkinter。標準ライブラリ）
# ------------------------------------------------------------------
# サーバーのスレッドで tkinter を動かすと固まることがあるので、別の Python で出す。
# 出すのは**このPCの画面**（サーバーは同じPCで動いている）。最前面に出す。
_BROWSE_SCRIPT = r"""
import sys
import tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
path = filedialog.askdirectory(parent=root, initialdir=sys.argv[1] or None,
                               title=sys.argv[2], mustexist=False)
root.destroy()
sys.stdout.buffer.write((path or "").encode("utf-8"))
"""

_browse_lock = threading.Lock()


def _run_dialog(initial: str, title: str) -> str:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # 作業フォルダーをアプリのフォルダーにしない（開いたまま残ると、アプリのフォルダーを消せなくなる）
    import tempfile
    done = subprocess.run([sys.executable, "-I", "-c", _BROWSE_SCRIPT, initial, title],
                          capture_output=True, timeout=BROWSE_TIMEOUT_SEC, creationflags=flags,
                          cwd=tempfile.gettempdir())
    if done.returncode != 0:
        tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        raise PlaceError(f"フォルダーを選ぶ画面を出せませんでした（{tail[0]}）。"
                         "パスを欄に直接入れてください。", "browse")
    return done.stdout.decode("utf-8", "replace").strip()


#: 試験で差し替える
dialog_runner: Callable[[str, str], str] = _run_dialog


def browse(key: str, initial: str = "") -> str:
    """フォルダーを選んでもらう。やめたら空文字。"""
    if key not in config.PLACES:
        raise PlaceError(f"知らない置き場所です: {key}", "key")
    if not _browse_lock.acquire(blocking=False):
        raise PlaceError("フォルダーを選ぶ画面がもう開いています（ほかの窓の裏に隠れていないか"
                         "確かめてください）。", "busy")
    try:
        start = clean(initial) or str(config.resolve("", key))
        try:
            ok, _ = _within(2.0, lambda: Path(start).is_dir())
        except OSError:
            ok = False
        chosen = dialog_runner(start if ok else "", f"{config.PLACES[key][0]}を選ぶ")
    except subprocess.TimeoutExpired as exc:
        raise PlaceError("フォルダーを選ぶ画面が長く開いたままだったので閉じました。", "browse") from exc
    except OSError as exc:
        raise PlaceError(f"フォルダーを選ぶ画面を出せませんでした（{exc}）。"
                         "パスを欄に直接入れてください。", "browse") from exc
    finally:
        _browse_lock.release()
    return os.path.normpath(chosen) if chosen else ""
