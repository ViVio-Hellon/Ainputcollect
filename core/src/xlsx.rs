//! .xlsx を読むだけの部品
//!
//! - ふりがな（rPh）を混ぜない / シート名で選ぶ / セルの生の値を保つ（'00001' や '  2.000' を数値にしない）
//! - 行・列は Excel と同じ1始まり。数式は計算しない（残っている値をそのまま読む）
use crate::fail::{unexpected, Fail};
use crate::py;
use roxmltree::{Document, Node};
use std::collections::BTreeMap;
use std::io::{Cursor, Read};

const NS: &str = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const NS_REL: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const NS_PKG: &str = "http://schemas.openxmlformats.org/package/2006/relationships";

#[derive(Debug, Clone, PartialEq, Default)]
pub enum Cell {
    #[default]
    None,
    Str(String),
    Int(i64),
    Float(f64),
    Bool(bool),
}

impl Cell {
    /// 文字にする（None は空）
    pub fn text(&self) -> String {
        match self {
            Cell::None => String::new(),
            Cell::Str(s) => s.clone(),
            Cell::Int(i) => i.to_string(),
            Cell::Float(f) => py::float_repr(*f),
            Cell::Bool(b) => if *b { "True".into() } else { "False".into() },
        }
    }
    pub fn is(&self, text: &str) -> bool {
        matches!(self, Cell::Str(s) if s == text)
    }
}

static NONE: Cell = Cell::None;

#[derive(Debug, Default)]
pub struct Sheet {
    /// 行番号 → その行の値（0番目が A列）。空の行は入らない
    pub rows: BTreeMap<u32, Vec<Cell>>,
    /// 結合セル（開始行, 開始列, 終了行, 終了列）
    pub merges: Vec<(u32, usize, u32, usize)>,
}

impl Sheet {
    pub fn value(&self, row: u32, col: usize) -> &Cell {
        self.rows.get(&row).and_then(|r| r.get(col.wrapping_sub(1))).unwrap_or(&NONE)
    }
}

#[derive(Debug)]
pub enum XlsxFail {
    /// xlsx として読めない（書き込み途中など。読み直す）
    Bad(String),
    /// 思わぬ形
    Other(Fail),
}
impl From<Fail> for XlsxFail {
    fn from(f: Fail) -> Self {
        XlsxFail::Other(f)
    }
}
fn bad_xml(e: roxmltree::Error) -> XlsxFail {
    XlsxFail::Bad(format!("xlsx の中身を読めません: {e}"))
}

/// 'BD56' → (56, 56列目)
pub fn split_ref(text: &str) -> Result<(u32, usize), Fail> {
    let n = text.find(|c: char| !c.is_ascii_uppercase()).unwrap_or(text.len());
    let (head, tail) = text.split_at(n);
    match (n > 0 && n <= 6, tail.parse::<u32>()) {
        (true, Ok(row)) if tail.bytes().all(|b| b.is_ascii_digit()) => {
            Ok((row, head.bytes().fold(0usize, |a, b| a * 26 + (b - 64) as usize)))
        }
        _ => Err(unexpected(format!("ValueError: セル番地として読めません: '{text}'"))),
    }
}

fn is(node: &Node, name: &str) -> bool {
    node.is_element() && node.tag_name().name() == name && node.tag_name().namespace() == Some(NS)
}

/// 要素の頭の文字（最初の子の要素より前）。無ければ None
fn text_of(node: Node) -> Option<String> {
    let mut out = String::new();
    for c in node.children() {
        if c.is_element() {
            break;
        }
        if c.is_text() {
            out.push_str(c.text().unwrap_or(""));
        }
    }
    (!out.is_empty()).then_some(out)
}

/// `<si>` / `<is>` の文字。ふりがな（rPh）は入れない
fn rich_text(node: Node) -> String {
    let mut out = String::new();
    for c in node.children() {
        if is(&c, "t") {
            out.push_str(&text_of(c).unwrap_or_default());
        } else if is(&c, "r") {
            for t in c.children().filter(|t| is(t, "t")) {
                out.push_str(&text_of(t).unwrap_or_default());
            }
        }
    }
    out
}

/// `float(文字)`（前後の空白・桁区切りの `_` も Python と同じに受ける）
fn parse_float(raw: &str) -> Option<f64> {
    let s = py::strip(raw);
    let b = s.as_bytes();
    let under_ok = (0..b.len()).all(|i| {
        b[i] != b'_' || (i > 0 && i + 1 < b.len() && b[i - 1].is_ascii_digit() && b[i + 1].is_ascii_digit())
    });
    if s.is_empty() || !under_ok {
        return None;
    }
    s.replace('_', "").parse().ok()
}

