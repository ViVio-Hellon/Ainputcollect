//! 2段の見出し（VBA: 4〜5行目をコピーして貼る）。取り込んだ最初の日次ファイルから読む
use crate::columns as c;
use crate::formats::raw_text;
use crate::xlsx::Sheet;
use serde_json::{json, Value};

#[derive(Debug, Clone, Default)]
pub struct Header {
    /// 上の段（文字, 何列ぶんか）
    pub top: Vec<(String, usize)>,
    pub names: Vec<String>,
    /// 元の列記号
    pub letters: Vec<String>,
}

impl Header {
    pub fn to_json(&self) -> Value {
        json!({"top": self.top.iter().map(|(t, s)| json!({"text": t, "span": s})).collect::<Vec<_>>(),
               "names": self.names, "letters": self.letters})
    }
}

/// 日次ファイルの見出し（109列ぶん）。無ければサンプルと同じもの
fn source(sheet: Option<&Sheet>) -> (Vec<String>, Vec<String>, Vec<(usize, usize)>) {
    match sheet {
        Some(s) => {
            let line = |row| (1..=c::TOTAL_COLUMNS).map(|col| raw_text(s.value(row, col))).collect();
            let merges = s.merges.iter().filter(|m| m.0 == c::HEADER_TOP_ROW && m.2 == c::HEADER_TOP_ROW)
                .map(|m| (m.1, m.3)).collect();
            (line(c::HEADER_TOP_ROW), line(c::HEADER_ROW), merges)
        }
        None => (c::REFERENCE_TOP.map(String::from).into(), c::REFERENCE_NAMES.map(String::from).into(),
                 c::REFERENCE_TOP_MERGES.to_vec()),
    }
}

pub fn build(sheet: Option<&Sheet>, cols: &[usize]) -> Header {
    let (tops, names, merges) = source(sheet);
    let mut top = Vec::new();
    let mut i = 0;
    while i < cols.len() {
        let col = cols[i];
        let mut span = 1;
        if let Some((_, end)) = merges.iter().rev().find(|m| m.0 == col) {
            while i + span < cols.len() && cols[i + span] == col + span && col + span <= *end {
                span += 1;
            }
        }
        top.push((tops[col - 1].clone(), span));
        i += span;
    }
    Header { top, names: cols.iter().map(|c| names[c - 1].clone()).collect(), letters: cols.iter().map(|x| c::letter(*x)).collect() }
}
