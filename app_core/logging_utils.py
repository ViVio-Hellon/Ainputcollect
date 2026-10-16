"""ログ（基盤仕様書 2.6）

2つに分けて残す。

- **文字のログ**: `%LOCALAPPDATA%\\AinputCollect\\logs\\ainput_YYYYMMDD.log`（日が変わったら次のファイル）。
  細かい動きを1行ずつ。この端末にだけ置く（31日で整理）。要求1つごとに番号を振り、
  その間に出た行の頭に `[番号]` を付ける（python-web-tools の `logging_utils.py` と同じ）
- **出来事の記録**: `event_log.py`。WARNING 以上・操作・断り・エラーを、番号付きで
  「設定」のログの置き場所へ JSONL で残す（なぜなぜ分析に使う。画面の「ログ」で見る）。
  文字のログの行にも同じ番号を `<E1016-1253-7KX>` の形で付けるので、両方を突き合わせられる

ログを書けなくても業務は止めない。
"""
from __future__ import annotations

import contextvars
import logging
import os
import secrets
import sys
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from . import app_config

ROOT_NAME = "ainput"
LINE_FORMAT = "%(asctime)s | %(name)s | %(levelname)s | %(op)s%(message)s"
DATE_FORMAT = "%Y/%m/%d %H:%M:%S"

_configured = False
_config_lock = threading.Lock()


def log_dir() -> Path:
    return app_config.local_dir("logs")


def log_path_for(day: date) -> Path:
    return log_dir() / f"ainput_{day:%Y%m%d}.log"


# ------------------------------------------------------------------
# 操作番号・エラー番号
# ------------------------------------------------------------------
_operation: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "ainput_operation", default=None)


def new_operation_id() -> str:
    return secrets.token_hex(3)


def begin_operation(info: dict) -> contextvars.Token:
    return _operation.set(dict(info))


def end_operation(token: contextvars.Token) -> None:
    _operation.reset(token)


def current_operation() -> Optional[dict]:
    return _operation.get()


class _OpFilter(logging.Filter):
    """行に要求の番号を付け、出来事として残したものにはその番号も付ける。"""

    def filter(self, record: logging.LogRecord) -> bool:
        op = _operation.get()
        if not hasattr(record, "op_id"):
            record.op_id = (op or {}).get("id", "")
        head = f"[{record.op_id}] " if record.op_id else ""
        if getattr(record, "event_id", ""):
            head += f"<{record.event_id}> "
        record.op = head
        return True


class DailyFileHandler(logging.FileHandler):
    """日付が変わったら、その日のファイルへ書き換える（開いたままの端末のため）。"""

    def __init__(self, **kwargs) -> None:
        path = log_path_for(date.today())
        path.parent.mkdir(parents=True, exist_ok=True)
        super().__init__(path, delay=True, **kwargs)

    def emit(self, record: logging.LogRecord) -> None:
        target = os.path.abspath(log_path_for(date.today()))
        if target != self.baseFilename:
            self.close()
            self.baseFilename = target
            self.stream = None
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
            except OSError:
                pass
        super().emit(record)


def _has_console() -> bool:
    """pythonw.exe では sys.stderr が None。そのときコンソールへは出さない。"""
    return getattr(sys, "stderr", None) is not None and hasattr(sys.stderr, "write")


def configure_logging() -> None:
    """起動時に1度だけ呼ぶ。2度呼んでも同じ。"""
    global _configured
    with _config_lock:
        if _configured:
            return
        root = logging.getLogger(ROOT_NAME)
        root.setLevel(logging.DEBUG)
        root.propagate = False
        formatter = logging.Formatter(LINE_FORMAT, datefmt=DATE_FORMAT)
        op_filter = _OpFilter()

        handlers: list[logging.Handler] = []
        try:
            file_handler = DailyFileHandler(encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(formatter)
            handlers.append(file_handler)
        except OSError:
            pass  # ローカル領域に書けない。start_app が理由を画面に出す
        if _has_console() and not os.environ.get("AINPUT_QUIET"):
            console = logging.StreamHandler()
            console.setLevel(logging.INFO)
            console.setFormatter(formatter)
            handlers.append(console)
        for handler in handlers:
            handler.addFilter(op_filter)
            root.addHandler(handler)
        _configured = True
    # 出来事の記録（WARNING 以上を番号付きで）。ここで付けると、どこで log.warning を
    # 書いても拾える
    from . import event_log
    event_log.install()


def get_logger(name: str = "") -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"{ROOT_NAME}.{name}" if name else ROOT_NAME)


def cleanup_old_logs(keep_days: int = 31) -> int:
    """古い文字のログを消す（起動時）。出来事の記録は event_log.purge が片付ける。"""
    removed = 0
    try:
        folder = log_dir()
        if not folder.is_dir():
            return 0
        today = date.today().toordinal()
        for path in folder.glob("ainput_*.log"):
            try:
                day = datetime.strptime(path.stem.split("_", 1)[1], "%Y%m%d").date()
            except ValueError:
                continue
            if today - day.toordinal() > keep_days:
                path.unlink()
                removed += 1
    except OSError:
        pass
    return removed
