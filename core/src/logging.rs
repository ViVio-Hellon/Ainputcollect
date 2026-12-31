//! 文字のログ `%LOCALAPPDATA%\AinputCollect\logs\ainput_YYYYMMDD.log`（31日で整理）と、操作の番号。
//! WARNING 以上は出来事の記録（`event_log`）にも残す。ログを書けなくても業務は止めない。
use crate::{app_config, event_log, py};
use chrono::{Local, NaiveDate};
use std::cell::RefCell;
use std::collections::HashMap;
use std::io::Write;
use std::panic::Location;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Instant;

#[derive(Debug, Clone, Copy, PartialEq, PartialOrd)]
pub enum Level {
    Info,
    Warning,
    Error,
}

/// いま行っている操作
#[derive(Debug, Clone, Default)]
pub struct Op {
    pub id: String,
    pub screen: String,
    pub tab: String,
    pub request: String,
    pub action: String,
}

thread_local! {
    static OP: RefCell<Option<Op>> = const { RefCell::new(None) };
}
static CONSOLE: AtomicBool = AtomicBool::new(false);
static FILE_LOCK: Mutex<()> = Mutex::new(());

/// 経過をコンソール（標準エラー）にも出す（start.bat）
pub fn set_console(on: bool) {
    CONSOLE.store(on, Ordering::SeqCst);
}

pub fn current_op() -> Option<Op> {
    OP.with(|o| o.borrow().clone())
}
/// 操作の間だけ番号を付ける
pub struct OpGuard(Option<Op>);
pub fn begin_op(op: Op) -> OpGuard {
    OpGuard(OP.with(|o| o.replace(Some(op))))
}
impl Drop for OpGuard {
    fn drop(&mut self) {
        OP.with(|o| *o.borrow_mut() = self.0.take());
    }
}

#[track_caller]
pub fn info(name: &str, msg: impl AsRef<str>) {
    write(Level::Info, name, msg.as_ref(), "", Location::caller());
}
#[track_caller]
pub fn warning(name: &str, msg: impl AsRef<str>) {
    write(Level::Warning, name, msg.as_ref(), "", Location::caller());
}
#[track_caller]
pub fn error(name: &str, msg: impl AsRef<str>) {
    write(Level::Error, name, msg.as_ref(), "", Location::caller());
}
/// 出来事として残したもの（番号つき）。二重には残さない
#[track_caller]
pub fn error_recorded(name: &str, msg: impl AsRef<str>, event_id: &str) {
    write(Level::Error, name, msg.as_ref(), event_id, Location::caller());
}

fn write(level: Level, name: &str, msg: &str, event_id: &str, at: &Location) {
    let now = Local::now();
    let word = match level {
        Level::Info => "INFO",
        Level::Warning => "WARNING",
        Level::Error => "ERROR",
    };
    let op = current_op().map(|o| o.id).filter(|i| !i.is_empty()).map(|i| format!("[{i}] ")).unwrap_or_default();
    let event = if event_id.is_empty() { String::new() } else { format!("<{event_id}> ") };
    let line = format!("{} | ainput.{name} | {word} | {op}{event}{msg}\n", now.format("%Y/%m/%d %H:%M:%S"));
    {
        let _lock = FILE_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let dir = app_config::local_dir("logs");
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join(format!("ainput_{}.log", now.format("%Y%m%d")));
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = f.write_all(py::newlines(&line).as_bytes());
        }
    }
    if CONSOLE.load(Ordering::SeqCst) {
        let _ = std::io::stderr().write_all(line.as_bytes());
    }
    if level >= Level::Warning && event_id.is_empty() {
        to_event(level, name, msg, at);
    }
}

/// 同じ警告が続くときは1分に1度だけ残し、間引いた数を次の1件に添える
fn to_event(level: Level, name: &str, msg: &str, at: &Location) {
    static SEEN: Mutex<Option<HashMap<String, (Instant, u32)>>> = Mutex::new(None);
    let place = format!("{}:{}", at.file().replace('\\', "/"), at.line());
    let skipped = {
        let mut guard = SEEN.lock().unwrap_or_else(|e| e.into_inner());
        let seen = guard.get_or_insert_with(HashMap::new);
        if let Some((when, n)) = seen.get_mut(&place) {
            if when.elapsed().as_secs() < event_log::REPEAT_SECONDS {
                *n += 1;
                return;
            }
        }
        seen.insert(place.clone(), (Instant::now(), 0)).map(|(_, n)| n).unwrap_or(0)
    };
    event_log::from_log(level == Level::Error, &format!("ainput.{name}"), msg, &place, skipped);
}

/// 古い文字のログを消す（起動時）
pub fn cleanup_old_logs() {
    let today = Local::now().date_naive();
    let Ok(dir) = std::fs::read_dir(app_config::local_dir("logs")) else { return };
    for e in dir.flatten() {
        let name = e.file_name().to_string_lossy().into_owned();
        let day = name.strip_prefix("ainput_").and_then(|n| n.strip_suffix(".log"));
        if let Some(day) = day.and_then(|d| NaiveDate::parse_from_str(d, "%Y%m%d").ok()) {
            if (today - day).num_days() > 31 {
                let _ = std::fs::remove_file(e.path());
            }
        }
    }
}
