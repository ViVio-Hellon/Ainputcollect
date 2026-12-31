//! 利用者の操作（画面のボタン1つぶん）── 画面の部品を知らない層。断るときは文言つきの `Refused`。
use crate::cancels::{List, Row};
use crate::collect::{self, Span};
use crate::columns as c;
use crate::config::{self, PLACES};
use crate::event_rules::{self as rule, Rec};
use crate::fail::{refused, refused_at, unexpected, Fail, Refused, Res};
use crate::headers::Header;
use crate::jobs::{self, Outcome};
use crate::state::{self, Loaded};
use crate::terminals::{self, Summary};
use crate::{csv_store, event_log, logging, lot_history, master, places, printing, py, shell_open, source_files};
use chrono::{Duration, Local, NaiveDate};
use serde_json::{json, Map, Value};
use std::path::PathBuf;
use std::sync::Arc;

fn loaded() -> Res<Arc<Loaded>> {
    state::current().ok_or_else(|| refused("先に「取込」で期間を選んで取り込んでください。", "not_loaded"))
}

// ----------------------------------------------------------------------
// 取込
// ----------------------------------------------------------------------
/// 取込を別スレッドで始めて、すぐ戻る。期間か、年月6桁（end なし）
pub fn start_import(start: &str, end: Option<&str>) -> Res<()> {
    let span = collect::to_span(start, end).map_err(|e| {
        let code = e.code().to_string();
        let field = if code.starts_with("end") { "end" } else if code.starts_with("month") { "yyyymm" } else { "start" };
        refused_at(e.message(), &code, field)
    })?;
    jobs::start("collect", &format!("{}の取込", span.label()), move |progress| import(span, progress))
}
fn import(span: Span, progress: jobs::Progress) -> Res<Outcome> {
    match collect::run(span, &config::load(), progress) {
        Err(Fail::Refused(r)) => {
            logging::info("actions", format!("取込を止めました（{}）: {}", span.label(), r.message));
            Ok(Outcome { ok: false, summary: r.message })
        }
        Err(e) => Err(e),
        Ok(result) => {
            let l = state::set_result(result);
            Ok(Outcome { ok: true, summary: format!("{}ファイルを取り込みました。キャンセル {}件・理由付き登録 {}件",
                                                    l.days.len(), l.cancels.events(), l.reasoned.events()) })
        }
    }
}
/// 元フォルダにある日次ファイルの日付（カレンダーの印）。読めなければ空
pub fn file_dates() -> Vec<NaiveDate> {
    let s = config::load();
    source_files::list_dated_files(&s.source_dir, &s.file_prefix).map(|v| v.into_iter().map(|d| d.0).collect()).unwrap_or_default()
}

// ----------------------------------------------------------------------
// いまの状態
// ----------------------------------------------------------------------
pub fn state_view() -> Value {
    let Some(l) = state::current() else {
        return json!({"loaded": false, "span_label": "", "files": 0, "period": ["", ""], "cancel_count": 0, "reasoned_count": 0,
                      "days": [], "changed": [], "terminals": [], "chips": ["まだ取り込んでいません"]});
    };
    let (first, last) = l.period();
    let days: Vec<Value> = l.days.iter().map(|d| json!({
        "file": d.file_name, "sheet": d.sheet_name, "rows": d.last_row - 5, "registrations": d.registrations,
        "continuations": d.continuations, "cancels": d.cancels, "reasoned": d.reasoned,
        "period": if !d.first_at.is_empty() { format!("{} 〜 {}", &d.first_at[5..], &d.last_at[5..]) }
                  else if d.sheet.is_some() { "記録なし".into() } else { "シートがありません".into() },
    })).collect();
    let mut chips = vec![l.span.label(), format!("{}ファイル", l.days.len())];
    if !first.is_empty() {
        chips.push(format!("記録 {} 〜 {}", &first[5..16], &last[5..16]));
    }
    chips.push(format!("取込 {}", l.loaded_at.format("%Y/%m/%d %H:%M")));
    json!({"loaded": true, "span_label": l.span.label(), "files": l.days.len(), "period": [first, last],
           "cancel_count": l.cancels.events(), "reasoned_count": l.reasoned.events(), "days": days,
           "changed": collect::changed_files(&l), "terminals": terminal_view().iter().map(Summary::to_json).collect::<Vec<_>>(),
           "chips": chips})
}

