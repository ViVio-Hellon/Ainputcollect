"""出来事の記録を**書く・読む**（`event_rules.py` の形で）

ViVio-Hellon/vba-daily-report-python-migration の `nippou/services/event_log.py` を、
標準ライブラリだけの土台に合わせて持ってきた。

【置き場所】
「設定」の**ログの置き場所**（`app/config.py` の log_dir）。決めていなければ
この端末の `%LOCALAPPDATA%\\AinputCollect\\logs`。

共有のログの置き場所には**ほかのツールも書く**ので、どのツールのファイルか分かるように
（VER2.6.0）、**ツール名のフォルダーを作ってその中に書き、ファイル名の頭にもツール名を付ける**
（取り出したときも開かずに分かるように）。ツール名は `config/app.json` の log_name（AinputCollect）。
ファイルは**端末ごと・日ごと**に分ける:

    <ログの置き場所>\\AinputCollect\\
        AinputCollect_出来事_2026-10-16_PC-L1.jsonl     1行が1件（JSON。"app" にツール名）
        AinputCollect_なぜなぜ_PC-L1.jsonl              書いてもらったなぜなぜ（1行が1回の保存）
        書き出し\\AinputCollect_エラー一覧_20261016_125301.csv   「CSVに書き出す」で作るもの

VER2.5.0 までは、ツール名なしでログの置き場所の直下に `出来事_…` / `なぜなぜ_…` を書いていた。
共有の直下にある同じ名前のファイルは、**ほかのツールのものかもしれないので読まないし消さない**。
この端末の手元（`%LOCALAPPDATA%\\AinputCollect\\logs` の直下）のものは確かにこのツールのものなので読む。
直下の古いファイルがこのツールのものと分かっているなら、ツール名のフォルダーへ移せば読む（名前はそのままでよい）。

共有フォルダーを指しても、**ほかの端末と同じファイルには書かない**（名前に端末が入る）。
読むときはフォルダーの中を全部読むので、どの端末で起きたことも1つの一覧に並ぶ。

【書けないとき ── 記録のせいで止めない】
共有に届かないときに要求ごとに待たされると、取込も画面も止まってしまう。
そこで書くのは裏の1本のスレッドで、要求は列に置くだけで戻る。書けなければ
手元の `logs` へ書き、5分たったらもう一度設定の先を試す（手元へ書いたあいだの
ぶんも、一覧には並ぶ）。

【古いもの】
`KEEP_DAYS` 日より前の**自分の端末のぶん**だけ消す（起動のとき）。ほかの端末の
ファイルには触らない。
"""
from __future__ import annotations

import atexit
import csv
import io
import json
import logging
import os
import queue
import re
import socket
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from . import app_config
from . import event_rules as rule

#: 残す日数。**半年**（同じエラーがまた起きたか、を見られる長さ）
KEEP_DAYS = 180
#: 設定の先に書けなかったあと、もう一度試すまで（秒）
RETRY_SECONDS = 300
#: 同じ警告を続けて残さない間（秒）
REPEAT_SECONDS = 60
#: 一覧を作るときに読む最大の件数（古いほうから捨てる）
READ_LIMIT = 50_000

EVENT_PREFIX = "出来事_"
NOTE_PREFIX = "なぜなぜ_"
EXPORT_DIR = "書き出し"


def tool() -> str:
    """ツール名（フォルダー名・ファイル名の頭）。"""
    return app_config.log_name()


def tool_dir(base: Path) -> Path:
    """ログの置き場所の中の、このツールのフォルダー。"""
    return Path(base) / tool()


def event_name(day: date, terminal: str) -> str:
    return f"{tool()}_{EVENT_PREFIX}{day:%Y-%m-%d}_{_safe(terminal)}.jsonl"


def note_name(terminal: str) -> str:
    return f"{tool()}_{NOTE_PREFIX}{_safe(terminal)}.jsonl"


