//! 値の見せ方（VBA の Format・時間変換と同じ結果）と、入力文字のそろえ方。
//! 画面の値は元の書式のまま見せる（'00001' を 1 にしない）。固定長の詰め物の空白だけを取る。
use crate::py;
use crate::xlsx::Cell;

/// 数値として読める文字か（前後の空白は許す）。読めたら (符号が負, 整数部, 小数部)
fn number(text: &str) -> Option<(bool, String, String)> {
    let s = py::strip(text);
    let (neg, body) = match s.strip_prefix('-') {
        Some(r) => (true, r),
        None => (false, s.strip_prefix('+').unwrap_or(s)),
    };
    let (int, frac) = match body.split_once('.') {
        Some((a, b)) => (a, b),
        None => (body, ""),
    };
    let ok = |x: &str| x.chars().all(|c| py::digit(c).is_some());
    if !ok(int) || !ok(frac) || (int.is_empty() && frac.is_empty()) {
        return None;
    }
    Some((neg, py::ascii_digits(int), py::ascii_digits(frac)))
}

/// 元の値を文字にする（固定長の空白は取る）
pub fn raw_text(v: &Cell) -> String {
    match v {
        Cell::None => String::new(),
        Cell::Float(f) if f.is_finite() && f.fract() == 0.0 => {
            let s = format!("{f:.0}");
            if s == "-0" { "0".into() } else { s }
        }
        other => py::strip(&other.text()).to_string(),
    }
}

/// VBA の `Format(値, "0.0")` と同じ（0.5 は切り上げ）。数値として読めない値はそのまま
pub fn vba_format(v: &Cell, pattern: &str) -> String {
    let text = v.text();
    let Some((neg, int, frac)) = number(&text) else { return py::strip(&text).to_string() };
    let digits = pattern.split_once('.').map(|p| p.1.len()).unwrap_or(0);
    let mut all: Vec<u8> = int.bytes().chain(frac.bytes().chain(std::iter::repeat(b'0')).take(digits)).map(|b| b - b'0').collect();
    if frac.as_bytes().get(digits).is_some_and(|b| *b >= b'5') {
        let mut i = all.len();
        loop {
            if i == 0 {
                all.insert(0, 1);
                break;
            }
            i -= 1;
            if all[i] < 9 {
                all[i] += 1;
                break;
            }
            all[i] = 0;
        }
    }
    let point = all.len() - digits;
    let s: String = all.iter().map(|d| (b'0' + d) as char).collect();
    let head = s[..point].trim_start_matches('0');
    let head = if head.is_empty() { "0" } else { head };
    let zero = all.iter().all(|d| *d == 0);
    let sign = if neg && !zero { "-" } else { "" };
    if digits == 0 { format!("{sign}{head}") } else { format!("{sign}{head}.{}", &s[point..]) }
}

/// 厚・巾・丈は、Format の結果が "0.000" / "0.0" なら空欄にする（VBA の If 文）
pub fn blank_if_zero(text: String, pattern: &str) -> String {
    if text == vba_format(&Cell::Int(0), pattern) { String::new() } else { text }
}

/// 数字だけでできていれば、後ろの6桁
fn six(v: &Cell) -> Option<String> {
    let t = raw_text(v);
    if !py::all_digits(&t) {
        return None;
    }
    let t = format!("{:0>6}", py::ascii_digits(&t));
    Some(t[t.len() - 6..].to_string())
}

fn stored(v: &Cell, head: &str, sep: char) -> String {
    match six(v) {
        Some(s) if s != "000000" => format!("{head}{}{sep}{}{sep}{}", &s[..2], &s[2..4], &s[4..]),
        _ => raw_text(v),
    }
}
/// 格納の年月日: '0240630' → '2024/06/30'。"000000" と数字でないものは元のまま
pub fn store_date(v: &Cell) -> String {
    stored(v, "20", '/')
}
/// 格納の時分秒: '0070605' → '07:06:05'
pub fn store_time(v: &Cell) -> String {
    stored(v, "", ':')
}
/// ロット履歴の年月日: '0240630' → '2024.06.30'。続き行（空白）は空欄（Q2）
pub fn history_date(v: &Cell) -> String {
    six(v).map(|s| format!("20{}.{}.{}", &s[..2], &s[2..4], &s[4..])).unwrap_or_default()
}
/// ロット履歴の時分秒: '0000350' → '00:03:50'
pub fn history_time(v: &Cell) -> String {
    six(v).map(|s| format!("{}:{}:{}", &s[..2], &s[2..4], &s[4..])).unwrap_or_default()
}

/// 並べ替え用の数（読めなければ 0。小数は切り捨て）
pub fn sort_number(v: &Cell) -> i128 {
    match number(&raw_text(v)) {
        Some((neg, int, _)) => {
            let n: i128 = if int.is_empty() { 0 } else { int.parse().unwrap_or(0) };
            if neg { -n } else { n }
        }
        None => 0,
    }
}

// ----------------------------------------------------------------------
// 入力文字（VBA ToNarrowAlphaNumeric）
// ----------------------------------------------------------------------
fn to_half_upper(c: char) -> char {
    let code = c as u32;
    match code {
        0xFF10..=0xFF19 => char::from_u32(code - 0xFF10 + 48).unwrap(),
        0xFF21..=0xFF3A => char::from_u32(code - 0xFF21 + 65).unwrap(),
        0xFF41..=0xFF5A => char::from_u32(code - 0xFF41 + 65).unwrap(),
        _ => c.to_ascii_uppercase(),
    }
}
/// 半角化 → 大文字化して、英数字だけを残す（ロットNO の欄）
pub fn to_narrow_alnum(text: &str) -> String {
    text.chars().map(to_half_upper).filter(|c| c.is_ascii_alphanumeric()).collect()
}
/// 端末ID: 前後の空白を除き、全角の英数字を半角の大文字に
pub fn normalize_id(text: &str) -> String {
    py::strip(text).chars().map(to_half_upper).collect()
}
/// 全角の数字も半角にして、数字だけ残す
pub fn to_digits(text: &str) -> String {
    text.chars().filter_map(py::digit).map(|d| (b'0' + d) as char).collect()
}
