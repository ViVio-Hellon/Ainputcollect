//! 出来事の記録の決まり ── あとから「なぜ」を辿れる形に残す。ここはファイルも時計も触らない。
//!
//! 1件ずつに番号（`E1016-1253-7KX`）を付け、画面のエラーにも同じ番号を出す。
use crate::py;
use chrono::{Duration, NaiveDate, NaiveDateTime, NaiveTime};
use serde_json::{json, Map, Value};

pub type Rec = Map<String, Value>;

pub const KINDS: [(&str, &str, char); 6] = [
    ("error", "エラー", 'E'),
    ("client", "画面のエラー", 'C'),
    ("warn", "警告", 'W'),
    ("refused", "断り", 'R'),
    ("op", "操作", 'O'),
    ("info", "記録", 'I'),
];
/// 番号の末尾に使う文字（0/O・1/I/L・5/S・8/B のように見間違えるものを除く）
const ALPHABET: &[u8] = b"234679ACDEFGHJKMNPQRTUVWXYZ";

/// 一覧の「見る範囲」
pub const SCOPES: [(&str, &str, &[&str]); 3] = [
    ("errors", "エラーだけ", &["error", "client"]),
    ("problems", "エラー・警告・断り", &["error", "client", "warn", "refused"]),
    ("all", "操作・記録も全部", &["error", "client", "warn", "refused", "op", "info"]),
];
pub const STATUS: [(&str, &str); 3] = [("open", "未着手"), ("doing", "対策中"), ("done", "対策済")];

pub const WHY_COUNT: usize = 5;
const NOTE_MAX: usize = 400;
const SECRET_WORDS: [&str; 6] = ["password", "passwd", "token", "secret", "合言葉", "パスワード"];
const INPUT_MAX_ITEMS: usize = 40;
const INPUT_MAX_LEN: usize = 120;
const MESSAGE_MAX: usize = 500;
const TRACE_MAX: usize = 8000;

/// 記録の欄（この順でファイルに並ぶ）
const FIELDS: [&str; 22] = [
    "id", "at", "kind", "terminal", "screen", "action", "label", "status", "message", "cause", "where", "month", "tab",
    "request", "ms", "logger", "version", "input", "crumbs", "trace", "count", "late",
];

pub fn kind_label(kind: &str) -> &'static str {
    KINDS.iter().find(|k| k.0 == kind).map(|k| k.1).unwrap_or("")
}
pub fn status_label(s: &str) -> &'static str {
    STATUS.iter().find(|k| k.0 == s).map(|k| k.1).unwrap_or("")
}
/// 知らない範囲は「エラーだけ」
pub fn scope(name: &str) -> &'static (&'static str, &'static str, &'static [&'static str]) {
    SCOPES.iter().find(|s| s.0 == name).unwrap_or(&SCOPES[0])
}

pub fn get(r: &Rec, key: &str) -> String {
    r.get(key).map(py::text).unwrap_or_default()
}
/// 先のほうが空なら次の欄
fn first(r: &Rec, keys: &[&str]) -> String {
    keys.iter().map(|k| get(r, k)).find(|s| !s.is_empty()).unwrap_or_default()
}

pub fn new_id(kind: &str, now: NaiveDateTime) -> String {
    let mut b = [0u8; 12];
    let _ = getrandom::getrandom(&mut b);
    let tail: String = b.chunks(4).map(|c| {
        let n = u32::from_le_bytes([c[0], c[1], c[2], c[3]]) as usize;
        ALPHABET[n % ALPHABET.len()] as char
    }).collect();
    let head = KINDS.iter().find(|k| k.0 == kind).map(|k| k.2).unwrap_or('X');
    format!("{head}{}-{tail}", now.format("%m%d-%H%M"))
}

pub fn clip(text: &str, limit: usize) -> String {
    if text.chars().count() <= limit {
        text.to_string()
    } else {
        text.chars().take(limit).collect::<String>() + "…"
    }
}