def scan_dirs() -> list[Path]:
    """読む（片付ける）フォルダー: 置き場所ごとのツールのフォルダーと、手元の直下（VER2.5.0 までのもの）。

    共有の直下は読まない（ほかのツールの「出来事_」かもしれない）。
    """
    out: list[Path] = []
    for base in read_dirs():
        out.append(tool_dir(base))
    out.append(default_dir())
    seen: set[str] = set()
    unique = []
    for folder in out:
        if _norm(folder) not in seen:
            seen.add(_norm(folder))
            unique.append(folder)
    return unique


def _globs(folder: Path, prefix: str, tail: str = "*.jsonl") -> list[Path]:
    """ツール名付き（今）と、ツール名なし（VER2.5.0 まで）の両方の名前。"""
    found: dict[str, Path] = {}
    for pattern in (f"{tool()}_{prefix}{tail}", f"{prefix}{tail}"):
        for path in folder.glob(pattern):
            found[_norm(path)] = path
    return sorted(found.values(), key=lambda p: p.name)

_lock = threading.Lock()
_queue: "queue.Queue[tuple]" = queue.Queue()
_thread: Optional[threading.Thread] = None
_fallback: dict[str, Any] = {"reason": "", "since": 0.0, "dir": ""}
_dir_provider: Optional[Callable[[], Path]] = None
_extra_provider: Optional[Callable[[], dict]] = None
#: 試験が書き先を一時フォルダーへ閉じ込めるとき
_override: dict[str, Optional[Path]] = {"dir": None}


# ------------------------------------------------------------------
# 端末・置き場所
# ------------------------------------------------------------------
def terminal_name() -> str:
    name = os.environ.get("COMPUTERNAME", "").strip()
    if not name:
        try:
            name = socket.gethostname()
        except OSError:
            name = ""
    return name or "この端末"


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "端末"


def set_dir_provider(provider: Optional[Callable[[], Path]]) -> None:
    """ログの置き場所を返す口（`app` が「設定」の値を渡す）。"""
    global _dir_provider
    _dir_provider = provider


def set_extra_provider(provider: Optional[Callable[[], dict]]) -> None:
    """どの記録にも添える様子（取り込んでいた月など）を返す口。"""
    global _extra_provider
    _extra_provider = provider


def default_dir() -> Path:
    if _override["dir"] is not None:
        return _override["dir"]
    return app_config.local_dir("logs")


def configured_dir() -> Path:
    if _override["dir"] is not None:
        return _override["dir"]
    if _dir_provider is not None:
        try:
            value = _dir_provider()
            if value:
                return Path(value)
        except Exception:  # noqa: BLE001 - 設定が読めなくても手元へ書く
            pass
    return default_dir()


def read_dirs() -> list[Path]:
    """読むフォルダー。**設定の先と、手元の逃げ先の両方**（同じなら1つ）。"""
    dirs = [configured_dir()]
    local = default_dir()
    if _norm(local) != _norm(dirs[0]):
        dirs.append(local)
    return dirs


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def status() -> dict[str, Any]:
    """いまどこへ書いているか。**書けていないなら、そう言う。**"""
    want = configured_dir()
    return {
        "dir": str(want),
        "tool_dir": str(tool_dir(want)),
        "tool": tool(),
        "default_dir": str(default_dir()),
        "is_default": _norm(want) == _norm(default_dir()),
        "writing_to": _fallback["dir"] or str(want),
        "fallback": _fallback["reason"],
        "keep_days": KEEP_DAYS,
        "terminal": terminal_name(),
        "text_log": str(app_config.local_dir("logs")),
    }


# ------------------------------------------------------------------
# 要求の様子
# ------------------------------------------------------------------
_CONTEXT_KEYS = ("screen", "tab", "request", "action")


