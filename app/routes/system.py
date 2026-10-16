"""起動確認・心拍・停止（基盤仕様書 2.3 / 2.8 / 2.9。ランチャー連携の約束どおり）

    GET  /api/health    起動確認。鍵は要らない（業務データを返さない）
    POST /api/alive     画面の心拍・裏に回った・閉じた
    POST /api/shutdown  安全な停止。取込中は 409 で断る（force で中断して止める）
    GET  /api/seen      画面が付けた番号（X-Req）の要求がアプリに届いていたか（?id=…）
    POST /api/diag      「通信の確認」の結果を出来事の記録へ残す
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, Optional

from app_core import app_config, event_log, idle_exit, jobs
from app_core import event_rules as rule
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

    @web.route("GET", "/api/seen")
    def seen(request: Request) -> Response:
        """「通信が途中で切れました」のとき、画面がすぐに聞く。届いていなければ seen=false。

        届いていない ＝ ブラウザーの外へ出る前に止められた（拡張機能・セキュリティソフト）か、
        途中で落ちた。届いていて status がある ＝ アプリは答えたが画面に戻らなかった。
        """
        item = web.seen(str(request.query.get("id", ""))[:40])
        return json_response({"seen": item is not None, **(item or {})})

    @web.route("POST", "/api/diag")
    def diag(request: Request) -> Response:
        """「通信の確認」（設定）の結果。届かなかった道があれば警告として残す。"""
        body = request.json()
        checks = [c for c in (body.get("checks") or []) if isinstance(c, dict)][:30]
        bad = [c for c in checks if not c.get("ok")]
        lines = [f"{'OK' if c.get('ok') else 'NG'} {str(c.get('name', ''))[:40]}"
                 f"（{str(c.get('detail', ''))[:120]}）" for c in checks]
        message = (f"{len(checks)}件中 {len(bad)}件が届きませんでした: "
                   + "、".join(str(c.get("name", "")) for c in bad)) if bad \
            else f"{len(checks)}件すべて届きました"
        item = event_log.note(message, kind=rule.KIND_WARN if bad else rule.KIND_INFO,
                              label="通信の確認", trace="\n".join(lines),
                              input={"ブラウザー": str(body.get("agent", ""))[:160]})
        return json_response({"id": item["id"], "message": message})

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