// ----------------------------------------------------------------------
// 一覧・ロット履歴・端末ID
// ----------------------------------------------------------------------
pub fn kind_name(kind: &str) -> Option<&'static str> {
    match kind {
        "cancels" => Some("キャンセル一覧"),
        "reasoned" => Some("理由付き登録"),
        "all" => Some("格納シート"),
        _ => None,
    }
}
fn rows_of(l: &Loaded, kind: &str, terminal: &str) -> Option<List> {
    Some(match kind {
        "cancels" => l.cancels.only(terminal),
        "reasoned" => l.reasoned.only(terminal),
        "all" => l.all().only(terminal),
        _ => return None,
    })
}
/// 一覧。取り込む前は None
pub fn rows_view(kind: &str, terminal: &str) -> Res<Option<List>> {
    if kind_name(kind).is_none() {
        return Err(unexpected(format!("ValueError: {kind}")));
    }
    Ok(state::current().and_then(|l| rows_of(&l, kind, terminal)))
}
pub fn lot(keyword: &str, terminal: &str) -> Res<lot_history::LotHistory> {
    let no = |e: Fail| match e {
        Fail::Refused(r) => refused_at(r.message, &r.code, "no"),
        e => e,
    };
    let l = loaded().map_err(no)?;
    lot_history::search(&l, keyword, terminal).map_err(no)
}
/// 端末IDごとの件数。ライン名は端末IDマスタから毎回引く
pub fn terminal_view() -> Vec<Summary> {
    let m = master::load();
    state::current().map(|l| l.terminals.iter().cloned().map(|mut t| {
        t.line = m.line_of(&t.terminal);
        t
    }).collect()).unwrap_or_default()
}
pub fn line_of(terminal: &str) -> String {
    if terminal.is_empty() { String::new() } else { master::load().line_of(terminal) }
}
/// ファイル名に付ける端末ID（_端末ID-I6_L-1）
fn terminal_part(terminal: &str) -> String {
    match (terminal, line_of(terminal)) {
        ("", _) => String::new(),
        (t, l) if l.is_empty() => format!("_端末ID-{t}"),
        (t, l) => format!("_端末ID-{t}_{l}"),
    }
}

// ----------------------------------------------------------------------
// 端末IDマスタ
// ----------------------------------------------------------------------
pub fn master_view() -> Value {
    let m = master::load();
    let mut v = m.to_json();
    v["dir"] = json!(config::load().master_dir.display().to_string());
    v["bundled"] = json!(master::bundled_path().display().to_string());
    v["unknown"] = state::current().map(|l| l.terminals.iter().map(|t| t.terminal.clone())
        .filter(|t| t != terminals::BLANK && !m.entries.iter().any(|e| e.0 == *t)).collect::<Vec<_>>()).unwrap_or_default().into();
    v
}
pub fn save_master(rows: &[Value], stamp: &str) -> Res<Value> {
    master::save(rows, stamp, &master::path_of())?;
    logging::info("actions", format!("端末IDマスタを保存しました（{}台）", rows.len()));
    Ok(master_view())
}

// ----------------------------------------------------------------------
// CSV
// ----------------------------------------------------------------------
pub const TERMINAL_HEADERS: [&str; 9] = ["ライン", "端末ID", "ﾄｳﾛｸ", "続き行", "ｷｬﾝｾﾙ", "理由付き登録", "日数", "最初の記録", "最後の記録"];

fn terminal_line(t: &Summary) -> Vec<String> {
    vec![t.name().into(), t.terminal.clone(), t.registrations.to_string(), t.continuations.to_string(), t.cancels.to_string(),
         t.reasoned.to_string(), t.days.to_string(), t.first_at.clone(), t.last_at.clone()]
}

/// CSV に保存（保存先のフォルダーへ直接書く）。書いた場所と行数
pub fn export(kind: &str, no: &str, terminal: &str) -> Res<(PathBuf, usize)> {
    let l = loaded()?;
    let key = l.span.key();
    let (header, rows, base) = if let Some(name) = kind_name(kind) {
        let list = rows_of(&l, kind, terminal).unwrap_or_default();
        (list.header, list.rows.iter().map(|r| r.values.clone()).collect::<Vec<_>>(), format!("{name}_{key}{}", terminal_part(terminal)))
    } else if kind == "lot" {
        let h = lot(no, terminal)?;
        (h.header, h.lines.into_iter().map(|r| r.values).collect(), format!("ロット履歴_{}_{key}{}", h.keyword, terminal_part(terminal)))
    } else if kind == "terminals" {
        let header = Header { top: vec![(format!("端末IDごと {}", l.span.label()), TERMINAL_HEADERS.len())],
                              names: TERMINAL_HEADERS.map(String::from).into(), letters: vec![] };
        (header, terminal_view().iter().map(terminal_line).collect(), format!("端末IDごと_{key}"))
    } else {
        return Err(refused("保存するものを選んでください。", "kind"));
    };
    let path = csv_store::write(&config::load().export_dir, &base, &header, &rows)?;
    logging::info("actions", format!("CSV に保存しました: {}（{}行）", path.display(), rows.len()));
    Ok((path, rows.len()))
}