// ----------------------------------------------------------------------
// 入力の要約（何を送ったか。伏せるものは伏せる）
// ----------------------------------------------------------------------
pub fn summarize_input(data: &Value) -> Rec {
    struct Sum {
        out: Rec,
        over: usize,
    }
    impl Sum {
        fn put(&mut self, path: &str, text: String) {
            if self.out.len() >= INPUT_MAX_ITEMS {
                self.over += 1;
                return;
            }
            let text = text.split(py::is_space).filter(|s| !s.is_empty()).collect::<Vec<_>>().join(" ");
            self.out.insert(path.into(), json!(clip(&text, INPUT_MAX_LEN)));
        }
        fn walk(&mut self, v: &Value, path: &str, depth: usize) {
            let last = path.rsplit('.').next().unwrap_or("").to_lowercase();
            if !path.is_empty() && SECRET_WORDS.iter().any(|w| last.contains(w)) {
                if !(v.is_null() || v.as_str() == Some("")) {
                    self.put(path, "***".into());
                }
                return;
            }
            match v {
                Value::Object(m) if depth >= 4 => self.put(path, format!("({}項目)", m.len())),
                Value::Object(m) => {
                    for (k, x) in m {
                        let p = if path.is_empty() { k.clone() } else { format!("{path}.{k}") };
                        self.walk(x, &p, depth + 1);
                    }
                }
                Value::Array(a) if a.is_empty() => {}
                Value::Array(a) if depth >= 4 || a.len() > 12 => self.put(path, format!("({}件)", a.len())),
                Value::Array(a) => {
                    for (i, x) in a.iter().enumerate() {
                        self.walk(x, &format!("{path}[{i}]"), depth + 1);
                    }
                }
                Value::Null => {}
                Value::String(s) if py::strip(s).is_empty() => {}
                v => self.put(if path.is_empty() { "値" } else { path }, py::text(v)),
            }
        }
    }
    let mut s = Sum { out: Rec::new(), over: 0 };
    s.walk(data, "", 0);
    if s.over > 0 {
        s.out.insert("…".into(), json!(format!("ほか {} 項目", s.over)));
    }
    s.out
}

// ----------------------------------------------------------------------
// 1件の形
// ----------------------------------------------------------------------
pub fn make(kind: &str, at: NaiveDateTime, id: &str, fields: Rec) -> Rec {
    let mut r = Rec::new();
    for f in FIELDS {
        r.insert(f.into(), json!(""));
    }
    r["id"] = json!(if id.is_empty() { new_id(kind, at) } else { id.to_string() });
    r["at"] = json!(at.format("%Y-%m-%dT%H:%M:%S%.3f").to_string());
    r["kind"] = json!(kind);
    for (k, v) in fields {
        if let (Some(slot), false) = (r.get_mut(&k), v.is_null()) {
            *slot = v;
        }
    }
    if get(&r, "label").is_empty() {
        r["label"] = json!(get(&r, "action"));
    }
    r["message"] = json!(clip(&get(&r, "message"), MESSAGE_MAX));
    r["trace"] = json!(clip(&get(&r, "trace"), TRACE_MAX));
    r
}

pub fn parse_at(text: &str) -> Option<NaiveDateTime> {
    for f in ["%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%d %H:%M:%S%.f", "%Y-%m-%dT%H:%M"] {
        if let Ok(d) = NaiveDateTime::parse_from_str(text, f) {
            return Some(d);
        }
    }
    NaiveDate::parse_from_str(text, "%Y-%m-%d").ok().map(|d| d.and_time(NaiveTime::MIN))
}
fn at_of(r: &Rec) -> Option<NaiveDateTime> {
    parse_at(&get(r, "at"))
}

// ----------------------------------------------------------------------
// 絞り込み・経過
// ----------------------------------------------------------------------
/// 一覧に出すもの。新しい順
pub fn select(records: &[Rec], scope_name: &str, terminal: &str, text: &str, limit: usize) -> Vec<Rec> {
    let kinds = scope(scope_name).2;
    let needle = py::strip(text).to_lowercase();
    let mut out: Vec<Rec> = records
        .iter()
        .filter(|r| kinds.contains(&get(r, "kind").as_str()))
        .filter(|r| terminal.is_empty() || get(r, "terminal") == terminal)
        .filter(|r| {
            needle.is_empty()
                || ["id", "message", "cause", "label", "action", "month", "screen", "where"]
                    .map(|k| get(r, k)).join(" ").to_lowercase().contains(&needle)
        })
        .cloned()
        .collect();
    out.sort_by_key(|r| std::cmp::Reverse(get(r, "at")));
    out.truncate(limit);
    out
}

