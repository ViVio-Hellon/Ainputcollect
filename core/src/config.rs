//! 業務の設定。置き場所は、環境変数 ＞ この端末の設定（settings.json）＞ config/ainput.json ＞ 既定 の順に決まる
//! （毎回読む。ファイルを直したら、起動し直さなくても次から効く）
use crate::{app_config, py, shell_open};
use serde_json::{json, Map, Value};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

/// 画面で変えられる置き場所（キー・呼び名・差し替える環境変数）
pub const PLACES: [(&str, &str, &str); 4] = [
    ("source_dir", "元フォルダ（日次ファイルの置き場所）", "AINPUT_SOURCE_DIR"),
    ("export_dir", "CSV の保存先", "AINPUT_EXPORT_DIR"),
    ("log_dir", "ログの置き場所", "AINPUT_LOG_DIR"),
    ("master_dir", "端末IDマスタの置き場所", "AINPUT_MASTER_DIR"),
];
const DEFAULTS: [(&str, &str); 8] = [
    ("source_dir", r"\\Nlmfanago02d\日軽稲沢\Aインプット実績"),
    ("file_prefix", "Aインプット履歴一覧_"),
    ("sheet_name", "Aインプットログ"),
    ("cancel_text", "ｷｬﾝｾﾙ"),
    ("register_text", "ﾄｳﾛｸ"),
    ("export_dir", ""),
    ("log_dir", ""),
    ("master_dir", ""),
];

pub fn origin_label(origin: &str) -> &'static str {
    match origin {
        "env" => "環境変数",
        "user" => "この端末の設定",
        "file" => "config/ainput.json",
        _ => "既定",
    }
}

