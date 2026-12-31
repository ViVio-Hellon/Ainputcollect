//! 端末IDごとに分ける（CZ列）。続き行は端末ID が空白なので、すぐ上の登録・キャンセルの行のものとみなす。
use crate::collect::{stamp_text, CollectResult, DaySheet};
use crate::columns as c;
use crate::formats::raw_text;
use crate::xlsx::Cell;
use serde_json::{json, Value};

/// 端末ID が空白の登録
pub const BLANK: &str = "（空白）";

pub fn key_of(v: &Cell) -> String {
    let t = raw_text(v);
    if t.is_empty() { BLANK.into() } else { t }
}
/// 「端末 I6（L-1）」
pub fn label(terminal: &str, line: &str) -> String {
    match (terminal, line) {
        ("", _) => "全部の端末".into(),
        (t, "") => format!("端末 {t}"),
        (t, l) => format!("端末 {t}（{l}）"),
    }
}
/// 並び: 端末ID の順（「（空白）」は最後）
pub fn order(t: &str) -> (bool, String) {
    (t == BLANK, t.to_string())
}

/// (行, 端末ID, 続き行か)。X の行・端末の分からない続き行は出さない
fn day_rows(day: &DaySheet) -> Vec<(u32, String, bool)> {
    let mut out = Vec::new();
    let mut current = String::new();
    for row in day.rows() {
        if c::is_blank_lot(day.value(row, c::COL_LOT)) {
            if !current.is_empty() {
                out.push((row, current.clone(), true));
            }
            continue;
        }
        if matches!(raw_text(day.value(row, c::COL_KUBUN)).as_str(), "X" | "") {
            current.clear();
            continue;
        }
        current = key_of(day.value(row, c::COL_TERMINAL));
        out.push((row, current.clone(), false));
    }
    out
}

#[derive(Debug, Clone, Default)]
pub struct Summary {
    pub terminal: String,
    pub registrations: usize,
    pub continuations: usize,
    pub cancels: usize,
    pub reasoned: usize,
    /// 記録のあった日次ファイルの数
    pub days: usize,
    pub first_at: String,
    pub last_at: String,
    /// 端末IDマスタのライン名（無ければ空）
    pub line: String,
}
impl Summary {
    /// 一覧に出す名前: ライン名（マスタに無ければ端末IDのまま）
    pub fn name(&self) -> &str {
        if self.line.is_empty() { &self.terminal } else { &self.line }
    }
    pub fn to_json(&self) -> Value {
        json!({"terminal": self.terminal, "line": self.line, "name": self.name(), "registrations": self.registrations,
               "continuations": self.continuations, "cancels": self.cancels, "reasoned": self.reasoned, "days": self.days,
               "first_at": self.first_at, "last_at": self.last_at,
               "rows": self.registrations + self.continuations + self.cancels})
    }
}

pub fn summarize(result: &CollectResult, cancel_text: &str, register_text: &str) -> Vec<Summary> {
    let mut found: Vec<Summary> = Vec::new();
    for day in &result.days {
        let mut seen: Vec<String> = Vec::new();
        for (row, terminal, continued) in day_rows(day) {
            let i = found.iter().position(|s| s.terminal == terminal).unwrap_or_else(|| {
                found.push(Summary { terminal: terminal.clone(), ..Summary::default() });
                found.len() - 1
            });
            let item = &mut found[i];
            if !seen.contains(&terminal) {
                seen.push(terminal);
                item.days += 1;
            }
            if continued {
                item.continuations += 1;
                continue;
            }
            let kubun = day.value(row, c::COL_KUBUN);
            if raw_text(kubun) == register_text {
                item.registrations += 1;
                item.reasoned += usize::from(!raw_text(day.value(row, c::COL_REASON)).is_empty());
            }
            item.cancels += usize::from(kubun.is(cancel_text));
            let at = stamp_text(day, row);
            if !at.is_empty() {
                if item.first_at.is_empty() || at < item.first_at {
                    item.first_at = at.clone();
                }
                if at > item.last_at {
                    item.last_at = at;
                }
            }
        }
    }
    found.sort_by_key(|s| order(&s.terminal));
    found
}
