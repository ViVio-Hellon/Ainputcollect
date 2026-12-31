//! 共有フォルダーの日次ファイルを、読むだけで扱う
//!
//! - 中身をまとめて読み込んで、すぐ閉じる（開いたままにすると、上流が差し替えられなくなる）
//! - 読む前後で大きさ・更新日時が変わっていたら、書き込みの途中とみなして読み直す（1・2・4秒待って計4回）
//! - (大きさ, 更新日時) が前と同じなら、前に読んだ結果を使い回す
use crate::fail::{refused, Res};
use crate::logging;
use crate::py;
use crate::xlsx::{read_sheet, Sheet, XlsxFail};
use chrono::NaiveDate;
use std::collections::HashMap;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, UNIX_EPOCH};

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Stamp {
    pub size: u64,
    pub mtime_ns: u128,
}
pub fn stamp_of(p: &Path) -> Option<Stamp> {
    let m = std::fs::metadata(p).ok()?;
    let t = m.modified().ok()?.duration_since(UNIX_EPOCH).ok()?;
    Some(Stamp { size: m.len(), mtime_ns: t.as_nanos() })
}

/// ファイル名の日付（`<prefix>20240701….xlsx`）。対象外の名前なら None
pub fn file_date(name: &str, prefix: &str) -> Option<NaiveDate> {
    let low = name.to_lowercase();
    if name.starts_with("~$") || !low.ends_with(".xlsx") || !low.starts_with(&prefix.to_lowercase()) {
        return None;
    }
    let d: String = name.chars().skip(prefix.chars().count()).take(8).collect();
    if d.len() != 8 || !d.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    NaiveDate::from_ymd_opt(d[..4].parse().ok().filter(|y| *y > 0)?, d[4..6].parse().ok()?, d[6..].parse().ok()?)
}

/// 元フォルダの日次ファイルを、ファイル名順に
pub fn list_dated_files(folder: &Path, prefix: &str) -> io::Result<Vec<(NaiveDate, PathBuf)>> {
    let mut found = Vec::new();
    for e in std::fs::read_dir(folder)? {
        let e = e?;
        let name = e.file_name().to_string_lossy().into_owned();
        if let Some(day) = file_date(&name, prefix) {
            if e.path().is_file() {
                found.push((name, day, e.path()));
            }
        }
    }
    found.sort();
    Ok(found.into_iter().map(|(_, d, p)| (d, p)).collect())
}
pub fn list_period_files(folder: &Path, prefix: &str, start: NaiveDate, end: NaiveDate) -> io::Result<Vec<PathBuf>> {
    Ok(list_dated_files(folder, prefix)?.into_iter().filter(|(d, _)| start <= *d && *d <= end).map(|(_, p)| p).collect())
}

pub type Shared = Option<Arc<Sheet>>;
static CACHE: Mutex<Option<HashMap<PathBuf, (Stamp, Shared)>>> = Mutex::new(None);
fn cache<T>(f: impl FnOnce(&mut HashMap<PathBuf, (Stamp, Shared)>) -> T) -> T {
    f(CACHE.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(HashMap::new))
}
/// 期間を替えたら、前の期間の分を覚えておかない
pub fn forget_other_files(keep: &[PathBuf]) {
    cache(|c| c.retain(|k, _| keep.contains(k)));
}

pub fn name_of(p: &Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

/// 日次ファイルから1枚読む。シートが無ければ None。読めなければ断り
pub fn read_day_sheet(path: &Path, sheet_name: &str) -> Res<(Shared, Stamp)> {
    let name = name_of(path);
    let waits = [0u64, 1, 2, 4];
    let mut last = String::new();
    for (i, wait) in waits.iter().enumerate() {
        std::thread::sleep(Duration::from_secs(*wait));
        let Some(before) = stamp_of(path) else {
            last = "ファイルが見つかりません".into();
            continue;
        };
        if let Some(hit) = cache(|c| c.get(path).filter(|h| h.0 == before).map(|h| h.1.clone())) {
            return Ok((hit, before));
        }
        let data = match std::fs::read(path) {
            Ok(d) => d,
            Err(e) => {
                last = format!("開けません（{}）", py::strerror(&e));
                continue;
            }
        };
        if stamp_of(path) != Some(before) || data.len() as u64 != before.size {
            last = "読んでいる間に書き換わりました（作成の途中かもしれません）".into();
            logging::info("source_files", format!("{name} が読んでいる間に変わりました（{}回目）", i + 1));
            continue;
        }
        match read_sheet(&data, sheet_name) {
            Ok(sheet) => {
                let sheet = sheet.map(Arc::new);
                cache(|c| c.insert(path.to_path_buf(), (before, sheet.clone())));
                return Ok((sheet, before));
            }
            Err(XlsxFail::Bad(e)) => {
                logging::info("source_files", format!("{name} を xlsx として読めませんでした（{}回目）: {e}", i + 1));
                last = e;
            }
            Err(XlsxFail::Other(f)) => return Err(f),
        }
    }
    Err(refused(format!("{name} を読めませんでした: {last}（{}回試しました）", waits.len()), "file_unreadable"))
}