/// 端末IDごとに別の CSV に分けて保存する。行の無い端末のファイルは作らない
pub fn export_by_terminal(kind: &str) -> Res<Vec<(String, PathBuf, usize)>> {
    let l = loaded()?;
    let Some(name) = kind_name(kind) else { return Err(refused("保存するものを選んでください。", "kind")) };
    let found = rows_of(&l, kind, "").unwrap_or_default();
    if found.rows.is_empty() {
        return Err(refused(format!("{name}は0件です。分けて保存するものがありません。"), "empty"));
    }
    found.terminals().into_iter().map(|t| export(kind, "", &t).map(|(p, n)| (t, p, n))).collect()
}

/// エクスプローラーでフォルダーを開く（Windows のみ）。元フォルダは作らない
pub fn open_folder(which: &str) -> Res<PathBuf> {
    let s = config::load();
    let folder = match which {
        "export" => s.export_dir,
        "log" => event_log::tool_dir(&s.log_dir),
        "source" => s.source_dir,
        "master" => s.master_dir,
        _ => return Err(refused("開くフォルダーを選んでください。", "which")),
    };
    if !shell_open::can_open() {
        return Err(refused(format!("このPCではフォルダーを開けません。場所: {}", folder.display()), "unsupported"));
    }
    let made = if which == "source" { Ok(()) } else { std::fs::create_dir_all(&folder) };
    made.and_then(|_| shell_open::open_folder(&folder)).map_err(|e| refused(
        format!("{} を開けませんでした（{}）。", folder.display(), py::oserror(&e, &folder)), "open_failed"))
}

// ----------------------------------------------------------------------
// 置き場所（設定）
// ----------------------------------------------------------------------
pub fn settings_view() -> Value {
    let s = config::load();
    let (user, _) = config::user_load();
    let rows: Vec<Value> = PLACES.iter().enumerate().map(|(i, (key, label, env))| json!({
        "key": key, "label": label, "value": config::user_value(&user, key), "path": s.dirs()[i].display().to_string(),
        "origin": s.origins[i], "origin_label": config::origin_label(s.origins[i]), "default": s.defaults[i],
        "env": if s.origins[i] == "env" { env } else { "" },
    })).collect();
    json!({"places": rows, "file": config::user_path().display().to_string(), "problem": s.load_error, "log": event_log::status()})
}

pub fn check_places(values: &Value) -> Vec<places::Check> {
    places::check_all(|k| values[k].as_str().map(places::clean), false)
}

/// 保存する。使えない場所は断り（extra に checks と can_force）
pub fn save_places(values: &Value, force: bool, reset: bool) -> Res<Value> {
    let before = config::load();
    let clean: Vec<(String, String)> = PLACES.iter()
        .filter_map(|p| if reset { Some((p.0.into(), String::new())) } else { values[p.0].as_str().map(|v| (p.0.into(), places::clean(v))) })
        .collect();
    if clean.is_empty() {
        return Err(refused("保存する置き場所がありません。", "values"));
    }
    let (user, _) = config::user_load();
    let given = |k: &str| clean.iter().find(|c| c.0 == k).map(|c| c.1.clone());
    let mut checks = places::check_all(|k| given(k).or_else(|| user.get(k).map(py::text)), true);
    checks.retain(|x| given(x.key).is_some());
    let bad: Vec<&places::Check> = checks.iter().filter(|x| x.level == "bad").collect();
    let hard = bad.iter().find(|x| x.key != "source_dir");
    // 既定に戻すときは、元フォルダは config/ainput.json の値（全端末の既定）を信じる
    if let Some(first) = hard.or(if force || reset { None } else { bad.first() }) {
        let mut extra = Map::new();
        extra.insert("checks".into(), checks.iter().map(|x| x.to_json()).collect());
        extra.insert("can_force".into(), json!(hard.is_none()));
        return Err(Fail::Refused(Box::new(Refused { message: format!("{}: {}", first.label, first.text), code: "place".into(),
                                                    field: first.key.into(), extra })));
    }
    let saved = config::user_save(&clean).map_err(|e| refused(
        format!("設定を保存できませんでした（{}）。", py::oserror(&e, &config::user_path())), "save_failed"))?;
    let after = config::load();
    let changes: Vec<String> = PLACES.iter().enumerate().filter(|(i, _)| before.dirs()[*i] != after.dirs()[*i])
        .map(|(i, p)| format!("{}: {} → {}", p.1, before.dirs()[i].display(), after.dirs()[i].display())).collect();
    if before.log_dir != after.log_dir {
        event_log::reset();
    }
    let mut message = String::from(if changes.is_empty() { "置き場所は変わっていません。" } else { "置き場所を保存しました。" });
    if !changes.is_empty() {
        let text = changes.join(" / ");
        logging::info("actions", format!("置き場所を変えました（{}）: {text}", saved.display()));
        event_log::note("info", &text, "置き場所を変えました", None);
    }
    let locked: Vec<&str> = PLACES.iter().enumerate().filter(|(i, _)| after.origins[*i] == "env").map(|(_, p)| p.1).collect();
    if !locked.is_empty() {
        message += &format!("（{}は環境変数で決まっているので、そちらが使われます）", locked.join("、"));
    }
    Ok(json!({"message": message, "changes": changes, "checks": checks.iter().map(|x| x.to_json()).collect::<Vec<_>>()}))
}

