//! CSV の保存（決まったフォルダーへ直接書く。ダウンロードは使わない）
//!
//! UTF-8（BOM付き）・先頭が0の数字は ="00001" の形・ファイル名に日時・一時ファイルに書いてから名前を変える。
//! 見出しは VBA のシートと同じ2段。
use crate::fail::{refused, Res};
use crate::headers::Header;
use crate::py;
use chrono::Local;
use std::path::{Path, PathBuf};

pub fn excel_safe(v: &str) -> String {
    match v.strip_prefix('0') {
        Some(rest) if !rest.is_empty() && py::all_digits(rest.strip_suffix('\n').unwrap_or(rest)) => format!("=\"{v}\""),
        _ => v.to_string(),
    }
}

pub fn write(folder: &Path, base: &str, header: &Header, rows: &[Vec<String>]) -> Res<PathBuf> {
    let failed = |m: String| refused(m, "export_failed");
    std::fs::create_dir_all(folder).map_err(|e| failed(format!(
        "{} を作れませんでした（{}）。config/ainput.json の export_dir を確かめてください。", folder.display(), py::strerror(&e))))?;
    let name = format!("{}_{}", py::safe_name(base), Local::now().format("%Y%m%d-%H%M%S"));
    let target = std::iter::once(format!("{name}.csv")).chain((2..).map(|n| format!("{name}_{n}.csv")))
        .map(|n| folder.join(n)).find(|p| !p.exists()).unwrap();
    let mut top = Vec::new();
    for (text, span) in &header.top {
        top.push(text.clone());
        top.extend(std::iter::repeat_n(String::new(), span - 1));
    }
    let mut out = String::from("\u{feff}") + &py::csv_line(&top) + &py::csv_line(&header.names);
    for row in rows {
        out += &py::csv_line(&row.iter().map(|v| excel_safe(v)).collect::<Vec<_>>());
    }
    py::write_replace(&target, &target.with_extension("csv.tmp"), out.as_bytes()).map_err(|e| failed(format!(
        "{} に書き出せませんでした（{}）。ファイルを開いたままにしていないか、書き込めるフォルダーかを確かめてください。",
        folder.display(), py::strerror(&e))))?;
    Ok(target)
}
