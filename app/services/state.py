"""いま取り込んである月（プロセスに1つ）

VBA ではブックのシートが状態だった。ここでは最後に取り込んだ結果を1つだけ持つ。
取込に失敗したときは、前の結果をそのまま残す（画面には対象年月と取込日時を必ず出す）。
"""
from __future__ import annotations

import threading
from typing import Optional

from app import config
from app.services import cancels, collect, lot_history

_lock = threading.Lock()
_result: Optional[collect.CollectResult] = None
_cancels: Optional[cancels.CancelList] = None


def set_result(result: collect.CollectResult) -> None:
    global _result, _cancels
    built = cancels.extract(result, config.load().cancel_text)
    with _lock:
        _result, _cancels = result, built


def current() -> Optional[collect.CollectResult]:
    with _lock:
        return _result


def cancel_list() -> Optional[cancels.CancelList]:
    with _lock:
        return _cancels


def lot(keyword: object) -> lot_history.LotHistory:
    result = current()
    if result is None:
        raise lot_history.LotError("先に「取込」で年月を指定して取り込んでください。", "not_loaded")
    return lot_history.search(result, keyword)


def clear() -> None:
    """試験用。"""
    global _result, _cancels
    with _lock:
        _result, _cancels = None, None
