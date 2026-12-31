//! 連携契約 v1（ランチャー ⇔ 業務ツール）の、ツール側の仕組み。窓だけのツールなので、モードは desktop だけ。
//!
//! ```text
//! 動いている exe
//!   runtime\state.json        pid・起動時刻・状態（starting / ready / busy）を書く
//!   runtime\stop_request.json を 0.3 秒ごとに見る → runtime\stop_reply.json に 0 / 3 を書く
//!   画面からの知らせ（client_state）: 保存していない変更と、生きている合図
//!
//! 別に起こした exe
//!   --status   state.json と錠と pid（起動時刻つき）で答える
//!   --stop     stop_request.json を置いて答えを待つ（--force は答えが無ければ pid を落とす）
//! ```
//!
//! - ポートを開かないので、停止の頼みはファイルで受ける（この端末の利用者のフォルダーの中だけ）
//! - 標準出力には通知だけを書き、書けなくても止まらない（`println!` は使わない）
//! - 見回りの間が大きく空いたらスリープとみなし、そのぶんを「画面が答えない時間」に数えない
use crate::process::{self, wait_gone};
use crate::{app_config, event_log, instance, jobs, launch, logging, py};
use serde_json::{json, Map, Value};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Mutex, MutexGuard, OnceLock};
use std::time::{Duration, SystemTime};

pub const PROTOCOL: i64 = 1;
pub const MODE: &str = "desktop";
/// 画面からの合図がこれだけ途切れたら、画面が答えないとみなす（裏の窓はタイマーが1分ごとに落とされる）
const PAGE_LAPSE: Duration = Duration::from_secs(180);
/// 最後の合図が「裏」（最小化など）なら、ここまで待つ
const HIDDEN_LAPSE: Duration = Duration::from_secs(12 * 60 * 60);
/// 見回りの間がこれより空いたらスリープとみなす
const SLEEP_GAP: Duration = Duration::from_secs(10);
/// 画面から知らせが来なくても、これだけ経てば ready を出す
const READY_FALLBACK: Duration = Duration::from_secs(20);

// ----------------------------------------------------------------------
// 標準出力
// ----------------------------------------------------------------------
pub fn out_line(text: &str) {
    let mut out = std::io::stdout().lock();
    let _ = out.write_all(text.as_bytes()).and_then(|_| out.write_all(b"\n")).and_then(|_| out.flush());
}

static LAUNCHER: AtomicBool = AtomicBool::new(false);
/// --launcher-protocol 1 で起こされたか（エラーの窓を自分で出さない）
pub fn launcher() -> bool {
    LAUNCHER.load(Ordering::SeqCst)
}
pub fn set_launcher(on: bool) {
    LAUNCHER.store(on, Ordering::SeqCst);
}

/// ランチャーへの通知（JSON Lines）。ランチャー管理下のときだけ書く
fn emit(event: &str, mode: &str, pid: u32, extra: Value) {
    if !launcher() {
        return;
    }
    let mut v = json!({"protocol": PROTOCOL, "event": event, "app_id": app_config::APP_ID, "mode": mode, "pid": pid,
                       "version": app_config::VERSION});
    if let (Value::Object(m), Value::Object(x)) = (&mut v, extra) {
        m.extend(x);
    }
    out_line(&v.to_string());
}
pub fn emit_ready(pid: u32, reused: bool) {
    emit("ready", MODE, pid, json!({"reused": reused}));
}
pub fn emit_error(mode: &str, code: &str, message: &str) {
    emit("error", mode, std::process::id(), json!({"code": code, "message": message}));
}

// ----------------------------------------------------------------------
// 置き場所
// ----------------------------------------------------------------------
fn file(name: &str) -> PathBuf {
    let d = app_config::local_dir("runtime");
    let _ = std::fs::create_dir_all(&d);
    d.join(name)
}
fn state_file() -> PathBuf {
    file("state.json")
}
fn request_file() -> PathBuf {
    file("stop_request.json")
}
fn reply_file() -> PathBuf {
    file("stop_reply.json")
}
pub fn write_json(path: &Path, v: &Value) {
    let _ = py::write_replace(path, &path.with_extension("json.tmp"), v.to_string().as_bytes());
}
pub fn read_json(path: &Path) -> Option<Value> {
    serde_json::from_slice(&std::fs::read(path).ok()?).ok()
}

