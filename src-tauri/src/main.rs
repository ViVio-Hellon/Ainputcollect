//! アイカス実績照会（exe は1つ。窓だけで、ポートは開かない）
//!
//! ```text
//! AinputCollect.exe                      窓を開く。もう開いていれば、その窓を前に出す
//! AinputCollect.exe --check              環境と設定のたどり方を表示して終わる（診断）
//! AinputCollect.exe --status [--text]    状態。0 = 使える / 2 = 準備中 / 1 = 動いていない
//! AinputCollect.exe --stop [--force]     停止。0 = 止めた / 3 = 取込中・未保存なので止めなかった / 1 = 失敗
//! AinputCollect.exe --compare-vba …      VBA が書き出した CSV と比べる
//! … --launcher-protocol 1                 ランチャー管理下（連携契約 v1）。標準出力に通知を書き、知らせの窓を自分で出さない
//! ```
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use ainput_core::{app_config, compare, control, instance, launch, legacy, logging, web};
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::Duration;
use tauri::http::Response;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::DialogExt;

const START_URL: &str = if cfg!(windows) { "http://app.localhost/" } else { "app://localhost/" };
/// 窓の × を画面が受け取ったか
static CLOSE_ACKED: AtomicBool = AtomicBool::new(false);

/// コンソールから素で起こされたとき（start.bat・--check）は、そのコンソールへ書けるようにする。
/// 標準出力がパイプ・ファイルのとき（ランチャー・bat の取り込み）は、付け替えない
fn attach_console() {
    #[cfg(windows)]
    unsafe {
        #[link(name = "kernel32")]
        extern "system" {
            fn GetStdHandle(n: u32) -> *mut std::ffi::c_void;
            fn AttachConsole(pid: u32) -> i32;
        }
        let h = GetStdHandle(-11i32 as u32); // STD_OUTPUT_HANDLE
        if h.is_null() || h as isize == -1 {
            AttachConsole(u32::MAX); // 親のコンソール
        }
    }
}

/// 窓がまだ無いときの知らせ（OS の窓で）。ランチャー管理下と AINPUT_QUIET では出さない
fn notice(text: &str) {
    eprintln!("{text}");
    if control::launcher() || std::env::var_os("AINPUT_QUIET").is_some() {
        return;
    }
    #[cfg(windows)]
    unsafe {
        #[link(name = "user32")]
        extern "system" {
            fn MessageBoxW(hwnd: *mut std::ffi::c_void, text: *const u16, caption: *const u16, kind: u32) -> i32;
        }
        let wide = |s: &str| s.encode_utf16().chain([0]).collect::<Vec<u16>>();
        MessageBoxW(std::ptr::null_mut(), wide(text).as_ptr(), wide(app_config::DISPLAY_NAME).as_ptr(), 0x30);
    }
}

/// 起動できない。理由を残し、ランチャーか利用者に伝えて終わる
fn give_up(mode: &str, code: &str, text: &str, exit: i32) -> ! {
    logging::error("launcher", format!("起動に失敗: {text}"));
    control::emit_error(mode, code, text);
    notice(&format!("起動できませんでした\n\n{text}\n\nログの場所: {}", app_config::local_dir("logs").display()));
    std::process::exit(exit)
}

#[tauri::command]
fn close_ack() {
    CLOSE_ACKED.store(true, Ordering::SeqCst);
}
#[tauri::command]
fn quit(app: AppHandle, reason: String) {
    launch::set_reason(&reason);
    app.exit(0);
}
/// 「参照…」。選ばなければ None
#[tauri::command(async)]
fn pick_folder(app: AppHandle, start: String) -> Option<String> {
    let mut d = app.dialog().file().set_title("フォルダーを選ぶ");
    if let Some(w) = app.get_webview_window("main") {
        d = d.set_parent(&w);
    }
    if !start.is_empty() && std::path::Path::new(&start).is_dir() {
        d = d.set_directory(&start);
    }
    d.blocking_pick_folder()?.into_path().ok().map(|p| p.display().to_string())
}

