"""標準ライブラリだけで動く、小さな Web の土台（WSGI）

python-web-tools は Flask で画面と API を作っているが、ラインPCには Flask を
入れられないため、ここで必要な分だけを書いた。約束は python-web-tools と揃える。

- 断りの形は `{"error": {"code", "message", "field"}}`。種類は HTTP の状態番号で分ける
  （400 入力の形がおかしい / 422 業務として断る / 403 資格が無い / 409 先に何かが動いている）
- `/api/` は起動ごとの鍵（`X-Tool-Token`）を求める。`/api/health` だけは鍵なしで答える
  （業務データを返さない。ランチャーと多重起動の判定が使う）
- 待ち受けは 127.0.0.1 だけ。Host が 127.0.0.1 / localhost 以外なら断る
  （悪意あるサイトが自分のドメインを 127.0.0.1 に向ける手口を防ぐ）
- 別のオリジンから来た POST は、鍵があっても断る
- 思わぬ例外は 500 で返し、文言にエラー番号を入れる（ログのエラー記録と同じ番号）
"""
from __future__ import annotations

import hmac
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import parse_qsl

from . import logging_utils
from .logging_utils import get_logger

log = get_logger("web")

TOKEN_HEADER = "X-Tool-Token"
MAX_BODY_BYTES = 256 * 1024
PUBLIC_API = ("/api/health",)

# Windows の mimetypes はレジストリを読むため、.js が text/plain になる端末がある。
# 配るファイルの種類は決まっているので、表で固定する
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}

