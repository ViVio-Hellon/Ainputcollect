//! 日次ファイル「Aインプットログ」の列（A〜DE の109列）。列番号は Excel と同じ1始まり（VBA の番号のまま）
use crate::py;
use crate::xlsx::Cell;

pub const TOTAL_COLUMNS: usize = 109;
pub const HEADER_TOP_ROW: u32 = 4;
pub const HEADER_ROW: u32 = 5;
pub const DATA_START_ROW: u32 = 6;

pub const COL_SEQ: usize = 1;
pub const COL_KUBUN: usize = 2;
pub const COL_LOT: usize = 3;
pub const COL_KENSA: usize = 4;
pub const COL_TERMINAL: usize = 104;
pub const COL_REASON: usize = 106;
pub const COL_DATE: usize = 107;
pub const COL_TIME: usize = 108;
/// レコード番号。最終行はこの列で決める
pub const COL_RECORD: usize = 109;

/// 格納に写す列（2〜108 = 107列）
pub fn store_columns() -> Vec<usize> {
    (2..=108).collect()
}
/// 摘出に残る85列（A〜D と AB〜DD）
pub fn history_columns() -> Vec<usize> {
    (1..=4).chain(28..=108).collect()
}
pub fn store_index(col: usize) -> usize {
    col - 2
}
pub fn history_index(col: usize) -> usize {
    if col <= 4 { col - 1 } else { col - 24 }
}

/// ロットごとの列（1行目にだけ入り、続きの行では必ず空欄）
pub fn is_lot_level(col: usize) -> bool {
    col <= 28 || (104..=108).contains(&col)
}

/// ロットNO（C列）が空欄か。**空欄の行は上の行と同じロット**（2行空欄なら上の上）
pub fn is_blank_lot(v: &Cell) -> bool {
    match v {
        Cell::None => true,
        Cell::Str(s) => py::strip(s).is_empty(),
        _ => false,
    }
}

/// 列番号 → 列記号（1 → A、109 → DE）
pub fn letter(mut col: usize) -> String {
    let mut name = String::new();
    while col > 0 {
        name.insert(0, (b'A' + ((col - 1) % 26) as u8) as char);
        col = (col - 1) / 26;
    }
    name
}

/// 見出し（大）。日次ファイルに見出しが無いとき用（サンプルと同じ）
pub const REFERENCE_TOP: [&str; 109] = [
    "", "", "", "", "", "ロット戻し", "", "", "検入", "", "", "", "", "", "ロット総重量", "", "", "ロット残重量", "", "", "ロットTP", "",
    "中精度", "ロットTP枚数", "", "", "ロット", "", "", "オーダー情報", "", "", "", "", "引当", "", "梱包", "引当", "梱包", "", "梱包実績情報",
    "", "", "", "", "", "", "", "", "包みＢＯＸ：1", "", "包みＢＯＸ：2", "", "包みＢＯＸ：3", "", "重量ＢＯＸ：1", "", "重量ＢＯＸ：2", "",
    "重量ＢＯＸ：3", "", "梱包TP", "", "", "正味", "風袋", "梱包", "EX", "EX風袋", "", "", "", "積み合わせ", "", "コイル", "", "", "", "",
    "梱包外寸", "", "", "不良", "BOX:1", "", "BOX:2", "", "BOX:3", "", "BOX:4", "", "BOX:5", "", "BOX:6", "", "BOX:7",
    "", "BOX:8", "", "BOX:9", "", "BOX:10", "", "", "", "キャンセル", "修正日付", "", "レコード",
];
/// 見出し（項目名）
pub const REFERENCE_NAMES: [&str; 109] = [
    "SEQ", "区分", "ロットNO", "検査NO", "形状", "高さ", "枚数", "重量", "高さ1", "山数1", "高さ2", "山数2", "高さ3", "山数3", "1", "2", "3",
    "1", "2", "3", "TP枚数", "TP重量", "枚数", "1", "2", "3", "検入本数", "引当数", "引当NO", "材質", "調質", "板厚", "板巾", "板丈",
    "BOXNO", "検査法", "NO", "コード", "枚数", "数量", "厚１", "巾１", "丈１", "厚２", "巾２", "丈２", "厚３", "巾３", "丈３", "枚数", "数量",
    "枚数", "数量", "枚数", "数量", "総重量", "残重量", "総重量", "残重量", "総重量", "残重量", "1", "2", "3", "重量", "重量", "コード", "ｹ-ｽNo",
    "1", "2", "3", "EXグロス重量", "コード", "相手梱包NO", "長さ", "内径", "肉厚", "本数", "巻数", "厚", "巾", "丈", "コード", "枚数", "高さ",
    "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ", "枚数", "高さ",
    "端末ID", "担当者", "理由", "年月日", "時分秒", "番号",
];
/// 見出し（大）で結合されている範囲
pub const REFERENCE_TOP_MERGES: &[(usize, usize)] = &[(6, 8), (9, 14), (15, 17), (18, 20), (21, 22), (24, 26), (30, 34), (39, 40), (41, 49), (50, 51), (52, 53), (54, 55), (56, 57), (58, 59), (60, 61), (62, 64), (69, 71), (73, 74), (75, 79), (80, 82), (84, 85), (86, 87), (88, 89), (90, 91), (92, 93), (94, 95), (96, 97), (98, 99), (100, 101), (102, 103), (107, 108)];
