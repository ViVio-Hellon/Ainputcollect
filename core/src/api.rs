//! 画面からの頼みの振り分け。`{"call","args","op"}` を受けて `{"ok",…}` を返す。
//!
//! `op`（`{"label","screen","input","quiet_ok"}`）があれば、操作1つとして出来事の記録に残す（`ops::perform`）。
//! 断りは `{"ok":false,"kind":"refused",…}`、思わぬエラーは番号つきの `{"kind":"failed",…}`。
use crate::actions::{self as act, LogQuery};
use crate::fail::{refused, unexpected, Cause, Fail, Res};
use crate::headers::Header;
use crate::{app_config, collect, config, control, event_log, event_rules as rule, jobs, master, ops, py, state};
use serde_json::{json, Value};
use std::path::PathBuf;

pub fn handle(body: &[u8]) -> Vec<u8> {
    let answer = match serde_json::from_slice::<Value>(body) {
        Ok(q) => call(q["call"].as_str().unwrap_or(""), &q["args"], &q["op"]),
        Err(e) => fail_json(&refused(format!("頼みの形が正しくありません（{e}）。"), "bad_request")),
    };
    serde_json::to_vec(&answer).unwrap_or_default()
}

/// 途中で止めてはいけない頼みか（ファイルを書くもの）
pub fn must_finish(body: &[u8]) -> bool {
    let call = serde_json::from_slice::<Value>(body).map(|q| py::text(&q["call"])).unwrap_or_default();
    ["export", "print", "save"].iter().any(|k| call.starts_with(k))
}

fn fail_json(e: &Fail) -> Value {
    match e {
        Fail::Refused(r) => json!({"ok": false, "kind": "refused", "message": r.message, "code": r.code, "field": r.field, "extra": r.extra}),
        Fail::Recorded { event_id, message } => json!({"ok": false, "kind": "failed", "message": message, "event_id": event_id}),
        Fail::Unexpected(c) => json!({"ok": false, "kind": "failed", "message": c.cause, "event_id": ""}),
    }
}

pub fn call(name: &str, args: &Value, op: &Value) -> Value {
    let work = || route(name, args);
    let done = match op["label"].as_str() {
        Some(label) => ops::perform(label, op["screen"].as_str().unwrap_or(""), &op["input"], op["quiet_ok"] != true, work),
        None => ops::catch(work).map_err(|e| match e {
            Fail::Unexpected(c) => ops::unexpected(&c, &format!("窓の操作（{}）", op["screen"].as_str().unwrap_or(name)), &Value::Null, None),
            e => e,
        }),
    };
    match done {
        Ok(v) => json!({"ok": true, "value": v}),
        Err(e) => fail_json(&e),
    }
}

fn route(name: &str, a: &Value) -> Res<Value> {
    let s = |k: &str| a[k].as_str().unwrap_or("");
    let shown = |p: PathBuf| json!(p.display().to_string());
    let saved = |(p, n): (PathBuf, usize)| json!({"path": p.display().to_string(), "rows": n});
    Ok(match name {
        // 窓
        "boot" => boot(),
        "state" => state_view(),
        "remember" => {
            ops::remember(s("text"));
            Value::Null
        }
        "client_state" => {
            control::client_report(s("page"), a["dirty"] == true, a["closed"] == true, a["hidden"] == true);
            Value::Null
        }
        "client_error" => {
            let (cause, trace) = (s("message").to_string(), s("stack").to_string());
            return Err(Fail::Unexpected(Box::new(Cause { place: "web/".into(), trace: format!("{cause}\n{trace}"), cause })));
        }
        // 取込
        "file_dates" => act::file_dates().iter().map(|d| d.to_string()).collect(),
        "import" => {
            act::start_import(s("start"), a["end"].as_str())?;
            Value::Null
        }
        "job" => json!({"running": jobs::running(), "last": jobs::last(), "busy": jobs::busy_labels()}),
        // 一覧
        "rows" => rows(s("kind"), s("terminal"))?,
        "sheet" => sheet(s("terminal"))?,
        "lot" => {
            let h = act::lot(s("no"), s("terminal"))?;
            let mut v = h.to_json();
            v["columns"] = json!(sheet_columns(&h.header));
            v
        }
        // 保存・印刷
        "export" => saved(act::export(s("kind"), s("no"), s("terminal"))?),
        "export_by_terminal" => {
            let written = act::export_by_terminal(s("kind"))?;
            let folder = written.first().and_then(|w| w.1.parent()).map(|p| p.display().to_string()).unwrap_or_default();
            let files: Value = written.iter().map(|(t, p, n)| json!([t, p.file_name().unwrap_or_default().to_string_lossy(), n])).collect();
            json!({"folder": folder, "files": files})
        }
        "print_rows" => shown(act::print_rows(s("kind"), s("mode"), a["index"].as_i64().unwrap_or(-1), s("terminal"))?),
        "print_lot" => shown(act::print_lot(s("no"), s("terminal"))?),
        "print_terminals" => shown(act::print_terminals()?),
        "print_sheet" => shown(act::print_sheet(s("id"))?),
        "open_folder" => shown(act::open_folder(s("which"))?),
        // 設定
        "settings" => act::settings_view(),
        "check_places" => act::check_places(a).iter().map(|c| c.to_json()).collect(),
        "save_places" => act::save_places(&a["values"], a["force"] == true, a["reset"] == true)?,
        "master" => act::master_view(),
        "save_master" => act::save_master(a["rows"].as_array().map(Vec::as_slice).unwrap_or_default(), s("stamp"))?,
        // ログ
        "log_list" => act::log_list(&query(a)),
        "log_sheet" => act::log_sheet(s("id"))?,
        "save_analysis" => act::save_analysis(s("id"), &a["body"])?,
        "export_log_csv" => saved(act::export_log_csv(&query(a))?),
        "open_errors" => json!(event_log::open_errors()),
        other => return Err(unexpected(format!("知らない頼み: {other}"))),
    })
}

