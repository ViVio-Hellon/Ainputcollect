//! 出来事の記録を書く・読む（`event_rules` の形で）
//!
//! ```text
//! <ログの置き場所>\AinputCollect\
//!     AinputCollect_出来事_2026-10-16_PC-L1.jsonl   1行が1件。端末ごと・日ごと
//!     AinputCollect_なぜなぜ_PC-L1.jsonl            書いてもらったなぜなぜ（1行が1回の保存）
//!     書き出し\AinputCollect_エラー一覧_….csv
//! ```
//!
//! - 共有の直下にある `出来事_…` は、ほかのツールのものかもしれないので読みも消しもしない。
//!   この端末の手元（`%LOCALAPPDATA%\AinputCollect\logs` の直下）のもの（VER2.5.0 まで）は読む
//! - 書くのは裏の1本のスレッド。書けなければ手元へ書き、5分たったら元の先をもう一度試す
//! - `KEEP_DAYS` 日より前の、自分の端末のぶんだけ消す（起動のとき）
use crate::event_rules::{self as rule, Rec};
use crate::fail::Cause;
use crate::{app_config, config, logging, py, state};
use chrono::{Datelike, Duration, Local, NaiveDate, NaiveDateTime};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Condvar, Mutex, OnceLock};
use std::time::{Duration as StdDuration, Instant};

const KEEP_DAYS: i64 = 180;
const RETRY_SECONDS: u64 = 300;
pub const REPEAT_SECONDS: u64 = 60;
const READ_LIMIT: usize = 50_000;
const TOOL: &str = app_config::LOG_NAME;
const EVENT_PREFIX: &str = "出来事_";
const NOTE_PREFIX: &str = "なぜなぜ_";

pub fn now() -> NaiveDateTime {
    Local::now().naive_local()
}
pub fn today() -> NaiveDate {
    Local::now().date_naive()
}

/// ログの置き場所の中の、このツールのフォルダー
pub fn tool_dir(base: &Path) -> PathBuf {
    base.join(TOOL)
}
pub fn default_dir() -> PathBuf {
    app_config::local_dir("logs")
}
fn configured_dir() -> PathBuf {
    config::load().log_dir
}
fn same(a: &Path, b: &Path) -> bool {
    py::norm(a) == py::norm(b)
}

pub fn terminal_name() -> String {
    let name = py::env("COMPUTERNAME");
    let name = if name.is_empty() { gethostname::gethostname().to_string_lossy().into_owned() } else { name };
    if name.is_empty() { "この端末".into() } else { name }
}
fn safe(name: &str) -> String {
    let mut out = String::new();
    for c in name.chars() {
        let c = if "\\/:*?\"<>|".contains(c) || py::is_space(c) { '_' } else { c };
        if c != '_' || !out.ends_with('_') {
            out.push(c);
        }
    }
    let s = out.trim_matches('_');
    if s.is_empty() { "端末".into() } else { s.into() }
}

/// 読む（片付ける）フォルダー: 置き場所ごとのツールのフォルダーと、手元の直下
fn scan_dirs() -> Vec<PathBuf> {
    let (want, local) = (configured_dir(), default_dir());
    let mut out: Vec<PathBuf> = Vec::new();
    for d in [tool_dir(&want), tool_dir(&local), local] {
        if !out.iter().any(|x| same(x, &d)) {
            out.push(d);
        }
    }
    out
}

/// ツール名付き（今）と、ツール名なし（VER2.5.0 まで）の両方の名前
fn find_files(folder: &Path, prefix: &str, suffix: &str) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = std::fs::read_dir(folder).into_iter().flatten().flatten().map(|e| e.path())
        .filter(|p| base_name(p).strip_prefix(prefix).is_some_and(|n| n.ends_with(suffix)))
        .collect();
    out.sort_by_key(|p| p.file_name().map(|n| n.to_os_string()));
    out
}
/// ファイル名（頭のツール名を除く）
fn base_name(p: &Path) -> String {
    let n = p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    n.strip_prefix(TOOL).and_then(|r| r.strip_prefix('_')).map(str::to_string).unwrap_or(n)
}

