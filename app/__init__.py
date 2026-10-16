"""アイカス実績照会のアプリ本体（業務側）

    routes/        画面の URL と API の受付
    services/      集約・キャンセル一覧・詳細30項目・ロット履歴・値の見せ方
    repositories/  日次ファイル（xlsx）の読み取り・CSV の保存
    models/        日次ファイルの列の定義
    templates/     画面の HTML
    static/        CSS・JavaScript

起動・停止・監視は app_core と直下の start_app.py / launch_guard.py / server.py が持つ。
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from app_core.web import WebApp

from .routes import api, logs, pages, settings, system


def create_app(*, token: str, port: int, on_shutdown: Optional[Callable[[str], None]] = None,
               started_at: Optional[float] = None) -> WebApp:
    _connect_event_log()
    web = WebApp(token=token, port=port)
    system.register(web, on_shutdown=on_shutdown, started_at=started_at or time.time())
    api.register(web)
    settings.register(web)
    logs.register(web)
    pages.register(web)
    return web


def _connect_event_log() -> None:
    """出来事の記録に、ログの置き場所（「設定」）と取り込んでいた月を渡す。"""
    from app_core import event_log

    from . import config
    from .services import state

    def month() -> dict:
        result = state.current()
        return {"month": f"{result.yyyymm[:4]}年{result.yyyymm[4:]}月分"} if result else {}

    event_log.set_dir_provider(lambda: config.load().log_dir)
    event_log.set_extra_provider(month)
    try:
        event_log.purge()
    except Exception:  # noqa: BLE001 - 片付けで止めない
        pass
