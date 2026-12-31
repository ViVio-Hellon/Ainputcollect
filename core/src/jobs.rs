//! 長い処理（取込）の受け付けと見張り
//!
//! 別スレッドで走らせ、進み具合はここが持つ。同時に2つ走らせない。状態を `cache\jobs.json` に残し、
//! 落ちる前に「実行中」だったものは次の起動で「中断」にする。
use crate::event_rules as rule;
use crate::fail::{refused, Fail, Res};
use crate::logging::{self, Op};
use crate::{app_config, event_log, ops, py};
use serde_json::{json, Value};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Instant;

const MAX_RECENT: usize = 20;

/// 取込の結果
pub struct Outcome {
    pub ok: bool,
    pub summary: String,
}
pub type Progress<'a> = &'a dyn Fn(i64, &str);

#[derive(Default)]
struct Book {
    /// 保存する形そのまま（id, kind, label, state, pct, message, started_at, finished_at, ok, summary, error, steps）
    running: Option<Value>,
    recent: Vec<Value>,
}

fn book() -> &'static Mutex<Book> {
    static BOOK: OnceLock<Mutex<Book>> = OnceLock::new();
    BOOK.get_or_init(|| Mutex::new(restore()))
}
fn with<T>(f: impl FnOnce(&mut Book) -> T) -> T {
    f(&mut book().lock().unwrap_or_else(|e| e.into_inner()))
}

fn restore() -> Book {
    let path = app_config::local_dir("cache").join("jobs.json");
    let Ok(text) = std::fs::read_to_string(path) else { return Book::default() };
    let Ok(v) = serde_json::from_str::<Value>(&text) else {
        logging::warning("jobs", "進捗の読み直しに失敗しました（形が違います）");
        return Book::default();
    };
    let usable = |j: &Value| ["id", "kind", "label"].iter().all(|k| j[*k].is_string());
    let mut recent: Vec<Value> = v["recent"].as_array().cloned().unwrap_or_default().into_iter().filter(usable).collect();
    if usable(&v["running"]) {
        let mut j = v["running"].clone();
        j["state"] = json!("interrupted");
        j["message"] = json!("");
        j["error"] = json!("アプリが終了したため、途中で止まっています");
        logging::warning("jobs", format!("前回の {} は中断扱いにしました id={}", py::text(&j["label"]), py::text(&j["id"])));
        recent.insert(0, j);
    }
    recent.truncate(MAX_RECENT);
    Book { running: None, recent }
}

fn persist(b: &Book) {
    let dir = app_config::local_dir("cache");
    let path = dir.join("jobs.json");
    let text = py::newlines(&py::dumps_indent(&json!({"running": b.running, "recent": b.recent}), 1));
    let done = std::fs::create_dir_all(&dir).and_then(|_| py::write_replace(&path, &dir.join("jobs.json.tmp"), text.as_bytes()));
    if let Err(e) = done {
        logging::warning("jobs", format!("進捗の保存に失敗: {}", py::oserror(&e, &path)));
    }
}

/// いま走っているもの（画面に出す形。elapsed_sec つき）
pub fn running() -> Option<Value> {
    with(|b| b.running.clone()).map(|mut j| {
        j["elapsed_sec"] = json!((py::epoch() - j["started_at"].as_f64().unwrap_or(0.0)).max(0.0));
        j
    })
}
/// 最近終わったもの（新しい順のいちばん上）
pub fn last() -> Option<Value> {
    with(|b| b.recent.first().cloned())
}
/// 止めてよいかの判断に使う
pub fn busy_labels() -> Vec<String> {
    with(|b| b.running.iter().map(|j| py::text(&j["label"])).collect())
}