// ----------------------------------------------------------------------
// 動いている側
// ----------------------------------------------------------------------
struct Page {
    last_seen: SystemTime,
    dirty: bool,
    hidden: bool,
}
impl Page {
    fn live(&self, now: SystemTime) -> bool {
        age(now, self.last_seen) < if self.hidden { HIDDEN_LAPSE } else { PAGE_LAPSE }
    }
}

struct Live {
    nonce: String,
    started: u64,
    started_at: SystemTime,
    ready: bool,
    page: Option<Page>,
    test_busy: bool,
    stopping: bool,
    last_written: String,
}

static LIVE: OnceLock<Mutex<Live>> = OnceLock::new();
static INFLIGHT: AtomicUsize = AtomicUsize::new(0);
type ExitHook = Box<dyn Fn(&str) + Send + Sync>;
static EXIT_HOOK: OnceLock<ExitHook> = OnceLock::new();

fn live() -> Option<MutexGuard<'static, Live>> {
    LIVE.get().map(|m| m.lock().unwrap_or_else(|e| e.into_inner()))
}
fn age(now: SystemTime, then: SystemTime) -> Duration {
    now.duration_since(then).unwrap_or_default()
}

/// 書き出しなど、途中で止めてはいけない処理の間だけ持つ
pub struct Busy;
impl Busy {
    pub fn start() -> Busy {
        INFLIGHT.fetch_add(1, Ordering::SeqCst);
        Busy
    }
}
impl Drop for Busy {
    fn drop(&mut self) {
        INFLIGHT.fetch_sub(1, Ordering::SeqCst);
    }
}

/// 窓の閉じ方を登録する（引数は終わる理由）
pub fn set_exit_hook(f: impl Fn(&str) + Send + Sync + 'static) {
    let _ = EXIT_HOOK.set(Box::new(f));
}

/// 起動を始めた（錠を握ったあと）。見回りを始める
pub fn begin() {
    let test_busy = launcher() && py::env("LAUNCHER_CONTRACT_TEST_BUSY") == "1";
    let l = Live {
        nonce: py::random_hex(12), started: process::started(std::process::id()).unwrap_or(0), started_at: SystemTime::now(),
        ready: false, page: None, test_busy, stopping: false, last_written: String::new(),
    };
    if LIVE.set(Mutex::new(l)).is_err() {
        return;
    }
    let _ = std::fs::remove_file(request_file());
    let _ = std::fs::remove_file(reply_file());
    if test_busy {
        logging::info("control", "試験のため、起動直後から処理中として振る舞います（LAUNCHER_CONTRACT_TEST_BUSY）");
    }
    write_state();
    std::thread::spawn(watch);
}

fn ready_once() {
    let fire = match live() {
        Some(mut l) => !std::mem::replace(&mut l.ready, true),
        None => false,
    };
    if fire {
        write_state();
        emit_ready(std::process::id(), false);
        launch::opened();
    }
}

/// 画面からの知らせ。はじめの知らせで「使える」になる
pub fn client_report(page: &str, dirty: bool, closed: bool, hidden: bool) {
    if page.is_empty() {
        return;
    }
    match live() {
        Some(mut l) => l.page = (!closed).then(|| Page { last_seen: SystemTime::now(), dirty, hidden }),
        None => return,
    }
    if !closed {
        ready_once();
    }
    write_state();
}

fn busy_reason(l: &Live, now: SystemTime) -> Option<String> {
    if l.test_busy {
        return Some("処理中です（契約確認の試験）。終わってから止めてください。".into());
    }
    let running = jobs::busy_labels();
    if !running.is_empty() {
        return Some(format!("{}の途中です。終わってから止めてください（中断して止めるには --force を付けます）。", running.join("、")));
    }
    if INFLIGHT.load(Ordering::SeqCst) > 0 {
        return Some("処理中です（保存・書き出し）。終わってから止めてください。".into());
    }
    if l.page.as_ref().is_some_and(|p| p.dirty && p.live(now)) {
        return Some("保存していない変更があります。画面で保存するか、変更を捨ててから止めてください。".into());
    }
    None
}
/// 止めない理由。分からないときも止めない
fn refusal(l: &Live, now: SystemTime) -> Option<String> {
    busy_reason(l, now).or_else(|| (!l.page.as_ref().is_some_and(|p| p.live(now)))
        .then(|| "画面が答えないため、保存していない変更があるか分かりません。窓を確かめてください。".into()))
}