// ----------------------------------------------------------------------
// 書く
// ----------------------------------------------------------------------
struct Item {
    name: String,
    line: String,
    want: PathBuf,
    local: PathBuf,
}
#[derive(Default)]
struct Fallback {
    reason: String,
    since: Option<Instant>,
    dir: String,
}
static FALLBACK: Mutex<Option<Fallback>> = Mutex::new(None);
static PENDING: (Mutex<usize>, Condvar) = (Mutex::new(0), Condvar::new());

fn sender() -> &'static Mutex<Sender<Item>> {
    static TX: OnceLock<Mutex<Sender<Item>>> = OnceLock::new();
    TX.get_or_init(|| {
        let (tx, rx) = channel::<Item>();
        std::thread::spawn(move || {
            for item in rx {
                append(&item);
                *PENDING.0.lock().unwrap_or_else(|e| e.into_inner()) -= 1;
                PENDING.1.notify_all();
            }
        });
        Mutex::new(tx)
    })
}

fn put(name: String, item: &Rec) {
    let line = py::dumps(&Value::Object(item.clone())) + "\n";
    let item = Item { name, line, want: tool_dir(&configured_dir()), local: tool_dir(&default_dir()) };
    *PENDING.0.lock().unwrap_or_else(|e| e.into_inner()) += 1;
    if sender().lock().unwrap_or_else(|e| e.into_inner()).send(item).is_err() {
        *PENDING.0.lock().unwrap_or_else(|e| e.into_inner()) -= 1;
    }
}

fn append(item: &Item) {
    if !same(&item.want, &item.local) {
        // 書けなかった直後は5分のあいだ手元へ（毎回待たされないように）
        let stuck = with_fallback(|f| f.since.is_some_and(|t| t.elapsed().as_secs() < RETRY_SECONDS));
        if !stuck {
            match write_line(&item.want.join(&item.name), &item.line) {
                Ok(()) => return with_fallback(|f| *f = Fallback::default()),
                Err(e) => with_fallback(|f| {
                    *f = Fallback {
                        reason: format!("{} に書けません（{}）", item.want.display(), py::oserror(&e, &item.want.join(&item.name))),
                        since: Some(Instant::now()),
                        dir: item.local.display().to_string(),
                    }
                }),
            }
        }
    }
    let _ = write_line(&item.local.join(&item.name), &item.line);
}
fn with_fallback<T>(f: impl FnOnce(&mut Fallback) -> T) -> T {
    f(FALLBACK.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(Fallback::default))
}
fn write_line(path: &Path, line: &str) -> io::Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    std::fs::OpenOptions::new().create(true).append(true).open(path)?.write_all(py::newlines(line).as_bytes())
}

/// 1件を列に置く。すぐ戻る（書くのは裏のスレッド）
pub fn record(mut item: Rec) {
    item.entry("app").or_insert_with(|| json!(TOOL));
    let day = rule::parse_at(&rule::get(&item, "at")).unwrap_or_else(now).date();
    let terminal = Some(rule::get(&item, "terminal")).filter(|t| !t.is_empty()).unwrap_or_else(terminal_name);
    put(format!("{TOOL}_{EVENT_PREFIX}{}_{}.jsonl", day.format("%Y-%m-%d"), safe(&terminal)), &item);
}

/// どの記録にも添える様子（端末・版・画面・取り込んでいた期間）
pub fn base_fields() -> Rec {
    let mut m = Rec::new();
    m.insert("terminal".into(), json!(terminal_name()));
    m.insert("version".into(), json!(app_config::VERSION));
    if let Some(op) = logging::current_op() {
        for (k, v) in [("screen", op.screen), ("tab", op.tab), ("request", op.request), ("action", op.action)] {
            if !v.is_empty() {
                m.insert(k.into(), json!(v));
            }
        }
    }
    if let Some(r) = state::current() {
        m.insert("month".into(), json!(r.span.label()));
    }
    m
}

