//! VBA（アイカス実績.xlsm）の結果と、このツールの結果を1セルずつ比べる
//!
//! ```text
//! AinputCollect.exe --compare-vba --month 202407 --kakuno 比較用_格納.csv
//! AinputCollect.exe --compare-vba --month 202407 --tekishutsu 比較用_摘出.csv --lot H6082A0   （--source で置き場所）
//! ```
//! VBA 側の CSV は `tools/比較用CSV出力.bas` で書き出す。数値として読める値は数値として、時刻は 7:06:05 と 07:06:05 を
//! 同じとみなす。摘出は並べ替えを直したので、行の集まりとして比べる。戻り値: 0 一致 / 1 違いあり / 2 使い方の誤り
use crate::fail::Res;
use crate::{cancels, collect, config, lot_history, py};
use std::collections::BTreeMap;

type Fixes = BTreeMap<String, usize>;

/// 比べるための形にそろえる
pub fn canon(text: &str) -> String {
    let s = py::strip(text);
    let (sign, body) = match s.strip_prefix(['-', '+']) {
        Some(b) => (if s.starts_with('-') { "-" } else { "" }, b),
        None => ("", s),
    };
    let (int, frac) = body.split_once('.').unwrap_or((body, ""));
    let digits = |x: &str| x.chars().all(|c| py::digit(c).is_some());
    if digits(int) && digits(frac) && !(int.is_empty() && frac.is_empty()) {
        let (int, frac) = (py::ascii_digits(int), py::ascii_digits(frac));
        let (int, frac) = (int.trim_start_matches('0'), frac.trim_end_matches('0'));
        let int = if int.is_empty() { "0" } else { int };
        return if frac.is_empty() { format!("{sign}{int}") } else { format!("{sign}{int}.{frac}") };
    }
    let p: Vec<&str> = s.split(':').collect();
    if p.len() == 3 && matches!(p[0].chars().count(), 1 | 2) && p[1..].iter().all(|x| x.chars().count() == 2) && p.iter().all(|x| digits(x)) {
        return format!("{:0>2}:{}:{}", py::ascii_digits(p[0]), p[1], p[2]);
    }
    s.to_string()
}

/// 摘出の年月日・時分秒で、VBA が直していなかった表示をそろえる
pub fn canon_history(text: &str, name: &str, fixes: &mut Fixes) -> String {
    let s = py::strip(text);
    let mut count = |k: &str| *fixes.entry(k.into()).or_insert(0) += 1;
    if name == "時分秒" {
        if py::strip(&s.replace(':', "")).is_empty() {
            if !s.is_empty() {
                count("続き行の時分秒（  :  :  ）");
            }
            return String::new();
        }
        if py::all_digits(s) && s.chars().count() <= 4 {
            count("00時台の時刻（数値のまま）");
            let six = format!("{:0>6}", py::ascii_digits(s));
            return format!("{}:{}:{}", &six[..2], &six[2..4], &six[4..]);
        }
    }
    if name == "年月日" && !s.is_empty() && py::strip(&s.replace('.', "").replacen("20", "", 1)).is_empty() {
        count("続き行の年月日（20  .  .  ）");
        return String::new();
    }
    canon(s)
}

/// VBA の CSV（3行目から。空の行は除く）
fn read_rows(path: &str) -> Result<Vec<Vec<String>>, String> {
    let data = std::fs::read(path).map_err(|e| format!("{path} を読めません: {}", py::strerror(&e)))?;
    let text = py::decode_csv(&data).ok_or_else(|| format!("{path} の文字コードが読めません"))?;
    Ok(py::csv_parse(&text).into_iter().skip(2).filter(|r| r.iter().any(|c| !py::strip(c).is_empty())).collect())
}

pub fn compare_kakuno(vba: &[Vec<String>], mine: &[Vec<String>]) -> Vec<String> {
    let mut out = Vec::new();
    if vba.len() != mine.len() {
        out.push(format!("行の数が違います: VBA {}行 / このツール {}行", vba.len(), mine.len()));
    }
    for (i, (a, b)) in vba.iter().zip(mine).enumerate() {
        for col in 0..a.len().max(b.len()) {
            let get = |r: &Vec<String>| r.get(col).cloned().unwrap_or_default();
            let (x, y) = (get(a), get(b));
            if canon(&x) != canon(&y) {
                out.push(format!("格納 {}行目 {}列目: VBA '{x}' / このツール '{y}'", i + 3, col + 1));
            }
        }
    }
    out
}

