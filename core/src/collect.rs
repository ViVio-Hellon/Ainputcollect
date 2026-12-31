//! 集約（VBA: 集約 ＋ 取込みコピー ＋ シート削除）。期間の日次ファイルから「Aインプットログ」を読んで、日ごとに並べる。
//!
//! 対象は**ファイル名の日付**で選ぶ。読めないファイルがあれば取込全体を止め、前に取り込んだものは残す。
use crate::columns as c;
use crate::config::{self, Settings};
use crate::fail::{refused, Fail, Res};
use crate::jobs::Progress;
use crate::source_files::{self, name_of, Shared, Stamp};
use crate::xlsx::{Cell, Sheet};
use crate::{formats, py};
use chrono::{DateTime, Datelike, Duration, Local, NaiveDate};
use std::collections::HashMap;
use std::path::PathBuf;

/// 一度に取り込める日数（2か月ぶん）
pub const MAX_DAYS: i64 = 62;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Span {
    pub start: NaiveDate,
    pub end: NaiveDate,
}

fn month_end(d: NaiveDate) -> NaiveDate {
    let (y, m) = if d.month() == 12 { (d.year() + 1, 1) } else { (d.year(), d.month() + 1) };
    NaiveDate::from_ymd_opt(y, m, 1).and_then(|n| n.pred_opt()).unwrap_or(d)
}

impl Span {
    pub fn days(&self) -> i64 {
        (self.end - self.start).num_days() + 1
    }
    /// ちょうど1か月の全部か
    pub fn is_month(&self) -> bool {
        self.start.day() == 1 && self.end == month_end(self.start)
    }
    /// 画面・印刷に出す名前（2024年07月分 / 2024/07/01〜2024/07/15 / 2024/07/01）
    pub fn label(&self) -> String {
        let f = |d: NaiveDate| d.format("%Y/%m/%d").to_string();
        if self.is_month() {
            self.start.format("%Y年%m月分").to_string()
        } else if self.start == self.end {
            f(self.start)
        } else {
            format!("{}〜{}", f(self.start), f(self.end))
        }
    }
    /// ファイル名に付ける印（202407 / 20240701-20240715 / 20240701）
    pub fn key(&self) -> String {
        let f = |d: NaiveDate| d.format("%Y%m%d").to_string();
        if self.is_month() {
            self.start.format("%Y%m").to_string()
        } else if self.start == self.end {
            f(self.start)
        } else {
            format!("{}-{}", f(self.start), f(self.end))
        }
    }
    /// どのファイルを探したか（断りの文に出す）
    pub fn pattern(&self, prefix: &str) -> String {
        let one = |d: NaiveDate| format!("{prefix}{}*.xlsx", d.format("%Y%m%d"));
        if self.start == self.end { one(self.start) } else { format!("{} 〜 {}", one(self.start), one(self.end)) }
    }
}

pub fn validate_month(text: &str) -> Res<String> {
    let v = py::ascii_digits(py::strip(text));
    if v.is_empty() {
        return Err(refused("年月を入力してください（例: 202401）。", "month_empty"));
    }
    if v.len() != 6 || !v.bytes().all(|b| b.is_ascii_digit()) || !(1..=12).contains(&v[4..].parse::<u32>().unwrap_or(0)) {
        return Err(refused("入力形式が正しくありません。6桁の数字（例: 202401）を入力してください。", "month_format"));
    }
    Ok(v)
}

/// 日付の文字（2024/07/01・2024-07-01・20240701・２０２４年７月１日）を日付にする
pub fn parse_day(text: &str) -> Option<NaiveDate> {
    let v: String = py::ascii_digits(py::strip(text)).replace('／', "/").replace('－', "-").replace(' ', "");
    let v = v.strip_suffix('日').unwrap_or(&v);
    let year = v.get(..4).filter(|y| y.bytes().all(|b| b.is_ascii_digit()))?;
    let rest = v[4..].strip_prefix(['/', '-', '.', '年']).unwrap_or(&v[4..]);
    let sep = ['/', '-', '.', '月'];
    let (month, day) = match rest.split_once(sep) {
        Some(p) => p,
        // 区切りなし: 月を2桁まで取り、日に1桁は残す
        None if rest.is_ascii() && rest.len() > 1 => rest.split_at((rest.len() - 1).min(2)),
        None => return None,
    };
    let part = |s: &str| -> Option<u32> {
        ((1..=2).contains(&s.len()) && s.bytes().all(|b| b.is_ascii_digit())).then(|| s.parse().ok())?
    };
    NaiveDate::from_ymd_opt(year.parse().ok().filter(|y| *y > 0)?, part(month)?, part(day)?)
}