fn query(a: &Value) -> LogQuery {
    let s = |k: &str| a[k].as_str().unwrap_or("").to_string();
    LogQuery { start: s("start"), end: s("end"), scope: s("scope"), terminal: s("terminal"), text: s("text") }
}

/// 画面を組み立てるときに要る、動かない値
fn boot() -> Value {
    let pairs = |v: &[(&str, &str)]| -> Value { v.iter().map(|(k, l)| json!([k, l])).collect() };
    json!({
        "name": app_config::DISPLAY_NAME, "version": app_config::version_label(), "poll_ms": app_config::JOB_POLL_MS,
        "max_days": collect::MAX_DAYS, "why_count": rule::WHY_COUNT, "print_modes": pairs(&act::PRINT_MODES),
        "scopes": rule::SCOPES.iter().map(|s| json!([s.0, s.1])).collect::<Vec<_>>(), "status": pairs(&rule::STATUS),
    })
}

fn state_view() -> Value {
    let mut v = act::state_view();
    let s = config::load();
    v["span"] = state::current().map(|l| json!([l.span.start.to_string(), l.span.end.to_string()])).unwrap_or_default();
    v["load_error"] = json!(s.load_error);
    v["places"] = json!([
        s.source_dir.display().to_string(),
        format!("{}YYYYMMDD*.xlsx（シート「{}」）", s.file_prefix, s.sheet_name),
        s.export_dir.display().to_string(),
        s.log_dir.join(app_config::LOG_NAME).display().to_string(),
        s.master_dir.join(master::FILE_NAME).display().to_string(),
    ]);
    v
}

fn rows(kind: &str, terminal: &str) -> Res<Value> {
    let Some(found) = act::rows_view(kind, terminal)? else { return Ok(Value::Null) };
    let mut v = found.to_json();
    v["columns"] = json!(sheet_columns(&found.header));
    v["every"] = json!(act::rows_view(kind, "")?.map(|l| l.events()).unwrap_or(0));
    Ok(v)
}

/// 格納シート（全部の行）。左に「端末（ライン）」を足す。行が多いので、値だけを渡す
fn sheet(terminal: &str) -> Res<Value> {
    let Some(found) = act::rows_view("all", terminal)? else { return Ok(Value::Null) };
    let m = master::load();
    let mut h = found.header.clone();
    h.top.insert(0, (String::new(), 1));
    h.names.insert(0, "端末（ライン）".into());
    h.letters.insert(0, "—".into());
    let lines: Vec<Value> = found.rows.iter().map(|r| {
        let head = format!("{} {}", r.terminal, m.line_of(&r.terminal));
        std::iter::once(py::strip(&head)).chain(r.values.iter().map(String::as_str)).collect::<Vec<_>>().into()
    }).collect();
    Ok(json!({"header": h.to_json(), "columns": sheet_columns(&h), "rows": lines,
              "kinds": found.rows.iter().map(|r| r.kind).collect::<Vec<_>>()}))
}

/// シートと同じ表の見出し（2段の見出しを「上の段 / 項目名 [列]」の1段にまとめる）と、列の幅
pub fn sheet_columns(h: &Header) -> Vec<(String, usize, &'static str)> {
    let tops: Vec<&str> = h.top.iter().flat_map(|(t, n)| std::iter::repeat_n(t.as_str(), (*n).max(1))).collect();
    h.names.iter().enumerate().map(|(i, name)| {
        let top = tops.get(i).copied().unwrap_or("");
        let text = if !top.is_empty() && top != name { format!("{top} / {name}") } else { name.clone() };
        let width = (14 * text.chars().count() + 40).clamp(90, 220);
        (format!("{text} [{}]", h.letters[i]), width, "w")
    }).collect()
}
