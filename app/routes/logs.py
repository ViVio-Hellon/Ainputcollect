"""ログ ── エラーの一覧・なぜなぜシート・CSV・画面のエラーの受け口

    GET  /api/log/events                    一覧（start / end / scope / terminal / q）
    GET  /api/log/event/<番号>              なぜなぜシート1枚（それまでの経過つき）
    POST /api/log/event/<番号>/analysis     なぜなぜを残す
    POST /api/log/csv                       いまの絞り込みのまま CSV へ（ログの置き場所の「書き出し」）
    POST /api/log/client                    画面（ブラウザー）で起きたエラー・繋がらなかったこと

ViVio-Hellon/vba-daily-report-python-migration の `app/routes/logs.py` と同じ約束。
判断（何を一覧に出すか・経過をどこまで拾うか・シートの形）は `app_core/event_rules.py`、
ファイルを読むのは `app_core/event_log.py`。ここは受け取って渡すだけ。
CSV は**ダウンロードさせない**。ログの置き場所に保存して、その場所を返す。
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta

from app_core import event_log
from app_core import event_rules as rule
from app_core.logging_utils import get_logger
from app_core.web import Request, Response, WebApp, error_response, json_response

log = get_logger("logs")

#: 一覧の既定の期間（日）。探しに来た人が見たいのは最近のもの
DEFAULT_DAYS = 7
#: いちどに読む最大の期間（日）
MAX_DAYS = 93
#: 画面のエラーの受け口は、壊れた画面が同じエラーを毎秒送ってくることがある。1分に30件まで
CLIENT_PER_MINUTE = 30
#: あとから届いた画面のエラー（アプリが止まっていて送れなかったもの）を受ける古さ（日）
LATE_DAYS = 7

_client_lock = threading.Lock()
_client_window: dict = {"start": 0.0, "count": 0}


def _period(source: dict) -> tuple[date, date]:
    today = date.today()
    try:
        end = date.fromisoformat(str(source.get("end", "") or today.isoformat()))
    except ValueError:
        end = today
    try:
        start = date.fromisoformat(str(source.get("start", "")
                                       or (end - timedelta(days=DEFAULT_DAYS - 1)).isoformat()))
    except ValueError:
        start = end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        start, end = end, start
    if (end - start).days >= MAX_DAYS:
        start = end - timedelta(days=MAX_DAYS - 1)
    return start, end


def _filters(source: dict) -> dict:
    scope = source.get("scope", rule.DEFAULT_SCOPE)
    return {"scope": scope if scope in rule.SCOPES else rule.DEFAULT_SCOPE,
            "terminal": str(source.get("terminal", "") or ""),
            "text": str(source.get("q", "") or "")}


def _not_found(event_id: str) -> Response:
    return error_response("not_found", f"番号 {event_id} の記録が見つかりません"
                          "（番号の打ち間違いか、ログの置き場所を変える前の記録です）。", 404)


def register(web: WebApp) -> None:

    @web.route("GET", "/api/log/events")
    def events(request: Request) -> Response:
        start, end = _period(request.query)
        filters = _filters(request.query)
        records = event_log.load(start, end)
        picked = rule.select(records, **filters)
        notes = event_log.analyses()
        counts = {key: sum(1 for r in records if r.get("kind") in kinds)
                  for key, kinds in rule.SCOPES.items()}
        return json_response({
            "rows": [rule.list_row(r, notes.get(str(r.get("id", "")))) for r in picked],
            "start": start.isoformat(), "end": end.isoformat(),
            "filters": filters, "counts": counts,
            "terminals": event_log.terminals(records),
            "status": event_log.status(),
            "scopes": [{"key": k, "label": v} for k, v in rule.SCOPE_LABELS.items()],
            "open_errors": event_log.open_errors(),
        })

    @web.route("GET", "/api/log/open")
    def open_count(_request: Request) -> Response:
        return json_response({"open_errors": event_log.open_errors()})

    @web.route("GET", "/api/log/event/*")
    def event(request: Request) -> Response:
        event_id = request.path.rsplit("/", 1)[-1]
        target, records = event_log.find(event_id)
        if target is None:
            return _not_found(event_id)
        steps = rule.timeline(records, target)
        note = event_log.analyses().get(event_id)
        return json_response({"sheet": rule.sheet(target, steps, note),
                              "why_count": rule.WHY_COUNT,
                              "statuses": [{"key": k, "label": v}
                                           for k, v in rule.STATUS_LABELS.items()]})

    @web.route("POST", "/api/log/event/*")
    def save_analysis(request: Request) -> Response:
        parts = request.path.rstrip("/").split("/")
        if len(parts) < 2 or parts[-1] != "analysis":
            return error_response("not_found", "見つかりません", 404)
        event_id = parts[-2]
        target, records = event_log.find(event_id)
        if target is None:
            return _not_found(event_id)
        note = event_log.save_analysis(event_id, request.json())
        log.info("なぜなぜを残しました: %s (%s)", event_id, rule.STATUS_LABELS.get(note["status"], ""))
        return json_response({"sheet": rule.sheet(target, rule.timeline(records, target), note),
                              "message": f"{event_id} のなぜなぜを残しました"})

    @web.route("POST", "/api/log/csv")
    def export_csv(request: Request) -> Response:
        body = request.json()
        start, end = _period(body)
        records = rule.select(event_log.load(start, end), limit=100_000, **_filters(body))
        if not records:
            return error_response("empty", "この絞り込みでは1件もありません。", 422)
        try:
            path = event_log.export_csv(records, event_log.analyses())
        except OSError as exc:
            return error_response("write_failed", f"CSVを書けませんでした: {exc}", 422)
        return json_response({"path": str(path), "folder": str(path.parent), "rows": len(records),
                              "message": f"{len(records)}件をCSVに書き出しました: {path}"})

    @web.route("POST", "/api/log/client")
    def client_error(request: Request) -> Response:
        """画面で起きたエラー。**番号を返す**（画面に出してもらう）。"""
        now = datetime.now()
        with _client_lock:
            if time.monotonic() - _client_window["start"] > 60:
                _client_window.update(start=time.monotonic(), count=0)
            _client_window["count"] += 1
            if _client_window["count"] > CLIENT_PER_MINUTE:
                return json_response({"id": "", "skipped": True})
        body = request.json()
        at = now
        late = ""
        happened = rule.parse_at(body.get("at"))
        if happened is not None:
            if happened.tzinfo is not None:
                happened = happened.astimezone().replace(tzinfo=None)
            if timedelta(0) <= now - happened <= timedelta(days=LATE_DAYS):
                at = happened
                if now - happened > timedelta(seconds=30):
                    late = (f"アプリが止まっていて送れなかったので、"
                            f"{now:%m/%d %H:%M:%S} にあとから届いた")
        fields = event_log.base_fields()
        fields.update({
            "screen": rule.clip(body.get("screen") or fields.get("screen") or "", 40),
            "label": rule.clip(body.get("label") or "画面のエラー", 80),
            "message": rule.clip(body.get("message"), rule.MESSAGE_MAX),
            "where": rule.clip(body.get("where"), 200),
            "cause": rule.clip(body.get("kind") or "error", 40),
            "trace": rule.clip(body.get("stack"), rule.TRACE_MAX),
            "crumbs": [rule.clip(c, 120) for c in list(body.get("crumbs") or [])[-20:]],
            "version": str(body.get("version") or fields.get("version") or ""),
            "late": late,
        })
        if body.get("tab"):
            fields["tab"] = rule.clip(body.get("tab"), 24)
        fields.pop("action", None)
        fields.pop("request", None)
        item = rule.make(rule.KIND_CLIENT, at=at, **fields)
        event_log.record(item)
        log.warning("画面のエラー: %s (%s)", item["message"], item["screen"],
                    extra={"event_id": item["id"]})
        return json_response({"id": item["id"]})