fn validate_span(start_text: &str, end_text: &str) -> Res<Span> {
    let one = |name: &str, text: &str, code: &str| -> Res<NaiveDate> {
        if py::strip(text).is_empty() {
            return Err(refused(format!("{name}を選んでください（カレンダーのボタンで選べます）。"), &format!("{code}_empty")));
        }
        parse_day(text).ok_or_else(|| refused(
            format!("{name}の形が正しくありません。カレンダーで選ぶか、2024/07/01 の形で入れてください。"), &format!("{code}_format")))
    };
    let span = Span { start: one("開始日", start_text, "start")?, end: one("終了日", end_text, "end")? };
    let f = |d: NaiveDate| d.format("%Y/%m/%d").to_string();
    if span.start > span.end {
        return Err(refused(format!("開始日（{}）が終了日（{}）より後になっています。", f(span.start), f(span.end)), "span_order"));
    }
    if span.days() > MAX_DAYS {
        return Err(refused(format!(
            "期間が長すぎます（{}日）。一度に取り込めるのは {MAX_DAYS}日までです。\n{} からなら {} までにしてください。",
            span.days(), f(span.start), f(span.start + Duration::days(MAX_DAYS - 1))), "span_too_long"));
    }
    Ok(span)
}

/// 年月6桁（end なし）か、(開始日, 終了日)
pub fn to_span(start: &str, end: Option<&str>) -> Res<Span> {
    let Some(end) = end else {
        let m = validate_month(start)?;
        let first = NaiveDate::from_ymd_opt(m[..4].parse().unwrap(), m[4..].parse().unwrap(), 1).unwrap();
        return Ok(Span { start: first, end: month_end(first) });
    };
    validate_span(start, end)
}

/// 日次ファイル1つ（VBA の日別シート1枚）
#[derive(Debug, Clone)]
pub struct DaySheet {
    pub file_name: String,
    pub stamp: Stamp,
    pub sheet_name: String,
    pub sheet: Shared,
    /// DE列で決めた最終行（データが無ければ 5）
    pub last_row: u32,
    pub registrations: usize,
    pub continuations: usize,
    pub cancels: usize,
    pub reasoned: usize,
    pub first_at: String,
    pub last_at: String,
}
static NONE: Cell = Cell::None;
impl DaySheet {
    pub fn rows(&self) -> std::ops::RangeInclusive<u32> {
        c::DATA_START_ROW..=self.last_row
    }
    pub fn value(&self, row: u32, col: usize) -> &Cell {
        self.sheet.as_ref().map(|s| s.value(row, col)).unwrap_or(&NONE)
    }
}

#[derive(Debug)]
pub struct CollectResult {
    pub span: Span,
    pub source_dir: PathBuf,
    pub days: Vec<DaySheet>,
    pub loaded_at: DateTime<Local>,
}
impl CollectResult {
    pub fn period(&self) -> (String, String) {
        let pick = |f: fn(&DaySheet) -> &String| self.days.iter().map(f).filter(|s| !s.is_empty());
        (pick(|d| &d.first_at).min().cloned().unwrap_or_default(), pick(|d| &d.last_at).max().cloned().unwrap_or_default())
    }
    /// 見出しを写す元（最初のシート）
    pub fn header_sheet(&self) -> Option<&Sheet> {
        self.days.iter().find_map(|d| d.sheet.as_deref())
    }
}

/// DE列（レコード番号）の最終行。VBA: Cells(Rows.Count, 109).End(xlUp).Row
fn last_data_row(sheet: &Sheet) -> u32 {
    sheet.rows.iter().rev().find(|(_, v)| v.get(c::COL_RECORD - 1).is_some_and(|x| *x != Cell::None && !x.is("")))
        .map(|(r, _)| *r).unwrap_or(0).max(c::HEADER_ROW)
}

/// VBA: If DC6 <> "X" And DC6 <> "" Then ActiveSheet.Name = DC6 & "_" & DD6
fn sheet_title(sheet: &Sheet, used: &mut HashMap<String, usize>, base: &str) -> String {
    let dc6 = sheet.value(c::DATA_START_ROW, c::COL_DATE);
    let name = if *dc6 == Cell::None || dc6.is("X") || dc6.is("") {
        base.to_string()
    } else {
        format!("{}_{}", dc6.text(), sheet.value(c::DATA_START_ROW, c::COL_TIME).text())
    };
    let n = used.entry(name.clone()).or_insert(0);
    *n += 1;
    if *n == 1 { name } else { format!("{name} ({n})") }
}

