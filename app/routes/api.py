"""業務の API（画面から呼ぶ）

    GET  /api/state         いま取り込んである月・日ごとの件数・元ファイルが変わったか・設定
    POST /api/month/load    取込を始める {"yyyymm": "202407"}（202 / 400 / 409）
    POST /api/collect       同じもの（VER1.2.1 までの道。画面はもう使わない）

【取込の道を /api/collect から変えた理由】（VER1.2.2）
広告・追跡を止めるブラウザーの拡張機能やセキュリティソフトは、アクセス解析の送り先に
よく使われる「/api/collect」「/collect」を含む URL を止めることがある。止められると
要求はアプリに届かず、画面には「通信が途中で切れました」（Failed to fetch）とだけ出る。
ラインPCで「取込」だけが一度も通らなかった記録がこの形だったので、その種の言葉を含まない道にした。
    GET  /api/jobs          取込の進捗
    GET  /api/cancels       キャンセル一覧（格納シート相当）と詳細30項目
    GET  /api/reasoned      理由付き登録の一覧（Q16。キャンセルではない登録で、理由が入っている行）
    GET  /api/lot?no=…      ロット履歴（摘出シート相当）
    POST /api/export        CSV に保存 {"kind": "cancels"} / {"kind": "reasoned"} / {"kind": "lot", "no": "…"}
    POST /api/open-folder   フォルダーをエクスプローラーで開く {"which": "export" | "log" | "source"}（Windows のみ）

業務の判断はすべてここから先（services）で行い、画面は返した形を表に並べるだけ。
"""
from __future__ import annotations

import os
from dataclasses import asdict
from datetime import datetime

from app import config
from app.repositories import csv_store
from app.services import collect, lot_history, state
from app_core import jobs
from app_core.logging_utils import get_logger
from app_core.web import Request, Response, WebApp, error_response, json_response

log = get_logger("api")


class _Outcome:
    """取込の結果（jobs が summary() と ok を見る）。"""

    def __init__(self, ok: bool, text: str) -> None:
        self.ok = ok
        self._text = text

    def summary(self) -> str:
        return self._text


def job_json(job) -> dict:
    data = asdict(job)
    data["elapsed_sec"] = round(job.elapsed_sec, 1)
    return data


