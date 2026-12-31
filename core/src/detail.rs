//! 詳細30項目（VBA: ALoad.ComboBox1_Change）。書式は VBA のとおり:
//! 厚は "0.000"、巾・丈・外寸・重量は "0.0"。厚・巾・丈はゼロなら空欄。それ以外は元の書式のまま
use crate::columns::letter;
use crate::formats;
use crate::xlsx::Cell;
use serde_json::{json, Value};

/// (呼び名, VBA のコントロール名, 列番号, 書式。z = ゼロは空欄)
type Field = (&'static str, &'static str, usize, &'static str);
pub const GROUPS: [(&str, &[Field]); 6] = [
    ("記録", &[("時間", "Tim", 107, "date"), ("担当者", "AK", 105, ""), ("端末ID", "PC", 104, ""), ("キャンセル理由", "RYU", 106, "")]),
    ("ロット・引当", &[("検番", "Ken", 4, ""), ("引当", "Hik", 29, ""), ("検査法", "KenH", 36, ""), ("引当コード", "Hiko", 38, "")]),
    ("梱包", &[("梱包NO", "KoNO", 37, ""), ("梱包コード", "Cod", 67, ""), ("数", "SS", 39, ""), ("包み", "SS1", 51, ""),
               ("重量", "Wei", 56, "0.0"), ("積み合せ", "Tum", 74, ""), ("EXケース", "EXC", 68, "")]),
    ("風袋", &[("風袋1", "EX1", 69, ""), ("風袋2", "EX2", 70, ""), ("風袋3", "EX3", 71, "")]),
    ("厚・巾・丈", &[("厚1", "A1", 41, "0.000z"), ("巾1", "H1", 42, "0.0z"), ("丈1", "T1", 43, "0.0z"),
                     ("厚2", "A2", 44, "0.000z"), ("巾2", "H2", 45, "0.0z"), ("丈2", "T2", 46, "0.0z"),
                     ("厚3", "A3", 47, "0.000z"), ("巾3", "H3", 48, "0.0z"), ("丈3", "T3", 49, "0.0z")]),
    ("梱包外寸", &[("外寸高さ", "GA", 80, "0.0"), ("外寸巾", "GH", 81, "0.0"), ("外寸丈", "GT", 82, "0.0")]),
];

fn show(style: &str, v: &Cell) -> String {
    match style.strip_suffix('z') {
        Some(p) => formats::blank_if_zero(formats::vba_format(v, p), p),
        None if style == "date" => formats::store_date(v),
        None if style.is_empty() => formats::raw_text(v),
        None => formats::vba_format(v, style),
    }
}

/// `relabel` … 理由付き登録では「キャンセル理由」を「理由」と呼ぶ
pub fn build<'a>(value_of: impl Fn(usize) -> &'a Cell, relabel: bool) -> Value {
    GROUPS.iter().map(|(group, fields)| {
        let fields: Vec<Value> = fields.iter().map(|(label, control, col, style)| {
            let label = if relabel && *label == "キャンセル理由" { "理由" } else { label };
            json!({"label": label, "control": control, "letter": letter(*col), "value": show(style, value_of(*col))})
        }).collect();
        json!({"group": group, "fields": fields})
    }).collect()
}
