"""出来事の記録の決まり ── **あとから「なぜ」を辿れる形に残す**

ViVio-Hellon/vba-daily-report-python-migration の `nippou/logic/event_log.py`
（v4.1.0「エラーを後から追う」）を、このツールの画面と操作に合わせて持ってきた。

【前は何が足りなかったのか】
文字のログ（`ainput_YYYYMMDD.log`）は1行の文だけで、誰が・どの画面で・何を押して・
その前に何をしていたのかが残っていなかった。画面で「アプリ（Python）に
接続できません」と出ても、そのときアプリが止まっていたのか、要求が途中で
切れたのかを後から確かめられなかった。

【何を残すか ── なぜなぜの段に合わせる】

    起きたこと      … いつ・どの端末・どの画面・何をした（操作）・何と出た
    直接の原因      … 例外の種類と文・**コードのどこで**（ファイル:行）
    そのときの状態  … 取り込んでいた月・版
    それまでの経過  … 同じ画面（タブ）で、その前に何をしていたか（操作の並び）

1件ずつに**番号**を付ける（`E1016-1253-7KX`）。画面のエラーにも同じ番号を
出すので、「この番号のエラーが出た」と言ってもらえば記録の1件に辿れる。

【この層の約束】
ここは**純粋**。ファイルも時計も触らない。記録の形・入力の要約・番号の作り方・
経過の拾い方・なぜなぜシートの組み立てだけを持つ。書く・読むのは `event_log.py`、
要求から拾うのは `web.py`。
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional, Sequence

# ------------------------------------------------------------------
# 種類 ── **一覧で絞り込む単位**。文言から推し量らない
# ------------------------------------------------------------------
KIND_ERROR = "error"       # 予期しないエラー（サーバー）。番号を画面に出す
KIND_CLIENT = "client"     # 画面（ブラウザー）のエラー・アプリに繋がらなかった
KIND_WARN = "warn"         # 記録に残った警告（読めない・書けない など）
KIND_REFUSED = "refused"   # 業務としての断り（4xx）。**なぜできなかったか**
KIND_OP = "op"             # 操作（押した・開いた）。経過を辿るためのもの
KIND_INFO = "info"         # 起動・終了・設定の変更・取込の結果など、残しておく出来事

KIND_LABELS = {
    KIND_ERROR: "エラー",
    KIND_CLIENT: "画面のエラー",
    KIND_WARN: "警告",
    KIND_REFUSED: "断り",
    KIND_OP: "操作",
    KIND_INFO: "記録",
}

#: 番号の頭の1文字。**読み上げても取り違えない**ように種類で分ける
_PREFIX = {KIND_ERROR: "E", KIND_CLIENT: "C", KIND_WARN: "W",
           KIND_REFUSED: "R", KIND_OP: "O", KIND_INFO: "I"}

#: 番号の末尾に使う文字。**0/O・1/I/L・5/S・8/B のように見間違えるものを除く**
_ALPHABET = "234679ACDEFGHJKMNPQRTUVWXYZ"

#: 一覧の「見る範囲」。**エラーだけ**が既定（探しに来た人が見たいもの）
SCOPES = {
    "errors": (KIND_ERROR, KIND_CLIENT),
    "problems": (KIND_ERROR, KIND_CLIENT, KIND_WARN, KIND_REFUSED),
    "all": tuple(KIND_LABELS),
}
SCOPE_LABELS = {
    "errors": "エラーだけ",
    "problems": "エラー・警告・断り",
    "all": "操作・記録も全部",
}
DEFAULT_SCOPE = "errors"

#: なぜなぜの状態
STATUS_OPEN = "open"
STATUS_DOING = "doing"
STATUS_DONE = "done"
STATUS_LABELS = {STATUS_OPEN: "未着手", STATUS_DOING: "対策中", STATUS_DONE: "対策済"}

#: なぜを書く欄の数（なぜなぜ分析は5回が目安）
WHY_COUNT = 5
NOTE_MAX = 400

#: 入力の要約で、**値を残さない**鍵（含んでいれば伏せる）
SECRET_WORDS = ("password", "passwd", "token", "secret", "合言葉", "パスワード")
INPUT_MAX_ITEMS = 40
INPUT_MAX_LEN = 120
MESSAGE_MAX = 500
TRACE_MAX = 8000


# ------------------------------------------------------------------
# 番号
# ------------------------------------------------------------------
def new_id(kind: str, now: datetime, rng: Optional[random.Random] = None) -> str:
    """出来事の番号。``E1016-1253-7KX`` の形（種類・月日・時分・3文字）。

    **日付と時刻を入れる**のは、番号だけ聞いても「いつのことか」が分かるように
    するため。同じ1分に何件あっても、末尾の3文字で見分ける（27³ ≒ 2万）。
    """
    pick = (rng or random).choice
    tail = "".join(pick(_ALPHABET) for _ in range(3))
    return f"{_PREFIX.get(kind, 'X')}{now:%m%d}-{now:%H%M}-{tail}"


def kind_of_status(status: int) -> str:
    if status >= 500:
        return KIND_ERROR
    if status >= 400:
        return KIND_REFUSED
    return KIND_OP


# ------------------------------------------------------------------
# 入力の要約 ── **何を送ったか**を残す。ただし伏せるものは伏せる
# ------------------------------------------------------------------
def is_secret(key: str) -> bool:
    low = str(key).lower()
    return any(word in low for word in SECRET_WORDS)


def summarize_input(data: Any, *, max_items: int = INPUT_MAX_ITEMS,
                    max_len: int = INPUT_MAX_LEN) -> dict[str, str]:
    """送られた中身を「鍵の道: 値」の平たい形にする。空の欄は残さない。
    鍵（token）などは ``***`` にする。長い値は切る。"""
    out: dict[str, str] = {}
    overflow = 0

    def put(path: str, value: Any) -> None:
        nonlocal overflow
        if len(out) >= max_items:
            overflow += 1
            return
        text = " ".join(str(value).split())
        if len(text) > max_len:
            text = text[:max_len] + "…"
        out[path] = text

    def walk(value: Any, path: str, depth: int) -> None:
        if path and is_secret(path.rsplit(".", 1)[-1]):
            if value not in (None, ""):
                put(path, "***")
            return
        if isinstance(value, dict):
            if depth >= 4:
                put(path, f"({len(value)}項目)")
                return
            for key, inner in value.items():
                walk(inner, f"{path}.{key}" if path else str(key), depth + 1)
            return
        if isinstance(value, (list, tuple)):
            if not value:
                return
            if depth >= 4 or len(value) > 12:
                put(path, f"({len(value)}件)")
                return
            for i, inner in enumerate(value):
                walk(inner, f"{path}[{i}]", depth + 1)
            return
        if value is None or (isinstance(value, str) and not value.strip()):
            return
        put(path or "値", value)

    walk(data, "", 0)
    if overflow:
        out["…"] = f"ほか {overflow} 項目"
    return out


def clip(text: Any, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


# ------------------------------------------------------------------
# コードのどこで起きたか
# ------------------------------------------------------------------
def where_in_code(frames: Sequence[tuple[str, int, str]], roots: Sequence[str]) -> str:
    """例外の通り道から、**このツールのコードの中でいちばん深い所**を1つ。

    `frames` は (ファイル, 行, 関数) の並び（浅い → 深い）。標準ライブラリの中で
    起きたエラーでも、**こちらのどの行が呼んだのか**がなぜなぜの2段目になる。
    """
    def norm(path: str) -> str:
        return str(path).replace("\\", "/")

    keys = [norm(r).rstrip("/") + "/" for r in roots if r]
    ours = [(f, n, fn) for f, n, fn in frames
            if any(norm(f).startswith(k) for k in keys) and "/site-packages/" not in norm(f)]
    pick = ours[-1] if ours else (frames[-1] if frames else None)
    if pick is None:
        return ""
    path, line, func = pick
    shown = norm(path)
    for key in keys:
        if shown.startswith(key):
            shown = shown[len(key):]
            break
    return f"{shown}:{line} ({func})"


# ------------------------------------------------------------------
# 操作の呼び名 ── 経過を**人が読める言葉**で並べる
# ------------------------------------------------------------------
ACTION_LABELS: dict[tuple[str, str], str] = {
    ("GET", "/"): "画面を開いた",
    ("GET", "/api/lot"): "ロット履歴を探す",
    ("POST", "/api/collect"): "取込を始める",
    ("POST", "/api/month/load"): "取込を始める",
    ("POST", "/api/diag"): "通信の確認",
    ("POST", "/api/export"): "CSVに保存",
    ("POST", "/api/open-folder"): "フォルダーを開く",
    ("POST", "/api/settings"): "置き場所を保存",
    ("POST", "/api/settings/check"): "置き場所を確かめる",
    ("POST", "/api/settings/browse"): "フォルダーを選ぶ",
    ("POST", "/api/shutdown"): "終了",
    ("POST", "/api/log/client"): "画面のエラーを知らせた",
    ("POST", "/api/log/csv"): "ログをCSVに書き出す",
    ("POST", "/api/log/event/"): "なぜなぜを残す",
    ("POST", "/api/log/"): "ログの操作",
}

#: 開いた画面として**ちょうど**その道のときだけ当てるもの（`/` がすべてに当たらないように）
_EXACT = ("/", "/api/settings")


def label_of(method: str, path: str) -> str:
    """操作の呼び名。知らないものは道をそのまま返す。"""
    method = (method or "").upper()
    best = ""
    label = ""
    for (m, head), text in ACTION_LABELS.items():
        if m != method:
            continue
        hit = path == head if head in _EXACT else path.startswith(head)
        if hit and len(head) > len(best):
            best, label = head, text
    return label or f"{method} {path}".strip()


def request_label(method: str, path: str, data: Any = None) -> str:
    """要求の呼び名。**同じ道でも中身で意味が変わる**ものはここで言い分ける。"""
    if path in ("/api/collect", "/api/month/load") and isinstance(data, dict) and data.get("yyyymm"):
        return f"取込を始める（{data.get('yyyymm')}）"
    if path == "/api/export" and isinstance(data, dict):
        return {"cancels": "キャンセル一覧をCSVに保存",
                "reasoned": "理由付き登録をCSVに保存",
                "lot": "ロット履歴をCSVに保存"}.get(str(data.get("kind")), "CSVに保存")
    if path == "/api/open-folder" and isinstance(data, dict) and data.get("which"):
        return {"export": "CSVの保存先を開く", "log": "ログの置き場所を開く",
                "source": "元フォルダを開く"}.get(str(data.get("which")), "フォルダーを開く")
    if path == "/api/settings" and isinstance(data, dict) and data.get("reset"):
        return "置き場所を既定に戻す"
    return label_of(method, path)


# ------------------------------------------------------------------
# どの要求を残すか
# ------------------------------------------------------------------
#: 残さない道（心拍・見張り・進み具合）。**断りやエラーなら残す**
QUIET_PATHS = frozenset({"/api/health", "/api/alive", "/api/jobs", "/api/log/client",
                         "/api/seen", "/api/diag", "/favicon.ico"})
_FILE_PREFIXES = ("/static/",)
#: 操作としては残さない頭。**ログを見る操作そのもの**は経過に要らない
_QUIET_PREFIXES = ("/api/log/events", "/api/log/event/")
#: 読むだけの問い合わせ（GET /api/…）でも、利用者が押した操作として残すもの
RECORDED_GETS = frozenset({"/api/lot"})


def should_record(method: str, path: str, status: int, *, quiet: bool = False) -> bool:
    """この要求を操作として残すか。

        残す     … 押した操作（POST）・開いた画面・ロットを探した・**断りとエラーは全部**
        残さない … 心拍や見張り・読むだけの問い合わせ（GET /api/…）・静的ファイル
    """
    method = method.upper()
    if path == "/api/alive" and 400 <= status < 500:
        # 閉じた古い画面の「さようなら」が、起動し直したアプリに断られただけ（画面は帯で知らせる）
        return False
    if status >= 400:
        return not (status == 404 and path == "/favicon.ico")
    if path.startswith(_FILE_PREFIXES) or path in QUIET_PATHS or quiet:
        return False
    if path.startswith(_QUIET_PREFIXES) and method == "GET":
        return False
    if method == "GET" and path.startswith("/api/"):
        return path in RECORDED_GETS
    return method in ("GET", "POST")


# ------------------------------------------------------------------
# 1件の形
# ------------------------------------------------------------------
#: 記録の欄。**この順でCSVにも出す**（人が読む順）
FIELDS = ("id", "at", "kind", "terminal", "screen", "action", "label", "status",
          "message", "cause", "where", "month", "tab", "request", "ms", "logger",
          "version", "input", "crumbs", "trace", "count", "late")


def make(kind: str, *, at: datetime, id: str = "", **fields: Any) -> dict[str, Any]:  # noqa: A002
    """出来事1件。**欄が欠けていても読めるよう、空で埋める。**"""
    record: dict[str, Any] = {name: "" for name in FIELDS}
    record.update({"id": id or new_id(kind, at),
                   "at": at.isoformat(timespec="milliseconds"),
                   "kind": kind})
    for name, value in fields.items():
        if name in record and value is not None:
            record[name] = value
    if not record["label"] and record["action"]:
        method, _, path = str(record["action"]).partition(" ")
        record["label"] = label_of(method, path)
    record["message"] = clip(record["message"], MESSAGE_MAX)
    record["trace"] = clip(record["trace"], TRACE_MAX)
    return record


def parse_at(text: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------
# 絞り込み・経過
# ------------------------------------------------------------------
def select(records: Iterable[dict], *, scope: str = DEFAULT_SCOPE, terminal: str = "",
           text: str = "", limit: int = 500) -> list[dict]:
    """一覧に出すもの。**新しい順**。"""
    kinds = SCOPES.get(scope, SCOPES[DEFAULT_SCOPE])
    needle = (text or "").strip().lower()
    out = []
    for rec in records:
        if rec.get("kind") not in kinds:
            continue
        if terminal and rec.get("terminal") != terminal:
            continue
        if needle and needle not in " ".join(
                str(rec.get(k, "")) for k in ("id", "message", "cause", "label", "action",
                                             "month", "screen", "where")).lower():
            continue
        out.append(rec)
    out.sort(key=lambda r: str(r.get("at", "")), reverse=True)
    return out[:limit]


def timeline(records: Iterable[dict], target: dict, *, before_minutes: int = 30,
             before_limit: int = 30, after_minutes: int = 5, after_limit: int = 5) -> list[dict]:
    """**それまでの経過。** 同じ端末の、その前 30分（最大30件）とその後 5分。

    同じ画面（タブ）の出来事があれば**タブで絞る**。タブが分からない出来事
    （起動・終了・裏で動いた取込・記録に残った警告）は端末で拾う ──
    「接続できません」の前に「自動終了しました」が並べば、それが答えになる。
    """
    at = parse_at(target.get("at", ""))
    if at is None:
        return [target]
    start = at - timedelta(minutes=before_minutes)
    end = at + timedelta(minutes=after_minutes)
    tab = target.get("tab") or ""
    terminal = target.get("terminal") or ""
    before: list[tuple[datetime, dict]] = []
    after: list[tuple[datetime, dict]] = []
    for rec in records:
        if rec.get("id") == target.get("id"):
            continue
        if terminal and rec.get("terminal") not in ("", terminal):
            continue
        if tab and rec.get("tab") and rec.get("tab") != tab:
            continue
        when = parse_at(rec.get("at", ""))
        if when is None or when < start or when > end:
            continue
        (before if when <= at else after).append((when, rec))
    before.sort(key=lambda p: p[0])
    after.sort(key=lambda p: p[0])
    return [r for _, r in before[-before_limit:]] + [target] + [r for _, r in after[:after_limit]]


# ------------------------------------------------------------------
# なぜなぜシート
# ------------------------------------------------------------------
def clean_note(text: Any) -> str:
    return str(text or "").strip()[:NOTE_MAX]


def clean_analysis(body: dict) -> dict[str, Any]:
    """書いてもらったなぜなぜ。**欄の数と長さをここで揃える。**"""
    whys = body.get("whys") or []
    whys = [clean_note(w) for w in list(whys)[:WHY_COUNT]]
    whys += [""] * (WHY_COUNT - len(whys))
    status = body.get("status") if body.get("status") in STATUS_LABELS else STATUS_OPEN
    return {"whys": whys, "measure": clean_note(body.get("measure")),
            "status": status, "by": clean_note(body.get("by"))[:40]}


#: 予期しないエラーで画面に出す決まり文句の目印（`user_message`）。
#: **中身を言っていない**ので、一覧と手がかりでは代わりに例外を出す
GENERIC_MARK = "思わぬエラー"


def user_message(event_id: str) -> str:
    return (f"思わぬエラーが起きました（エラー番号 {event_id}）。もう一度押しても同じなら、"
            "この番号を管理者に伝えてください。「ログ」でこのときの様子を見られます。")


def is_generic(message: str) -> bool:
    return GENERIC_MARK in str(message or "")


def headline(rec: dict) -> str:
    """一覧の「何と出た」。決まり文句なら**例外のほう**を出す（何が壊れたかが読める）。"""
    message = str(rec.get("message") or "")
    if is_generic(message) and rec.get("cause"):
        return str(rec["cause"])
    return message or str(rec.get("cause") or "")


def step_text(rec: dict) -> str:
    """経過の1行。``12:53:01 取込を始める（202610） → 断り: 元フォルダに…``"""
    at = parse_at(rec.get("at", ""))
    when = at.strftime("%H:%M:%S") if at else ""
    kind = rec.get("kind")
    what = rec.get("label") or rec.get("action") or KIND_LABELS.get(kind, "")
    if kind == KIND_OP:
        tail = ""
    elif rec.get("message") or rec.get("cause"):
        tail = f" → {KIND_LABELS.get(kind, kind)}: {clip(headline(rec), 160)}"
    else:
        tail = f" → {KIND_LABELS.get(kind, kind)}"
    if kind in (KIND_WARN, KIND_INFO) and not rec.get("label"):
        what = rec.get("message", "")
        tail = f"（{KIND_LABELS.get(kind, kind)}）"
    return f"{when} {what}{tail}".strip()


def why_hint(rec: dict) -> str:
    """なぜ1の**手がかり**（書くのは人）。記録から言えることだけを並べる。"""
    parts = []
    label = rec.get("label") or rec.get("action")
    if label:
        parts.append(f"「{label}」の途中で")
    message = rec.get("message")
    if message and not is_generic(message):
        parts.append(f"「{clip(message, 80)}」と出た。")
    if rec.get("cause"):
        parts.append(f"直接には {clip(rec['cause'], 120)}")
    if rec.get("where"):
        parts.append(f"（コードの {rec['where']}）")
    return " ".join(parts)


def sheet(target: dict, steps: Sequence[dict], analysis: Optional[dict] = None) -> dict[str, Any]:
    """なぜなぜシート1枚。**記録から言えること**と**人が書くこと**を分けて持つ。"""
    at = parse_at(target.get("at", ""))
    facts = [
        ("番号", target.get("id", "")),
        ("いつ", at.strftime("%Y/%m/%d %H:%M:%S") if at else target.get("at", "")),
        ("種類", KIND_LABELS.get(target.get("kind"), target.get("kind", ""))),
        ("どの端末", target.get("terminal", "")),
        ("どの画面", target.get("screen", "")),
        ("何をした", target.get("label") or target.get("action", "")),
        ("何と出た", target.get("message", "")),
        ("届き方", target.get("late", "")),
    ]
    cause = [
        ("例外", target.get("cause", "")),
        ("コードの場所", target.get("where", "")),
        ("記録した所", target.get("logger", "")),
        ("応答", str(target.get("status") or "")),
        ("かかった時間", f"{target['ms']}ミリ秒" if target.get("ms") not in ("", None) else ""),
    ]
    state = [
        ("取り込んでいた月", target.get("month", "")),
        ("版", target.get("version", "")),
        ("要求の番号", target.get("request", "")),
    ]
    note = analysis or {}
    return {
        "id": target.get("id", ""),
        "facts": [{"label": k, "value": str(v)} for k, v in facts if v],
        "cause": [{"label": k, "value": str(v)} for k, v in cause if v],
        "state": [{"label": k, "value": str(v)} for k, v in state if v],
        "input": target.get("input") or {},
        "crumbs": target.get("crumbs") or [],
        "trace": target.get("trace", ""),
        "steps": [{"id": r.get("id", ""), "text": step_text(r), "kind": r.get("kind", ""),
                   "is_target": r.get("id") == target.get("id")} for r in steps],
        "hint": why_hint(target),
        "analysis": {
            "whys": list(note.get("whys") or [""] * WHY_COUNT),
            "measure": note.get("measure", ""),
            "status": note.get("status", STATUS_OPEN),
            "status_label": STATUS_LABELS.get(note.get("status", STATUS_OPEN), ""),
            "by": note.get("by", ""),
            "at": note.get("at", ""),
            "terminal": note.get("terminal", ""),
        },
    }


# ------------------------------------------------------------------
# CSV（Excel で開く）
# ------------------------------------------------------------------
CSV_HEADER = ("番号", "日時", "種類", "端末", "画面", "操作", "応答", "何と出た", "例外",
              "コードの場所", "取り込んでいた月", "版", "送った中身",
              *(f"なぜ{i}" for i in range(1, WHY_COUNT + 1)),
              "対策", "状態", "書いた人", "書いた日時")


def csv_row(rec: dict, analysis: Optional[dict] = None) -> list[str]:
    note = analysis or {}
    whys = list(note.get("whys") or [])
    whys += [""] * (WHY_COUNT - len(whys))
    at = parse_at(rec.get("at", ""))
    sent = "; ".join(f"{k}={v}" for k, v in (rec.get("input") or {}).items())
    return [
        rec.get("id", ""),
        at.strftime("%Y/%m/%d %H:%M:%S") if at else str(rec.get("at", "")),
        KIND_LABELS.get(rec.get("kind"), str(rec.get("kind", ""))),
        rec.get("terminal", ""), rec.get("screen", ""),
        rec.get("label") or rec.get("action", ""),
        str(rec.get("status") or ""), rec.get("message", ""),
        rec.get("cause", ""), rec.get("where", ""), rec.get("month", ""),
        rec.get("version", ""), sent,
        *whys[:WHY_COUNT],
        note.get("measure", ""),
        STATUS_LABELS.get(note.get("status", ""), "") if note else "",
        note.get("by", ""), note.get("at", ""),
    ]


def list_row(rec: dict, analysis: Optional[dict] = None) -> dict[str, Any]:
    """一覧の1行。**画面はこれを写すだけ。**"""
    at = parse_at(rec.get("at", ""))
    note = analysis or {}
    return {
        "id": rec.get("id", ""),
        "at": at.strftime("%m/%d %H:%M:%S") if at else str(rec.get("at", "")),
        "kind": rec.get("kind", ""),
        "kind_label": KIND_LABELS.get(rec.get("kind"), ""),
        "terminal": rec.get("terminal", ""),
        "screen": rec.get("screen", ""),
        "label": rec.get("label") or rec.get("action", ""),
        "message": clip(headline(rec), 160),
        "count": rec.get("count") or "",
        "status": note.get("status", "") if note else "",
        "status_label": STATUS_LABELS.get(note.get("status", ""), "") if note else "",
    }