_REASONS = {200: "OK", 202: "Accepted", 204: "No Content", 302: "Found",
            400: "Bad Request", 403: "Forbidden", 404: "Not Found",
            405: "Method Not Allowed", 409: "Conflict", 413: "Payload Too Large",
            422: "Unprocessable Entity", 500: "Internal Server Error",
            503: "Service Unavailable"}


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes = b""

    @classmethod
    def from_environ(cls, environ: dict) -> "Request":
        headers = {}
        for key, value in environ.items():
            if key.startswith("HTTP_"):
                headers[key[5:].replace("_", "-").lower()] = value
        if environ.get("CONTENT_TYPE"):
            headers["content-type"] = environ["CONTENT_TYPE"]
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        body = b""
        if 0 < length <= MAX_BODY_BYTES:
            body = environ["wsgi.input"].read(length)
        elif length > MAX_BODY_BYTES:
            headers["x-too-large"] = "1"
        raw_path = environ.get("PATH_INFO", "/") or "/"
        # wsgiref は PATH_INFO を latin-1 の文字列で渡す（PEP 3333）。UTF-8 に読み直す
        try:
            path = raw_path.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            path = raw_path
        return cls(method=environ.get("REQUEST_METHOD", "GET").upper(), path=path,
                   query=dict(parse_qsl(environ.get("QUERY_STRING", ""), keep_blank_values=True)),
                   headers=headers, body=body)

    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")

    def json(self) -> dict:
        if not self.body:
            return {}
        try:
            value = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    headers: list[tuple[str, str]] = field(default_factory=list)

    def header(self, name: str) -> str:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return ""

    def json(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


def json_response(payload: object, status: int = 200) -> Response:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return Response(status, body, [("Content-Type", CONTENT_TYPES[".json"]),
                                   ("Cache-Control", "no-store")])


def error_response(code: str, message: str, status: int, *, field_name: str = "",
                   **extra) -> Response:
    """断りの形を1つにする（画面は `error.message` をそのまま出す）。"""
    payload = {"error": {"code": code, "message": message, "field": field_name}}
    payload.update(extra)
    return json_response(payload, status)


def html_response(text: str, status: int = 200) -> Response:
    return Response(status, text.encode("utf-8"), [("Content-Type", CONTENT_TYPES[".html"]),
                                                   ("Cache-Control", "no-store")])


def empty_response(status: int = 204) -> Response:
    return Response(status, b"", [("Cache-Control", "no-store")])


Handler = Callable[[Request], Response]


class WebApp:
    """ルート表を持つ WSGI アプリ。"""

    def __init__(self, *, token: str, port: int) -> None:
        self.token = token
        self.port = port
        self._routes: dict[tuple[str, str], Handler] = {}
        self._static: list[tuple[str, Path]] = []

    # -- 登録 ------------------------------------------------------------
    def route(self, method: str, path: str) -> Callable[[Handler], Handler]:
        def register(func: Handler) -> Handler:
            self._routes[(method.upper(), path)] = func
            return func
        return register

    def mount_static(self, prefix: str, directory: Path) -> None:
        self._static.append((prefix.rstrip("/") + "/", Path(directory).resolve()))

    # -- 判定 ------------------------------------------------------------
    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def has_token(self, request: Request) -> bool:
        """鍵は X-Tool-Token で受け取る。画面を閉じるときの合図（sendBeacon）は
        見出しを付けられないので、本文の "token" でも受け取る。"""
        given = request.header(TOKEN_HEADER) or str(request.json().get("token", ""))
        return bool(given) and hmac.compare_digest(given.encode("utf-8"),
                                                   self.token.encode("utf-8"))

    # -- 応答 ------------------------------------------------------------
    def handle(self, request: Request) -> Response:
        if request.header("host").lower() not in self.allowed_hosts():
            return error_response("forbidden_host", "許可されていない宛先です", 403)
        origin = request.header("origin")
        if request.method == "POST" and origin and \
                origin not in {f"http://{h}" for h in self.allowed_hosts()}:
            return error_response("forbidden_origin", "別のサイトからの要求は受け付けません", 403)
        if request.header("x-too-large"):
            return error_response("too_large", "要求が大きすぎます", 413)
        if request.path.startswith("/api/") and request.path not in PUBLIC_API \
                and not self.has_token(request):
            # 再起動したサーバーに古い画面が話しかけている。画面に再読み込みを促させる
            return error_response("token", "この画面は古くなりました。画面を開き直してください。",
                                  403, reload=True)
        method = "GET" if request.method == "HEAD" else request.method
        handler = self._routes.get((method, request.path))
        if handler is None:
            if method == "GET":
                static = self._serve_static(request.path)
                if static is not None:
                    return static
            if any(path == request.path for (_m, path) in self._routes):
                return error_response("method", "この操作はできません", 405)
            if request.path.startswith("/api/"):
                return error_response("not_found", "見つかりません", 404)
            return Response(404, "見つかりません".encode("utf-8"),
                            [("Content-Type", CONTENT_TYPES[".txt"])])
        return self._call(handler, request)

    def _call(self, handler: Handler, request: Request) -> Response:
        quiet = request.path in ("/api/health", "/api/alive", "/api/jobs") \
            or not request.path.startswith("/api/")
        token = logging_utils.begin_operation(
            {"id": logging_utils.new_operation_id(), "path": request.path})
        try:
            if not quiet:
                log.info("%s %s", request.method, request.path)
            return handler(request)
        except Exception as exc:  # noqa: BLE001 - 1件の失敗でサーバーを止めない
            ref = logging_utils.new_error_ref()
            log.exception("要求の処理に失敗しました: %s %s", request.method, request.path,
                          extra={"ref": ref})
            return error_response("internal", f"思わぬエラーが起きました（エラー番号 {ref}）。"
                                  f"{exc}", 500, ref=ref)
        finally:
            logging_utils.end_operation(token)

    def _serve_static(self, path: str) -> Optional[Response]:
        for prefix, folder in self._static:
            if not path.startswith(prefix):
                continue
            target = (folder / path[len(prefix):]).resolve()
            try:
                target.relative_to(folder)
            except ValueError:
                return error_response("forbidden_path", "許可されていない場所です", 403)
            if not target.is_file():
                return None
            kind = CONTENT_TYPES.get(target.suffix.lower())
            if kind is None:
                return None  # 配る予定の無い種類のファイルは返さない
            return Response(200, target.read_bytes(), [("Content-Type", kind),
                                                       ("Cache-Control", "no-cache")])
        return None

    # -- WSGI -----------------------------------------------------------
    def __call__(self, environ: dict, start_response: Callable) -> Iterable[bytes]:
        response = self.handle(Request.from_environ(environ))
        return send(response, start_response, head=environ.get("REQUEST_METHOD") == "HEAD")


def send(response: Response, start_response: Callable, *, head: bool = False) -> list[bytes]:
    status = f"{response.status} {_REASONS.get(response.status, 'Status')}"
    headers = list(response.headers)
    headers.append(("Content-Length", str(len(response.body))))
    headers.append(("X-Content-Type-Options", "nosniff"))
    start_response(status, headers)
    return [b""] if head else [response.body]


def call(app: Callable, method: str, path: str, *, port: int, token: str = "",
         body: Optional[dict] = None, query: str = "", headers: Optional[dict] = None) -> Response:
    """試験用: WSGI アプリへ1回だけ要求を送り、`Response` で受け取る。"""
    import io
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    environ = {
        "REQUEST_METHOD": method, "PATH_INFO": path.encode("utf-8").decode("latin-1"),
        "QUERY_STRING": query, "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/json", "wsgi.input": io.BytesIO(raw),
        "HTTP_HOST": f"127.0.0.1:{port}",
    }
    if token:
        environ["HTTP_X_TOOL_TOKEN"] = token
    for key, value in (headers or {}).items():
        environ["HTTP_" + key.upper().replace("-", "_")] = value
    captured: dict = {}

    def start_response(status, response_headers):
        captured["status"] = int(status.split()[0])
        captured["headers"] = response_headers

    chunks = app(environ, start_response)
    return Response(captured["status"], b"".join(chunks), captured["headers"])