def context() -> dict:
    """要求の最中（または取込の最中）なら、その画面・タブ・要求の番号。"""
    from . import logging_utils
    op = logging_utils.current_operation() or {}
    out = {k: op[k] for k in _CONTEXT_KEYS if op.get(k)}
    if _extra_provider is not None:
        try:
            out.update({k: v for k, v in (_extra_provider() or {}).items() if v})
        except Exception:  # noqa: BLE001 - 様子が取れないだけ
            pass
    return out


def base_fields() -> dict:
    fields = {"terminal": terminal_name(), "version": app_config.version()}
    fields.update(context())
    return fields


# ------------------------------------------------------------------
# 書く
# ------------------------------------------------------------------
def record(item: dict) -> dict:
    """1件を列に置く。**すぐ戻る**（書くのは裏のスレッド）。書く先は置いた時点で決める。"""
    at = rule.parse_at(item.get("at", "")) or datetime.now()
    item.setdefault("app", tool())
    _put(event_name(at.date(), item.get("terminal") or terminal_name()), item)
    return item


def _put(name: str, item: dict) -> None:
    _ensure_thread()
    _queue.put((name, item, tool_dir(configured_dir()), tool_dir(default_dir())))


def note(message: str, *, kind: str = rule.KIND_INFO, **fields: Any) -> dict:
    """残しておく出来事（起動・終了・設定の変更・取込の結果 など）。"""
    base = base_fields()
    base.update(fields)
    return record(rule.make(kind, at=datetime.now(), message=message, **base))


def save_analysis(event_id: str, body: dict) -> dict:
    """なぜなぜを残す。**上書きせず足していく**（読むときは新しいものが勝つ）。"""
    note_body = rule.clean_analysis(body)
    note_body.update({"id": event_id, "at": datetime.now().isoformat(timespec="seconds"),
                      "terminal": terminal_name()})
    note_body["app"] = tool()
    _put(note_name(terminal_name()), note_body)
    flush()
    return note_body


def flush(timeout: float = 5.0) -> bool:
    """列が空になるまで待つ（試験・読む前・終わり際）。"""
    if _thread is None:
        return True
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _queue.unfinished_tasks == 0:
            return True
        time.sleep(0.01)
    return False


def _ensure_thread() -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_drain, name="event-log", daemon=True)
        _thread.start()


def _drain() -> None:
    while True:
        name, item, want, local = _queue.get()
        try:
            _append(name, item, want, local)
        except Exception:  # noqa: BLE001 - 書き手は止めない
            pass
        finally:
            _queue.task_done()


def _append(name: str, item: dict, want: Path, local: Path) -> None:
    line = json.dumps(item, ensure_ascii=False, default=str) + "\n"
    if _norm(want) != _norm(local):
        # 書けなかった直後は5分のあいだ手元へ（毎回待たされないように）
        stuck = _fallback["reason"] and time.monotonic() - _fallback["since"] < RETRY_SECONDS
        if not stuck:
            try:
                _write(want / name, line)
                if _fallback["reason"]:
                    _fallback.update(reason="", since=0.0, dir="")
                return
            except OSError as exc:
                _fallback.update(reason=f"{want} に書けません（{exc}）",
                                 since=time.monotonic(), dir=str(local))
    _write(local / name, line)


def reset() -> None:
    """置き場所を変えたとき。**書けなかった印を消して、すぐ新しい先を試す。**"""
    flush(2.0)
    _fallback.update(reason="", since=0.0, dir="")


def _write(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)


atexit.register(flush, 2.0)


