"""画面の配信

    GET /          画面（app/templates/index.html）。起動ごとの鍵などを埋め込む
    GET /static/…  CSS・JavaScript
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from app_core import app_config, idle_exit
from app_core.web import Request, Response, WebApp, html_response

APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = APP_DIR / "templates" / "index.html"
STATIC_DIR = APP_DIR / "static"
BOOT_SLOT = "<!--BOOT-->"


def render_index(token: str) -> str:
    page = TEMPLATE.read_text(encoding="utf-8")
    boot = {
        "token": token,
        "displayName": app_config.display_name(),
        "version": app_config.version_label(),
        "healthPollMs": app_config.health_poll_seconds() * 1000,
        "heartbeatMs": idle_exit.HEARTBEAT_MS,
        "jobPollMs": app_config.job_poll_ms(),
    }
    script = ("<script>window.APP = " + json.dumps(boot, ensure_ascii=False).replace("</", "<\\/")
              + ";</script>")
    return (page.replace(BOOT_SLOT, script, 1)
                .replace("{{display_name}}", html.escape(app_config.display_name()))
                .replace("{{version}}", html.escape(app_config.version_label())))


def register(web: WebApp) -> None:
    web.mount_static("/static", STATIC_DIR)

    @web.route("GET", "/")
    def index(_request: Request) -> Response:
        return html_response(render_index(web.token))