/// それまでの経過。同じ端末の、その前30分（最大30件）とその後5分（最大5件）。タブが分かれば同じタブだけ
pub fn timeline(records: &[Rec], target: &Rec) -> Vec<Rec> {
    let Some(at) = at_of(target) else { return vec![target.clone()] };
    let (tab, terminal) = (get(target, "tab"), get(target, "terminal"));
    let (mut before, mut after) = (Vec::new(), Vec::new());
    for r in records {
        let (t, other) = (get(r, "tab"), get(r, "terminal"));
        if get(r, "id") == get(target, "id")
            || (!terminal.is_empty() && !other.is_empty() && other != terminal)
            || (!tab.is_empty() && !t.is_empty() && t != tab)
        {
            continue;
        }
        let Some(when) = at_of(r) else { continue };
        if when < at - Duration::minutes(30) || when > at + Duration::minutes(5) {
            continue;
        }
        if when <= at { before.push((when, r)) } else { after.push((when, r)) }
    }
    before.sort_by_key(|p| p.0);
    after.sort_by_key(|p| p.0);
    let skip = before.len().saturating_sub(30);
    before.into_iter().skip(skip).map(|p| p.1.clone())
        .chain(std::iter::once(target.clone()))
        .chain(after.into_iter().take(5).map(|p| p.1.clone()))
        .collect()
}

// ----------------------------------------------------------------------
// なぜなぜシート
// ----------------------------------------------------------------------
pub fn clean_analysis(body: &Value) -> Rec {
    let note = |v: Option<&Value>, max: usize| -> String {
        py::strip(&v.map(py::text).unwrap_or_default()).chars().take(max).collect()
    };
    let list = body["whys"].as_array().cloned().unwrap_or_default();
    let whys: Vec<String> = (0..WHY_COUNT).map(|i| note(list.get(i), NOTE_MAX)).collect();
    let status = body["status"].as_str().filter(|s| !status_label(s).is_empty()).unwrap_or("open");
    let mut m = Rec::new();
    m.insert("whys".into(), json!(whys));
    m.insert("measure".into(), json!(note(body.get("measure"), NOTE_MAX)));
    m.insert("status".into(), json!(status));
    m.insert("by".into(), json!(note(body.get("by"), 40)));
    m
}

pub fn user_message(event_id: &str) -> String {
    format!("思わぬエラーが起きました（エラー番号 {event_id}）。もう一度押しても同じなら、\
             この番号を管理者に伝えてください。「ログ」でこのときの様子を見られます。")
}
fn is_generic(message: &str) -> bool {
    message.contains("思わぬエラー")
}

/// 一覧の「何と出た」。決まり文句なら例外のほうを出す
fn headline(r: &Rec) -> String {
    let (message, cause) = (get(r, "message"), get(r, "cause"));
    if (is_generic(&message) || message.is_empty()) && !cause.is_empty() { cause } else { message }
}

fn step_text(r: &Rec) -> String {
    let when = at_of(r).map(|d| d.format("%H:%M:%S").to_string()).unwrap_or_default();
    let kind = get(r, "kind");
    let label = match kind_label(&kind) {
        "" => kind.clone(),
        l => l.to_string(),
    };
    let mut what = first(r, &["label", "action"]);
    if what.is_empty() {
        what = kind_label(&kind).into();
    }
    let mut tail = if kind == "op" {
        String::new()
    } else if !first(r, &["message", "cause"]).is_empty() {
        format!(" → {label}: {}", clip(&headline(r), 160))
    } else {
        format!(" → {label}")
    };
    if (kind == "warn" || kind == "info") && get(r, "label").is_empty() {
        what = get(r, "message");
        tail = format!("（{label}）");
    }
    py::strip(&format!("{when} {what}{tail}")).to_string()
}

fn why_hint(r: &Rec) -> String {
    let mut parts = Vec::new();
    let label = first(r, &["label", "action"]);
    if !label.is_empty() {
        parts.push(format!("「{label}」の途中で"));
    }
    let message = get(r, "message");
    if !message.is_empty() && !is_generic(&message) {
        parts.push(format!("「{}」と出た。", clip(&message, 80)));
    }
    let cause = get(r, "cause");
    if !cause.is_empty() {
        parts.push(format!("直接には {}", clip(&cause, 120)));
    }
    let place = get(r, "where");
    if !place.is_empty() {
        parts.push(format!("（コードの {place}）"));
    }
    parts.join(" ")
}