fn show(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

fn run_window() {
    if let Err(text) = launch::check_local_area() {
        give_up(control::MODE, "config_error", &text, 1);
    }
    let held = instance::acquire();
    if held.is_none() {
        let s = control::wait_ready(Duration::from_secs(30));
        if let Some(pid) = s.pid {
            ainput_core::process::allow_foreground(pid);
        }
        if control::launcher() {
            // 連携契約 v1 §3: 動いている方の ready（reused）を出して 0 で終わる
            match s.pid.filter(|_| s.state != "starting") {
                Some(pid) => control::emit_ready(pid, true),
                None => give_up(control::MODE, "internal", "もう動いている方の準備が終わりません。", 1),
            }
            return;
        }
    } else if let Some(pid) = legacy::running() {
        let shown = legacy::show(pid);
        give_up(control::MODE, "already_running_other_mode",
                &format!("前の版（Python 版）が動いています（pid {pid}）。{}閉じてから、もう一度起動してください。閉じられないときは stop.bat --force で止めます。",
                         if shown { "その窓を前に出しました。" } else { "" }), 2);
    } else {
        launch::startup();
        control::begin();
    }
    let first = held.is_some();

    let app = tauri::Builder::default()
        // 2つ目の exe: 開かずに、開いている窓を前に出す
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![close_ack, quit, pick_folder])
        // 画面の要求を core へ（ポートを使わない）
        .register_asynchronous_uri_scheme_protocol("app", |_, request, responder| {
            thread::spawn(move || {
                let (status, kind, body) = web::respond(request.method().as_str(), request.uri().path(), request.body());
                let answer = Response::builder().status(status).header("content-type", kind).header("cache-control", "no-store").body(body);
                responder.respond(answer.expect("応答の形"));
            });
        })
        .setup(move |app| {
            if !first {
                // single-instance が前に出せなかった環境でも、2つ目の窓は開かない
                notice("もう開いています。開いている窓を使ってください。");
                std::process::exit(0);
            }
            let handle = app.handle().clone();
            control::set_exit_hook(move |reason| {
                launch::set_reason(reason);
                handle.exit(0);
            });
            let url = WebviewUrl::CustomProtocol(START_URL.parse().expect("URL"));
            let window = WebviewWindowBuilder::new(app, "main", url)
                .title(format!("{} {}", app_config::DISPLAY_NAME, app_config::version_label()))
                .inner_size(1280.0, 820.0)
                .min_inner_size(960.0, 640.0)
                .build();
            if let Err(e) = window {
                give_up(control::MODE, "internal", &format!("窓を出せませんでした（{e}）。Microsoft Edge WebView2 ランタイムがこの PC にあるか確かめてください。"), 1);
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            let WindowEvent::CloseRequested { api, .. } = event else { return };
            // 取込中なら画面が確かめる。画面が受けなければ、そのまま閉じる
            api.prevent_close();
            CLOSE_ACKED.store(false, Ordering::SeqCst);
            let app = window.app_handle().clone();
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.eval("window.AINPUTDesktop && window.AINPUTDesktop.closeRequested()");
            }
            thread::spawn(move || {
                thread::sleep(Duration::from_millis(2500));
                if !CLOSE_ACKED.load(Ordering::SeqCst) {
                    launch::set_reason("画面が答えないので窓を閉じた");
                    app.exit(0);
                }
            });
        })
        .build(tauri::generate_context!());
    let app = app.unwrap_or_else(|e| give_up(control::MODE, "internal", &format!("窓を出せませんでした（{e}）。"), 1));
    app.run(move |_, event| {
        if let RunEvent::Exit = event {
            control::finish();
            launch::finished();
            // 錠は、ここまで握っておく
            let _ = &held;
        }
    });
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let has = |f: &str| args.iter().any(|a| a == f);
    control::set_launcher(args.windows(2).any(|w| w[0] == "--launcher-protocol" && w[1] == "1"));
    let finish = |(text, code): (String, i32)| -> ! {
        control::out_line(text.trim_end());
        std::process::exit(code)
    };
    if ["--check", "--console", "--version", "--status", "--stop", "--compare-vba"].iter().any(|f| has(f)) {
        attach_console();
    }
    if has("--version") {
        finish((format!("{} {}", app_config::DISPLAY_NAME, app_config::VERSION), 0));
    }
    if has("--status") {
        finish(control::status(has("--text")));
    }
    if has("--stop") {
        finish(legacy::stop(has("--force")).unwrap_or_else(|| control::stop(has("--force"))));
    }
    if has("--check") {
        finish(match launch::check_local_area() {
            Ok(()) => (launch::check_report(), 0),
            Err(e) => (e, 1),
        });
    }
    if let Some(i) = args.iter().position(|a| a == "--compare-vba") {
        finish(compare::run(&args[i + 1..]));
    }
    if has("--browser") {
        give_up("browser", "config_error", "このツールは窓だけです（ブラウザ版はありません）。引数なしで起動してください。", 2);
    }
    logging::set_console(has("--console"));
    run_window();
}
