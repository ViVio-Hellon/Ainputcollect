//! 窓が読む画面（web/ を exe に埋め込んだもの）と、画面からの頼みの入口
use crate::{api, control::Busy};

const PAGES: [(&str, &str, &[u8]); 7] = [
    ("/", "text/html; charset=utf-8", include_bytes!("../../web/index.html")),
    ("/app.css", "text/css; charset=utf-8", include_bytes!("../../web/app.css")),
    ("/app.js", JS, include_bytes!("../../web/app.js")),
    ("/tabs.js", JS, include_bytes!("../../web/tabs.js")),
    ("/settings_logs.js", JS, include_bytes!("../../web/settings_logs.js")),
    ("/parts.js", JS, include_bytes!("../../web/parts.js")),
    ("/dates.js", JS, include_bytes!("../../web/dates.js")),
];
const JS: &str = "text/javascript; charset=utf-8";

/// （状態, 種類, 中身）
pub fn respond(method: &str, path: &str, body: &[u8]) -> (u16, &'static str, Vec<u8>) {
    if method == "POST" && path == "/api" {
        let _busy = api::must_finish(body).then(Busy::start);
        return (200, "application/json; charset=utf-8", api::handle(body));
    }
    match PAGES.iter().find(|p| p.0 == path) {
        Some(p) if method == "GET" => (200, p.1, p.2.to_vec()),
        _ => (404, "text/plain; charset=utf-8", b"not found".to_vec()),
    }
}