/// なぜなぜシート1枚（記録から言えることと、人が書くこと）
pub fn sheet(target: &Rec, steps: &[Rec], analysis: Option<&Rec>) -> Value {
    let pairs = |items: Vec<(&str, String)>| -> Vec<Value> {
        items.into_iter().filter(|(_, v)| !v.is_empty()).map(|(k, v)| json!({"label": k, "value": v})).collect()
    };
    let g = |k: &str| get(target, k);
    let kind = g("kind");
    let ms = g("ms");
    let empty = Rec::new();
    let note = analysis.unwrap_or(&empty);
    let or = |k: &str, default: Value| target.get(k).filter(|v| v.is_object() || v.is_array()).cloned().unwrap_or(default);
    let status = note.get("status").map(py::text).unwrap_or_else(|| "open".into());
    json!({
        "id": g("id"),
        "facts": pairs(vec![
            ("番号", g("id")),
            ("いつ", at_of(target).map(|d| d.format("%Y/%m/%d %H:%M:%S").to_string()).unwrap_or_else(|| g("at"))),
            ("種類", if kind_label(&kind).is_empty() { kind.clone() } else { kind_label(&kind).into() }),
            ("どの端末", g("terminal")),
            ("どの画面", g("screen")),
            ("何をした", first(target, &["label", "action"])),
            ("何と出た", g("message")),
            ("届き方", g("late")),
        ]),
        "cause": pairs(vec![
            ("例外", g("cause")),
            ("コードの場所", g("where")),
            ("記録した所", g("logger")),
            ("応答", g("status")),
            ("かかった時間", if ms.is_empty() { ms } else { format!("{ms}ミリ秒") }),
        ]),
        "state": pairs(vec![("取り込んでいた期間", g("month")), ("版", g("version")), ("要求の番号", g("request"))]),
        "input": or("input", json!({})),
        "crumbs": or("crumbs", json!([])),
        "trace": g("trace"),
        "steps": steps.iter().map(|r| json!({"id": get(r, "id"), "text": step_text(r), "kind": get(r, "kind"),
                                             "is_target": get(r, "id") == g("id")})).collect::<Vec<_>>(),
        "hint": why_hint(target),
        "analysis": {
            "whys": note.get("whys").filter(|w| w.as_array().is_some_and(|a| !a.is_empty())).cloned()
                .unwrap_or_else(|| json!(vec![""; WHY_COUNT])),
            "measure": get(note, "measure"), "status": status, "status_label": status_label(&status),
            "by": get(note, "by"), "at": get(note, "at"), "terminal": get(note, "terminal"),
        },
    })
}

// ----------------------------------------------------------------------
// CSV・一覧の1行
// ----------------------------------------------------------------------
pub fn csv_header() -> Vec<String> {
    let mut h: Vec<String> = ["番号", "日時", "種類", "端末", "画面", "操作", "応答", "何と出た", "例外", "コードの場所",
                              "取り込んでいた期間", "版", "送った中身"].map(String::from).into();
    h.extend((1..=WHY_COUNT).map(|i| format!("なぜ{i}")));
    h.extend(["対策", "状態", "書いた人", "書いた日時"].map(String::from));
    h
}

pub fn csv_row(r: &Rec, analysis: Option<&Rec>) -> Vec<String> {
    let empty = Rec::new();
    let note = analysis.unwrap_or(&empty);
    let kind = get(r, "kind");
    let sent = r.get("input").and_then(Value::as_object)
        .map(|m| m.iter().map(|(k, v)| format!("{k}={}", py::text(v))).collect::<Vec<_>>().join("; ")).unwrap_or_default();
    let mut out = vec![
        get(r, "id"),
        at_of(r).map(|d| d.format("%Y/%m/%d %H:%M:%S").to_string()).unwrap_or_else(|| get(r, "at")),
        if kind_label(&kind).is_empty() { kind.clone() } else { kind_label(&kind).into() },
        get(r, "terminal"), get(r, "screen"), first(r, &["label", "action"]), get(r, "status"), get(r, "message"),
        get(r, "cause"), get(r, "where"), get(r, "month"), get(r, "version"), sent,
    ];
    let whys = note.get("whys").and_then(Value::as_array).cloned().unwrap_or_default();
    out.extend((0..WHY_COUNT).map(|i| whys.get(i).map(py::text).unwrap_or_default()));
    out.extend([get(note, "measure"), status_label(&get(note, "status")).into(), get(note, "by"), get(note, "at")]);
    out
}

pub fn list_row(r: &Rec, analysis: Option<&Rec>) -> Value {
    let status = analysis.map(|n| get(n, "status")).unwrap_or_default();
    json!({
        "id": get(r, "id"),
        "at": at_of(r).map(|d| d.format("%m/%d %H:%M:%S").to_string()).unwrap_or_else(|| get(r, "at")),
        "kind": get(r, "kind"), "kind_label": kind_label(&get(r, "kind")),
        "terminal": get(r, "terminal"), "screen": get(r, "screen"), "label": first(r, &["label", "action"]),
        "message": clip(&headline(r), 160), "count": get(r, "count"),
        "status": status, "status_label": status_label(&status),
    })
}