# ------------------------------------------------------------------
# 記録（logging）から拾う ── `log.warning` / `log.exception` を書いた所は全部入る
# ------------------------------------------------------------------
class EventHandler(logging.Handler):
    """WARNING 以上の記録を、出来事として残す。

    **すでに出来事として残したもの**（`event_id` を持つ記録）は二重に残さない。
    同じ警告が続くときは1分に1度だけ残し、間引いた数を次の1件に添える。
    """

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self._seen: dict[tuple, list] = {}

    def emit(self, rec: logging.LogRecord) -> None:
        try:
            if getattr(rec, "event_id", None):
                return
            key = (rec.name, str(rec.msg), rec.levelno)
            now = time.monotonic()
            seen = self._seen.get(key)
            if seen is not None and now - seen[0] < REPEAT_SECONDS:
                seen[1] += 1
                return
            skipped = seen[1] if seen else 0
            self._seen[key] = [now, 0]
            if len(self._seen) > 500:
                self._seen.clear()
            record(from_log_record(rec, skipped=skipped))
        except Exception:  # noqa: BLE001 - 記録で落とさない
            self.handleError(rec)


def from_log_record(rec: logging.LogRecord, *, skipped: int = 0) -> dict:
    kind = rule.KIND_ERROR if rec.levelno >= logging.ERROR else rule.KIND_WARN
    fields: dict[str, Any] = base_fields()
    fields["logger"] = rec.name
    if rec.exc_info and rec.exc_info[0] is not None:
        fields.update(describe_exception(rec.exc_info[1]))
    else:
        fields["where"] = f"{_short(rec.pathname)}:{rec.lineno} ({rec.funcName})"
    if skipped:
        fields["count"] = f"前の1分に同じものがほか {skipped} 件"
    return rule.make(kind, at=datetime.fromtimestamp(rec.created),
                     message=rec.getMessage(), **fields)


def describe_exception(exc: BaseException) -> dict[str, str]:
    """例外を**なぜなぜの2段目**の形にする（種類と文・コードの場所・通り道）。"""
    frames = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
    root = str(app_config.APP_ROOT)
    where = rule.where_in_code([(f.filename, f.lineno, f.name) for f in frames], [root])
    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return {"cause": f"{type(exc).__name__}: {exc}", "where": where,
            "trace": trace.replace(root, "")}


def _short(path: str) -> str:
    root = str(app_config.APP_ROOT)
    text = str(path)
    return text[len(root):].lstrip("\\/") if text.startswith(root) else Path(text).name


_handler: Optional[EventHandler] = None


def install(log_dir: Optional[Path] = None) -> None:
    """記録（logging）へ拾う口を付け、古いぶんを片付ける。**何度呼んでも1つ。**"""
    global _handler
    from .logging_utils import ROOT_NAME
    if log_dir is not None:
        _override["dir"] = Path(log_dir)
    root = logging.getLogger(ROOT_NAME)
    if _handler is None or _handler not in root.handlers:
        _handler = EventHandler()
        root.addHandler(_handler)
    try:
        purge()
    except Exception:  # noqa: BLE001 - 片付けで止めない
        pass


def purge(today: Optional[date] = None, keep_days: int = KEEP_DAYS) -> int:
    """`keep_days` 日より前の**自分の端末のぶん**を消す。消した数を返す。"""
    today = today or date.today()
    limit = today - timedelta(days=keep_days)
    mine = _safe(terminal_name())
    removed = 0
    for folder in scan_dirs():          # 共有の直下（ほかのツールかもしれない）は消さない
        try:
            files = _globs(folder, EVENT_PREFIX, f"*_{mine}.jsonl")
        except OSError:
            continue
        for path in files:
            day = _file_date(path)
            if day is not None and day < limit:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    continue
    return removed


# ------------------------------------------------------------------
# 読む
# ------------------------------------------------------------------
def _file_date(path: Path) -> Optional[date]:
    m = re.match(rf"(?:{re.escape(tool())}_)?{EVENT_PREFIX}(\d{{4}}-\d{{2}}-\d{{2}})_", path.name)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def files_between(start: date, end: date) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for folder in scan_dirs():
        try:
            found = _globs(folder, EVENT_PREFIX)
        except OSError:
            continue
        for path in found:
            day = _file_date(path)
            if day is None or day < start or day > end:
                continue
            key = _norm(path)
            if key in seen:
                continue
            seen.add(key)
            out.append(path)
    return out


