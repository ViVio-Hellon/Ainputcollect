//! キャンセル一覧・理由付き登録・格納シート（VBA: 全シート処理 ＋ 時間変換 ＋ 格納シート）
//!
//! - 日次ファイルの順に、B列が ｷｬﾝｾﾙ と一致する行を集める。写すのは B〜DD列（107列）
//! - **ロットNO（C列）が空欄の行は、上の行と同じロット**（2行空欄なら上の上）。続く空欄の行も一覧に入れ、
//!   ロットNO を埋める。詳細・端末ID では、ロットごとの列を1行目のもので埋めて見せる
//!   （CSV と表は、ロットNO 以外は元のまま。区分を埋めるとキャンセルが増えて見えるため）
//! - 理由付き登録（B列 ﾄｳﾛｸ ＋ DB列に理由）は**キャンセルではない**ので、同じ形の別の一覧にする
use crate::collect::CollectResult;
use crate::columns as c;
use crate::formats::{self, raw_text};
use crate::headers::{self, Header};
use crate::xlsx::Cell;
use crate::{detail, terminals};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::Arc;

#[derive(Debug, Clone, Default)]
pub struct Row {
    pub index: usize,
    pub sheet: String,
    pub file: String,
    pub row_no: u32,
    pub lot: String,
    pub values: Vec<String>,
    pub detail: Value,
    /// 理由付き登録だけ: 同じロットの直前のキャンセル
    pub after_cancel: String,
    pub terminal: String,
    /// ロットの何行目か（1 = キャンセル・登録の行そのもの）と、行の数
    pub pack: usize,
    pub packs: usize,
    /// 続きの行: 1行目の年月日・時分秒
    parent: (String, String),
    /// 格納シートだけ: register / reasoned / cancel / continued / other
    pub kind: &'static str,
}

fn own_or(own: &str, parent: &str) -> String {
    if own.is_empty() { parent.into() } else { own.into() }
}

impl Row {
    pub fn date(&self) -> String {
        own_or(&self.values[c::store_index(c::COL_DATE)], &self.parent.0)
    }
    pub fn time(&self) -> String {
        own_or(&self.values[c::store_index(c::COL_TIME)], &self.parent.1)
    }
    pub fn at(&self) -> String {
        format!("{} {}", self.date(), self.time())
    }
    pub fn reason(&self) -> &str {
        &self.values[c::store_index(c::COL_REASON)]
    }
    pub fn pack_label(&self) -> String {
        format!("{}/{}", self.pack, self.packs)
    }
    /// 詳細30項目の1つ
    pub fn field(&self, label: &str) -> String {
        self.detail.as_array().into_iter().flatten().flat_map(|g| g["fields"].as_array().into_iter().flatten())
            .find(|f| f["label"] == label).and_then(|f| f["value"].as_str()).unwrap_or("").to_string()
    }
    pub fn to_json(&self) -> Value {
        json!({"index": self.index, "sheet": self.sheet, "file": self.file, "row": self.row_no, "lot": self.lot,
               "values": self.values, "date": self.date(), "time": self.time(), "reason": self.reason(),
               "after_cancel": self.after_cancel, "terminal": self.terminal, "pack": self.pack, "packs": self.packs,
               "pack_label": self.pack_label(), "kind": self.kind, "detail": self.detail})
    }
}

#[derive(Debug, Clone, Default)]
pub struct List {
    pub header: Header,
    pub rows: Vec<Arc<Row>>,
}
impl List {
    /// キャンセル（登録）の回数 ＝ 1行目の数
    pub fn events(&self) -> usize {
        self.rows.iter().filter(|r| r.pack == 1).count()
    }
    pub fn terminals(&self) -> Vec<String> {
        let mut out: Vec<String> = self.rows.iter().map(|r| r.terminal.clone()).collect();
        out.sort_by_key(|t| terminals::order(t));
        out.dedup();
        out
    }
    /// その端末IDの行だけ（空なら全部）。行の index は元のまま
    pub fn only(&self, terminal: &str) -> List {
        let rows = self.rows.iter().filter(|r| terminal.is_empty() || r.terminal == terminal).cloned().collect();
        List { header: self.header.clone(), rows }
    }
    pub fn to_json(&self) -> Value {
        let mut seen = std::collections::HashSet::new();
        let lots: Vec<&str> = self.rows.iter().map(|r| r.lot.as_str()).filter(|l| !l.is_empty() && seen.insert(*l)).collect();
        json!({"header": self.header.to_json(), "rows": self.rows.iter().map(|r| r.to_json()).collect::<Vec<_>>(),
               "lots": lots, "count": self.rows.len(), "events": self.events()})
    }
}