// ----------------------------------------------------------------------
// ログ
// ----------------------------------------------------------------------
/// 一覧の既定の期間（日）と、いちどに読む最大の期間（日）
const DEFAULT_DAYS: i64 = 7;
const LOG_MAX_DAYS: i64 = 93;

/// 一覧の絞り込み
#[derive(Default)]
pub struct LogQuery {
    pub start: String,
    pub end: String,
    pub scope: String,
    pub terminal: String,
    pub text: String,
}

pub fn log_period(q: &LogQuery) -> (NaiveDate, NaiveDate) {
    let day = |s: &str| {
        let s = py::strip(s);
        NaiveDate::parse_from_str(s, "%Y-%m-%d").or_else(|_| NaiveDate::parse_from_str(s, "%Y%m%d")).ok()
    };
    let mut end = day(&q.end).unwrap_or_else(event_log::today);
    let mut start = day(&q.start).unwrap_or(end - Duration::days(DEFAULT_DAYS - 1));
    if start > end {
        std::mem::swap(&mut start, &mut end);
    }
    (start.max(end - Duration::days(LOG_MAX_DAYS - 1)), end)
}

pub fn log_list(q: &LogQuery) -> Value {
    let (first, last) = log_period(q);
    let scope = rule::scope(&q.scope).0;
    let records = event_log::load(first, last);
    let notes = event_log::analyses();
    let rows: Vec<Value> = rule::select(&records, scope, &q.terminal, &q.text, 1000).iter()
        .map(|r| rule::list_row(r, notes.get(&rule::get(r, "id")))).collect();
    let counts: Map<String, Value> = rule::SCOPES.iter().map(|s| {
        (s.0.to_string(), json!(records.iter().filter(|r| s.2.contains(&rule::get(r, "kind").as_str())).count()))
    }).collect();
    let mut names: Vec<String> = records.iter().map(|r| rule::get(r, "terminal")).filter(|t| !t.is_empty()).collect();
    names.sort();
    names.dedup();
    json!({"rows": rows, "start": first.to_string(), "end": last.to_string(), "scope": scope, "counts": counts,
           "terminals": names, "status": event_log::status(), "open_errors": event_log::open_errors()})
}

fn find_event(id: &str, tail: &str) -> Res<(Rec, Vec<Rec>)> {
    match event_log::find(id) {
        (Some(r), all) => Ok((r, all)),
        _ => Err(refused(format!("番号 {id} の記録が見つかりません{tail}。"), "not_found")),
    }
}
pub fn log_sheet(event_id: &str) -> Res<Value> {
    let id = py::strip(event_id).to_uppercase();
    let (target, all) = find_event(&id, "（番号の打ち間違いか、ログの置き場所を変える前の記録です）")?;
    Ok(rule::sheet(&target, &rule::timeline(&all, &target), event_log::analyses().get(&id)))
}
pub fn save_analysis(id: &str, body: &Value) -> Res<Value> {
    let (target, all) = find_event(id, "")?;
    let note = event_log::save_analysis(id, body);
    logging::info("actions", format!("なぜなぜを残しました: {id} ({})", rule::status_label(&rule::get(&note, "status"))));
    Ok(rule::sheet(&target, &rule::timeline(&all, &target), Some(&note)))
}
pub fn export_log_csv(q: &LogQuery) -> Res<(PathBuf, usize)> {
    let (first, last) = log_period(q);
    let records = rule::select(&event_log::load(first, last), &q.scope, &q.terminal, &q.text, 100_000);
    if records.is_empty() {
        return Err(refused("この絞り込みでは1件もありません。", "empty"));
    }
    let path = event_log::export_csv(&records, &event_log::analyses())
        .map_err(|e| refused(format!("CSVを書けませんでした: {e}"), "write_failed"))?;
    Ok((path, records.len()))
}

