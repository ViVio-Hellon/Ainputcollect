//! 端末IDマスタ（端末ID → ライン名）。置き場所の `端末IDマスタ.csv` 1つ
//!
//! - 「端末ID,ライン名」の2列。UTF-8（BOM付き）で書く。Shift_JIS で保存したものも読める
//! - 置き場所にまだ無いときは、アプリの `config/端末IDマスタ.csv` の中身を見せる（保存すると作る）
//! - 読んでから保存までに、ほかの端末が変えていたら保存しない
use crate::fail::{refused, Res};
use crate::formats::normalize_id;
use crate::{app_config, config, py, source_files};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub const FILE_NAME: &str = "端末IDマスタ.csv";
const MAX_ID: usize = 10;
const MAX_NAME: usize = 30;

/// 端末ID → ライン名（並びはファイルの順）
pub type Entries = Vec<(String, String)>;

#[derive(Debug, Clone, Default)]
pub struct Master {
    pub path: PathBuf,
    pub entries: Entries,
    /// 読んだときのファイルの (大きさ, 更新日時)。無ければ空
    pub stamp: String,
    pub error: String,
}
impl Master {
    pub fn line_of(&self, terminal: &str) -> String {
        self.entries.iter().find(|e| e.0 == terminal).map(|e| e.1.clone()).unwrap_or_default()
    }
    pub fn to_json(&self) -> Value {
        json!({"path": self.path.display().to_string(),
               "entries": self.entries.iter().map(|(k, v)| json!({"id": k, "name": v})).collect::<Vec<_>>(),
               "stamp": self.stamp, "exists": !self.stamp.is_empty(), "error": self.error})
    }
}

pub fn bundled_path() -> PathBuf {
    app_config::app_root().join("config").join(FILE_NAME)
}
pub fn path_of() -> PathBuf {
    config::load().master_dir.join(FILE_NAME)
}
fn stamp(p: &Path) -> String {
    source_files::stamp_of(p).map(|s| format!("{}:{}", s.size, s.mtime_ns)).unwrap_or_default()
}

pub fn parse(text: &str) -> Entries {
    let mut out: Entries = Vec::new();
    for (i, row) in py::csv_parse(text).into_iter().enumerate() {
        if row.iter().all(|c| py::strip(c).is_empty()) {
            continue;
        }
        let key = normalize_id(&row[0]);
        if key.is_empty() || (i == 0 && key == "端末ID") {
            continue;
        }
        let name = row.get(1).map(|c| py::strip(c).to_string()).unwrap_or_default();
        match out.iter_mut().find(|e| e.0 == key) {
            Some(e) => e.1 = name,
            None => out.push((key, name)),
        }
    }
    out
}

/// マスタを読む。読めなくても `error` に理由を入れて空のマスタを返す（画面を止めない）
pub fn load() -> Master {
    load_from(path_of())
}
pub fn load_from(path: PathBuf) -> Master {
    static CACHE: Mutex<Option<Master>> = Mutex::new(None);
    let now = stamp(&path);
    let mut cache = CACHE.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(hit) = cache.as_ref().filter(|m| !now.is_empty() && m.path == path && m.stamp == now) {
        return hit.clone();
    }
    let source = if now.is_empty() { bundled_path() } else { path.clone() };
    let mut m = Master { path, stamp: now, ..Master::default() };
    match std::fs::read(&source) {
        Ok(data) => match py::decode_csv(&data) {
            Some(t) => m.entries = parse(&t),
            None => m.error = format!("{} を読めませんでした（文字コードが UTF-8 でも Shift_JIS でもありません。）", source.display()),
        },
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => m.error = format!("{} を読めませんでした（{}）", source.display(), py::oserror(&e, &source)),
    }
    if !m.stamp.is_empty() && m.error.is_empty() {
        *cache = Some(m.clone());
    }
    m
}

/// [{id, name}] を確かめる
fn validate(rows: &[Value]) -> Res<Entries> {
    let mut out: Entries = Vec::new();
    for (n, row) in rows.iter().enumerate() {
        let key = normalize_id(&py::text(&row["id"]));
        let name = py::text(&row["name"]);
        let name = py::strip(&name).to_string();
        let bad = |m: String, code: &str| Err(refused(m, code));
        match () {
            _ if key.is_empty() && name.is_empty() => continue,
            _ if key.is_empty() => return bad(format!("{}行目: 端末ID を入れてください。", n + 1), "id_empty"),
            _ if name.is_empty() => return bad(format!("端末ID {key}: ライン名を入れてください。"), "name_empty"),
            _ if key.chars().count() > MAX_ID || key.contains([',', '"']) =>
                return bad(format!("端末ID {key}: {MAX_ID}文字までの英数字にしてください。"), "id_format"),
            _ if name.chars().count() > MAX_NAME => return bad(format!("端末ID {key}: ライン名は{MAX_NAME}文字までにしてください。"), "name_long"),
            _ if out.iter().any(|e| e.0 == key) => return bad(format!("端末ID {key} が2つあります。1つにしてください。"), "duplicate"),
            _ => out.push((key, name)),
        }
    }
    Ok(out)
}

pub fn save(rows: &[Value], expected_stamp: &str, path: &Path) -> Res<Master> {
    let entries = validate(rows)?;
    if stamp(path) != expected_stamp {
        return Err(refused("読んだあとで、ほかの端末が端末IDマスタを変えました。\
                            「読み直す」で今の中身を見てから、もう一度変えてください。", "changed"));
    }
    let mut out = String::from("\u{feff}") + &py::csv_line(&["端末ID", "ライン名"]);
    for (k, v) in &entries {
        out += &py::csv_line(&[k, v]);
    }
    let dir = path.parent().unwrap_or(Path::new("."));
    let temp = dir.join(format!(".{FILE_NAME}.{}.tmp", std::process::id()));
    std::fs::create_dir_all(dir).and_then(|_| py::write_replace(path, &temp, out.as_bytes())).map_err(|e| refused(format!(
        "{} に保存できませんでした（{}）。Excel で開いたままにしていないか、書き込めるフォルダーかを確かめてください。",
        path.display(), py::strerror(&e)), "save_failed"))?;
    Ok(load_from(path.to_path_buf()))
}