pub fn compare_tekishutsu(vba: &[Vec<String>], mine: &[Vec<String>], names: &[String]) -> (Vec<String>, Fixes) {
    let mut fixes = Fixes::new();
    let mut count: BTreeMap<Vec<String>, i64> = BTreeMap::new();
    for (rows, step) in [(vba, 1), (mine, -1)] {
        for r in rows {
            let key = names.iter().enumerate()
                .map(|(i, n)| canon_history(r.get(i).map(String::as_str).unwrap_or(""), n, &mut fixes)).collect();
            *count.entry(key).or_insert(0) += step;
        }
    }
    let out = count.iter().filter(|(_, n)| **n != 0).map(|(r, n)| format!(
        "{}にだけある行（{}）: {} …", if *n > 0 { "VBA " } else { "このツール" }, n.abs(), r[..6.min(r.len())].join(" | "))).collect();
    (out, fixes)
}

const USAGE: &str = "使い方: --compare-vba --month 202407 (--kakuno 比較用_格納.csv | --tekishutsu 比較用_摘出.csv --lot ロットNO) [--source 置き場所]";

/// (出す文, 戻り値)
pub fn run(args: &[String]) -> (String, i32) {
    let get = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned();
    let (month, kakuno, tekishutsu, lot) = (get("--month"), get("--kakuno"), get("--tekishutsu"), get("--lot"));
    let (Some(month), true, true) = (month, kakuno.is_some() || tekishutsu.is_some(), tekishutsu.is_none() || lot.is_some()) else {
        return (USAGE.into(), 2);
    };
    let mut settings = config::load();
    if let Some(s) = get("--source") {
        settings.source_dir = py::path(&s);
    }
    let result = match collect::to_span(&month, None).and_then(|s| collect::run(s, &settings, &|_, _| {})) {
        Ok(r) => r,
        Err(e) => return (e.message(), 2),
    };
    let mut lines = Vec::new();
    let mut problems = Vec::new();
    if let Some(path) = kakuno {
        let mine: Vec<Vec<String>> = cancels::extract(&result, &settings.cancel_text).rows.iter().map(|r| r.values.clone()).collect();
        let vba = match read_rows(&path) {
            Ok(v) => v,
            Err(e) => return (e, 2),
        };
        let found = compare_kakuno(&vba, &mine);
        lines.push(format!("格納: VBA とこのツールを比べました（このツール {}行）。違い {}件", mine.len(), found.len()));
        problems.extend(found);
    }
    if let (Some(path), Some(lot)) = (tekishutsu, lot) {
        let history: Res<_> = lot_history::search(&result, &lot, "");
        let (h, vba) = match (history, read_rows(&path)) {
            (Ok(h), Ok(v)) => (h, v),
            (Err(e), _) => return (e.message(), 2),
            (_, Err(e)) => return (e, 2),
        };
        let mine: Vec<Vec<String>> = h.lines.iter().map(|l| l.values.clone()).collect();
        let (found, fixes) = compare_tekishutsu(&vba, &mine, &h.header.names);
        lines.push(format!("摘出（{}）: 行の集まりとして比べました（このツール {}行）。違い {}件", h.keyword, mine.len(), found.len()));
        lines.extend(fixes.iter().map(|(k, n)| format!("  VBA が直していなかった表示をそろえて比べたもの: {k} {n}件")));
        lines.push("  並びは比べていません（このツールは日時の新しい順に直した）".into());
        problems.extend(found);
    }
    let code = i32::from(!problems.is_empty());
    lines.extend(problems.iter().take(200).map(|p| format!("  {p}")));
    if problems.len() > 200 {
        lines.push(format!("  ほか {}件", problems.len() - 200));
    }
    (lines.join("\n"), code)
}