/// 別スレッドで走らせて、すぐ戻る。もう走っていれば断る
pub fn start(kind: &str, label: &str, work: impl FnOnce(Progress) -> Res<Outcome> + Send + 'static) -> Res<()> {
    let id = py::random_hex(6);
    with(|b| {
        if let Some(j) = &b.running {
            return Err(refused(format!("{}の途中です。終わるまでお待ちください。", py::text(&j["label"])), "busy"));
        }
        b.running = Some(json!({
            "id": id, "kind": kind, "label": label, "state": "running", "pct": 0, "message": format!("{label}を準備しています"),
            "started_at": py::epoch(), "finished_at": 0.0, "ok": false, "summary": "", "error": "", "steps": [],
        }));
        persist(b);
        Ok(())
    })?;
    let parent = logging::current_op().unwrap_or_default();
    let from = if parent.id.is_empty() { String::new() } else { format!(" 始めた操作 [{}]", parent.id) };
    logging::info("jobs", format!("開始: {label} ({kind}) id={id}{from}"));
    let op = Op { id: id[..6].into(), action: format!("job {kind}"), ..parent };
    let label = Arc::new(label.to_string());
    std::thread::spawn(move || {
        let _op = logging::begin_op(op);
        let started = Instant::now();
        match ops::catch(|| work(&progress)) {
            Ok(o) => finish(&label, &id, started, o, String::new(), false),
            Err(Fail::Refused(r)) => finish(&label, &id, started, Outcome { ok: false, summary: r.message }, String::new(), false),
            Err(Fail::Recorded { message, .. }) => finish(&label, &id, started, Outcome { ok: false, summary: String::new() }, message, true),
            Err(Fail::Unexpected(c)) => {
                let now = event_log::now();
                let r = rule::new_id("error", now);
                let mut f = event_log::base_fields();
                event_log::add_cause(&mut f, &c);
                f.insert("label".into(), json!(format!("{label}の途中")));
                f.insert("message".into(), json!(format!("{label}の途中で思わぬエラーが起きました（エラー番号 {r}）")));
                f.insert("logger".into(), json!("ainput.jobs"));
                event_log::record(rule::make("error", now, &r, f));
                logging::error_recorded("jobs", format!("失敗: {label} id={id}\n{}", c.trace), &r);
                let text = format!("{}（エラー番号 {r}）", c.cause);
                finish(&label, &id, started, Outcome { ok: false, summary: String::new() }, text, true);
            }
        }
    });
    Ok(())
}

fn close_step(j: &mut Value, now: f64) -> bool {
    match j["steps"].as_array_mut().and_then(|s| s.last_mut()) {
        Some(s) if s["finished_at"].as_f64() == Some(0.0) => {
            s["finished_at"] = json!(now);
            true
        }
        _ => false,
    }
}

fn progress(pct: i64, message: &str) {
    with(|b| {
        let Some(j) = b.running.as_mut() else { return };
        let pct = pct.clamp(0, 100);
        j["pct"] = json!(pct);
        if !message.is_empty() && j["message"].as_str() != Some(message) {
            // 文言が変わった = 段が変わった。前の段を閉じて次を開く
            let now = py::epoch();
            close_step(j, now);
            j["steps"].as_array_mut().unwrap().push(json!({"label": message, "started_at": now, "finished_at": 0.0, "ok": true}));
            j["message"] = json!(message);
        }
        if pct % 10 == 0 {
            persist(b);
        }
    });
}

fn finish(label: &str, id: &str, started: Instant, o: Outcome, error: String, recorded: bool) {
    let state = if o.ok { "done" } else { "failed" };
    // 終わりの記録を先に置く（画面が「終わった」を見たときには、記録も並んでいる）
    if !recorded {
        let (kind, title) = if o.ok { ("info", format!("{label}が終わりました")) } else { ("refused", format!("{label}を止めました")) };
        let text = if o.summary.is_empty() { &error } else { &o.summary };
        event_log::note(kind, text, &title, Some(started.elapsed().as_millis()));
    }
    logging::info("jobs", format!("終了: {label} id={id} state={state} {:.1}秒", started.elapsed().as_secs_f64()));
    with(|b| {
        let Some(mut j) = b.running.take() else { return };
        let now = py::epoch();
        j["state"] = json!(state);
        j["ok"] = json!(o.ok);
        j["summary"] = json!(o.summary);
        j["error"] = json!(error);
        j["finished_at"] = json!(now);
        if o.ok {
            j["pct"] = json!(100);
        }
        j["message"] = json!("");
        if close_step(&mut j, now) && recorded {
            j["steps"].as_array_mut().unwrap().last_mut().unwrap()["ok"] = json!(false);
        }
        b.recent.insert(0, j);
        b.recent.truncate(MAX_RECENT);
        persist(b);
    });
}
