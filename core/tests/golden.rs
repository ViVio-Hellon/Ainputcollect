//! 見本（前の Python 版の答え 1843件）と、1件ずつ比べる。
//! 見本は `tests/golden/`（作り物のデータだけ）。**合わないときは、見本ではなくこちらを直す。**
use ainput_core::fail::{Fail, Res};
use ainput_core::xlsx::{self, Cell, XlsxFail};
use ainput_core::*;
use chrono::NaiveDate;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};

fn golden() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests").join("golden")
}
fn cell(v: &Value) -> Cell {
    match v.as_object().and_then(|m| m.iter().next()) {
        None => Cell::None,
        Some((k, x)) => match k.as_str() {
            "b" => Cell::Bool(x == true),
            "i" => Cell::Int(x.as_str().unwrap().parse().unwrap()),
            "f" => Cell::Float(x.as_str().unwrap().parse().unwrap()),
            _ => Cell::Str(x.as_str().unwrap().into()),
        },
    }
}
fn typed(c: &Cell) -> Value {
    match c {
        Cell::None => Value::Null,
        Cell::Bool(b) => json!({"b": b}),
        Cell::Int(i) => json!({"i": i.to_string()}),
        Cell::Float(_) => json!({"f": c.text()}),
        Cell::Str(s) => json!({"s": s}),
    }
}
fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}
fn day(d: Option<NaiveDate>) -> Value {
    json!(d.map(|d| d.to_string()))
}
fn date(s: &str) -> NaiveDate {
    s.parse().unwrap()
}

/// 書いたファイル: 名前の日時は _STAMP に、紙の印刷時刻は 0 にして比べる
fn file(p: PathBuf) -> Value {
    let name = p.file_name().unwrap().to_string_lossy().into_owned();
    let (stem, ext) = name.rsplit_once('.').unwrap();
    let bytes: Vec<char> = stem.chars().collect();
    let is_stamp = |s: &[char]| s.len() == 16 && s[0] == '_' && s[9] == '-' && s.iter().enumerate().all(|(i, c)| i == 0 || i == 9 || c.is_ascii_digit());
    let cut = (0..bytes.len()).find(|i| bytes.len() >= i + 16 && is_stamp(&bytes[*i..i + 16])
        && (bytes.len() == i + 16 || (bytes[i + 16] == '_' && bytes[i + 17..].iter().all(|c| c.is_ascii_digit())))).unwrap();
    let name = format!("{}_STAMP.{ext}", bytes[..cut].iter().collect::<String>());
    let mut text = std::fs::read_to_string(&p).unwrap();
    if ext == "html" {
        text = text.replace("\r\n", "\n");
        let at = text.find("　印刷 20").expect("印刷時刻") + "　印刷 ".len();
        text.replace_range(at..at + 16, "0000/00/00 00:00");
    }
    json!({"name": name, "size": text.len(), "sha256": hex(&Sha256::digest(text.as_bytes()))})
}

struct Run {
    root: PathBuf,
    records: Vec<event_rules::Rec>,
    note: event_rules::Rec,
    /// fuzz の場面は sha256 で比べる
    digest: bool,
    master_dir: PathBuf,
}
impl Run {
    fn pack(&self, v: Value) -> Value {
        if !self.digest {
            return v;
        }
        let t = py::dumps_sorted(&v);
        json!({"sha256": hex(&Sha256::digest(t.as_bytes())), "size": t.len()})
    }
    fn exported(&self, r: Res<(PathBuf, usize)>) -> Res<Value> {
        r.map(|(p, n)| json!([file(p), n]))
    }