def _read_lines(paths: Iterable[Path]) -> list[dict]:
    out: list[dict] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue  # 書きかけで切れた行
            if isinstance(item, dict):
                out.append(item)
    return out[-READ_LIMIT:]


def load(start: date, end: date) -> list[dict]:
    """期間の出来事ぜんぶ（全端末）。**同じ番号は1件にする**（逃げ先と二重のとき）。"""
    flush(1.0)
    seen: set[str] = set()
    out = []
    for item in _read_lines(files_between(start, end)):
        key = str(item.get("id", ""))
        if key and key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def find(event_id: str) -> tuple[Optional[dict], list[dict]]:
    """番号の1件と、**その日（と前後1日）の出来事**（経過を作るため）。"""
    day = date_from_id(event_id)
    if day is None:
        return None, []
    records = load(day - timedelta(days=1), day + timedelta(days=1))
    for item in records:
        if item.get("id") == event_id:
            return item, records
    return None, records


def date_from_id(event_id: str, today: Optional[date] = None) -> Optional[date]:
    """番号の月日から日を引く（年は今年。先の日付なら去年）。"""
    m = re.match(r"^[A-Z](\d{2})(\d{2})-", str(event_id))
    if not m:
        return None
    today = today or date.today()
    try:
        day = date(today.year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    return day if day <= today + timedelta(days=1) else day.replace(year=today.year - 1)


def analyses() -> dict[str, dict]:
    """書いてもらったなぜなぜ。**番号ごとに新しいもの**（全端末）。"""
    flush(1.0)
    paths: list[Path] = []
    for folder in scan_dirs():
        try:
            paths.extend(_globs(folder, NOTE_PREFIX))
        except OSError:
            continue
    latest: dict[str, dict] = {}
    for item in _read_lines(paths):
        key = str(item.get("id", ""))
        if not key:
            continue
        if key not in latest or str(item.get("at", "")) >= str(latest[key].get("at", "")):
            latest[key] = item
    return latest


def open_errors(days: int = 2, *, today: Optional[date] = None) -> int:
    """**まだなぜなぜを済ませていない**エラーの数（この `days` 日）。タブの印に出す。"""
    today = today or date.today()
    records = load(today - timedelta(days=days - 1), today)
    notes = analyses()
    return sum(1 for r in records
               if r.get("kind") in rule.SCOPES["errors"]
               and (notes.get(str(r.get("id", ""))) or {}).get("status") != rule.STATUS_DONE)


def terminals(records: Iterable[dict]) -> list[str]:
    return sorted({str(r.get("terminal", "")) for r in records if r.get("terminal")})


# ------------------------------------------------------------------
# CSV（ダウンロードはしない。ログの置き場所の「書き出し」へ保存する）
# ------------------------------------------------------------------
def export_csv(records: list[dict], notes: dict[str, dict], *,
               now: Optional[datetime] = None) -> Path:
    """一覧をCSVに出す（Excel で開ける UTF-8 BOM 付き）。出した場所を返す。"""
    now = now or datetime.now()
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(rule.CSV_HEADER)
    for rec in records:
        writer.writerow(rule.csv_row(rec, notes.get(str(rec.get("id", "")))))
    name = f"{tool()}_エラー一覧_{now:%Y%m%d_%H%M%S}.csv"
    last: Optional[OSError] = None
    for folder in (configured_dir(), default_dir()):
        path = tool_dir(folder) / EXPORT_DIR / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Python 3.9 の write_text は newline を受け取らないので open で書く
            with path.open("w", encoding="utf-8-sig", newline="") as fh:
                fh.write(buf.getvalue())
            return path
        except OSError as exc:
            last = exc
            continue
    raise OSError(f"CSVを書けるフォルダーがありません（{last}）")
