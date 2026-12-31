//! 前の版（VER2 の Python 版）との引き継ぎ。
//!
//! 設定・マスタ・ログ・取込の記録は同じ場所・同じ形をそのまま使うので、移すものは無い。
//! ここが見るのは「前の版がまだ動いていないか」だけ（`runtime\app.lock` と `runtime\control\` の合図）。
//! 前の版は残ったロックを自分で片付けられないことがある（強制終了・電源断）ので、居なければ片付ける。
use crate::control::{read_json, write_json};
use crate::{app_config, logging, process, py};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::time::{Duration, SystemTime};

/// 起動時刻の照合の許し幅（秒）
const TOLERANCE: f64 = 2.0;

fn lock_file() -> PathBuf {
    app_config::local_dir("runtime").join("app.lock")
}
fn signals() -> PathBuf {
    app_config::local_dir("runtime").join("control")
}

/// 前の版が動いていれば、その PID。残りもののロックは片付ける
pub fn running() -> Option<u32> {
    let v = read_json(&lock_file())?;
    let pid = v["pid"].as_u64().unwrap_or(0) as u32;
    let own = process::started_epoch(pid).is_some_and(|t| match v["proc_started"].as_f64().filter(|p| *p > 0.0) {
        Some(p) => (t - p).abs() <= TOLERANCE,
        // 起動時刻を書かない古い版: ロックを書いたあとに起動したプロセスは本人ではない
        None => t <= v["started_at"].as_f64().unwrap_or(0.0) + TOLERANCE,
    });
    if own {
        return Some(pid);
    }
    let _ = std::fs::remove_file(lock_file());
    let _ = std::fs::remove_dir_all(signals());
    logging::info("legacy", format!("前の版（Python）の残ったロックを片付けました（pid {pid} は不在）"));
    None
}

fn ask(kind: &str, force: bool, limit: Duration) -> Option<Value> {
    let nonce = py::random_hex(6);
    let _ = std::fs::create_dir_all(signals());
    let (req, rep) = (signals().join(format!("req_{nonce}.json")), signals().join(format!("rep_{nonce}.json")));
    write_json(&req, &json!({"kind": kind, "nonce": nonce, "at": py::epoch(), "force": force}));
    let end = SystemTime::now() + limit;
    while SystemTime::now() < end {
        if let Some(v) = read_json(&rep) {
            let _ = std::fs::remove_file(&rep);
            return Some(v);
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    let _ = std::fs::remove_file(req);
    None
}

/// 前の版の窓を前に出してもらう
pub fn show(pid: u32) -> bool {
    process::allow_foreground(pid);
    ask("show", false, Duration::from_secs(5)).is_some()
}

/// --stop: 前の版が動いていれば、それを止める。動いていなければ None
pub fn stop(force: bool) -> Option<(String, i32)> {
    let pid = running()?;
    let started = process::started(pid);
    let answer = ask("stop", force, Duration::from_secs(6)).unwrap_or_default();
    if answer["busy"] == true {
        let what: Vec<String> = answer["running"].as_array().into_iter().flatten().map(py::text).collect();
        return Some((format!("前の版（Python）を止めませんでした: {}（中断して止めるには --force を付けます）。", what.join("、")), 3));
    }
    let gone = |sec| process::wait_gone(pid, started, Duration::from_secs(sec));
    if (answer["stopping"] == true && gone(15)) || (force && process::kill(pid) && gone(10)) {
        return Some(("前の版（Python）を終了しました。".into(), 0));
    }
    Some((format!("前の版（Python。pid {pid}）が答えません。強制終了するときは --stop --force で止めてください。"), 1))
}
