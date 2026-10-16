"""起動確認・心拍・停止（基盤仕様書 2.3 / 2.8 / 2.9。ランチャー連携の約束どおり）

    GET  /api/health    起動確認。鍵は要らない（業務データを返さない）
    POST /api/alive     画面の心拍・裏に回った・閉じた
    POST /api/shutdown  安全な停止。取込中は 409 で断る（force で中断して止める）
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, Optional

from app_core import app_config, idle_exit, jobs
from app_core.web import Request, Response, WebApp, json_response

SHUTDOWN_DELAY_SEC = 0.4


def register(web: WebApp, *, on_shutdown: Optional[Callable[[str], None]],
             started_at: float) -> None:

    @web.route("GET", "/api/health")
    def health(_request: Request) -> Response:
        running = jobs.get_registry().running()
        return json_response({
            "app_id": app_config.app_id(),
            "display_name": app_config.display_name(),
            "version": app_config.version(),
            "app_root": str(app_config.APP_ROOT),
            "monitor_level": app_config.monitor_level(),
            "port": web.port,
            "pid": os.getpid(),
            "ready": True,
            "stage": "起動完了",
            "startup_error": "",
            "uptime_sec": round(time.time() - started_at, 1),
            "job": running.label if running else None,
        })

    @web.route("GET", "/favicon.ico")
    def favicon(_request: Request) -> Response:
        return Response(204, b"", [("Cache-Control", "no-store")])

    @web.route("POST", "/api/alive")
    def alive(request: Request) -> Response:
        body = request.json()
        watch = idle_exit.get()
        screen = str(body.get("screen", ""))[:64]
        if watch is not None:
            if body.get("leaving"):
                watch.leaving(screen)
            elif body.get("visible") is False or body.get("frozen"):
                # 裏に回った・ブラウザーがタブを止める（freeze）。心拍が止まっても落とさない
                watch.hidden(screen)
            else:
                watch.beat(screen, visible=True if body.get("visible") else None)
        return json_response({"ok": True})

    @web.route("POST", "/api/shutdown")
    def shutdown(request: Request) -> Response:
        body = request.json()
        running = jobs.get_registry().busy_labels()
        if running and not body.get("force"):
            return json_response({
                "stopped": False, "reason": "busy", "running": running,
                "message": f"{'、'.join(running)}の途中です。終わってから止めてください。",
            }, 409)
        reason = str(body.get("reason", "停止の要求"))[:120]
        if on_shutdown is not None:
            timer = threading.Timer(SHUTDOWN_DELAY_SEC, on_shutdown, args=(reason,))
            timer.daemon = True
            timer.start()
        return json_response({"stopped": True})
