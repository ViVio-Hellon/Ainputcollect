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

from .routes import api, pages, system


def create_app(*, token: str, port: int, on_shutdown: Optional[Callable[[str], None]] = None,
               started_at: Optional[float] = None) -> WebApp:
    web = WebApp(token=token, port=port)
    system.register(web, on_shutdown=on_shutdown, started_at=started_at or time.time())
    api.register(web)
    pages.register(web)
    return web