pub fn cell_text(col: usize, v: &Cell) -> String {
    match col {
        c::COL_DATE => formats::store_date(v),
        c::COL_TIME => formats::store_time(v),
        _ => raw_text(v),
    }
}

/// B列が `cancel_text` と一致する行（VBA と同じ判定）
pub fn extract(result: &CollectResult, cancel_text: &str) -> List {
    finish(pick(result, |kubun, _| kubun.is(cancel_text), Some(false)))
}

/// 理由付き登録。同じロットの直前のキャンセルを添える
pub fn extract_reasoned(result: &CollectResult, register_text: &str, cancels: &List) -> List {
    let mut found = pick(result, |kubun, reason| raw_text(kubun) == register_text && !raw_text(reason).is_empty(), Some(true));
    let mut by_lot: HashMap<&str, Vec<String>> = HashMap::new();
    for r in cancels.rows.iter().filter(|r| r.pack == 1) {
        by_lot.entry(&r.lot).or_default().push(r.at());
    }
    for r in &mut found.1 {
        let at = r.at();
        r.after_cancel = by_lot.get(r.lot.as_str()).into_iter().flatten().filter(|x| **x <= at).max().cloned().unwrap_or_default();
    }
    finish(found)
}

/// 格納シート: 取り込んだ全部の行（X の行だけ除く）。行が多いので詳細は作らない
pub fn extract_all(result: &CollectResult, cancel_text: &str, register_text: &str) -> List {
    let mut found = pick(result, |kubun, _| raw_text(kubun) != "X", None);
    let cancel = raw_text(&Cell::Str(cancel_text.into()));
    for r in &mut found.1 {
        r.kind = if r.pack != 1 {
            "continued"
        } else if r.values[0] == cancel {
            "cancel"
        } else if r.values[0] == register_text {
            if r.reason().is_empty() { "register" } else { "reasoned" }
        } else {
            "other"
        };
    }
    finish(found)
}

fn finish((header, rows): (Header, Vec<Row>)) -> List {
    List { header, rows: rows.into_iter().map(Arc::new).collect() }
}

/// `matches(区分, 理由)` に合う行と、そのすぐ下に続くロットNO 空欄の行を集める。
/// `with_detail` … None = 詳細なし / Some(true) = 「理由」と呼ぶ
fn pick(result: &CollectResult, matches: impl Fn(&Cell, &Cell) -> bool, with_detail: Option<bool>) -> (Header, Vec<Row>) {
    let cols = c::store_columns();
    let header = headers::build(result.header_sheet(), &cols);
    let mut rows: Vec<Row> = Vec::new();
    for day in result.days.iter().filter(|d| d.sheet.is_some()) {
        let mut owner: Option<usize> = None; // いま続いているロットの1行目（rows の位置）
        let mut owner_lot = String::new(); // いちばん近い、空欄でない行のロットNO
        for row_no in day.rows() {
            let own = |col: usize| day.value(row_no, col);
            let blank = c::is_blank_lot(own(c::COL_LOT));
            let hit = matches(own(c::COL_KUBUN), own(c::COL_REASON));
            if !blank {
                owner = None;
                owner_lot = raw_text(own(c::COL_LOT));
            }
            if !hit && (!blank || owner.is_none()) {
                continue;
            }
            // ロットごとの列は続きの行では空欄なので、1行目のものを見せる
            let first = owner.filter(|_| blank).map(|i| rows[i].row_no);
            let shown = |col: usize| match first {
                Some(f) if c::is_lot_level(col) && c::is_blank_lot(own(col)) => day.value(f, col),
                _ => own(col),
            };
            let mut row = Row {
                index: rows.len(), sheet: day.sheet_name.clone(), file: day.file_name.clone(), row_no,
                lot: owner_lot.clone(), values: cols.iter().map(|x| cell_text(*x, own(*x))).collect(),
                detail: with_detail.map(|relabel| detail::build(shown, relabel)).unwrap_or_else(|| json!([])),
                terminal: terminals::key_of(shown(c::COL_TERMINAL)), pack: 1, packs: 1, ..Row::default()
            };
            if blank {
                row.values[c::store_index(c::COL_LOT)] = owner_lot.clone();
            }
            match owner.filter(|_| blank) {
                Some(i) => {
                    row.parent = (rows[i].date(), rows[i].time());
                    row.pack = rows.len() - i + 1;
                    rows.push(row);
                    let n = rows.len() - i;
                    for r in &mut rows[i..] {
                        r.packs = n;
                    }
                }
                None => {
                    owner = Some(rows.len());
                    rows.push(row);
                }
            }
        }
    }
    (header, rows)
}