/// 記録の日時（2024/06/30 07:06:05）。読めなければ空
pub fn stamp_text(day: &DaySheet, row: u32) -> String {
    let (d, t) = (formats::store_date(day.value(row, c::COL_DATE)), formats::store_time(day.value(row, c::COL_TIME)));
    if d.contains('/') && t.contains(':') { format!("{d} {t}") } else { String::new() }
}

fn summarize_day(day: &mut DaySheet, cancel_text: &str) {
    let mut times: Vec<String> = Vec::new();
    let (mut cont, mut reg, mut reasoned, mut cancels) = (0, 0, 0, 0);
    for row in day.rows() {
        let kubun = day.value(row, c::COL_KUBUN);
        if c::is_blank_lot(day.value(row, c::COL_LOT)) {
            cont += 1;
        } else if formats::raw_text(kubun) == "ﾄｳﾛｸ" {
            reg += 1;
            reasoned += usize::from(!formats::raw_text(day.value(row, c::COL_REASON)).is_empty());
        }
        cancels += usize::from(kubun.is(cancel_text));
        times.push(stamp_text(day, row));
    }
    times.retain(|t| !t.is_empty());
    (day.continuations, day.registrations, day.reasoned, day.cancels) = (cont, reg, reasoned, cancels);
    day.first_at = times.iter().min().cloned().unwrap_or_default();
    day.last_at = times.iter().max().cloned().unwrap_or_default();
}

pub fn run(span: Span, settings: &Settings, progress: Progress) -> Res<CollectResult> {
    let folder = &settings.source_dir;
    progress(2, "元フォルダを確かめています");
    if !folder.is_dir() {
        return Err(refused(format!("ソースフォルダが見つかりません。\n{}", folder.display()), "source_missing"));
    }
    let paths = source_files::list_period_files(folder, &settings.file_prefix, span.start, span.end).map_err(|e| refused(
        format!("ソースフォルダを読めません（{}）。\n{}", py::oserror(&e, folder), folder.display()), "source_unreadable"))?;
    if paths.is_empty() {
        return Err(refused(format!("指定された期間（{}）のファイルが見つかりません。\n{}\\{}", span.label(), folder.display(),
                                   span.pattern(&settings.file_prefix)), "no_files"));
    }
    let mut days = Vec::new();
    let mut used = HashMap::new();
    for (i, path) in paths.iter().enumerate() {
        progress(5 + (90 * i / paths.len()) as i64, &format!("{} / {} 件目を処理しています…", i + 1, paths.len()));
        let (sheet, stamp) = source_files::read_day_sheet(path, &settings.sheet_name).map_err(|e| match e {
            Fail::Refused(r) => refused(format!("{}\n取込を止めました。前に取り込んだ内容はそのまま残っています。", r.message), "file_unreadable"),
            other => other,
        })?;
        let mut day = DaySheet {
            file_name: name_of(path), stamp,
            sheet_name: sheet.as_deref().map(|s| sheet_title(s, &mut used, &settings.sheet_name)).unwrap_or_default(),
            last_row: sheet.as_deref().map(last_data_row).unwrap_or(c::HEADER_ROW),
            sheet, registrations: 0, continuations: 0, cancels: 0, reasoned: 0, first_at: String::new(), last_at: String::new(),
        };
        summarize_day(&mut day, &settings.cancel_text);
        days.push(day);
    }
    source_files::forget_other_files(&paths);
    let result = CollectResult { span, source_dir: folder.clone(), days, loaded_at: Local::now() };
    progress(100, "取込が終わりました");
    Ok(result)
}

/// 取り込んだあとで、元フォルダのファイルが増えた・変わった・消えたもの
pub fn changed_files(result: &CollectResult) -> Vec<String> {
    let prefix = config::load().file_prefix;
    let Ok(paths) = source_files::list_period_files(&result.source_dir, &prefix, result.span.start, result.span.end) else {
        return vec![];
    };
    let mut out = Vec::new();
    for p in &paths {
        let name = name_of(p);
        match result.days.iter().find(|d| d.file_name == name) {
            None => out.push(format!("{name}（新しいファイル）")),
            Some(d) if source_files::stamp_of(p).is_some_and(|s| s != d.stamp) => out.push(format!("{name}（更新）")),
            _ => {}
        }
    }
    let names: Vec<String> = paths.iter().map(|p| name_of(p)).collect();
    out.extend(result.days.iter().filter(|d| !names.contains(&d.file_name)).map(|d| format!("{}（見つからない）", d.file_name)));
    out
}