// ----------------------------------------------------------------------
// 印刷
// ----------------------------------------------------------------------
/// 印刷の紙を置いておく日数
const PRINT_KEEP_DAYS: u64 = 7;
pub const PRINT_MODES: [(&str, &str); 4] = [
    ("list", "一覧（主な列）"),
    ("detail_one", "選んでいる1件の詳細30項目"),
    ("detail_all", "全部の詳細30項目（1件ずつ）"),
    ("sheet", "シートと同じ表（全部の列を区切って）"),
];

/// 紙をドキュメント\アイカス実績照会\印刷 に書いて、既定のブラウザーで開く
fn write_print(base: &str, html: &str) -> Res<PathBuf> {
    let folder = shell_open::print_dir();
    let failed = |e: std::io::Error, p: &PathBuf| unexpected(py::oserror(&e, p));
    std::fs::create_dir_all(&folder).map_err(|e| failed(e, &folder))?;
    for old in std::fs::read_dir(&folder).into_iter().flatten().flatten() {
        let age = old.metadata().and_then(|m| m.modified()).ok().and_then(|t| t.elapsed().ok());
        if old.path().extension().is_some_and(|x| x == "html") && age.is_some_and(|a| a.as_secs() > PRINT_KEEP_DAYS * 86400) {
            let _ = std::fs::remove_file(old.path());
        }
    }
    let path = folder.join(format!("{}_{}.html", py::safe_name(base), Local::now().format("%Y%m%d-%H%M%S")));
    std::fs::write(&path, py::newlines(html)).map_err(|e| failed(e, &path))?;
    let real = shell_open::open_file(&path).map_err(|e| refused(format!(
        "印刷の窓を開けませんでした（{}）。紙はここにあります: {}", py::oserror(&e, &path), shell_open::real_path(&path).display()), "print_open"))?;
    logging::info("actions", format!("印刷の紙を開きました: {}", real.display()));
    Ok(real)
}

/// 一覧を印刷する。`index` は絞り込んだ中での位置
pub fn print_rows(kind: &str, mode: &str, index: i64, terminal: &str) -> Res<PathBuf> {
    let l = loaded()?;
    let Some(name) = kind_name(kind) else { return Err(unexpected(format!("ValueError: {kind}"))) };
    let found = rows_of(&l, kind, terminal).unwrap_or_default();
    let Some((_, mode_label)) = PRINT_MODES.iter().find(|m| m.0 == mode) else {
        return Err(refused("印刷するものを選んでください。", "mode"));
    };
    if kind == "all" && mode != "sheet" {
        return Err(refused("格納シートは「シートと同じ表」だけ印刷できます。", "mode"));
    }
    let month = l.span.label() + &terminal_label(terminal);
    if found.rows.is_empty() {
        return Err(refused(format!("{month}の{name}は0件です。"), "empty"));
    }
    let title = format!("{name}　{month}");
    let count = format!("{}件・{}行（{mode_label}）", found.events(), found.rows.len());
    let base = format!("{name}_{}{}", l.span.key(), terminal_part(terminal));
    let reasoned = kind == "reasoned";
    match mode {
        "list" => {
            let mut heads = vec!["年月日", "時分秒", "ロットNO", "行", "検査NO", "端末ID", "担当者", "理由"];
            if reasoned {
                heads.push("直前のキャンセル");
            }
            let line = |r: &Arc<Row>| {
                let mut v = vec![r.date(), r.time(), r.lot.clone(), r.pack_label(), r.field("検番"), r.terminal.clone(), r.field("担当者"),
                                 if reasoned { r.reason().into() } else { r.field("キャンセル理由") }];
                if reasoned {
                    v.push(if r.after_cancel.is_empty() { "—".into() } else { r.after_cancel.clone() });
                }
                v
            };
            let body = printing::table(&heads, &found.rows.iter().map(line).collect::<Vec<_>>(), &[], &[0, 1, 2, 3], &[]);
            write_print(&format!("{base}_一覧"), &printing::page(&title, &count, &body, false))
        }
        "detail_one" | "detail_all" => {
            let one = mode == "detail_one";
            let picked = if one {
                let i = usize::try_from(index).ok().filter(|i| *i < found.rows.len())
                    .ok_or_else(|| refused("一覧から1件選んでから印刷してください。", "no_selection"))?;
                &found.rows[i..=i]
            } else {
                &found.rows[..]
            };
            let body: String = picked.iter().enumerate().map(|(i, r)| {
                let pack = if r.packs > 1 { format!("（ロットの{}行目）", r.pack_label()) } else { String::new() };
                printing::detail_card(r, &format!("{}. ロットNO {}{pack}", i + 1, r.lot))
            }).collect();
            let tail = if one { format!("_{}", picked[0].lot) } else { String::new() };
            write_print(&format!("{base}_詳細{tail}"),
                        &printing::page(&title, &format!("{}行（{mode_label}）", picked.len()), &body, false))
        }
        _ => {
            let keep = [c::COL_LOT, c::COL_DATE, c::COL_TIME].map(c::store_index);
            let body = printing::split_table(&found.header, &found.rows.iter().map(|r| &r.values).collect::<Vec<_>>(), &keep, &[]);
            write_print(&format!("{base}_表"), &printing::page(&title, &count, &body, true))
        }
    }
}
fn terminal_label(terminal: &str) -> String {
    if terminal.is_empty() { String::new() } else { format!("・{}", terminals::label(terminal, &line_of(terminal))) }
}

