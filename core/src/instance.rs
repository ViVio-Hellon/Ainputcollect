//! 同時に2つ動かさないための錠。OS の名前付きミューテックス（`Local\\nlm.ainput-collect.instance`）。
//! Windows 以外（試験）は、一時フォルダのファイルの錠（`AINPUT_LOCK_DIR` で差し替え）。
use crate::app_config::APP_ID;

pub use sys::Lock;

fn name() -> String {
    format!("{APP_ID}.instance")
}
/// 取れたら錠（落とすと離す）。もう動いていれば None
pub fn acquire() -> Option<Lock> {
    sys::create(&name())
}
/// 動いているか（錠を握らずに見る）
pub fn running() -> bool {
    sys::exists(&name())
}

#[cfg(windows)]
mod sys {
    use std::ffi::c_void;

    type Handle = *mut c_void;
    const ERROR_ALREADY_EXISTS: u32 = 183;
    const SYNCHRONIZE: u32 = 0x0010_0000;

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateMutexW(attrs: *mut c_void, owner: i32, name: *const u16) -> Handle;
        fn OpenMutexW(access: u32, inherit: i32, name: *const u16) -> Handle;
        fn CloseHandle(h: Handle) -> i32;
        fn GetLastError() -> u32;
    }

    pub struct Lock(Handle);
    unsafe impl Send for Lock {}
    unsafe impl Sync for Lock {}
    impl Drop for Lock {
        fn drop(&mut self) {
            unsafe { CloseHandle(self.0) };
        }
    }

    fn wide(name: &str) -> Vec<u16> {
        format!("Local\\{name}").encode_utf16().chain(std::iter::once(0)).collect()
    }

    /// 作れたら錠を返す。すでにあれば None
    pub fn create(name: &str) -> Option<Lock> {
        let w = wide(name);
        unsafe {
            let h = CreateMutexW(std::ptr::null_mut(), 0, w.as_ptr());
            let existed = GetLastError() == ERROR_ALREADY_EXISTS;
            if h.is_null() {
                return None;
            }
            if existed {
                CloseHandle(h);
                return None;
            }
            Some(Lock(h))
        }
    }

    pub fn exists(name: &str) -> bool {
        let w = wide(name);
        unsafe {
            let h = OpenMutexW(SYNCHRONIZE, 0, w.as_ptr());
            if h.is_null() {
                false
            } else {
                CloseHandle(h);
                true
            }
        }
    }
}

#[cfg(not(windows))]
mod sys {
    use std::fs::{File, OpenOptions};
    use std::path::PathBuf;

    pub struct Lock(#[allow(dead_code)] File);

    fn dir() -> PathBuf {
        match std::env::var("AINPUT_LOCK_DIR") {
            Ok(d) if !d.trim().is_empty() => PathBuf::from(d),
            _ => std::env::temp_dir(),
        }
    }

    pub fn create(name: &str) -> Option<Lock> {
        let file = OpenOptions::new()
            .create(true)
            .append(true)
            .read(true)
            .open(dir().join(format!("{name}.lock")))
            .ok()?;
        match file.try_lock() {
            Ok(()) => Some(Lock(file)),
            Err(_) => None,
        }
    }

    pub fn exists(name: &str) -> bool {
        match create(name) {
            Some(lock) => {
                drop(lock);
                false
            }
            None => true,
        }
    }
}
