//! 起動・終了の記録と、環境の確認。窓を出す前後に `src-tauri` から呼ぶ
use crate::control::{read_json, write_json};
use crate::{app_config, config, event_log, logging, py};
use chrono::Local;
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

static BOOT: OnceLock<Instant> = OnceLock::new();
static REASON: Mutex<String> = Mutex::new(String::new());

fn mark_file() -> PathBuf {
    app_config::local_dir("runtime").join("前回の起動.json")
}
fn stamp() -> String {
    Local::now().format("%Y/%m/%d %H:%M:%S").to_string()
}

/// ローカル領域に書けるか。書けなければ、利用者に見せる文
pub fn check_local_area() -> Result<(), String> {
    app_config::ensure_local_dirs().map_err(|e| {
        let root = app_config::local_root();
        format!("ローカル領域に書き込めません: {}（{}）\n\nこのフォルダーの権限か、ディスクの空きを確かめてください。", root.display(), py::oserror(&e, &root))
    })
}

/// 起動を始めた（錠を握ったあと）。前回が正しく終わっていなければ、それも残す
pub fn startup() {
    let _ = BOOT.set(Instant::now());
    crate::legacy::take_over();
    logging::cleanup_old_logs();
    logging::info("launcher", format!("起動を始めます（{} {} / {}）", app_config::DISPLAY_NAME, app_config::version_label(),
                                      app_config::app_root().display()));
    if let Some(m) = read_json(&mark_file()).filter(|m| m.is_object() && !m["ended"].is_string()) {
        let or = |v: &Value| if v.is_null() { "?".into() } else { py::text(v) };
        logging::warning("launcher", format!("前回（{} に起動・PID {}）は正しく終わっていませんでした（強制終了・PCの電源断・異常終了のどれか）",
                                             or(&m["started"]), or(&m["pid"])));
    }
    write_json(&mark_file(), &json!({"pid": std::process::id(), "started": stamp()}));
}

/// 窓が使えるようになった
pub fn opened() {
    let sec = BOOT.get().map(|t| t.elapsed().as_secs_f64()).unwrap_or(0.0);
    logging::info("launcher", format!("窓を開きました（起動から {sec:.2}秒）"));
    event_log::note("info", &format!("起動しました（{}・PID {}・{sec:.1}秒）", app_config::version_label(), std::process::id()),
                    "アプリの起動", None);
}

/// 終わる理由（はじめに決まったものを残す）
pub fn set_reason(text: &str) {
    let mut r = REASON.lock().unwrap_or_else(|e| e.into_inner());
    if r.is_empty() {
        *r = text.into();
    }
}

/// 終わるときの記録
pub fn finished() {
    set_reason("窓を閉じた");
    let reason = REASON.lock().unwrap_or_else(|e| e.into_inner()).clone();
    let mut m = read_json(&mark_file()).filter(Value::is_object).unwrap_or_else(|| json!({}));
    m["ended"] = json!(stamp());
    m["reason"] = json!(reason);
    write_json(&mark_file(), &m);
    event_log::note("info", &format!("終了しました（{reason}）"), "アプリの終了", None);
    event_log::flush(3.0);
    logging::info("launcher", format!("終了しました（{reason}）"));
}

/// --check: 環境の確認（診断用）
pub fn check_report() -> String {
    let exe = std::env::current_exe().map(|p| p.display().to_string()).unwrap_or_default();
    format!("実行環境の確認: 問題ありません\n\nアプリID      : {}\n表示名        : {}\nバージョン    : {}\nアプリ本体    : {}\n実行ファイル  : {exe}\nローカル領域  : {}\n\n{}",
            app_config::APP_ID, app_config::DISPLAY_NAME, app_config::VERSION, app_config::app_root().display(),
            app_config::local_root().display(), config::describe())
}
