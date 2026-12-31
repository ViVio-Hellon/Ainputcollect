//! いま取り込んである期間（プロセスに1つ）。取込に失敗したときは、前の結果をそのまま残す。
use crate::cancels::{self, List};
use crate::collect::CollectResult;
use crate::{config, terminals};
use std::sync::{Arc, Mutex, OnceLock};

pub struct Loaded {
    pub result: CollectResult,
    pub cancels: List,
    pub reasoned: List,
    pub terminals: Vec<terminals::Summary>,
    /// 格納シート（全部の行）。行が多いので、初めて見るときに作る
    all: OnceLock<List>,
}
impl std::ops::Deref for Loaded {
    type Target = CollectResult;
    fn deref(&self) -> &CollectResult {
        &self.result
    }
}
impl Loaded {
    pub fn all(&self) -> &List {
        self.all.get_or_init(|| {
            let s = config::load();
            cancels::extract_all(&self.result, &s.cancel_text, &s.register_text)
        })
    }
}

static NOW: Mutex<Option<Arc<Loaded>>> = Mutex::new(None);

pub fn set_result(result: CollectResult) -> Arc<Loaded> {
    let s = config::load();
    let found = cancels::extract(&result, &s.cancel_text);
    let loaded = Arc::new(Loaded {
        reasoned: cancels::extract_reasoned(&result, &s.register_text, &found),
        terminals: terminals::summarize(&result, &s.cancel_text, &s.register_text),
        cancels: found, result, all: OnceLock::new(),
    });
    *NOW.lock().unwrap_or_else(|e| e.into_inner()) = Some(loaded.clone());
    loaded
}
pub fn current() -> Option<Arc<Loaded>> {
    NOW.lock().unwrap_or_else(|e| e.into_inner()).clone()
}
pub fn clear() {
    *NOW.lock().unwrap_or_else(|e| e.into_inner()) = None;
}
