//! ロット履歴（VBA: 摘出）。ロットNO をセル全体の一致で探し、見つかった行と続き行をまとめて、
//! 登録ごとに、親行の年月日・時分秒の新しい順に並べる（同じ日時は見つけた順）。
use crate::collect::{CollectResult, DaySheet};
use crate::columns as c;
use crate::fail::{refused, Res};
use crate::formats;
use crate::headers::{self, Header};
use crate::terminals;
use crate::xlsx::Cell;
use serde_json::{json, Value};

/// 1回の登録（見つかった親行＋続き行）
#[derive(Clone)]
struct Block {
    day: usize,
    rows: Vec<u32>,
    key: (i128, i128),
    terminal: String,
}
pub struct Line {
    pub block: usize,
    pub parent: bool,
    pub values: Vec<String>,
    json: Value,
}
pub struct LotHistory {
    pub keyword: String,
    pub header: Header,
    pub lines: Vec<Line>,
    pub blocks: usize,
    pub terminal: String,
    pub all_blocks: usize,
}
impl LotHistory {
    pub fn to_json(&self) -> Value {
        json!({"keyword": self.keyword, "header": self.header.to_json(), "rows": self.lines.iter().map(|l| &l.json).collect::<Vec<_>>(),
               "blocks": self.blocks, "count": self.lines.len(), "terminal": self.terminal, "all_blocks": self.all_blocks})
    }
}

pub fn cell_text(col: usize, v: &Cell) -> String {
    match col {
        c::COL_DATE => formats::history_date(v),
        c::COL_TIME => formats::history_time(v),
        _ => formats::raw_text(v),
    }
}
fn continuation(day: &DaySheet, start: u32) -> impl Iterator<Item = u32> + '_ {
    (start + 1..=day.last_row).take_while(|r| c::is_blank_lot(day.value(*r, c::COL_LOT)))
}

/// `terminal` を渡すと、その端末IDの登録だけ
pub fn search(result: &CollectResult, keyword: &str, terminal: &str) -> Res<LotHistory> {
    let word = formats::to_narrow_alnum(keyword);
    if word.is_empty() {
        return Err(refused("ロットNOを入力してください。", "lot_empty"));
    }
    let cols = c::history_columns();
    let mut blocks: Vec<Block> = Vec::new();
    for (i, day) in result.days.iter().enumerate() {
        for row in day.rows() {
            let v = day.value(row, c::COL_LOT);
            if *v == Cell::None || v.text().to_uppercase() != word {
                continue;
            }
            blocks.push(Block {
                day: i, rows: std::iter::once(row).chain(continuation(day, row)).collect(),
                key: (formats::sort_number(day.value(row, c::COL_DATE)), formats::sort_number(day.value(row, c::COL_TIME))),
                terminal: terminals::key_of(day.value(row, c::COL_TERMINAL)),
            });
        }
    }
    blocks.sort_by_key(|b| std::cmp::Reverse(b.key));
    let all_blocks = blocks.len();
    blocks.retain(|b| terminal.is_empty() || b.terminal == terminal);
    let mut lines = Vec::new();
    for (n, b) in blocks.iter().enumerate() {
        let day = &result.days[b.day];
        for row in &b.rows {
            let values: Vec<String> = cols.iter().map(|x| cell_text(*x, day.value(*row, *x))).collect();
            let parent = *row == b.rows[0];
            let json = json!({"block": n + 1, "parent": parent, "terminal": b.terminal, "sheet": day.sheet_name,
                              "file": day.file_name, "row": row, "values": values});
            lines.push(Line { block: n + 1, parent, values, json });
        }
    }
    Ok(LotHistory { keyword: word, header: headers::build(result.header_sheet(), &cols), lines, blocks: blocks.len(),
                    terminal: terminal.into(), all_blocks })
}
