"""利用者の操作（窓のボタン1つぶん）── 画面の部品を知らない層

窓（`desktop/`）はここを呼んで、返ってきた形を並べるだけ。業務の判断はすべて
ここから先（services・repositories）で行う。試験もここを呼んで確かめる。

断るときは `ops.Refused`（文言はそのまま利用者に見せる）。記録（操作・断り・エラー）は
呼ぶ側が `ops.perform` で包んで残す。

| 操作 | 関数 | 元（ブラウザー版の API） |
| --- | --- | --- |
| いまの状態 | `state_view` | GET /api/state |
| 取込を始める | `start_import` | POST /api/month/load（VER2.2.0 から期間） |
| カレンダーの印 | `file_dates` | （VER2.2.0 で追加） |
| 端末IDごと | `terminal_view`・`export_by_terminal`・`print_terminals`（一覧・履歴・CSV・印刷は `terminal=` で絞る） | （VER2.3.0 で追加） |
| 端末IDマスタ | `master_view`・`save_master`・`line_of` | （VER2.4.0 で追加） |
| キャンセル一覧・理由付き登録 | `rows_view` | GET /api/cancels・/api/reasoned |
| ロット履歴 | `lot` | GET /api/lot |
| CSV に保存 | `export` | POST /api/export |
| フォルダーを開く | `open_folder` | POST /api/open-folder |
| 置き場所 | `settings_view`・`check_places`・`save_places` | /api/settings |
| ログ | `log_list`・`log_sheet`・`save_analysis`・`export_log_csv` | /api/log/* |
| 印刷 | `print_rows`・`print_lot`・`print_sheet` | （VER2.1.0 で追加） |
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from app import config
from app.repositories import csv_store, source_files
from app.models import columns as C
import dataclasses

from app.services import cancels, collect, lot_history, places, printing, state, terminal_master, terminals
from app_core import app_config, event_log, jobs, shell_open, user_settings
from app_core import event_rules as rule
from app_core.logging_utils import get_logger
from app_core.ops import Refused

log = get_logger("actions")


# ------------------------------------------------------------------
# 取込
# ------------------------------------------------------------------
class _Outcome:
    """取込の結果（jobs が summary() と ok を見る）。"""

    def __init__(self, ok: bool, text: str) -> None:
        self.ok = ok
        self._text = text

    def summary(self) -> str:
        return self._text


def start_import(start: object, end: object = None) -> jobs.Job:
    """取込を別スレッドで始めて、すぐ戻る。進み具合は `jobs.get_registry()` で見る。

    `start_import("2024/07/01", "2024/07/15")` で期間、`start_import("202407")` でその月の全部。
    """
    try:
        span = collect.to_span(start, end)
    except collect.CollectError as exc:
        field = "end" if exc.code.startswith("end") else ("yyyymm" if exc.code.startswith("month") else "start")
        raise Refused(str(exc), code=exc.code, field=field) from exc

    def work(progress) -> _Outcome:
        try:
            result = collect.run(span, progress)
        except collect.CollectError as exc:
            log.info("取込を止めました（%s）: %s", span.label, exc)
            return _Outcome(False, str(exc))
        state.set_result(result)
        found = state.cancel_list()
        reasoned = state.reasoned_list()
        return _Outcome(True, f"{result.files}ファイルを取り込みました。"
                              f"キャンセル {found.events if found else 0}件・"
                              f"理由付き登録 {reasoned.events if reasoned else 0}件")

    try:
        return jobs.get_registry().start("collect", f"{span.label}の取込", work)
    except jobs.JobBusy as exc:
        raise Refused(f"{exc.running.label}の途中です。終わるまでお待ちください。", code="busy") from exc


def file_dates() -> set:
    """元フォルダにある日次ファイルの日付（カレンダーで印を付ける）。読めなければ空。"""
    settings = config.load()
    try:
        return {day for day, _path in source_files.list_dated_files(settings.source_dir, settings.file_prefix)}
    except OSError:
        return set()


# ------------------------------------------------------------------
# いまの状態
# ------------------------------------------------------------------
@dataclass
class DayRow:
    file: str
    sheet: str
    rows: int
    registrations: int
    continuations: int
    cancels: int
    reasoned: int
    period: str


@dataclass
class StateView:
    loaded: bool
    settings: config.Settings
    span: Optional[collect.Span] = None
    span_label: str = ""
    files: int = 0
    period: tuple = ("", "")
    loaded_at: str = ""
    cancel_count: int = 0
    reasoned_count: int = 0
    days: list = None          # list[DayRow]
    changed: list = None       # 取り込んだあとで変わった元ファイル
    terminals: list = None     # list[terminals.TerminalSummary]（端末IDごとの件数）

    @property
    def chips(self) -> list[str]:
        if not self.loaded:
            return ["まだ取り込んでいません"]
        out = [self.span_label, f"{self.files}ファイル"]
        if self.period[0]:
            out.append(f"記録 {self.period[0][5:16]} 〜 {self.period[1][5:16]}")
        out.append(f"取込 {self.loaded_at}")
        return out


def state_view() -> StateView:
    settings = config.load()
    result = state.current()
    if result is None:
        return StateView(loaded=False, settings=settings, days=[], changed=[], terminals=[])
    first, last = result.period
    found, reasoned = state.cancel_list(), state.reasoned_list()
    days = []
    for d in result.days:
        if d.first_at:
            period = f"{d.first_at[5:]} 〜 {d.last_at[5:]}"
        else:
            period = "記録なし" if d.has_sheet else "シートがありません"
        days.append(DayRow(d.file_name, d.sheet_name, max(0, d.last_row - 5), d.registrations,
                           d.continuations, d.cancels, d.reasoned, period))
    return StateView(
        loaded=True, settings=settings, span=result.span, span_label=result.span.label, files=result.files,
        period=(first, last),
        loaded_at=datetime.fromtimestamp(result.loaded_at).strftime("%Y/%m/%d %H:%M"),
        cancel_count=found.events if found else 0,
        reasoned_count=reasoned.events if reasoned else 0,
        days=days, changed=collect.changed_files(result, settings), terminals=terminal_view())


# ------------------------------------------------------------------
# キャンセル一覧・理由付き登録・ロット履歴
# ------------------------------------------------------------------
KIND_NAMES = {"cancels": "キャンセル一覧", "reasoned": "理由付き登録", "all": "格納シート"}


def rows_view(kind: str, terminal: str = "") -> Optional[cancels.CancelList]:
    """"cancels"（キャンセル一覧）・"reasoned"（理由付き登録）・"all"（格納シート＝取り込んだ全部の行）。
    取り込む前は None。

    `terminal` を渡すと、その端末IDの行だけにする（"" は全部の端末）。
    """
    if kind == "cancels":
        found = state.cancel_list()
    elif kind == "reasoned":
        found = state.reasoned_list()
    elif kind == "all":
        found = state.all_rows()
    else:
        raise ValueError(kind)
    return found.only(terminal) if found is not None else None


def lot(keyword: object, terminal: str = "") -> lot_history.LotHistory:
    """ロット履歴。`terminal` を渡すと、その端末IDで登録・キャンセルしたもの（と続き行）だけ。"""
    try:
        return state.lot(keyword).only(terminal)
    except lot_history.LotError as exc:
        raise Refused(str(exc), code=exc.code, field="no") from exc


def terminal_view() -> list:
    """端末IDごとの件数（list[terminals.TerminalSummary]）。取り込む前は空。

    ライン名は端末IDマスタから毎回引く（マスタを直したら、取り込み直さなくても変わる）。
    """
    master = terminal_master.load()
    return [dataclasses.replace(t, line=master.line_of(t.terminal)) for t in state.terminal_summary()]


def line_of(terminal: str) -> str:
    """端末IDのライン名（マスタに無ければ空）。"""
    return terminal_master.load().line_of(terminal) if terminal else ""


def _terminal_part(terminal: str) -> str:
    """ファイル名に付ける端末ID（_端末ID-I6_L-1。ライン名はマスタにあれば）。全部なら付けない。"""
    if not terminal:
        return ""
    line = line_of(terminal)
    return f"_端末ID-{terminal}" + (f"_{line}" if line else "")


# ------------------------------------------------------------------
# 端末IDマスタ（「設定」の「端末IDマスタ」）
# ------------------------------------------------------------------
def master_view() -> dict:
    """マスタの中身と、取り込んだデータにあってマスタに無い端末ID。"""
    master = terminal_master.load()
    data = master.to_json()
    data["dir"] = str(config.load().master_dir)
    data["bundled"] = str(terminal_master.bundled_path())
    data["unknown"] = [t.terminal for t in state.terminal_summary()
                       if t.terminal not in master.entries and t.terminal != terminals.BLANK]
    return data


def save_master(rows: list, stamp: str) -> dict:
    """マスタを保存する。`rows` は [{id, name}]、`stamp` は読んだときの master_view()["stamp"]。"""
    try:
        terminal_master.save(rows, expected_stamp=stamp)
    except terminal_master.MasterError as exc:
        raise Refused(str(exc), code=exc.code) from exc
    log.info("端末IDマスタを保存しました（%d台）", len(rows))
    return master_view()


def export_by_terminal(kind: str) -> list[tuple[str, Path, int]]:
    """キャンセル一覧・理由付き登録を、**端末IDごとに別の CSV** に分けて保存する。

    [(端末ID, 書いた場所, 行数)] を返す。行の無い端末のファイルは作らない。
    """
    if state.current() is None:
        raise Refused("先に「取込」で期間を選んで取り込んでください。", code="not_loaded")
    if kind not in KIND_NAMES:
        raise Refused("保存するものを選んでください。", code="kind")
    found = rows_view(kind)
    if not found.rows:
        raise Refused(f"{KIND_NAMES[kind]}は0件です。分けて保存するものがありません。", code="empty")
    written = []
    for terminal in found.terminals():
        path, rows = export(kind, terminal=terminal)
        written.append((terminal, path, rows))
    return written


def export(kind: str, no: str = "", terminal: str = "") -> tuple[Path, int]:
    """CSV に保存（ダウンロードではなく、保存先のフォルダーへ書く）。書いた場所と行数を返す。"""
    result = state.current()
    if result is None:
        raise Refused("先に「取込」で期間を選んで取り込んでください。", code="not_loaded")
    settings = config.load()
    if kind in KIND_NAMES:
        found = rows_view(kind, terminal)
        header = found.header.to_json()
        rows = [r.values for r in found.rows]
        base = f"{KIND_NAMES[kind]}_{result.span.key}{_terminal_part(terminal)}"
    elif kind == "lot":
        history = lot(no, terminal)
        header = history.header.to_json()
        rows = [r["values"] for r in history.table()]
        base = f"ロット履歴_{history.keyword}_{result.span.key}{_terminal_part(terminal)}"
    elif kind == "terminals":
        header = {"top": [{"text": f"端末IDごと {result.span.label}", "span": len(TERMINAL_HEADERS)}],
                  "names": TERMINAL_HEADERS}
        rows = [_terminal_line(t) for t in terminal_view()]
        base = f"端末IDごと_{result.span.key}"
    else:
        raise Refused("保存するものを選んでください。", code="kind")
    try:
        path = csv_store.write(settings.export_dir, base, header, rows)
    except csv_store.ExportError as exc:
        raise Refused(str(exc), code="export_failed") from exc
    log.info("CSV に保存しました: %s（%d行）", path, len(rows))
    return path, len(rows)


TERMINAL_HEADERS = ["ライン", "端末ID", "ﾄｳﾛｸ", "続き行", "ｷｬﾝｾﾙ", "理由付き登録", "日数", "最初の記録", "最後の記録"]


def _terminal_line(t) -> list[str]:
    return [t.name, t.terminal, str(t.registrations), str(t.continuations), str(t.cancels), str(t.reasoned),
            str(t.days), t.first_at, t.last_at]


def open_folder(which: str) -> Path:
    """エクスプローラーでフォルダーを開く（Windows のみ）。元フォルダは作らない（読むだけ）。"""
    settings = config.load()
    folders = {"export": settings.export_dir, "log": event_log.tool_dir(settings.log_dir),
               "source": settings.source_dir, "master": settings.master_dir}
    if which not in folders:
        raise Refused("開くフォルダーを選んでください。", code="which")
    folder = folders[which]
    if not shell_open.can_open():
        raise Refused(f"このPCではフォルダーを開けません。場所: {folder}", code="unsupported")
    try:
        if which != "source":
            folder.mkdir(parents=True, exist_ok=True)
        # Store 版の Python では AppData の中身が別の場所にあるので、本当の場所を開く
        return shell_open.open_folder(folder)
    except OSError as exc:
        raise Refused(f"{folder} を開けませんでした（{exc}）。", code="open_failed") from exc


# ------------------------------------------------------------------
# 置き場所（設定）
# ------------------------------------------------------------------
def settings_view() -> dict:
    s = config.load()
    chosen = user_settings.load()
    current = {"source_dir": s.source_dir, "export_dir": s.export_dir, "log_dir": s.log_dir,
               "master_dir": s.master_dir}
    rows = []
    for key, (label, env) in config.PLACES.items():
        origin = s.origins.get(key, "default")
        rows.append({
            "key": key, "label": label, "value": chosen.get(key, ""), "path": str(current[key]),
            "origin": origin, "origin_label": config.ORIGIN_LABELS.get(origin, origin),
            "default": s.defaults.get(key, ""), "env": env if origin == "env" else "",
        })
    return {"places": rows, "file": str(user_settings.path()),
            "problem": s.load_error, "log": event_log.status()}


def _clean_values(values: dict) -> dict:
    # エクスプローラーの「パスのコピー」の引用符は取って残す
    return {key: places.clean(values.get(key)) for key in config.PLACES if key in values}


def check_places(values: dict) -> list[places.Check]:
    return places.check_all(_clean_values(values))


def save_places(values: Optional[dict] = None, *, force: bool = False, reset: bool = False) -> dict:
    """保存する。使えない場所は `Refused`（extra に checks と can_force）。"""
    before = config.load()
    if reset:
        clean = {key: "" for key in config.PLACES}
    else:
        clean = _clean_values(values or {})
        if not clean:
            raise Refused("保存する置き場所がありません。", code="values")
    checks = places.check_all({**user_settings.load(), **clean}, prepare=True)
    checks = [c for c in checks if c.key in clean]
    bad = [c for c in checks if c.level == places.BAD]
    hard = [c for c in bad if c.key != "source_dir"]
    # 既定に戻すときは、元フォルダは config/ainput.json の値（全端末の既定）を信じる
    if hard or (bad and not (force or reset)):
        first = (hard or bad)[0]
        raise Refused(f"{first.label}: {first.text}", code="place", field=first.key,
                      checks=checks, can_force=not hard)
    try:
        saved = user_settings.save(clean)
    except OSError as exc:
        raise Refused(f"設定を保存できませんでした（{exc}）。", code="save_failed") from exc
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
    locked = [r["label"] for r in settings_view()["places"] if r["origin"] == "env"]
    if locked:
        message += f"（{'、'.join(locked)}は環境変数で決まっているので、そちらが使われます）"
    return {"message": message, "changes": changes, "checks": checks}


# ------------------------------------------------------------------
# ログ
# ------------------------------------------------------------------
#: 一覧の既定の期間（日）と、いちどに読む最大の期間（日）
DEFAULT_DAYS = 7
MAX_DAYS = 93


def log_period(start_text: str = "", end_text: str = "") -> tuple[date, date]:
    today = date.today()
    try:
        end = date.fromisoformat(str(end_text or today.isoformat()).strip())
    except ValueError:
        end = today
    try:
        start = date.fromisoformat(str(start_text or "").strip()) if str(start_text or "").strip() \
            else end - timedelta(days=DEFAULT_DAYS - 1)
    except ValueError:
        start = end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        start, end = end, start
    if (end - start).days >= MAX_DAYS:
        start = end - timedelta(days=MAX_DAYS - 1)
    return start, end


def log_list(*, start: str = "", end: str = "", scope: str = rule.DEFAULT_SCOPE,
             terminal: str = "", text: str = "") -> dict:
    first, last = log_period(start, end)
    scope = scope if scope in rule.SCOPES else rule.DEFAULT_SCOPE
    records = event_log.load(first, last)
    picked = rule.select(records, scope=scope, terminal=terminal, text=text)
    notes = event_log.analyses()
    counts = {key: sum(1 for r in records if r.get("kind") in kinds) for key, kinds in rule.SCOPES.items()}
    return {
        "rows": [rule.list_row(r, notes.get(str(r.get("id", "")))) for r in picked],
        "start": first.isoformat(), "end": last.isoformat(), "scope": scope,
        "counts": counts, "terminals": event_log.terminals(records),
        "status": event_log.status(), "open_errors": event_log.open_errors(),
    }


def log_sheet(event_id: str) -> dict:
    event_id = str(event_id or "").strip().upper()
    target, records = event_log.find(event_id)
    if target is None:
        raise Refused(f"番号 {event_id} の記録が見つかりません"
                      "（番号の打ち間違いか、ログの置き場所を変える前の記録です）。", code="not_found")
    return rule.sheet(target, rule.timeline(records, target), event_log.analyses().get(event_id))


def save_analysis(event_id: str, body: dict) -> dict:
    target, records = event_log.find(event_id)
    if target is None:
        raise Refused(f"番号 {event_id} の記録が見つかりません。", code="not_found")
    note = event_log.save_analysis(event_id, body)
    log.info("なぜなぜを残しました: %s (%s)", event_id, rule.STATUS_LABELS.get(note["status"], ""))
    return rule.sheet(target, rule.timeline(records, target), note)


def export_log_csv(*, start: str = "", end: str = "", scope: str = rule.DEFAULT_SCOPE,
                   terminal: str = "", text: str = "") -> tuple[Path, int]:
    first, last = log_period(start, end)
    records = rule.select(event_log.load(first, last), scope=scope if scope in rule.SCOPES else rule.DEFAULT_SCOPE,
                          terminal=terminal, text=text, limit=100_000)
    if not records:
        raise Refused("この絞り込みでは1件もありません。", code="empty")
    try:
        path = event_log.export_csv(records, event_log.analyses())
    except OSError as exc:
        raise Refused(f"CSVを書けませんでした: {exc}", code="write_failed") from exc
    return path, len(records)


# ------------------------------------------------------------------
# 印刷（VER2.1.0）
# ------------------------------------------------------------------
#: 印刷の紙を置いておく日数。ダウンロードではなく、この端末の作業フォルダーに書いて開く
PRINT_KEEP_DAYS = 7

PRINT_MODES = {
    "list": "一覧（主な列）",
    "detail_one": "選んでいる1件の詳細30項目",
    "detail_all": "全部の詳細30項目（1件ずつ）",
    "sheet": "シートと同じ表（全部の列を区切って）",
}


def print_folder() -> Path:
    """印刷の紙の置き場所。**AppData・TEMP には置かない**（Store 版の Python だと Windows が別の場所へ移し、
    ブラウザーから見えなくなる）。ドキュメント\\アイカス実績照会\\印刷 なら、どの Python でも同じ（VER2.6.2）。"""
    return shell_open.print_dir()


def _open_for_print(path: Path) -> Path:
    """印刷の窓を開く。Windows は既定のブラウザー（Edge）で開き、紙が開くと印刷の窓が出る。

    Store 版の Python は AppData に書いたファイルを別の場所へ移すので、ブラウザーには
    本当の場所を渡す（渡さないと「ファイルが見つかりません」。VER2.6.1）。
    """
    return shell_open.open_file(path)


#: 試験で差し替える
print_opener = _open_for_print


def _write_print(base: str, text: str) -> Path:
    folder = print_folder()
    folder.mkdir(parents=True, exist_ok=True)
    limit = time.time() - PRINT_KEEP_DAYS * 86400
    for old in folder.glob("*.html"):
        try:
            if old.stat().st_mtime < limit:
                old.unlink()
        except OSError:
            pass
    safe = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in base)
    path = folder / f"{safe}_{datetime.now():%Y%m%d-%H%M%S}.html"
    path.write_text(text, encoding="utf-8")
    real = shell_open.real_path(path)
    try:
        opened = print_opener(path)
    except OSError as exc:
        raise Refused(f"印刷の窓を開けませんでした（{exc}）。紙はここにあります: {real}", code="print_open") from exc
    if isinstance(opened, Path):
        real = opened
    if str(real) != str(path):
        log.info("印刷の紙を開きました: %s（本当の置き場所。Python が書いた場所は %s）", real, path)
    else:
        log.info("印刷の紙を開きました: %s", path)
    return real


def print_rows(kind: str, mode: str, index: int = -1, terminal: str = "") -> Path:
    """キャンセル一覧・理由付き登録を印刷する。`mode` は PRINT_MODES のどれか。

    `terminal` を渡すと、その端末IDの行だけ（`index` もその中での位置）。
    """
    result = state.current()
    found = rows_view(kind, terminal) if result is not None else None
    if found is None:
        raise Refused("先に「取込」で期間を選んで取り込んでください。", code="not_loaded")
    if mode not in PRINT_MODES:
        raise Refused("印刷するものを選んでください。", code="mode")
    name = KIND_NAMES.get(kind, kind)
    if kind == "all" and mode != "sheet":
        raise Refused("格納シートは「シートと同じ表」だけ印刷できます。", code="mode")
    month = result.span.label + (f"・{terminals.label(terminal, line_of(terminal))}" if terminal else "")
    data = found.to_json()
    rows = data["rows"]
    if not rows:
        raise Refused(f"{month}の{name}は0件です。", code="empty")
    title_count = f"{found.events}件・{len(rows)}行"

    def field(row: dict, label: str) -> str:
        for group in row["detail"]:
            for f in group["fields"]:
                if f["label"] == label:
                    return f["value"]
        return ""

    title = f"{name}　{month}"
    if mode == "list":
        headers = ["年月日", "時分秒", "ロットNO", "行", "検査NO", "端末ID", "担当者", "理由"]
        if kind == "reasoned":
            headers.append("直前のキャンセル")
        lines = []
        for r in rows:
            line = [r["date"], r["time"], r["lot"], r["pack_label"], field(r, "検番"), r["terminal"],
                    field(r, "担当者"),
                    r["reason"] if kind == "reasoned" else field(r, "キャンセル理由")]
            if kind == "reasoned":
                line.append(r["after_cancel"] or "—")
            lines.append(line)
        body = printing.table(headers, lines, nowrap={0, 1, 2, 3})
        return _write_print(f"{name}_{result.span.key}{_terminal_part(terminal)}_一覧",
                            printing.page(title, f"{title_count}（{PRINT_MODES[mode]}）", body, landscape=False))
    if mode in ("detail_one", "detail_all"):
        if mode == "detail_one":
            if not (0 <= index < len(rows)):
                raise Refused("一覧から1件選んでから印刷してください。", code="no_selection")
            picked = [rows[index]]
        else:
            picked = rows
        body = "".join(printing.detail_card(r, title=f"{i + 1}. ロットNO {r['lot']}"
                                                   + (f"（ロットの{r['pack_label']}行目）" if r["packs"] > 1 else ""))
                       for i, r in enumerate(picked))
        base = f"{name}_{result.span.key}{_terminal_part(terminal)}_詳細" + (f"_{picked[0]['lot']}" if mode == "detail_one" else "")
        return _write_print(base, printing.page(title, f"{len(picked)}行（{PRINT_MODES[mode]}）", body,
                                                landscape=False))
    keep = [cancels.STORE_COLUMNS.index(c) for c in (C.COL_LOT, C.COL_DATE, C.COL_TIME)]
    body = printing.split_table(data["header"], [r["values"] for r in rows], keep=keep)
    return _write_print(f"{name}_{result.span.key}{_terminal_part(terminal)}_表",
                        printing.page(title, f"{title_count}（{PRINT_MODES[mode]}）", body))


def print_lot(keyword: object, terminal: str = "") -> Path:
    """ロット履歴（摘出シート）を、全部の列を区切って印刷する。"""
    history = lot(keyword, terminal)
    data = history.to_json()
    if not data["count"]:
        raise Refused(f"{data['keyword']} は見つかりません。先に「探す」で確かめてください。", code="empty")
    result = state.current()
    month = (result.span.label if result else "") + (f"・{terminals.label(terminal, line_of(terminal))}"
                                                      if terminal else "")
    cols = lot_history.HISTORY_COLUMNS
    keep = [cols.index(c) for c in (1, C.COL_KUBUN, C.COL_LOT, C.COL_DATE, C.COL_TIME)]
    classes, last = [], 0
    for r in data["rows"]:
        classes.append(" ".join(x for x in ("parent" if r["parent"] else "",
                                             "block-start" if r["block"] != last else "") if x))
        last = r["block"]
    body = printing.split_table(data["header"], [r["values"] for r in data["rows"]], keep=keep,
                                row_classes=classes)
    return _write_print(f"ロット履歴_{data['keyword']}{_terminal_part(terminal)}",
                        printing.page(f"ロット履歴　{data['keyword']}",
                                      f"{month}　登録 {data['blocks']}回・{data['count']}行（新しい順。太字は登録の行）", body))


def print_terminals() -> Path:
    """端末IDごとの件数を印刷する（A4 縦）。"""
    result = state.current()
    if result is None:
        raise Refused("先に「取込」で期間を選んで取り込んでください。", code="not_loaded")
    items = terminal_view()
    lines = [_terminal_line(t) for t in items]
    totals = [sum(int(line[i]) for line in lines) for i in range(2, 6)]
    lines.append(["合計", "", *[str(n) for n in totals], "", "", ""])
    body = printing.table(TERMINAL_HEADERS, lines, numeric={2, 3, 4, 5, 6}, nowrap={0, 1, 7, 8},
                          row_classes=[""] * len(items) + ["parent"])
    return _write_print(f"端末IDごと_{result.span.key}",
                        printing.page(f"端末IDごと　{result.span.label}", f"{len(items)}台", body, landscape=False))


def print_sheet(event_id: str) -> Path:
    """なぜなぜシートを印刷する（対策の打合せに持っていく）。"""
    sheet = log_sheet(event_id)
    return _write_print(f"なぜなぜシート_{sheet['id']}",
                        printing.page(f"なぜなぜシート　{sheet['id']}", "", printing.why_sheet(sheet), landscape=False))
