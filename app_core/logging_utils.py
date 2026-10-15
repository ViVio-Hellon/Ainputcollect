"""ログ（基盤仕様書 2.6）

python-web-tools の `packaging_tool/logging_utils.py` から、後から追うための
仕掛けをそのまま持ってきた。

- 出力先: `%LOCALAPPDATA%\\AinputCollect\\logs\\ainput_YYYYMMDD.log`（日が変わったら次のファイル）
- **操作番号**: 画面からの要求1つごとに番号を振り、その間に出た行の頭に `[番号]` を付ける
- **エラー番号**: ERROR 以上の行に番号を振り、`エラー記録_YYYYMM.jsonl` に1件1行で残す。
  直前の動き（直近の行）とトレースバックを一緒に入れる。画面のエラー表示にも同じ番号を出す

ログを書けなくても業務は止めない。
"""
from __future__ import annotations

import collections
import contextvars
import json
import logging
import os
import secrets
import sys
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from . import app_config

ROOT_NAME = "ainput"
LINE_FORMAT = "%(asctime)s | %(name)s | %(levelname)s | %(op)s%(message)s"
DATE_FORMAT = "%Y/%m/%d %H:%M:%S"
RECENT_LINES = 40

_configured = False
_config_lock = threading.Lock()


def log_dir() -> Path:
    return app_config.local_dir("logs")


def log_path_for(day: date) -> Path:
    return log_dir() / f"ainput_{day:%Y%m%d}.log"


def error_path_for(when: datetime) -> Path:
    return log_dir() / f"エラー記録_{when:%Y%m}.jsonl"


# ------------------------------------------------------------------
# 操作番号・エラー番号
# ------------------------------------------------------------------
_operation: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar(
    "ainput_operation", default=None)


def new_operation_id() -> str:
    return secrets.token_hex(3)


_ref_lock = threading.Lock()
_refs_used: "collections.OrderedDict[str, set[str]]" = collections.OrderedDict()


def new_error_ref(now: Optional[datetime] = None) -> str:
    """エラー番号。番号を見ただけでいつのことか分かる形（例 E261015-103200-a3）。"""
    now = now or datetime.now()
    stamp = f"E{now:%y%m%d-%H%M%S}"
    with _ref_lock:
        used = _refs_used.setdefault(stamp, set())
        _refs_used.move_to_end(stamp)
        while len(_refs_used) > 8:
            _refs_used.popitem(last=False)
        width = 1 if len(used) < 256 else 2
        suffix = secrets.token_hex(width)
        while suffix in used:
            suffix = secrets.token_hex(width)
        used.add(suffix)
    return f"{stamp}-{suffix}"


def begin_operation(info: dict) -> contextvars.Token:
    return _operation.set(dict(info))


def end_operation(token: contextvars.Token) -> None:
    _operation.reset(token)


def current_operation() -> Optional[dict]:
    return _operation.get()


class _OpFilter(logging.Filter):
    """行に操作番号を付け、ERROR 以上にはエラー番号を振る（1度だけ振る）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        op = _operation.get()
        if not hasattr(record, "op_id"):
            record.op_id = (op or {}).get("id", "")
        if record.levelno >= logging.ERROR and not getattr(record, "ref", ""):
            record.ref = new_error_ref(datetime.fromtimestamp(record.created))
        head = f"[{record.op_id}] " if record.op_id else ""
        if getattr(record, "ref", ""):
            head += f"<{record.ref}> "
        record.op = head
        return True


# ------------------------------------------------------------------
# 直前の動き・エラー記録
# ------------------------------------------------------------------
_recent: collections.deque = collections.deque(maxlen=RECENT_LINES * 2)
_recent_lock = threading.Lock()


class _RecentHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record).split("\n", 1)[0]
        except Exception:  # noqa: BLE001 - ログで止めない
            return
        with _recent_lock:
            _recent.append(line)


def recent_lines() -> list[str]:
    with _recent_lock:
        return list(_recent)


_error_lock = threading.Lock()


class _ErrorRecordHandler(logging.Handler):
    """ERROR 以上を `エラー記録_YYYYMM.jsonl` へ1件1行で残す。"""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            when = datetime.fromtimestamp(record.created)
            detail = getattr(record, "detail", "") or ""
            if record.exc_info:
                detail = (detail + "\n" if detail else "") + \
                    logging.Formatter().formatException(record.exc_info)
            ref = getattr(record, "ref", "")
            entry: dict[str, Any] = {
                "ref": ref,
                "at": when.strftime(DATE_FORMAT),
                "level": record.levelname,
                "where": record.name,
                "message": record.getMessage(),
                "detail": detail,
                "operation": current_operation() or {},
                "recent": [line for line in recent_lines() if ref not in line][-RECENT_LINES:],
                "pc": os.environ.get("COMPUTERNAME", ""),
                "login": os.environ.get("USERNAME", ""),
                "version": app_config.version(),
            }
            path = error_path_for(when)
            with _error_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001 - ログで業務を止めない
            self.handleError(record)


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
            error_handler = _ErrorRecordHandler(level=logging.ERROR)
            handlers.append(error_handler)
            file_handler = DailyFileHandler(encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(formatter)
            handlers.append(file_handler)
        except OSError:
            pass  # ローカル領域に書けない。start_app が理由を画面に出す
        recent_handler = _RecentHandler(level=logging.INFO)
        recent_handler.setFormatter(formatter)
        handlers.append(recent_handler)
        if _has_console() and not os.environ.get("AINPUT_QUIET"):
            console = logging.StreamHandler()
            console.setLevel(logging.INFO)
            console.setFormatter(formatter)
            handlers.append(console)
        for handler in handlers:
            handler.addFilter(op_filter)
            root.addHandler(handler)
        _configured = True


def get_logger(name: str = "") -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"{ROOT_NAME}.{name}" if name else ROOT_NAME)


def cleanup_old_logs(keep_days: int = 31) -> int:
    """古いログを消す（起動時）。エラー記録は月ごとなので13か月残す。"""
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
