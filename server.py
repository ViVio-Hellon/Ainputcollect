"""Web の待ち受けだけを担当する（標準ライブラリの wsgiref ＋ スレッド）

python-web-tools は waitress で待ち受けているが、ラインPCには入れられないため、
標準ライブラリの `wsgiref` にスレッドを足して使う。相手は同じPCのブラウザー1つなので、
これで足りる。

【待機画面でも止められる】
本体を組み立てられなかったとき（フォルダの一部が欠けた・設定が壊れた など）、Python は
待機画面で理由を出したまま残る。そのあいだも stop.bat（`POST /api/shutdown`）に**答えて止まる**。
前は「起動しています」（503）と断っていたので、stop.bat が PID で止めるしかなく、
それもできないと Python が残り、アプリのフォルダを消せなくなった（all-tools で起きたこと）。

【待機画面と本体の入れ替え】（python-web-tools の boot_server.py と同じ考え方）
待ち受けを先に始めて、本体ができるまでは待機画面（`loading.html`）と
`/api/health`（ready=false）だけを答える。本体ができたら `Handover.install()` で
呼び先を差し替える。**待ち受けは開き直さない**（開き直すと、その瞬間の問い合わせが落ちる）。
"""
from __future__ import annotations

import hmac
import json
import os
import socket
import socketserver
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

from app_core import app_config
from app_core.logging_utils import get_logger
from app_core.web import Request, error_response, html_response, json_response, send

log = get_logger("server")

LOADING_PAGE = Path(__file__).resolve().parent / "loading.html"


class _ThreadingWSGIServer(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True
    # Windows の SO_REUSEADDR は「同じポートを2つで握れる」意味になるので付けない
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif os.name == "posix":
            # Linux / macOS の SO_REUSEADDR は「閉じた直後（TIME_WAIT）のポートを使い直せる」
            # 意味だけで、待ち受け中のポートは奪えない（開発機で起動し直すとポートが変わらないように）
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        socketserver.TCPServer.server_bind(self)
        # HTTPServer.server_bind は socket.getfqdn() を呼ぶ。社内ネットワークでは
        # 名前の逆引きに数秒かかることがあるので、呼ばずに済ませる
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)
        self.setup_environ()


class _LogStream:
    """wsgiref が標準エラーへ書くもの（通信の途中で切られたときの記録など）をログへ回す。

    Start.vbs は pythonw で起動するので sys.stderr が None になる。wsgiref はそこへ
    書こうとして AttributeError を起こし、その要求のスレッドが黙って落ちる。
    """

    def write(self, text: str) -> int:
        text = text.strip()
        if text:
            log.debug("wsgiref: %s", text)
        return len(text)

    def flush(self) -> None:
        pass


class _QuietHandler(WSGIRequestHandler):
    """1要求ごとに標準エラーへ行を出さない（pythonw では出す先も無い）。"""

    def get_stderr(self):
        return _LogStream()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.debug("%s - %s", self.address_string(), format % args)

    def address_string(self) -> str:
        return str(self.client_address[0])


class BootApp:
    """本体ができるまで、待機画面と /api/health だけを答える WSGI アプリ。"""

    def __init__(self, port: int, token: str) -> None:
        self.port = port
        self.token = token
        self.stage = "アプリを準備しています"
        self.startup_error = ""
        self.started_at = time.time()
        #: 止める合図を受けたら呼ぶ（start_app の request_stop）。まだ無ければ 503 で断る
        self.on_shutdown: Optional[Callable[[str], None]] = None

    def mark_stage(self, stage: str) -> None:
        self.stage = stage

    def mark_error(self, message: str) -> None:
        self.startup_error = message
        self.stage = "起動に失敗しました"

    def health(self) -> dict:
        """本体の /api/health と同じ形（ready=false）。"""
        return {
            "app_id": app_config.app_id(),
            "display_name": app_config.display_name(),
            "version": app_config.version(),
            "app_root": str(app_config.APP_ROOT),
            "port": self.port,
            "pid": os.getpid(),
            "ready": False,
            "stage": self.stage,
            "startup_error": self.startup_error,
            "uptime_sec": round(time.time() - self.started_at, 1),
            "job": None,
        }

    def shutdown(self, request: Request):
        """待機画面のあいだの停止。鍵（app.lock の token）を確かめてから止める。"""
        given = request.header("X-Tool-Token") or str(request.json().get("token", ""))
        if not given or not hmac.compare_digest(given.encode("utf-8"), self.token.encode("utf-8")):
            return error_response("token", "鍵が違います", 403)
        if self.on_shutdown is None:
            return error_response("starting", "起動しています。しばらくお待ちください。", 503)
        reason = str(request.json().get("reason") or "停止の要求（待機画面のあいだ）")[:120]
        timer = threading.Timer(0.2, self.on_shutdown, args=(reason,))
        timer.daemon = True
        timer.start()
        return json_response({"stopped": True, "stage": self.stage})

    def __call__(self, environ: dict, start_response: Callable):
        request = Request.from_environ(environ)
        if request.path == "/api/health":
            return send(json_response(self.health()), start_response)
        if request.path == "/api/shutdown" and request.method == "POST":
            return send(self.shutdown(request), start_response)
        if request.path in ("/", ""):
            try:
                page = LOADING_PAGE.read_text(encoding="utf-8")
            except OSError:
                page = ("<!doctype html><meta charset='utf-8'><title>起動中</title>"
                        "<p>起動しています…</p><script>setTimeout(()=>location.reload(),800)</script>")
            page = page.replace("{{display_name}}", app_config.display_name()) \
                       .replace("{{version}}", app_config.version_label())
            return send(html_response(page), start_response)
        return send(error_response("starting", "起動しています。しばらくお待ちください。", 503),
                    start_response)


class Handover:
    """WSGI の呼び先を1つ持ち、あとから差し替えられるようにする。"""

    def __init__(self, first: Callable) -> None:
        self._app = first
        self._lock = threading.Lock()
        self.handed_over = False

    def install(self, app: Callable) -> None:
        with self._lock:
            self._app = app
            self.handed_over = True
        log.info("待ち受けを本体へ引き継ぎました")

    def __call__(self, environ: dict, start_response: Callable):
        with self._lock:
            app = self._app
        return app(environ, start_response)


class AppServer:
    """待ち受けを始めて、止める。"""

    def __init__(self, app: Callable, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.httpd = _ThreadingWSGIServer((host, port), _QuietHandler)
        self.httpd.set_app(app)
        self._thread: Optional[threading.Thread] = None
        self.stopped = threading.Event()

    def run_in_background(self) -> threading.Thread:
        self._thread = threading.Thread(target=self._serve, name="http-server", daemon=True)
        self._thread.start()
        log.info("待ち受けを始めました: http://%s:%s/", self.host, self.port)
        return self._thread

    def _serve(self) -> None:
        try:
            self.httpd.serve_forever(poll_interval=0.3)
        finally:
            self.stopped.set()

    def stop(self) -> None:
        """待ち受けを止める（どのスレッドから呼んでもよい）。"""
        if self.stopped.is_set() and self._thread is None:
            return
        try:
            self.httpd.shutdown()
        except Exception:  # noqa: BLE001 - 止める途中の失敗で終了を妨げない
            pass
        try:
            self.httpd.server_close()
        except OSError:
            pass
        self.stopped.set()
        log.info("待ち受けを止めました")