fn cell_value(cell: Node, strings: &[String]) -> Cell {
    let kind = cell.attribute("t").unwrap_or("");
    let child = |name: &str| cell.children().find(|c| is(c, name));
    if kind == "inlineStr" {
        return child("is").map(|n| Cell::Str(rich_text(n))).unwrap_or(Cell::None);
    }
    let Some(raw) = child("v").and_then(text_of) else { return Cell::None };
    match kind {
        "s" => {
            let hit = py::strip(&raw).parse::<i64>().ok().and_then(|i| {
                let i = if i < 0 { i + strings.len() as i64 } else { i };
                usize::try_from(i).ok().and_then(|i| strings.get(i))
            });
            Cell::Str(hit.cloned().unwrap_or(raw))
        }
        "str" | "e" | "d" => Cell::Str(raw),
        "b" => Cell::Bool(!matches!(raw.as_str(), "0" | "" | "false" | "FALSE")),
        _ => match parse_float(&raw) {
            None => Cell::Str(raw),
            Some(f) if f.is_finite() && f.fract() == 0.0 && f.abs() < 9007199254740992.0 => Cell::Int(f as i64),
            Some(f) => Cell::Float(f),
        },
    }
}

/// 1枚のシートを読む。そのシートが無ければ None
pub fn read_sheet(data: &[u8], sheet_name: &str) -> Result<Option<Sheet>, XlsxFail> {
    let broken = |e: String| XlsxFail::Bad(format!("xlsx として読めません（書き込み途中か、壊れています）: {e}"));
    let mut zf = zip::ZipArchive::new(Cursor::new(data)).map_err(|_| broken("File is not a zip file".into()))?;
    let names: Vec<String> = zf.file_names().map(str::to_string).collect();
    let has = |n: &str| names.iter().any(|x| x == n);
    if !has("xl/workbook.xml") {
        return Err(XlsxFail::Bad("xlsx として読めません（xl/workbook.xml がありません）".into()));
    }
    let mut read = |name: &str| -> Result<String, XlsxFail> {
        if !names.iter().any(|x| x == name) {
            return Err(XlsxFail::Bad(format!("xlsx の中身が足りません（\"There is no item named '{name}' in the archive\"）")));
        }
        let mut f = zf.by_name(name).map_err(|e| broken(e.to_string()))?;
        let mut buf = Vec::new();
        f.read_to_end(&mut buf).map_err(|e| broken(e.to_string()))?;
        let buf = buf.strip_prefix(b"\xEF\xBB\xBF").map(<[u8]>::to_vec).unwrap_or(buf);
        String::from_utf8(buf).map_err(|e| XlsxFail::Bad(format!("xlsx の中身を読めません: {e}")))
    };
    let rels = read("xl/_rels/workbook.xml.rels")?;
    let book = read("xl/workbook.xml")?;
    let rels = Document::parse(&rels).map_err(bad_xml)?;
    let book = Document::parse(&book).map_err(bad_xml)?;
    let mut targets = std::collections::HashMap::new();
    for rel in rels.root_element().children().filter(|n| n.has_tag_name((NS_PKG, "Relationship"))) {
        let t = rel.attribute("Target").unwrap_or("");
        let t = match t.strip_prefix('/') {
            Some(_) => t.trim_start_matches('/').to_string(),
            None if t.starts_with("xl/") => t.to_string(),
            None => format!("xl/{t}"),
        };
        targets.insert(rel.attribute("Id"), t.replace("xl/worksheets/../", "xl/"));
    }
    let part = book.root_element().children().find(|n| is(n, "sheets")).and_then(|sheets| {
        sheets.children().filter(|n| n.is_element()).find_map(|s| {
            let path = targets.get(&s.attribute((NS_REL, "id")))?;
            (has(path) && s.attribute("name").unwrap_or("") == sheet_name).then(|| path.clone())
        })
    });
    let Some(part) = part else { return Ok(None) };
    let mut strings = Vec::new();
    if has("xl/sharedStrings.xml") {
        let text = read("xl/sharedStrings.xml")?;
        let doc = Document::parse(&text).map_err(bad_xml)?;
        strings = doc.descendants().filter(|n| is(n, "si")).map(rich_text).collect();
    }
    let text = read(&part)?;
    let doc = Document::parse(&text).map_err(bad_xml)?;
    let mut sheet = Sheet::default();
    for node in doc.descendants() {
        if is(&node, "row") {
            let mut values: Vec<Cell> = Vec::new();
            let r = node.attribute("r").unwrap_or("");
            let mut row_no: u32 = if r.is_empty() { 0 } else {
                py::strip(r).parse().map_err(|_| unexpected(format!("ValueError: 行番号として読めません: '{r}'")))?
            };
            for c in node.children().filter(|c| is(c, "c")) {
                let mut col = values.len() + 1;
                if let Some(at) = c.attribute("r").filter(|a| !a.is_empty()) {
                    (row_no, col) = split_ref(at)?;
                }
                while values.len() + 1 < col {
                    values.push(Cell::None);
                }
                values.push(cell_value(c, &strings));
            }
            if row_no > 0 && values.iter().any(|v| *v != Cell::None) {
                sheet.rows.insert(row_no, values);
            }
        } else if is(&node, "mergeCell") {
            if let Some((a, b)) = node.attribute("ref").and_then(|r| r.split_once(':')) {
                let ((r1, c1), (r2, c2)) = (split_ref(a)?, split_ref(b)?);
                sheet.merges.push((r1, c1, r2, c2));
            }
        }
    }
    Ok(Some(sheet))
}
