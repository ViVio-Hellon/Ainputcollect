//! 前の版（Python）と同じ形の文字・ファイルを作るための道具
use serde_json::Value;
use std::io;
use std::path::{Component, Path, PathBuf};

/// Python の `str.strip()` で落ちる文字
pub fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}
pub fn strip(s: &str) -> &str {
    s.trim_matches(is_space)
}

/// 数字（半角・全角）→ 値
pub fn digit(c: char) -> Option<u8> {
    match c {
        '0'..='9' => Some(c as u8 - b'0'),
        '０'..='９' => Some((c as u32 - 0xFF10) as u8),
        _ => None,
    }
}
/// `str.isdigit()`
pub fn all_digits(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| digit(c).is_some())
}
/// 全角の数字を半角に
pub fn ascii_digits(s: &str) -> String {
    s.chars().map(|c| digit(c).map(|d| (b'0' + d) as char).unwrap_or(c)).collect()
}

/// Python の `repr(float)`
pub fn float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf".into() } else { "-inf".into() };
    }
    let e = format!("{f:e}");
    let (mantissa, exp) = e.split_once('e').unwrap();
    let exp: i32 = exp.parse().unwrap();
    if f != 0.0 && !(-4..16).contains(&exp) {
        return format!("{mantissa}e{}{:02}", if exp < 0 { '-' } else { '+' }, exp.abs());
    }
    let s = format!("{f}");
    if s.contains('.') { s } else { s + ".0" }
}

// ----------------------------------------------------------------------
// JSON（`json.dumps(…, ensure_ascii=False)` と同じ区切り）
// ----------------------------------------------------------------------
pub fn dumps(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, false, &mut out);
    out
}
pub fn dumps_sorted(v: &Value) -> String {
    let mut out = String::new();
    write_json(v, true, &mut out);
    out
}
fn write_json(v: &Value, sort: bool, out: &mut String) {
    match v {
        Value::Array(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                write_json(x, sort, out);
            }
            out.push(']');
        }
        Value::Object(m) => {
            let mut items: Vec<_> = m.iter().collect();
            if sort {
                items.sort_by(|a, b| a.0.cmp(b.0));
            }
            out.push('{');
            for (i, (k, x)) in items.into_iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                out.push_str(&Value::String(k.clone()).to_string());
                out.push_str(": ");
                write_json(x, sort, out);
            }
            out.push('}');
        }
        other => out.push_str(&other.to_string()),
    }
}

/// 字下げつき（`json.dumps(…, indent=n)`）
pub fn dumps_indent(v: &Value, indent: usize) -> String {
    use serde_json::ser::{PrettyFormatter, Serializer};
    let pad = vec![b' '; indent];
    let mut buf = Vec::new();
    let mut ser = Serializer::with_formatter(&mut buf, PrettyFormatter::with_indent(&pad));
    let _ = serde::Serialize::serialize(v, &mut ser);
    String::from_utf8(buf).unwrap_or_default()
}

/// 値を文字に（`str(x)`）。文字はそのまま、無ければ空
pub fn text(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) if n.is_f64() => float_repr(n.as_f64().unwrap()),
        other => other.to_string(),
    }
}

// ----------------------------------------------------------------------
// CSV（`csv.writer` / `csv.reader` の既定の形）
// ----------------------------------------------------------------------
pub fn csv_line<S: AsRef<str>>(cells: &[S]) -> String {
    let mut out = String::new();
    for (i, c) in cells.iter().enumerate() {
        let c = c.as_ref();
        if i > 0 {
            out.push(',');
        }
        if c.contains([',', '"', '\r', '\n']) || (cells.len() == 1 && c.is_empty()) {
            out.push('"');
            out.push_str(&c.replace('"', "\"\""));
            out.push('"');
        } else {
            out.push_str(c);
        }
    }
    out + "\r\n"
}

pub fn csv_parse(text: &str) -> Vec<Vec<String>> {
    #[derive(PartialEq)]
    enum S {
        StartRecord,
        StartField,
        InField,
        InQuoted,
        QuoteInQuoted,
    }
    let mut rows = Vec::new();
    let mut row: Vec<String> = Vec::new();
    let mut cell = String::new();
    let mut st = S::StartRecord;
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        let newline = c == '\n' || c == '\r';
        if newline && st != S::InQuoted {
            if c == '\r' && chars.peek() == Some(&'\n') {
                chars.next();
            }
            if st != S::StartRecord {
                row.push(std::mem::take(&mut cell));
            }
            rows.push(std::mem::take(&mut row));
            st = S::StartRecord;
            continue;
        }
        match st {
            S::StartRecord | S::StartField => match c {
                '"' => st = S::InQuoted,
                ',' => {
                    row.push(String::new());
                    st = S::StartField;
                }
                _ => {
                    cell.push(c);
                    st = S::InField;
                }
            },
            S::InField => {
                if c == ',' {
                    row.push(std::mem::take(&mut cell));
                    st = S::StartField;
                } else {
                    cell.push(c);
                }
            }
            S::InQuoted => {
                if c == '"' {
                    st = S::QuoteInQuoted;
                } else {
                    cell.push(c);
                }
            }
            S::QuoteInQuoted => match c {
                '"' => {
                    cell.push('"');
                    st = S::InQuoted;
                }
                ',' => {
                    row.push(std::mem::take(&mut cell));
                    st = S::StartField;
                }
                _ => {
                    cell.push(c);
                    st = S::InField;
                }
            },
        }
    }
    if st != S::StartRecord {
        row.push(cell);
        rows.push(row);
    }
    rows
}

