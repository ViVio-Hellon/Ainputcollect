//! アプリ固有の値と、ユーザー別ローカル領域（`%LOCALAPPDATA%\AinputCollect`）
use crate::py;
use std::io;
use std::path::PathBuf;
use std::sync::OnceLock;

pub const APP_ID: &str = "nlm.ainput-collect";
pub const DISPLAY_NAME: &str = "アイカス実績照会";
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
/// ログの置き場所で使うツール名（フォルダー名・ファイル名の頭）
pub const LOG_NAME: &str = "AinputCollect";
const LOCAL_DIR_NAME: &str = "AinputCollect";
/// 取込の進み具合を画面が見に来る間隔（ミリ秒）
pub const JOB_POLL_MS: u32 = 300;

pub fn version_label() -> String {
    format!("VER{VERSION}")
}

/// アプリのフォルダー（exe のある所）。試験では AINPUT_APP_ROOT で差し替える
pub fn app_root() -> PathBuf {
    static ROOT: OnceLock<PathBuf> = OnceLock::new();
    ROOT.get_or_init(|| {
        let over = py::env("AINPUT_APP_ROOT");
        if !over.is_empty() {
            return py::path(&over);
        }
        let dir = std::env::current_exe().ok().and_then(|p| p.parent().map(PathBuf::from)).unwrap_or_else(|| PathBuf::from("."));
        crate::shell_open::real_path(&dir)
    })
    .clone()
}

/// `%LOCALAPPDATA%\AinputCollect`。環境変数 AINPUT_LOCAL_DIR で丸ごと差し替えられる
pub fn local_root() -> PathBuf {
    let over = py::env("AINPUT_LOCAL_DIR");
    if !over.is_empty() {
        return py::path(&over);
    }
    for name in ["LOCALAPPDATA", "XDG_DATA_HOME"] {
        let base = std::env::var(name).unwrap_or_default();
        if !base.is_empty() {
            return py::path(&base).join(LOCAL_DIR_NAME);
        }
    }
    py::home().join(".local").join("share").join(LOCAL_DIR_NAME)
}

pub fn local_dir(name: &str) -> PathBuf {
    local_root().join(name)
}

/// ローカル領域を作り、書けるか確かめる
pub fn ensure_local_dirs() -> io::Result<()> {
    for name in ["runtime", "logs", "cache", "work"] {
        std::fs::create_dir_all(local_dir(name))?;
    }
    let probe = local_dir("runtime").join(".write-test");
    std::fs::write(&probe, "ok")?;
    std::fs::remove_file(probe)
}
