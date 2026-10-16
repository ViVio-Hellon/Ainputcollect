"""操作1つを、出来事の記録に残しながら行う（窓の版の「拾う口」）

ブラウザーの版では、要求ごとに `web.py` が操作・断り・エラーを記録していた。
窓（tkinter）の版には要求が無いので、ボタン1回ぶんの操作をここで包む。

    perform("取込を始める（202407）", lambda: actions.start_import("202407"), screen="取込",
            input={"yyyymm": "202407"})

- うまくいった        → 操作（O…）として残す（経過を辿るため）
- 業務として断った    → `Refused` を投げる。断り（R…）として**画面に出す文言ごと**残す
- 思わぬエラー        → 番号（E…）を付けて残し、`Failed` を投げる。窓は番号を出す

**記録のせいで操作を落とさない。** 記録で何が起きても握りつぶす。
直前に行った操作を15件だけ覚えておき、エラーの記録に添える（なぜなぜの「その前に何をしていたか」）。
"""
from __future__ import annotations

import collections
import os
import threading
import time
from datetime import datetime
from typing import Any, Callable, Optional, TypeVar

from . import event_log, logging_utils
from . import event_rules as rule
from .logging_utils import get_logger

log = get_logger("ops")

T = TypeVar("T")

#: 経過を絞る「タブ」。窓は1つなので、起動ごとに1つの番号にする（起動し直しを見分ける）
WINDOW_TAB = f"窓{os.getpid()}"

_crumbs: collections.deque = collections.deque(maxlen=15)
_crumb_lock = threading.Lock()


class Refused(Exception):
    """業務としての断り。メッセージはそのまま利用者に見せる。"""

    def __init__(self, message: str, *, code: str = "", field: str = "", **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.extra = extra


class Failed(Exception):
    """思わぬエラー。番号を付けて記録済み。メッセージに番号が入っている。"""

    def __init__(self, event_id: str, message: str) -> None:
        super().__init__(message)
        self.event_id = event_id


def remember(text: str) -> None:
    with _crumb_lock:
        _crumbs.append(f"{datetime.now():%H:%M:%S} {text}")


def crumbs() -> list[str]:
    with _crumb_lock:
        return list(_crumbs)


def context(screen: str, label: str) -> dict:
    op_id = logging_utils.new_operation_id()
    return {"id": op_id, "request": op_id, "screen": screen, "tab": WINDOW_TAB, "action": label}


def perform(label: str, work: Callable[[], T], *, screen: str, input: Optional[dict] = None,  # noqa: A002
            record_ok: bool = True) -> T:
    """`work` を行い、結果に応じて記録する。断りは `Refused`、思わぬエラーは `Failed` で返す。"""
    remember(label)
    token = logging_utils.begin_operation(context(screen, label))
    started = time.monotonic()
    try:
        log.info("操作: %s", label)
        try:
            result = work()
        except Refused as exc:
            _record(rule.KIND_REFUSED, label, input, started, message=str(exc))
            log.info("断り: %s（%s）", exc, label)
            raise
        except Failed:
            raise
        except Exception as exc:  # noqa: BLE001 - 番号を付けて窓に出す
            raise unexpected(exc, label=label, input=input, started=started) from exc
        if record_ok:
            _record(rule.KIND_OP, label, input, started)
        return result
    finally:
        logging_utils.end_operation(token)


def unexpected(exc: BaseException, *, label: str = "", input: Optional[dict] = None,  # noqa: A002
               started: Optional[float] = None) -> Failed:
    """思わぬエラーを番号つきで残し、窓に見せる `Failed` を返す。"""
    now = datetime.now()
    event_id = rule.new_id(rule.KIND_ERROR, now)
    message = rule.user_message(event_id)
    try:
        fields = _fields(label, input, started)
        fields.update(event_log.describe_exception(exc))
        fields["crumbs"] = crumbs()
        event_log.record(rule.make(rule.KIND_ERROR, at=now, id=event_id, message=message, **fields))
    except Exception:  # noqa: BLE001 - 記録で止めない
        pass
    log.error("予期しないエラー: %s", label or "（操作の外）", exc_info=exc, extra={"event_id": event_id})
    return Failed(event_id, message)


def _fields(label: str, input: Optional[dict], started: Optional[float]) -> dict:  # noqa: A002
    fields = event_log.base_fields()
    fields.update({
        "label": label,
        "action": label,
        "input": rule.summarize_input(input) if input else {},
        "ms": int((time.monotonic() - started) * 1000) if started else "",
    })
    return fields


def _record(kind: str, label: str, input: Optional[dict], started: float,  # noqa: A002
            *, message: str = "") -> None:
    try:
        fields = _fields(label, input, started)
        if message:
            fields["message"] = message
        event_log.record(rule.make(kind, at=datetime.now(), **fields))
    except Exception:  # noqa: BLE001 - 記録で操作を落とさない
        pass
