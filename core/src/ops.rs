//! 操作1つを、出来事の記録に残しながら行う（画面のボタン1回ぶん）
//!
//! うまくいった → 操作（O…） / 業務として断った → 断り（R…）を文言ごと / 思わぬエラー → 番号（E…）を付けて残す。
//! 直前の操作を15件だけ覚えておき、エラーの記録に添える。記録のせいで操作を落とさない。
use crate::event_rules::{self as rule, Rec};
use crate::fail::{Cause, Fail, Res};
use crate::logging::{self, Op};
use crate::{event_log, py};
use serde_json::{json, Value};
use std::cell::RefCell;
use std::collections::VecDeque;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{Mutex, Once};
use std::time::Instant;

static CRUMBS: Mutex<VecDeque<String>> = Mutex::new(VecDeque::new());

pub fn remember(text: &str) {
    let mut c = CRUMBS.lock().unwrap_or_else(|e| e.into_inner());
    if c.len() >= 15 {
        c.pop_front();
    }
    c.push_back(format!("{} {text}", event_log::now().format("%H:%M:%S")));
}
fn crumbs() -> Vec<String> {
    CRUMBS.lock().unwrap_or_else(|e| e.into_inner()).iter().cloned().collect()
}

/// 経過を絞る「タブ」。起動ごとに1つの番号にする（起動し直しを見分ける）
pub fn window_tab() -> String {
    format!("窓{}", std::process::id())
}

thread_local! {
    static PANIC: RefCell<Option<Cause>> = const { RefCell::new(None) };
}
/// 途中で落ちた処理も、場所を取っておいて「思わぬエラー」にする
pub fn catch<T>(work: impl FnOnce() -> Res<T>) -> Res<T> {
    static HOOK: Once = Once::new();
    HOOK.call_once(|| {
        let before = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            let text = info.payload().downcast_ref::<&str>().map(|s| s.to_string())
                .or_else(|| info.payload().downcast_ref::<String>().cloned()).unwrap_or_default();
            let place = info.location().map(|l| format!("{}:{}", l.file().replace('\\', "/"), l.line())).unwrap_or_default();
            let trace = format!("{place}\npanic: {text}\n{}", std::backtrace::Backtrace::capture());
            PANIC.with(|p| *p.borrow_mut() = Some(Cause { cause: format!("panic: {text}"), place, trace }));
            before(info);
        }));
    });
    catch_unwind(AssertUnwindSafe(work)).unwrap_or_else(|_| {
        let c = PANIC.with(|p| p.borrow_mut().take()).unwrap_or(Cause { cause: "panic".into(), ..Cause::default() });
        Err(Fail::Unexpected(Box::new(c)))
    })
}

fn fields(label: &str, input: &Value, started: Option<Instant>) -> Rec {
    let mut f = event_log::base_fields();
    f.insert("label".into(), json!(label));
    f.insert("action".into(), json!(label));
    f.insert("input".into(), Value::Object(rule::summarize_input(input)));
    if let Some(s) = started {
        f.insert("ms".into(), json!(s.elapsed().as_millis() as u64));
    }
    f
}

/// 思わぬエラーを番号つきで残す
pub fn unexpected(c: &Cause, label: &str, input: &Value, started: Option<Instant>) -> Fail {
    let now = event_log::now();
    let id = rule::new_id("error", now);
    let message = rule::user_message(&id);
    let mut f = fields(label, input, started);
    event_log::add_cause(&mut f, c);
    f.insert("crumbs".into(), json!(crumbs()));
    f.insert("message".into(), json!(message));
    event_log::record(rule::make("error", now, &id, f));
    let what = if label.is_empty() { "（操作の外）" } else { label };
    logging::error_recorded("ops", format!("予期しないエラー: {what}\n{}", c.trace), &id);
    Fail::Recorded { event_id: id, message }
}

pub fn perform<T>(label: &str, screen: &str, input: &Value, record_ok: bool, work: impl FnOnce() -> Res<T>) -> Res<T> {
    remember(label);
    let id = py::random_hex(3);
    let _op = logging::begin_op(Op { id: id.clone(), request: id, screen: screen.into(), tab: window_tab(), action: label.into() });
    let started = Instant::now();
    logging::info("ops", format!("操作: {label}"));
    let result = catch(work);
    match result {
        Ok(v) => {
            if record_ok {
                event_log::record(rule::make("op", event_log::now(), "", fields(label, input, Some(started))));
            }
            Ok(v)
        }
        Err(Fail::Refused(r)) => {
            let mut f = fields(label, input, Some(started));
            f.insert("message".into(), json!(r.message));
            event_log::record(rule::make("refused", event_log::now(), "", f));
            logging::info("ops", format!("断り: {}（{label}）", r.message));
            Err(Fail::Refused(r))
        }
        Err(Fail::Unexpected(c)) => Err(unexpected(&c, label, input, Some(started))),
        Err(done) => Err(done),
    }
}
