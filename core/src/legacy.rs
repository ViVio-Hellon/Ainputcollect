//! 前の版（VER2 の Python 版）との引き継ぎ。
//!
//! 設定・マスタ・ログ・取込の記録は同じ場所・同じ形をそのまま使うので、ふつうは移すものが無い。
//! 例外は Microsoft Store 版の Python で動かしていた端末。`%LOCALAPPDATA%` への書き込みを、Windows が
//! `%LOCALAPPDATA%\Packages\PythonSoftwareFoundation.Python.…\LocalCache\Local\AinputCollect` へ移していたので、
//! そこから設定とログを一度だけ写す（ある物は上書きしない・元は消さない）。
//!
//! もう1つ見るのは「前の版がまだ動いていないか」（`runtime\app.lock` と `runtime\control\` の合図）。
//! 前の版は残ったロックを自分で片付けられないことがある（強制終了・電源断）ので、居なければ片付ける。
use crate::control::{read_json, write_json};
use crate::{app_config, logging, process, py};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

/// 起動時刻の照合の許し幅（秒）
const TOLERANCE: f64 = 2.0;

/// Store 版の Python が使っていた置き場所（新しく使われた順）
fn store_roots() -> Vec<PathBuf> {
    let over = py::env("AINPUT_STORE_PACKAGES"); // 試験用
    let packages = if !over.is_empty() {
        py::path(&over)
    } else if !py::env("AINPUT_LOCAL_DIR").is_empty() || std::env::var_os("LOCALAPPDATA").is_none() {
        return vec![];
    } else {
        PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default()).join("Packages")
    };
    let mut found: Vec<(SystemTime, PathBuf)> = std::fs::read_dir(packages).into_iter().flatten().flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with("PythonSoftwareFoundation.Python"))
        .map(|e| e.path().join("LocalCache").join("Local").join("AinputCollect"))
        .filter(|d| d.is_dir())
        .map(|d| {
            let used = ["settings.json", "runtime", "logs"].iter().filter_map(|n| std::fs::metadata(d.join(n)).ok()?.modified().ok()).max();
            (used.unwrap_or(SystemTime::UNIX_EPOCH), d)
        })
        .collect();
    found.sort();
    found.into_iter().rev().map(|x| x.1).collect()
}

fn events(dir: &Path, out: &mut Vec<PathBuf>) {
    for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = e.path();
        if p.is_dir() {
            events(&p, out);
        } else if p.extension().is_some_and(|x| x == "jsonl") {
            out.push(p);
        }
    }
}

/// Store 版の Python の設定とログ（エラーとなぜなぜ）を写す。一度だけ。起動してすぐ、記録を書き始める前に呼ぶ
pub fn take_over() {
    let mark = app_config::local_dir("runtime").join("前の版から引き継ぎ.json");
    let roots = store_roots();
    if roots.is_empty() || mark.exists() {
        return;
    }
    let (mut copied, mut failed) = (vec![], vec![]);
    for root in &roots {
        let mut files = vec![root.join("settings.json")];
        events(&root.join("logs"), &mut files);
        for from in files {
            let Ok(name) = from.strip_prefix(root) else { continue };
            let to = app_config::local_root().join(name);
            if !from.is_file() || to.exists() {
                continue;
            }
            let done = std::fs::create_dir_all(to.parent().unwrap_or(&to)).and_then(|_| std::fs::copy(&from, &to));
            let list = if done.is_ok() { &mut copied } else { &mut failed };
            list.push(name.display().to_string());
        }
    }
    if failed.is_empty() {
        write_json(&mark, &json!({"from": roots.iter().map(|r| r.display().to_string()).collect::<Vec<_>>(), "copied": copied}));
        logging::info("legacy", format!("前の版（Store 版の Python）の設定とログを写しました: {}件", copied.len()));
    } else { // 次の起動でもう一度試す
        logging::warning("legacy", format!("前の版（Store 版の Python）の設定とログを写せませんでした: {}", failed.join("、")));
    }
}

/// 動いている前の版（置き場所と PID）。残りもののロックは片付ける
fn found() -> Option<(PathBuf, u32)> {
    std::iter::once(app_config::local_root()).chain(store_roots()).find_map(|root| {
        let lock = root.join("runtime").join("app.lock");
        let v = read_json(&lock)?;
        let pid = v["pid"].as_u64().unwrap_or(0) as u32;
        let own = process::started_epoch(pid).is_some_and(|t| match v["proc_started"].as_f64().filter(|p| *p > 0.0) {
            Some(p) => (t - p).abs() <= TOLERANCE,
            // 起動時刻を書かない古い版: ロックを書いたあとに起動したプロセスは本人ではない
            None => t <= v["started_at"].as_f64().unwrap_or(0.0) + TOLERANCE,
        });
        if own {
            return Some((root, pid));
        }
        let _ = std::fs::remove_file(lock);
        let _ = std::fs::remove_dir_all(signals(&root));
        logging::info("legacy", format!("前の版（Python）の残ったロックを片付けました（pid {pid} は不在）"));
        None
    })
}
/// 前の版が動いていれば、その PID
pub fn running() -> Option<u32> {
    found().map(|x| x.1)
}
fn signals(root: &Path) -> PathBuf {
    root.join("runtime").join("control")
}

fn ask(root: &Path, kind: &str, force: bool, limit: Duration) -> Option<Value> {
    let nonce = py::random_hex(6);
    let dir = signals(root);
    let _ = std::fs::create_dir_all(&dir);
    let (req, rep) = (dir.join(format!("req_{nonce}.json")), dir.join(format!("rep_{nonce}.json")));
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
    found().is_some_and(|(root, _)| ask(&root, "show", false, Duration::from_secs(5)).is_some())
}

/// --stop: 前の版が動いていれば、それを止める。動いていなければ None
pub fn stop(force: bool) -> Option<(String, i32)> {
    let (root, pid) = found()?;
    let started = process::started(pid);
    let answer = ask(&root, "stop", force, Duration::from_secs(6)).unwrap_or_default();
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