/// 残しておく出来事（起動・終了・設定の変更・取込の結果 など）
pub fn note(kind: &str, message: &str, label: &str, ms: Option<u128>) {
    let mut f = base_fields();
    f.insert("message".into(), json!(message));
    f.insert("label".into(), json!(label));
    if let Some(ms) = ms {
        f.insert("ms".into(), json!(ms as u64));
    }
    record(rule::make(kind, now(), "", f));
}

pub fn add_cause(f: &mut Rec, c: &Cause) {
    f.insert("cause".into(), json!(c.cause));
    f.insert("where".into(), json!(c.place));
    f.insert("trace".into(), json!(c.trace));
}

/// 文字のログの WARNING 以上から
pub fn from_log(is_error: bool, logger: &str, message: &str, place: &str, skipped: u32) {
    let mut f = base_fields();
    f.insert("logger".into(), json!(logger));
    f.insert("message".into(), json!(message));
    f.insert("where".into(), json!(place));
    if skipped > 0 {
        f.insert("count".into(), json!(format!("前の1分に同じものがほか {skipped} 件")));
    }
    record(rule::make(if is_error { "error" } else { "warn" }, now(), "", f));
}

/// なぜなぜを残す。上書きせず足していく（読むときは新しいものが勝つ）
pub fn save_analysis(event_id: &str, body: &Value) -> Rec {
    let mut n = rule::clean_analysis(body);
    n.insert("id".into(), json!(event_id));
    n.insert("at".into(), json!(now().format("%Y-%m-%dT%H:%M:%S").to_string()));
    n.insert("terminal".into(), json!(terminal_name()));
    n.insert("app".into(), json!(TOOL));
    put(format!("{TOOL}_{NOTE_PREFIX}{}.jsonl", safe(&terminal_name())), &n);
    flush(5.0);
    n
}

/// 列が空になるまで待つ（読む前・終わり際）
pub fn flush(seconds: f64) {
    let guard = PENDING.0.lock().unwrap_or_else(|e| e.into_inner());
    let _ = PENDING.1.wait_timeout_while(guard, StdDuration::from_secs_f64(seconds), |n| *n > 0);
}

/// 置き場所を変えたとき。書けなかった印を消して、すぐ新しい先を試す
pub fn reset() {
    flush(2.0);
    with_fallback(|f| *f = Fallback::default());
}

/// いまどこへ書いているか
pub fn status() -> Value {
    let want = configured_dir();
    let (reason, dir) = with_fallback(|f| (f.reason.clone(), f.dir.clone()));
    json!({
        "dir": want.display().to_string(), "tool_dir": tool_dir(&want).display().to_string(), "tool": TOOL,
        "default_dir": default_dir().display().to_string(), "is_default": same(&want, &default_dir()),
        "writing_to": if dir.is_empty() { want.display().to_string() } else { dir }, "fallback": reason,
        "keep_days": KEEP_DAYS, "terminal": terminal_name(),
    })
}

// ----------------------------------------------------------------------
// 片付け・読む
// ----------------------------------------------------------------------
fn file_date(p: &Path) -> Option<NaiveDate> {
    let name = base_name(p);
    let rest = name.strip_prefix(EVENT_PREFIX)?;
    let day = rest.get(..10).filter(|_| rest[10..].starts_with('_'))?;
    NaiveDate::parse_from_str(day, "%Y-%m-%d").ok()
}

/// 半年より前の、自分の端末のぶんを消す
pub fn purge() {
    let limit = today() - Duration::days(KEEP_DAYS);
    let mine = format!("_{}.jsonl", safe(&terminal_name()));
    for folder in scan_dirs() {
        for p in find_files(&folder, EVENT_PREFIX, &mine) {
            if file_date(&p).is_some_and(|d| d < limit) {
                let _ = std::fs::remove_file(p);
            }
        }
    }
}

fn read_lines(paths: &[PathBuf]) -> Vec<Rec> {
    let mut out = Vec::new();
    for p in paths {
        let Ok(text) = std::fs::read_to_string(p) else { continue };
        out.extend(text.lines().filter_map(|l| match serde_json::from_str(l.trim()) {
            Ok(Value::Object(m)) => Some(m),
            _ => None, // 書きかけで切れた行
        }));
    }
    let skip = out.len().saturating_sub(READ_LIMIT);
    out.split_off(skip)
}

