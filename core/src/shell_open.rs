//! ファイル・フォルダーを、ほかのアプリ（ブラウザー・エクスプローラー）で開く。
//! ほかのアプリに見せるファイルは、ドキュメント（OneDrive へ移していてもそこ）の下に書く。
use crate::{app_config, py};
use std::io;
use std::path::{Path, PathBuf};

#[cfg(windows)]
fn known_documents() -> Option<PathBuf> {
    use std::ffi::{c_void, OsString};
    use std::os::windows::ffi::OsStringExt;
    #[repr(C)]
    struct Guid(u32, u16, u16, [u8; 8]);
    #[link(name = "shell32")]
    extern "system" {
        fn SHGetKnownFolderPath(id: *const Guid, flags: u32, token: *mut c_void, out: *mut *mut u16) -> i32;
    }
    #[link(name = "ole32")]
    extern "system" {
        fn CoTaskMemFree(p: *mut c_void);
    }
    // FOLDERID_Documents
    let id = Guid(0xFDD39AD0, 0x238F, 0x46AF, [0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7]);
    unsafe {
        let mut p: *mut u16 = std::ptr::null_mut();
        let hr = SHGetKnownFolderPath(&id, 0, std::ptr::null_mut(), &mut p);
        let out = (hr == 0 && !p.is_null()).then(|| {
            let n = (0..).take_while(|i| *p.add(*i) != 0).count();
            PathBuf::from(OsString::from_wide(std::slice::from_raw_parts(p, n)))
        });
        CoTaskMemFree(p.cast());
        out
    }
}
#[cfg(not(windows))]
fn known_documents() -> Option<PathBuf> {
    None
}

/// ドキュメント（無ければ利用者のフォルダー）
pub fn documents_dir() -> PathBuf {
    if let Some(d) = known_documents().filter(|d| d.is_dir()) {
        return d;
    }
    let base = py::home();
    let docs = base.join("Documents");
    if docs.is_dir() { docs } else { base }
}

/// ほかのアプリに見せるファイルの置き場所（ドキュメント\アイカス実績照会）。AINPUT_SHARED_DIR で差し替え
pub fn shared_dir() -> PathBuf {
    let over = py::env("AINPUT_SHARED_DIR");
    if over.is_empty() { documents_dir().join(app_config::DISPLAY_NAME) } else { py::path(&over) }
}
pub fn print_dir() -> PathBuf {
    shared_dir().join("印刷")
}

/// ほかのアプリから見える、本当の置き場所。分からなければそのまま
pub fn real_path(path: &Path) -> PathBuf {
    let Ok(real) = std::fs::canonicalize(path) else { return path.to_path_buf() };
    let s = real.to_string_lossy();
    if let Some(unc) = s.strip_prefix(r"\\?\UNC\") {
        return PathBuf::from(format!(r"\\{unc}"));
    }
    match s.strip_prefix(r"\\?\") {
        Some(rest) => PathBuf::from(rest),
        None => real,
    }
}

pub fn can_open() -> bool {
    cfg!(windows)
}

/// 既定のアプリで開く（.html なら既定のブラウザー、フォルダーならエクスプローラー）
fn start(path: &Path) -> io::Result<()> {
    // 試験: 開かずに、開こうとしたものを書き残す
    let log = py::env("AINPUT_OPEN_LOG");
    if !log.is_empty() {
        use std::io::Write;
        return std::fs::OpenOptions::new().create(true).append(true).open(log)
            .and_then(|mut f| writeln!(f, "{}", path.display()));
    }
    #[cfg(windows)]
    unsafe {
        use std::os::windows::ffi::OsStrExt;
        #[link(name = "shell32")]
        extern "system" {
            fn ShellExecuteW(hwnd: *mut std::ffi::c_void, op: *const u16, file: *const u16, args: *const u16,
                             dir: *const u16, show: i32) -> isize;
        }
        let wide = |s: &std::ffi::OsStr| s.encode_wide().chain(std::iter::once(0)).collect::<Vec<u16>>();
        let (op, file) = (wide(std::ffi::OsStr::new("open")), wide(path.as_os_str()));
        let r = ShellExecuteW(std::ptr::null_mut(), op.as_ptr(), file.as_ptr(), std::ptr::null(), std::ptr::null(), 1);
        if r > 32 { Ok(()) } else { Err(io::Error::from_raw_os_error(r as i32)) }
    }
    #[cfg(not(windows))]
    {
        let _ = std::process::Command::new("xdg-open").arg(path)
            .stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).spawn();
        Ok(())
    }
}

pub fn open_file(path: &Path) -> io::Result<PathBuf> {
    let real = real_path(path);
    start(&real).map(|_| real)
}
pub fn open_folder(folder: &Path) -> io::Result<PathBuf> {
    if !can_open() {
        return Err(io::Error::other("このPCではフォルダーを開けません"));
    }
    open_file(folder)
}