    fn answer(&mut self, call: &str, a: &[Value]) -> Res<Value> {
        let s = |i: usize| a.get(i).and_then(Value::as_str).unwrap_or("").to_string();
        let v = || cell(&a[0]);
        Ok(match call {
            "raw_text" => json!(formats::raw_text(&v())),
            "vba_format" => json!(formats::vba_format(&v(), &s(1))),
            "blank_if_zero" => json!(formats::blank_if_zero(formats::vba_format(&v(), &s(1)), &s(1))),
            "store_date" => json!(formats::store_date(&v())),
            "store_time" => json!(formats::store_time(&v())),
            "history_date" => json!(formats::history_date(&v())),
            "history_time" => json!(formats::history_time(&v())),
            "sort_number" => json!(formats::sort_number(&v()).to_string()),
            "is_blank_lot" => json!(columns::is_blank_lot(&v())),
            "terminal_key" => json!(terminals::key_of(&v())),
            "to_narrow_alnum" => json!(formats::to_narrow_alnum(&s(0))),
            "normalize_id" => json!(formats::normalize_id(&s(0))),
            "to_digits" => json!(formats::to_digits(&s(0))),
            "parse_day" => day(collect::parse_day(&s(0))),
            "validate_month" => json!(collect::validate_month(&s(0))?),
            "span" => {
                let x = collect::to_span(&s(0), a[1].as_str())?;
                json!({"start": x.start.to_string(), "end": x.end.to_string(), "days": x.days(), "label": x.label(), "key": x.key(),
                       "pattern": x.pattern("頭_"), "is_month": x.is_month()})
            }
            "file_date" => day(source_files::file_date(&s(0), &s(1))),
            "letter" => json!(columns::letter(a[0].as_u64().unwrap() as usize)),
            "split_ref" => json!(xlsx::split_ref(&s(0))?),
            "excel_safe" => json!(csv_store::excel_safe(&s(0))),
            "csv_line" => json!(py::csv_line(&a[0].as_array().unwrap().iter().map(py::text).collect::<Vec<_>>())),
            "clean_place" => json!(places::clean(&s(0))),
            "canon" => json!(compare::canon(&s(0))),
            "canon_history" => {
                let mut f = Default::default();
                let r = compare::canon_history(&s(0), &s(1), &mut f);
                json!([r, f])
            }
            "read_sheet" => {
                let data = std::fs::read(golden().join("fixtures/special").join(s(0))).unwrap();
                match xlsx::read_sheet(&data, "Aインプットログ") {
                    Ok(None) => Value::Null,
                    Ok(Some(x)) => {
                        let rows: Map<String, Value> = x.rows.iter().map(|(k, r)| (k.to_string(), r.iter().map(typed).collect())).collect();
                        json!({"rows": rows, "merges": x.merges})
                    }
                    Err(XlsxFail::Bad(e)) => json!({"error": e.split('（').next().unwrap().split(':').next().unwrap()}),
                    Err(XlsxFail::Other(f)) => return Err(f),
                }
            }
            "rows" => self.pack(actions::rows_view(&s(0), &s(1))?.unwrap().to_json()),
            "export" => self.exported(actions::export(&s(0), &s(1), &s(2)))?,
            "print_rows" => file(actions::print_rows(&s(0), &s(1), a[2].as_i64().unwrap(), &s(3))?),
            "export_by_terminal" => actions::export_by_terminal(&s(0))?.into_iter().map(|(t, p, n)| json!([t, file(p), n])).collect(),
            "lot" => self.pack(actions::lot(&s(0), &s(1))?.to_json()),
            "print_lot" => file(actions::print_lot(&s(0), &s(1))?),
            "print_terminals" => file(actions::print_terminals()?),
            "master_unknown" => actions::master_view()["unknown"].clone(),
            "master_parse" => json!(master::parse(&s(0))),
            "master_save" => {
                let p = self.master_dir.join("端末IDマスタ.csv");
                let _ = std::fs::remove_file(&p);
                master::save(a[0].as_array().unwrap(), "", &p)?;
                json!(hex(&std::fs::read(&p).unwrap()))
            }
            "summarize_input" => Value::Object(event_rules::summarize_input(&a[0])),
            "event_select" => event_rules::select(&self.records, &s(0), &s(1), &s(2), 1000).iter().map(|r| r["id"].clone()).collect(),
            "event_row" | "event_csv" | "event_sheet" | "event_paper" => {
                let r = &self.records[a[0].as_u64().unwrap() as usize];
                let note = (r["id"] == self.note["id"]).then_some(&self.note);
                let sheet = || event_rules::sheet(r, &event_rules::timeline(&self.records, r), note);
                match call {
                    "event_row" => event_rules::list_row(r, note),
                    "event_csv" => json!(event_rules::csv_row(r, note)),
                    "event_sheet" => sheet(),
                    _ => json!(printing::why_sheet(&sheet())),
                }
            }
            "clean_analysis" => Value::Object(event_rules::clean_analysis(&a[0])),
            "date_from_id" => day(event_log::date_from_id(&s(0), date(&s(1)))),
            "header_reference" | "sheet_columns" => {
                let cols = if a[0] == 2 { columns::store_columns() } else { columns::history_columns() };
                let h = headers::build(None, &cols);
                if call == "header_reference" { h.to_json() } else { json!(api::sheet_columns(&h)) }
            }
            "looks_absolute" => json!(places::looks_absolute(&s(0))),
            "settings_bytes" => {
                config::user_save(&[("log_dir".into(), "/x/ログ".into()), ("export_dir".into(), "".into())]).unwrap();
                let t = std::fs::read_to_string(config::user_path()).unwrap().replace("\r\n", "\n");
                std::fs::remove_file(config::user_path()).unwrap();
                json!(t)
            }
            other => panic!("知らない見本: {other}"),
        })
    }

    fn load(&mut self, a: &Value) -> Res<Value> {
        let scene = a["scene"].as_str().unwrap();
        self.digest = scene == "fuzz";
        let folder = golden().join("fixtures").join(scene);
        std::env::set_var("AINPUT_SOURCE_DIR", &folder);
        state::clear();
        let r = collect::to_span(a["start"].as_str().unwrap(), a["end"].as_str())
            .and_then(|s| collect::run(s, &config::load(), &|_, _| {}));
        let r = r.map_err(|e| match e {
            Fail::Refused(mut r) => {
                r.message = r.message.replace(&folder.display().to_string(), "<元>");
                Fail::Refused(r)
            }
            e => e,
        })?;
        state::set_result(r);
        let mut v = actions::state_view();
        v["chips"].as_array_mut().unwrap().pop();
        Ok(v)
    }
}