fn write_state() {
    let Some(mut l) = live() else { return };
    let state = if !l.ready { "starting" } else if busy_reason(&l, SystemTime::now()).is_some() { "busy" } else { "ready" };
    let v = json!({"app_id": app_config::APP_ID, "pid": std::process::id(), "started": l.started, "mode": MODE,
                   "state": state, "nonce": l.nonce, "version": app_config::VERSION});
    let text = v.to_string();
    if text != l.last_written {
        write_json(&state_file(), &v);
        l.last_written = text;
    }
}

/// 終わるときに状態を片付ける（この exe が書いたものだけ）
pub fn finish() {
    if read_json(&state_file()).is_some_and(|v| v["pid"] == std::process::id()) {
        let _ = std::fs::remove_file(state_file());
    }
}

fn watch() {
    let mut last_tick = SystemTime::now();
    loop {
        std::thread::sleep(Duration::from_millis(300));
        let now = SystemTime::now();
        let gap = age(now, last_tick);
        last_tick = now;
        let fallback = {
            let Some(mut l) = live() else { return };
            if l.stopping {
                continue;
            }
            if gap > SLEEP_GAP {
                if let Some(p) = l.page.as_mut() {
                    p.last_seen += gap;
                }
                logging::info("control", format!("スリープから戻ったとみなしました（{}秒）", gap.as_secs()));
            }
            !l.ready && age(now, l.started_at) > READY_FALLBACK
        };
        if fallback {
            ready_once();
        }
        handle_request();
        write_state();
    }
}

fn handle_request() {
    let Some(req) = read_json(&request_file()) else { return };
    let _ = std::fs::remove_file(request_file());
    let force = req["force"] == true;
    let reply = |code: i32, message: &str| write_json(&reply_file(), &json!({"id": req["id"], "code": code, "message": message}));
    let why = {
        let Some(l) = live() else { return };
        if req["nonce"] != json!(l.nonce) {
            return reply(1, "停止の頼みが、いま動いている版のものではありません。");
        }
        refusal(&l, SystemTime::now())
    };
    if let (Some(why), false) = (&why, force) {
        logging::info("control", format!("停止の頼みを断りました: {why}"));
        return reply(3, why);
    }
    reply(0, "終了します。");
    if let Some(mut l) = live() {
        l.stopping = true;
    }
    finish();
    if force {
        // 窓が閉じきらなくても、5秒で終わる
        std::thread::spawn(|| {
            std::thread::sleep(Duration::from_secs(5));
            event_log::flush(1.0);
            std::process::exit(0);
        });
    }
    match EXIT_HOOK.get() {
        Some(f) => f(if force { "stop.bat（--force）" } else { "stop.bat" }),
        None => std::process::exit(0),
    }
}

// ----------------------------------------------------------------------
// 別に起こした exe の側（--status / --stop / 2つ目の起動）
// ----------------------------------------------------------------------
pub struct Seen {
    /// stopped / starting / ready / busy
    pub state: String,
    pub pid: Option<u32>,
    nonce: String,
}

/// いま動いているもの（錠・state.json・pid と起動時刻で確かめる）
pub fn seen() -> Seen {
    let file = read_json(&state_file());
    let valid = file.as_ref().and_then(|v| {
        let pid = v["pid"].as_u64()? as u32;
        (process::started(pid) == Some(v["started"].as_u64()?)).then_some((pid, v))
    });
    if let Some((pid, v)) = valid {
        return Seen { state: v["state"].as_str().unwrap_or("starting").into(), pid: Some(pid), nonce: py::text(&v["nonce"]) };
    }
    if instance::running() {
        return Seen { state: "starting".into(), pid: None, nonce: String::new() };
    }
    if file.is_some() {
        let _ = std::fs::remove_file(state_file());
        logging::info("control", "前の起動の状態ファイルが残っていたので片付けました（異常終了の後始末）");
    }
    Seen { state: "stopped".into(), pid: None, nonce: String::new() }
}