/// 期間の出来事ぜんぶ（全端末）。同じ番号は1件にする
pub fn load(start: NaiveDate, end: NaiveDate) -> Vec<Rec> {
    flush(1.0);
    let paths: Vec<PathBuf> = scan_dirs().iter().flat_map(|d| find_files(d, EVENT_PREFIX, ".jsonl"))
        .filter(|p| file_date(p).is_some_and(|d| start <= d && d <= end)).collect();
    let mut seen = HashSet::new();
    read_lines(&paths).into_iter().filter(|r| {
        let id = rule::get(r, "id");
        id.is_empty() || seen.insert(id)
    }).collect()
}

/// 番号の1件と、その日（と前後1日）の出来事
pub fn find(event_id: &str) -> (Option<Rec>, Vec<Rec>) {
    let Some(day) = date_from_id(event_id, today()) else { return (None, vec![]) };
    let records = load(day - Duration::days(1), day + Duration::days(1));
    (records.iter().find(|r| rule::get(r, "id") == event_id).cloned(), records)
}

/// 番号の月日から日を引く（年は今年。先の日付なら去年）
pub fn date_from_id(event_id: &str, today: NaiveDate) -> Option<NaiveDate> {
    let b = event_id.as_bytes();
    if b.len() < 6 || !b[0].is_ascii_uppercase() || !b[1..5].iter().all(u8::is_ascii_digit) || b[5] != b'-' {
        return None;
    }
    let day = NaiveDate::from_ymd_opt(today.year(), event_id[1..3].parse().ok()?, event_id[3..5].parse().ok()?)?;
    if day <= today + Duration::days(1) { Some(day) } else { day.with_year(today.year() - 1) }
}

/// 書いてもらったなぜなぜ。番号ごとに新しいもの（全端末）
pub fn analyses() -> HashMap<String, Rec> {
    flush(1.0);
    let paths: Vec<PathBuf> = scan_dirs().iter().flat_map(|d| find_files(d, NOTE_PREFIX, ".jsonl")).collect();
    let mut latest: HashMap<String, Rec> = HashMap::new();
    for item in read_lines(&paths) {
        let id = rule::get(&item, "id");
        if !id.is_empty() && latest.get(&id).is_none_or(|old| rule::get(&item, "at") >= rule::get(old, "at")) {
            latest.insert(id, item);
        }
    }
    latest
}

/// まだなぜなぜを済ませていないエラーの数（この2日）。タブの印に出す
pub fn open_errors() -> usize {
    let notes = analyses();
    load(today() - Duration::days(1), today()).iter()
        .filter(|r| rule::SCOPES[0].2.contains(&rule::get(r, "kind").as_str()))
        .filter(|r| notes.get(&rule::get(r, "id")).is_none_or(|n| rule::get(n, "status") != "done"))
        .count()
}

/// 一覧をCSVに出す（ログの置き場所の「書き出し」へ。UTF-8 BOM 付き）
pub fn export_csv(records: &[Rec], notes: &HashMap<String, Rec>) -> io::Result<PathBuf> {
    let text = csv_text(records, notes);
    let name = format!("{TOOL}_エラー一覧_{}.csv", now().format("%Y%m%d_%H%M%S"));
    let mut last = String::new();
    for folder in [configured_dir(), default_dir()] {
        let dir = tool_dir(&folder).join("書き出し");
        let path = dir.join(&name);
        match std::fs::create_dir_all(&dir).and_then(|_| std::fs::write(&path, &text)) {
            Ok(()) => return Ok(path),
            Err(e) => last = py::oserror(&e, &path),
        }
    }
    Err(io::Error::other(format!("CSVを書けるフォルダーがありません（{last}）")))
}
pub fn csv_text(records: &[Rec], notes: &HashMap<String, Rec>) -> String {
    let mut text = String::from("\u{feff}") + &py::csv_line(&rule::csv_header());
    for r in records {
        text += &py::csv_line(&rule::csv_row(r, notes.get(&rule::get(r, "id"))));
    }
    text
}