/// ロット履歴（摘出シート）を、全部の列を区切って印刷する
pub fn print_lot(keyword: &str, terminal: &str) -> Res<PathBuf> {
    let h = lot(keyword, terminal)?;
    if h.lines.is_empty() {
        return Err(refused(format!("{} は見つかりません。先に「探す」で確かめてください。", h.keyword), "empty"));
    }
    let month = loaded()?.span.label() + &terminal_label(terminal);
    let keep = [1, c::COL_KUBUN, c::COL_LOT, c::COL_DATE, c::COL_TIME].map(c::history_index);
    let mut last = 0;
    let classes: Vec<String> = h.lines.iter().map(|l| {
        let first = l.block != last;
        last = l.block;
        [l.parent.then_some("parent"), first.then_some("block-start")].into_iter().flatten().collect::<Vec<_>>().join(" ")
    }).collect();
    let body = printing::split_table(&h.header, &h.lines.iter().map(|l| &l.values).collect::<Vec<_>>(), &keep, &classes);
    let sub = format!("{month}　登録 {}回・{}行（新しい順。太字は登録の行）", h.blocks, h.lines.len());
    write_print(&format!("ロット履歴_{}{}", h.keyword, terminal_part(terminal)),
                &printing::page(&format!("ロット履歴　{}", h.keyword), &sub, &body, true))
}

/// 端末IDごとの件数を印刷する（A4 縦）
pub fn print_terminals() -> Res<PathBuf> {
    let l = loaded()?;
    let items = terminal_view();
    let mut lines: Vec<Vec<String>> = items.iter().map(terminal_line).collect();
    let sum = |f: fn(&Summary) -> usize| items.iter().map(f).sum::<usize>().to_string();
    lines.push(vec!["合計".into(), String::new(), sum(|t| t.registrations), sum(|t| t.continuations), sum(|t| t.cancels),
                    sum(|t| t.reasoned), String::new(), String::new(), String::new()]);
    let mut classes = vec![String::new(); items.len()];
    classes.push("parent".into());
    let body = printing::table(&TERMINAL_HEADERS, &lines, &[2, 3, 4, 5, 6], &[0, 1, 7, 8], &classes);
    write_print(&format!("端末IDごと_{}", l.span.key()),
                &printing::page(&format!("端末IDごと　{}", l.span.label()), &format!("{}台", items.len()), &body, false))
}

/// なぜなぜシートを印刷する（対策の打合せに持っていく）
pub fn print_sheet(event_id: &str) -> Res<PathBuf> {
    let sheet = log_sheet(event_id)?;
    let id = sheet["id"].as_str().unwrap_or("").to_string();
    write_print(&format!("なぜなぜシート_{id}"), &printing::page(&format!("なぜなぜシート　{id}"), "", &printing::why_sheet(&sheet), false))
}
