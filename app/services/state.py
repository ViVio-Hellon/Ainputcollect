"""いま取り込んである期間（プロセスに1つ）

VBA ではブックのシートが状態だった。ここでは最後に取り込んだ結果を1つだけ持つ。
取込に失敗したときは、前の結果をそのまま残す（画面には対象の期間と取込日時を必ず出す）。
"""
from __future__ import annotations

import threading
from typing import Optional

from app import config
from app.services import cancels, collect, lot_history

_lock = threading.Lock()
_result: Optional[collect.CollectResult] = None
_cancels: Optional[cancels.CancelList] = None
_reasoned: Optional[cancels.CancelList] = None


def set_result(result: collect.CollectResult) -> None:
    global _result, _cancels, _reasoned
    settings = config.load()
    built = cancels.extract(result, settings.cancel_text)
    reasoned = cancels.extract_reasoned(result, settings.register_text, built)
    with _lock:
        _result, _cancels, _reasoned = result, built, reasoned


def current() -> Optional[collect.CollectResult]:
    with _lock:
        return _result


def cancel_list() -> Optional[cancels.CancelList]:
    with _lock:
        return _cancels


def reasoned_list() -> Optional[cancels.CancelList]:
    """理由付き登録の一覧（Q16）。"""
    with _lock:
        return _reasoned


def lot(keyword: object) -> lot_history.LotHistory:
    result = current()
    if result is None:
        raise lot_history.LotError("先に「取込」で期間を選んで取り込んでください。", "not_loaded")
    return lot_history.search(result, keyword)


def clear() -> None:
    """試験用。"""
    global _result, _cancels, _reasoned
    with _lock:
        _result, _cancels, _reasoned = None, None, None