#[test]
fn answers_match_python() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().to_path_buf();
    let set = |k: &str, p: &str| std::env::set_var(k, root.join(p));
    set("AINPUT_LOCAL_DIR", "local");
    set("AINPUT_EXPORT_DIR", "export");
    set("AINPUT_MASTER_DIR", "master");
    set("AINPUT_SHARED_DIR", "shared");
    set("AINPUT_LOG_DIR", "logs");
    set("AINPUT_OPEN_LOG", "opened.txt");
    std::env::set_var("AINPUT_APP_ROOT", Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap());
    std::env::set_var("COMPUTERNAME", "PC-TEST");
    std::fs::create_dir_all(root.join("master")).unwrap();
    std::fs::copy(app_config::app_root().join("config/端末IDマスタ.csv"), root.join("master/端末IDマスタ.csv")).unwrap();

    let cases: Vec<Value> = serde_json::from_slice(&std::fs::read(golden().join("cases.json")).unwrap()).unwrap();
    let find = |call: &str| cases.iter().find(|c| c["call"] == call).unwrap()["result"].clone();
    let recs = |v: Value| -> Vec<event_rules::Rec> { v.as_array().unwrap().iter().map(|r| r.as_object().unwrap().clone()).collect() };
    let mut run = Run { master_dir: root.join("m1"), root, records: recs(find("RECORDS")),
                        note: find("NOTE").as_object().unwrap().clone(), digest: false };
    let mut bad = Vec::new();
    let mut n = 0;
    for c in &cases {
        let call = c["call"].as_str().unwrap();
        let empty = vec![];
        let args = c["args"].as_array().unwrap_or(&empty);
        if let Some(rest) = call.strip_prefix("before_") {
            // 取り込む前の断り
            state::clear();
            let r = match rest {
                "export" => actions::export("cancels", "", "").map(|_| ()),
                "print_rows" => actions::print_rows("cancels", "list", -1, "").map(|_| ()),
                "export_by_terminal" => actions::export_by_terminal("cancels").map(|_| ()),
                "print_terminals" => actions::print_terminals().map(|_| ()),
                _ => actions::lot("A000001", "").map(|_| ()),
            };
            check(&mut bad, c, r.map(|_| Value::Null));
            n += 1;
            continue;
        }
        let got = match call {
            // カレンダーは画面（web/dates.js）が持つ。web/test が同じ見本と比べる
            "RECORDS" | "NOTE" | "month_cells" | "add_months" => continue,
            "RECORDS_JSONL" => Ok(json!(run.records.iter().map(|r| py::dumps(&Value::Object(r.clone())) + "\n").collect::<String>())),
            "load" => run.load(&c["args"]),
            _ => run.answer(call, args),
        };
        check(&mut bad, c, got);
        n += 1;
    }
    // ログの CSV（全文）
    let notes = [(event_rules::get(&run.note, "id"), run.note.clone())].into();
    let text = event_log::csv_text(&run.records, &notes);
    assert_eq!(text, std::fs::read_to_string(golden().join("files/log/エラー一覧.csv")).unwrap());
    event_log::flush(5.0);
    // 開いた紙は、書いた場所にある
    let opened = std::fs::read_to_string(run.root.join("opened.txt")).unwrap();
    assert!(opened.lines().count() > 100 && opened.lines().all(|l| Path::new(l).is_file()), "開こうとした紙が無い");
    println!("{n} 件中 {} 件が違います", bad.len());
    assert!(bad.is_empty(), "見本と違います:\n{}", bad.iter().take(25).cloned().collect::<Vec<_>>().join("\n"));
    assert!(n > 1800);
}

fn check(bad: &mut Vec<String>, c: &Value, got: Res<Value>) {
    let want = c.as_object().unwrap();
    let ok = match &got {
        Ok(v) => want.get("result").map(norm).as_ref() == Some(&norm(v)),
        Err(Fail::Refused(r)) => want.get("refused").and_then(Value::as_str) == Some(&r.message)
            && want["code"] == json!(r.code) && want.get("field").is_none_or(|f| *f == json!(r.field)),
        Err(_) => false,
    };
    if !ok {
        let clip = |s: String| s.chars().take(600).collect::<String>();
        let show = match got {
            Ok(v) => v.to_string(),
            Err(e) => format!("{e:?}"),
        };
        bad.push(format!("● {} {}\n   見本 {}\n   いま {}", want["call"], clip(want["args"].to_string()),
                         clip(want.get("result").unwrap_or(&json!([want.get("refused"), want.get("code"), want.get("field")])).to_string()), clip(show)));
    }
}
/// 並びを気にせず比べる（オブジェクトの欄の順。配列の順は比べる）
fn norm(v: &Value) -> String {
    py::dumps_sorted(v)
}