def register(web: WebApp) -> None:

    @web.route("GET", "/api/state")
    def get_state(_request: Request) -> Response:
        settings = config.load()
        result = state.current()
        registry = jobs.get_registry()
        running = registry.running()
        recent = registry.recent()
        payload = {
            "loaded": result is not None,
            "settings": {
                "source_dir": str(settings.source_dir),
                "export_dir": str(settings.export_dir),
                "log_dir": str(settings.log_dir),
                "origins": settings.origins,
                "file_pattern": f"{settings.file_prefix}YYYYMM*.xlsx",
                "sheet_name": settings.sheet_name,
                "problem": settings.load_error,
            },
            "job": job_json(running) if running else None,
            "last_job": job_json(recent[0]) if recent else None,
        }
        if result is not None:
            first, last = result.period
            cancels = state.cancel_list()
            reasoned = state.reasoned_list()
            payload.update({
                "yyyymm": result.yyyymm,
                "month_label": f"{result.yyyymm[:4]}年{result.yyyymm[4:]}月分",
                "files": result.files,
                "period": {"first": first, "last": last},
                "loaded_at": datetime.fromtimestamp(result.loaded_at).strftime("%Y/%m/%d %H:%M"),
                "cancel_count": len(cancels.rows) if cancels else 0,
                "reasoned_count": len(reasoned.rows) if reasoned else 0,
                "days": [{
                    "file": d.file_name, "sheet": d.sheet_name, "has_sheet": d.has_sheet,
                    "rows": max(0, d.last_row - 5), "registrations": d.registrations,
                    "continuations": d.continuations, "cancels": d.cancels,
                    "reasoned": d.reasoned,
                    "first_at": d.first_at, "last_at": d.last_at,
                } for d in result.days],
                "changed": collect.changed_files(result, settings),
            })
        return json_response(payload)

    @web.route("POST", "/api/month/load")
    @web.route("POST", "/api/collect")
    def start_collect(request: Request) -> Response:
        body = request.json()
        try:
            yyyymm = collect.validate_month(body.get("yyyymm"))
        except collect.CollectError as exc:
            return error_response(exc.code, str(exc), 400, field_name="yyyymm")

        def work(progress) -> _Outcome:
            try:
                result = collect.run(yyyymm, progress)
            except collect.CollectError as exc:
                log.info("取込を止めました（%s）: %s", yyyymm, exc)
                return _Outcome(False, str(exc))
            state.set_result(result)
            cancels = state.cancel_list()
            reasoned = state.reasoned_list()
            return _Outcome(True, f"{result.files}ファイルを取り込みました。"
                                  f"キャンセル {len(cancels.rows) if cancels else 0}件・"
                                  f"理由付き登録 {len(reasoned.rows) if reasoned else 0}件")

        try:
            job = jobs.get_registry().start("collect", f"{yyyymm[:4]}年{yyyymm[4:]}月分の取込", work)
        except jobs.JobBusy as exc:
            return error_response("busy", f"{exc.running.label}の途中です。終わるまでお待ちください。", 409)
        return json_response({"job": job_json(job)}, 202)

    @web.route("GET", "/api/jobs")
    def get_jobs(_request: Request) -> Response:
        registry = jobs.get_registry()
        running = registry.running()
        return json_response({"running": job_json(running) if running else None,
                              "recent": [job_json(j) for j in registry.recent()[:5]]})

    @web.route("GET", "/api/cancels")
    def get_cancels(_request: Request) -> Response:
        cancels = state.cancel_list()
        if cancels is None:
            return json_response({"loaded": False, "rows": [], "lots": [], "count": 0})
        payload = cancels.to_json()
        payload["loaded"] = True
        return json_response(payload)

    @web.route("GET", "/api/reasoned")
    def get_reasoned(_request: Request) -> Response:
        reasoned = state.reasoned_list()
        if reasoned is None:
            return json_response({"loaded": False, "rows": [], "lots": [], "count": 0})
        payload = reasoned.to_json()
        payload["loaded"] = True
        return json_response(payload)

    @web.route("GET", "/api/lot")
    def get_lot(request: Request) -> Response:
        try:
            history = state.lot(request.query.get("no", ""))
        except lot_history.LotError as exc:
            status = 409 if exc.code == "not_loaded" else 400
            return error_response(exc.code, str(exc), status, field_name="no")
        return json_response(history.to_json())

    @web.route("POST", "/api/export")
    def export(request: Request) -> Response:
        body = request.json()
        kind = body.get("kind")
        result = state.current()
        if result is None:
            return error_response("not_loaded", "先に「取込」で年月を指定して取り込んでください。", 409)
        settings = config.load()
        if kind == "cancels":
            cancels = state.cancel_list()
            header = cancels.header.to_json()
            rows = [r.values for r in cancels.rows]
            base = f"キャンセル一覧_{result.yyyymm}"
        elif kind == "reasoned":
            reasoned = state.reasoned_list()
            header = reasoned.header.to_json()
            rows = [r.values for r in reasoned.rows]
            base = f"理由付き登録_{result.yyyymm}"
        elif kind == "lot":
            try:
                history = state.lot(body.get("no", ""))
            except lot_history.LotError as exc:
                return error_response(exc.code, str(exc), 400, field_name="no")
            header = history.header.to_json()
            rows = [r["values"] for r in history.table()]
            base = f"ロット履歴_{history.keyword}_{result.yyyymm}"
        else:
            return error_response("kind", "保存するものを選んでください。", 400)
        try:
            path = csv_store.write(settings.export_dir, base, header, rows)
        except csv_store.ExportError as exc:
            return error_response("export_failed", str(exc), 422)
        log.info("CSV に保存しました: %s（%d行）", path, len(rows))
        return json_response({"path": str(path), "folder": str(path.parent), "rows": len(rows)})

    @web.route("POST", "/api/open-folder")
    def open_folder(request: Request) -> Response:
        settings = config.load()
        which = str(request.json().get("which") or "export")
        folders = {"export": settings.export_dir, "log": settings.log_dir,
                   "source": settings.source_dir}
        if which not in folders:
            return error_response("which", "開くフォルダーを選んでください。", 400)
        folder = folders[which]
        if not hasattr(os, "startfile"):
            return error_response("unsupported", f"このPCではフォルダーを開けません。場所: {folder}", 422)
        try:
            if which != "source":
                folder.mkdir(parents=True, exist_ok=True)  # 元フォルダは作らない（読むだけ）
            os.startfile(str(folder))  # type: ignore[attr-defined]
        except OSError as exc:
            return error_response("open_failed", f"{folder} を開けませんでした（{exc}）。", 422)
        return json_response({"opened": str(folder)})