/// 準備ができるまで待つ
pub fn wait_ready(limit: Duration) -> Seen {
    let end = SystemTime::now() + limit;
    loop {
        let s = seen();
        if s.state != "starting" || SystemTime::now() > end {
            return s;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

/// --status。（標準出力の1行, 終了コード）
pub fn status(text: bool) -> (String, i32) {
    let s = seen();
    let (message, code) = match s.state.as_str() {
        "ready" => ("窓が使えます", 0),
        "busy" => ("窓が使えます（処理中か、保存していない変更があります）", 0),
        "starting" => ("準備中です", 2),
        _ => ("動いていません", 1),
    };
    if text {
        return (message.into(), code);
    }
    let mut m = Map::new();
    m.insert("protocol".into(), json!(PROTOCOL));
    m.insert("app_id".into(), json!(app_config::APP_ID));
    m.insert("mode".into(), if code == 1 { Value::Null } else { json!(MODE) });
    m.insert("state".into(), json!(s.state));
    m.insert("pid".into(), json!(s.pid));
    m.insert("message".into(), json!(message));
    (Value::Object(m).to_string(), code)
}

/// --stop。（標準出力の1行, 終了コード 0 / 3 / 1）
pub fn stop(force: bool) -> (String, i32) {
    let s = wait_ready(Duration::from_secs(if force { 3 } else { 10 }));
    if s.state == "stopped" {
        return ("動いていません（止める必要はありません）。".into(), 0);
    }
    let Some(pid) = s.pid else {
        return ("起動の途中で、止める相手を確かめられませんでした。少し待ってからもう一度止めてください。".into(), 1);
    };
    let started = process::started(pid);
    let id = py::random_hex(12);
    let _ = std::fs::remove_file(reply_file());
    write_json(&request_file(), &json!({"id": id, "force": force, "nonce": s.nonce, "by": std::process::id()}));
    let end = SystemTime::now() + Duration::from_secs(if force { 5 } else { 10 });
    let mut reply = None;
    while reply.is_none() && SystemTime::now() < end && process::started(pid).is_some() {
        std::thread::sleep(Duration::from_millis(100));
        reply = read_json(&reply_file()).filter(|r| r["id"] == json!(id));
    }
    let _ = std::fs::remove_file(reply_file());
    let _ = std::fs::remove_file(request_file());
    if let Some(r) = reply.as_ref().filter(|r| r["code"] != 0) {
        return (py::text(&r["message"]), r["code"].as_i64().unwrap_or(1) as i32);
    }
    if wait_gone(pid, started, Duration::from_secs(20)) {
        logging::info("control", format!("止めました（pid {pid}{}）", if force { "・強制" } else { "" }));
        return ("終了しました。".into(), 0);
    }
    if force && process::kill(pid) && wait_gone(pid, started, Duration::from_secs(10)) {
        logging::warning("control", format!("答えないので落としました（pid {pid}）"));
        return ("答えないので強制終了しました。".into(), 0);
    }
    (if reply.is_some() { "終了の手続きをしましたが、まだ動いています。" }
     else { "答えません（固まっているかもしれません）。強制終了するときは --stop --force で止めてください。" }.into(), 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(ago: u64, dirty: bool, hidden: bool) -> Live {
        let page = Some(Page { last_seen: SystemTime::now() - Duration::from_secs(ago), dirty, hidden });
        Live { nonce: String::new(), started: 0, started_at: SystemTime::now(), ready: true, page, test_busy: false,
               stopping: false, last_written: String::new() }
    }
    fn refuses(l: &Live) -> bool {
        refusal(l, SystemTime::now()).is_some()
    }

    #[test]
    fn stops_only_when_sure() {
        assert!(!refuses(&at(1, false, false)), "使っていないなら止めてよい");
        assert!(refuses(&at(1, true, false)), "未保存なら止めない");
        assert!(refuses(&at(240, false, false)), "表の画面が4分答えないなら、分からないので止めない");
        assert!(!refuses(&at(240, false, true)), "裏なら4分の途切れはふつう");
        assert!(refuses(&at(240, true, true)), "裏でも未保存なら止めない");
        assert!(refuses(&Live { page: None, ..at(0, false, false) }), "画面が無いなら分からない");
        assert!(refuses(&Live { test_busy: true, ..at(1, false, false) }));
    }
}
