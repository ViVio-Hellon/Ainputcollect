//! 置き場所を確かめる（保存する前に、使えないなら理由を言う）。共有に届かないときは8秒で見切る。
//! 元フォルダには書き込まない決まりなので、書く先に元フォルダ（とその中）は選べない。
use crate::config::{self, Settings};
use crate::py;
use serde_json::{json, Value};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::mpsc::channel;
use std::time::Duration;

const CHECK_TIMEOUT_SEC: u64 = 8;

#[derive(Debug, Clone)]
pub struct Check {
    pub key: &'static str,
    pub label: &'static str,
    pub input: String,
    pub path: String,
    /// ok / warn / bad
    pub level: &'static str,
    pub text: String,
}
impl Check {
    pub fn to_json(&self) -> Value {
        json!({"key": self.key, "label": self.label, "input": self.input, "path": self.path, "level": self.level,
               "text": self.text, "is_default": self.input.is_empty()})
    }
}

/// 別スレッドで走らせ、時間で見切る（None = 応答なし）
fn within<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static) -> Option<T> {
    let (tx, rx) = channel();
    std::thread::spawn(move || {
        let _ = tx.send(work());
    });
    rx.recv_timeout(Duration::from_secs(CHECK_TIMEOUT_SEC)).ok()
}

/// エクスプローラーの「パスのコピー」は引用符付きなので取る
pub fn clean(text: &str) -> String {
    py::strip(py::strip(text).trim_matches('"')).to_string()
}
pub fn looks_absolute(text: &str) -> bool {
    let b = text.as_bytes();
    text.starts_with(r"\\") || text.starts_with(['%', '~']) || Path::new(text).is_absolute()
        // ドライブ名の無い \データ も、前の版（Python 3.12 まで）は受け付けていた
        || (cfg!(windows) && text.starts_with(['/', '\\']))
        || (b.len() > 2 && b[0].is_ascii_alphabetic() && b[1] == b':' && matches!(b[2], b'\\' | b'/'))
}
fn inside(child: &Path, parent: &Path) -> bool {
    let (a, b) = (py::norm(child), py::norm(parent));
    a == b || a.starts_with(&(b.trim_end_matches(['\\', '/']).to_string() + std::path::MAIN_SEPARATOR_STR))
}

fn check(place: &(&'static str, &'static str, &str), text: &str, settings: &Settings, source: &Path, prepare: bool) -> Check {
    let (key, label, _) = *place;
    let raw = clean(text);
    if !raw.is_empty() && !looks_absolute(&raw) {
        return Check { key, label, path: raw.clone(), input: raw, level: "bad",
                       text: r"フルパスで入れてください（例 C:\データ\… / \\サーバー\共有\…）".into() };
    }
    let path = config::resolve(&raw, key);
    let (level, text) = if key == "source_dir" {
        check_source(path.clone(), settings.file_prefix.clone())
    } else if inside(&path, source) {
        ("bad", "元フォルダ（とその中）には書き込みません。別の場所を選んでください。".into())
    } else {
        check_writable(path.clone(), prepare)
    };
    Check { key, label, input: raw, path: path.display().to_string(), level, text }
}

fn check_source(path: PathBuf, prefix: String) -> (&'static str, String) {
    let p = prefix.clone();
    let shown = path.clone();
    let look = move || -> io::Result<Option<Vec<String>>> {
        if !path.is_dir() {
            return Ok(None);
        }
        let mut names: Vec<String> = std::fs::read_dir(&path)?.flatten().map(|e| e.file_name().to_string_lossy().into_owned())
            .filter(|n| n.starts_with(&p) && n.to_lowercase().ends_with(".xlsx") && !n.starts_with("~$")).collect();
        names.sort();
        Ok(Some(names))
    };
    match within(look) {
        None => ("warn", format!("{CHECK_TIMEOUT_SEC}秒たっても応答がありません。共有フォルダーに\
                                  届いていないかもしれません（ネットワーク・名前を確かめてください）。")),
        Some(Err(e)) => ("bad", format!("開けません（{}）", py::oserror(&e, &shown))),
        Some(Ok(None)) => ("bad", "見つかりません。名前の打ち間違いか、共有フォルダーに届いていません。".into()),
        Some(Ok(Some(n))) => match n.last() {
            None => ("warn", format!("フォルダーはありますが、{prefix}YYYYMMDD.xlsx が1つもありません。")),
            Some(last) => ("ok", format!("見つかりました。対象のファイル {}件（いちばん新しいもの: {last}）", n.len())),
        },
    }
}

fn check_writable(path: PathBuf, prepare: bool) -> (&'static str, String) {
    let shown = path.clone();
    let look = move || -> io::Result<&'static str> {
        if path.is_dir() {
            if prepare {
                let probe = path.join(format!(".書き込み確認_{}", py::random_hex(3)));
                std::fs::write(&probe, "ok")?;
                std::fs::remove_file(probe)?;
            }
            return Ok("dir");
        }
        if path.exists() {
            return Ok("file");
        }
        if prepare {
            std::fs::create_dir_all(&path)?;
            return Ok("made");
        }
        Ok("missing")
    };
    match within(look) {
        None => (if prepare { "bad" } else { "warn" },
                 format!("{CHECK_TIMEOUT_SEC}秒たっても応答がありません（共有フォルダーに届いていないかもしれません）。")),
        Some(Err(e)) => ("bad", format!("書けません（{}）", py::oserror(&e, &shown))),
        Some(Ok("file")) => ("bad", "同じ名前のファイルがあります。フォルダーを指してください。".into()),
        Some(Ok("missing")) => ("warn", "まだありません。保存すると作ります。".into()),
        Some(Ok("made")) => ("ok", "フォルダーを作りました。".into()),
        Some(Ok(_)) => ("ok", if prepare { "書けます。" } else { "あります。" }.into()),
    }
}

/// `values(キー)` は入れた値（無ければ None = 空として確かめる）。`prepare` なら書く先を作って書けるか試す
pub fn check_all(values: impl Fn(&str) -> Option<String>, prepare: bool) -> Vec<Check> {
    let settings = config::load();
    let source = match values("source_dir") {
        Some(v) => config::resolve(&clean(&v), "source_dir"),
        None => settings.source_dir.clone(),
    };
    config::PLACES.iter().map(|p| check(p, &values(p.0).unwrap_or_default(), &settings, &source, prepare)).collect()
}
