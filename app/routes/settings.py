"""置き場所の設定（「設定」の画面）

    GET  /api/settings          いまの置き場所・どこで決まったか・既定
    POST /api/settings/check    保存する前に確かめる {"values": {...}}
    POST /api/settings          保存する {"values": {...}, "force": false} / 既定に戻す {"reset": true}
    POST /api/settings/browse   フォルダーを選ぶ画面を出す {"key": "log_dir", "initial": "…"}

保存先は**この端末・この利用者だけ**（`%LOCALAPPDATA%\\AinputCollect\\settings.json`）。
共有の config/ainput.json は書き換えない（全端末が変わってしまうため）。

使えない場所は保存しない（422 と理由）。ただし元フォルダは、共有に一時的に
届かないだけのこともあるので、画面で「それでも保存する」を選べば保存する（force）。
"""
from __future__ import annotations

from app import config
from app.services import places
from app_core import event_log, user_settings
from app_core.logging_utils import get_logger
from app_core.web import Request, Response, WebApp, error_response, json_response

log = get_logger("settings")


def settings_json() -> dict:
    s = config.load()
    chosen = user_settings.load()
    current = {"source_dir": s.source_dir, "export_dir": s.export_dir, "log_dir": s.log_dir}
    rows = []
    for key, (label, env) in config.PLACES.items():
        origin = s.origins.get(key, "default")
        rows.append({
            "key": key, "label": label,
            "value": chosen.get(key, ""),
            "path": str(current[key]),
            "origin": origin,
            "origin_label": config.ORIGIN_LABELS.get(origin, origin),
            "default": s.defaults.get(key, ""),
            "env": env if origin == "env" else "",
        })
    return {"places": rows, "file": str(user_settings.path()),
            "problem": s.load_error, "log": event_log.status()}


def _values(body: dict) -> dict:
    raw = body.get("values") if isinstance(body.get("values"), dict) else {}
    # エクスプローラーの「パスのコピー」の引用符は取って残す
    return {key: places.clean(raw.get(key)) for key in config.PLACES if key in raw}


def register(web: WebApp) -> None:

    @web.route("GET", "/api/settings")
    def get_settings(_request: Request) -> Response:
        return json_response(settings_json())

    @web.route("POST", "/api/settings/check")
    def check(request: Request) -> Response:
        values = _values(request.json())
        return json_response({"checks": [c.to_json() for c in places.check_all(values)]})

    @web.route("POST", "/api/settings")
    def save(request: Request) -> Response:
        body = request.json()
        before = config.load()
        if body.get("reset"):
            values = {key: "" for key in config.PLACES}
        else:
            values = _values(body)
            if not values:
                return error_response("values", "保存する置き場所がありません。", 400)
        checks = places.check_all({**user_settings.load(), **values}, prepare=True)
        checks = [c for c in checks if c.key in values]
        bad = [c for c in checks if c.level == places.BAD]
        hard = [c for c in bad if c.key != "source_dir"]
        # 既定に戻すときは、元フォルダは config/ainput.json の値（全端末の既定）を信じる
        if hard or (bad and not (body.get("force") or body.get("reset"))):
            first = (hard or bad)[0]
            return error_response(
                "place", f"{first.label}: {first.text}", 422, field_name=first.key,
                checks=[c.to_json() for c in checks],
                can_force=not hard)
        try:
            saved = user_settings.save(values)
        except OSError as exc:
            return error_response("save_failed", f"設定を保存できませんでした（{exc}）。", 422)
        after = config.load()
        changes = []
        for key, (label, _env) in config.PLACES.items():
            old, new = str(getattr(before, key)), str(getattr(after, key))
            if old != new:
                changes.append(f"{label}: {old} → {new}")
        if before.log_dir != after.log_dir:
            event_log.reset()
        message = "置き場所を保存しました。" if changes else "置き場所は変わっていません。"
        if changes:
            log.info("置き場所を変えました（%s）: %s", saved, " / ".join(changes))
            event_log.note(" / ".join(changes), label="置き場所を変えました")
        locked = [r["label"] for r in settings_json()["places"] if r["origin"] == "env"]
        if locked:
            message += f"（{'、'.join(locked)}は環境変数で決まっているので、そちらが使われます）"
        return json_response({"message": message, "changes": changes,
                              "checks": [c.to_json() for c in checks], **settings_json()})

    @web.route("POST", "/api/settings/browse")
    def browse(request: Request) -> Response:
        body = request.json()
        try:
            chosen = places.browse(str(body.get("key", "")), str(body.get("initial", "")))
        except places.PlaceError as exc:
            return error_response(exc.code, str(exc), 409 if exc.code == "busy" else 422)
        return json_response({"path": chosen, "cancelled": not chosen})
