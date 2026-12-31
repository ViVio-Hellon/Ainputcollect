//! プロセスの確かめ方。番号（PID）は使い回されるので、起動時刻と組で見る
use std::time::{Duration, SystemTime};

/// 起動時刻(OS の値そのまま)。動いていなければ None
#[cfg(windows)]
pub fn started(pid: u32) -> Option<u64> {
    use std::ffi::c_void;
    #[link(name = "kernel32")]
    extern "system" {
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> *mut c_void;
        fn GetProcessTimes(h: *mut c_void, c: *mut u64, e: *mut u64, k: *mut u64, u: *mut u64) -> i32;
        fn GetExitCodeProcess(h: *mut c_void, code: *mut u32) -> i32;
        fn CloseHandle(h: *mut c_void) -> i32;
    }
    unsafe {
        let h = OpenProcess(0x1000, 0, pid); // PROCESS_QUERY_LIMITED_INFORMATION
        if h.is_null() {
            return None;
        }
        let (mut c, mut e, mut k, mut u, mut code) = (0u64, 0u64, 0u64, 0u64, 0u32);
        let ok = GetProcessTimes(h, &mut c, &mut e, &mut k, &mut u) != 0;
        let alive = GetExitCodeProcess(h, &mut code) != 0 && code == 259; // STILL_ACTIVE
        CloseHandle(h);
        if ok && alive { Some(c) } else { None }
    }
}

#[cfg(not(windows))]
pub fn started(pid: u32) -> Option<u64> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let rest = stat.rsplit_once(')')?.1;
    let fields: Vec<&str> = rest.split_whitespace().collect();
    if fields.first() == Some(&"Z") {
        return None; // 終わったが親が片付けていない
    }
    fields.get(19)?.parse().ok()
}

/// 確かめた pid を落とす(--stop --force)
#[cfg(windows)]
pub fn kill(pid: u32) -> bool {
    use std::ffi::c_void;
    #[link(name = "kernel32")]
    extern "system" {
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> *mut c_void;
        fn TerminateProcess(h: *mut c_void, code: u32) -> i32;
        fn CloseHandle(h: *mut c_void) -> i32;
    }
    unsafe {
        let h = OpenProcess(0x0001, 0, pid); // PROCESS_TERMINATE
        if h.is_null() {
            return false;
        }
        let ok = TerminateProcess(h, 1) != 0;
        CloseHandle(h);
        ok
    }
}

#[cfg(not(windows))]
pub fn kill(pid: u32) -> bool {
    extern "C" {
        fn kill(pid: i32, sig: i32) -> i32;
    }
    unsafe { kill(pid as i32, 9) == 0 }
}

/// 起動時刻をエポック秒で（前の版 = Python 版の記録と比べるため）
#[cfg(windows)]
pub fn started_epoch(pid: u32) -> Option<f64> {
    started(pid).map(|t| t as f64 / 10_000_000.0 - 11_644_473_600.0) // 1601年からの100ナノ秒
}
#[cfg(not(windows))]
pub fn started_epoch(pid: u32) -> Option<f64> {
    let ticks = started(pid)? as f64;
    let stat = std::fs::read_to_string("/proc/stat").ok()?;
    let boot: f64 = stat.lines().find_map(|l| l.strip_prefix("btime "))?.trim().parse().ok()?;
    Some(boot + ticks / 100.0)
}

/// 居なくなるまで待つ
pub fn wait_gone(pid: u32, start: Option<u64>, limit: Duration) -> bool {
    let end = SystemTime::now() + limit;
    while SystemTime::now() < end {
        let now = started(pid);
        if now.is_none() || (start.is_some() && now != start) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    false
}

/// その番号のプロセスに、前に出る権利を譲る（Windows は、利用者が操作したプロセスだけが前に出せる）
pub fn allow_foreground(_pid: u32) {
    #[cfg(windows)]
    unsafe {
        #[link(name = "user32")]
        extern "system" {
            fn AllowSetForegroundWindow(pid: u32) -> i32;
        }
        AllowSetForegroundWindow(_pid);
    }
}