#[derive(Debug, Clone, Default)]
pub struct Settings {
    pub source_dir: PathBuf,
    pub export_dir: PathBuf,
    pub log_dir: PathBuf,
    pub master_dir: PathBuf,
    pub file_prefix: String,
    pub sheet_name: String,
    pub cancel_text: String,
    pub register_text: String,
    pub load_error: String,
    /// それぞれの置き場所がどこで決まったか・決めていなかったら使う先（PLACES の順）
    pub origins: [&'static str; 4],
    pub defaults: [String; 4],
}

impl Settings {
    /// PLACES の順
    pub fn dirs(&self) -> [&Path; 4] {
        [&self.source_dir, &self.export_dir, &self.log_dir, &self.master_dir]
    }
}

pub fn config_path() -> PathBuf {
    let over = py::env("AINPUT_BUSINESS_CONFIG");
    if over.is_empty() { app_config::app_root().join("config").join("ainput.json") } else { py::path(&over) }
}

/// 引用符を取り、~ と %VAR% を展開する。相対パスはアプリのフォルダからたどる
fn resolve_dir(text: &str) -> PathBuf {
    let text = py::expand(py::strip(text).trim_matches('"'));
    let p = py::path(&text);
    if p.is_absolute() || text.starts_with(r"\\") { p } else { app_config::app_root().join(p) }
}
fn builtin_default(key: &str) -> PathBuf {
    match key {
        "export_dir" => shell_open::documents_dir().join(app_config::DISPLAY_NAME),
        "log_dir" => app_config::local_dir("logs"),
        "master_dir" => app_config::app_root().join("config"),
        _ => resolve_dir(DEFAULTS[0].1),
    }
}
/// 画面で入れた値を、実際に使うパスにする（空なら既定）
pub fn resolve(text: &str, key: &str) -> PathBuf {
    if py::strip(text).is_empty() { builtin_default(key) } else { resolve_dir(text) }
}

pub fn load() -> Settings {
    let path = config_path();
    let mut error = String::new();
    let mut raw = Map::new();
    match std::fs::read_to_string(&path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => error = format!("業務の設定ファイルがありません: {}", path.display()),
        Err(e) => error = format!("業務の設定ファイルを読めませんでした（{}）: {}", path.display(), py::oserror(&e, &path)),
        Ok(t) => match serde_json::from_str(&t) {
            Ok(Value::Object(m)) => raw = m,
            Ok(_) => error = format!("{} のいちばん外側が {{ }} ではありません", path.display()),
            Err(e) => error = format!("業務の設定ファイルを読めませんでした（{}）: {e}", path.display()),
        },
    }
    let value = |key: &str| -> String {
        let default = DEFAULTS.iter().find(|d| d.0 == key).map(|d| d.1).unwrap_or("");
        raw.get(key).and_then(Value::as_str).unwrap_or(default).to_string()
    };
    let (user, problem) = user_load();
    if error.is_empty() {
        error = problem;
    }
    let mut dirs: Vec<PathBuf> = Vec::new();
    let mut origins = ["default"; 4];
    let mut defaults: [String; 4] = Default::default();
    for (i, (key, _, env)) in PLACES.iter().enumerate() {
        let from_file = value(key);
        let from_file = py::strip(&from_file);
        let base = resolve(from_file, key);
        defaults[i] = base.display().to_string();
        let (from_env, from_user) = (py::env(env), user_value(&user, key));
        let (dir, origin) = if !from_env.is_empty() {
            (resolve_dir(&from_env), "env")
        } else if !py::strip(&from_user).is_empty() {
            (resolve_dir(&from_user), "user")
        } else {
            (base, if from_file.is_empty() { "default" } else { "file" })
        };
        origins[i] = origin;
        dirs.push(dir);
    }
    let mut dirs = dirs.into_iter();
    let mut next = || dirs.next().unwrap_or_default();
    Settings {
        source_dir: next(), export_dir: next(), log_dir: next(), master_dir: next(),
        file_prefix: value("file_prefix"), sheet_name: value("sheet_name"),
        cancel_text: value("cancel_text"), register_text: value("register_text"),
        load_error: error, origins, defaults,
    }
}

pub fn describe() -> String {
    let s = load();
    let mut lines = vec![
        format!("元フォルダ    : {}", s.source_dir.display()),
        format!("対象ファイル  : {}YYYYMM*.xlsx / シート「{}」", s.file_prefix, s.sheet_name),
        format!("CSV の保存先  : {}", s.export_dir.display()),
        format!("ログの置き場所: {}", s.log_dir.display()),
        format!("端末IDマスタ  : {}", s.master_dir.display()),
        format!("この端末の設定: {}", user_path().display()),
    ];
    if !s.load_error.is_empty() {
        lines.push(format!("【注意】{} — 既定値で動いています", s.load_error));
    }
    lines.join("\n")
}

// ----------------------------------------------------------------------
// この端末・この利用者だけの設定（%LOCALAPPDATA%\AinputCollect\settings.json）
// ----------------------------------------------------------------------
pub fn user_path() -> PathBuf {
    app_config::local_dir("settings.json")
}
/// 決めてある値（文字だけ）と、読めなかった理由。壊れていても「何も決めていない」として読む
pub fn user_load() -> (Map<String, Value>, String) {
    let path = user_path();
    let bad = |why: String| (Map::new(), format!("この端末の設定（{}）{why} — 既定値で動いています", path.display()));
    match std::fs::read_to_string(&path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => (Map::new(), String::new()),
        Err(e) => bad(format!("を読めませんでした: {}", py::oserror(&e, &path))),
        Ok(t) => match serde_json::from_str(&t) {
            Ok(Value::Object(m)) => (m.into_iter().filter(|(_, v)| v.is_string()).collect(), String::new()),
            Ok(_) => bad("の形が違います".into()),
            Err(e) => bad(format!("を読めませんでした: {e}")),
        },
    }
}
pub fn user_value(user: &Map<String, Value>, key: &str) -> String {
    user.get(key).map(py::text).unwrap_or_default()
}
/// 値を書く。空の値は「決めていない（既定に従う）」として消す
pub fn user_save(values: &[(String, String)]) -> io::Result<PathBuf> {
    static LOCK: Mutex<()> = Mutex::new(());
    let _lock = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let mut current = user_load().0;
    for (k, v) in values {
        let v = py::strip(v);
        if v.is_empty() {
            current.shift_remove(k);
        } else {
            current.insert(k.clone(), json!(v));
        }
    }
    let target = user_path();
    std::fs::create_dir_all(app_config::local_root())?;
    let text = py::newlines(&(py::dumps_indent(&Value::Object(current), 2) + "\n"));
    py::write_replace(&target, &app_config::local_dir("settings.json.tmp"), text.as_bytes())?;
    Ok(target)
}