/// UTF-8（BOM付きでも）か Shift_JIS（CP932）として読む
pub fn decode_csv(data: &[u8]) -> Option<String> {
    let body = data.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(data);
    if let Ok(s) = std::str::from_utf8(body) {
        return Some(s.to_string());
    }
    let (s, _, bad) = encoding_rs::SHIFT_JIS.decode(data);
    (!bad).then(|| s.into_owned())
}

// ----------------------------------------------------------------------
// ファイル
// ----------------------------------------------------------------------
/// 文字のファイルの改行（Windows では CRLF。前の版の text モードと同じ）
pub fn newlines(s: &str) -> String {
    if cfg!(windows) { s.replace('\n', "\r\n") } else { s.to_string() }
}

/// 一時ファイルに書いてから名前を替える
pub fn write_replace(target: &Path, tmp: &Path, data: &[u8]) -> io::Result<()> {
    std::fs::write(tmp, data).and_then(|_| std::fs::rename(tmp, target)).inspect_err(|_| {
        let _ = std::fs::remove_file(tmp);
    })
}

/// `exc.strerror`
pub fn strerror(e: &io::Error) -> String {
    let s = e.to_string();
    match s.rfind(" (os error ") {
        Some(i) => s[..i].trim_end().to_string(),
        None => s,
    }
}
/// `str(exc)`
pub fn oserror(e: &io::Error, path: &Path) -> String {
    match e.raw_os_error() {
        Some(n) => format!("[{} {n}] {}: '{}'", if cfg!(windows) { "WinError" } else { "Errno" }, strerror(e), path.display()),
        None => e.to_string(),
    }
}

// ----------------------------------------------------------------------
// パス
// ----------------------------------------------------------------------
/// 区切りをそろえ、余分な区切り・末尾の区切りを除く（`str(Path(x))`）
pub fn path(text: &str) -> PathBuf {
    let p: PathBuf = Path::new(text).components().collect();
    if p.as_os_str().is_empty() { PathBuf::from(".") } else { p }
}

/// 比べるための形（`normcase(normpath(x))`）
pub fn norm(p: &Path) -> String {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::CurDir => {}
            Component::ParentDir => {
                if matches!(out.components().next_back(), Some(Component::Normal(_))) {
                    out.pop();
                } else if !matches!(out.components().next_back(), Some(Component::RootDir | Component::Prefix(_))) {
                    out.push("..");
                }
            }
            c => out.push(c),
        }
    }
    let s = out.to_string_lossy().into_owned();
    let s = if s.is_empty() { ".".to_string() } else { s };
    if cfg!(windows) { s.to_lowercase().replace('/', "\\") } else { s }
}

pub fn home() -> PathBuf {
    let name = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    std::env::var_os(name).map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."))
}

pub fn env(name: &str) -> String {
    std::env::var(name).map(|v| strip(&v).to_string()).unwrap_or_default()
}

/// `~` と `%NAME%`（Windows）・`$NAME`・`${NAME}` を展開する。無い名前はそのまま
pub fn expand(text: &str) -> String {
    let mut s = text.to_string();
    if s == "~" || s.starts_with("~/") || s.starts_with("~\\") {
        s = home().to_string_lossy().into_owned() + &s[1..];
    }
    let mut out = String::new();
    let mut rest = s.as_str();
    while let Some(c) = rest.chars().next() {
        let tail = &rest[c.len_utf8()..];
        let close = match c {
            '%' if cfg!(windows) => tail.find('%').map(|i| (&tail[..i], &tail[i + 1..])),
            '$' if tail.starts_with('{') => tail.find('}').map(|i| (&tail[1..i], &tail[i + 1..])),
            '$' => {
                let n = tail.find(|c: char| !(c.is_ascii_alphanumeric() || c == '_')).unwrap_or(tail.len());
                Some((&tail[..n], &tail[n..]))
            }
            _ => None,
        };
        if let Some((name, after)) = close {
            if let (false, Ok(v)) = (name.is_empty(), std::env::var(name)) {
                out.push_str(&v);
                rest = after;
                continue;
            }
        }
        out.push(c);
        rest = tail;
    }
    out
}

pub fn random_hex(bytes: usize) -> String {
    let mut b = vec![0u8; bytes];
    let _ = getrandom::getrandom(&mut b);
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// エポック秒
pub fn epoch() -> f64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

/// ファイル名に使えない文字を `_` に
pub fn safe_name(s: &str) -> String {
    s.chars().map(|c| if "\\/:*?\"<>|".contains(c) { '_' } else { c }).collect()
}
