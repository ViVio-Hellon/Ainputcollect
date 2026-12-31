//! 印刷用の紙（HTML）を組み立てる ── ここは文字を作るだけ。
//!
//! 既定のブラウザー（Edge）は**印刷の窓としてだけ**使う（通信もサーバーも無い。開くのは手元のファイル）。
//! - 文字・罫線は紙の端から 6mm 内側に置く（プリンターは縁の約4mmに刷れない）。`@page` の余白ではなく
//!   紙の中の余白で取る（印刷の窓で余白「なし」を選んでもはみ出さない）
//! - 表を紙の幅より広くしない。倍率は 100% のまま
use crate::cancels::Row;
use crate::headers::Header;
use serde_json::Value;

/// シートと同じ表を区切るとき、1枚に入れる列の数（A4 横）
const COLUMNS_PER_PAGE: usize = 11;
const MARGIN_MM: u32 = 6;
const CSS: &str = include_str!("../assets/print.css");
const FIT_WIDTH: &str = include_str!("../assets/fit_width.html");
const AUTO_PRINT: &str = include_str!("../assets/auto_print.html");
const HINT: &str = include_str!("../assets/hint.html");

pub fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;").replace('\'', "&#x27;")
}

/// 印刷の紙1つ。上の帯と案内は画面だけ（紙には出ない）
pub fn page(title: &str, subtitle: &str, body: &str, landscape: bool) -> String {
    let (orientation, width, height) = if landscape { ("landscape", 297, 210) } else { ("portrait", 210, 297) };
    let css = CSS.replace("{{orientation}}", orientation).replace("{{margin}}", &MARGIN_MM.to_string())
        .replace("{{width}}", &width.to_string()).replace("{{height}}", &height.to_string());
    let fit = FIT_WIDTH.replace("{{room_mm}}", &(width - 2 * MARGIN_MM - 2).to_string());
    let (t, sub) = (esc(title), esc(subtitle));
    let at = chrono::Local::now().format("%Y/%m/%d %H:%M");
    format!("<!doctype html><html lang='ja'><head><meta charset='utf-8'><title>{t}</title><style>{css}</style></head><body>\
             <div class='bar'><button onclick='window.print()'>印刷する</button>\
             <span>押すと印刷の窓が開きます（Ctrl+P と同じ）。印刷が済んだら、この窓は閉じてかまいません。</span></div>{HINT}\
             <div class='paper'><h1>{t}</h1><p class='sub'>{sub}　印刷 {at}</p>{body}</div>{fit}{AUTO_PRINT}</body></html>")
}

/// 表。`nowrap` の列（ロットNO・日時など）は折り返さない
pub fn table<S: AsRef<str>>(headers: &[S], rows: &[Vec<String>], numeric: &[usize], nowrap: &[usize], classes: &[String]) -> String {
    let mut out = String::from("<table><thead><tr>");
    for (j, h) in headers.iter().enumerate() {
        out += &format!("<th{}>{}</th>", if nowrap.contains(&j) { " class=key" } else { "" }, esc(h.as_ref()));
    }
    out += "</tr></thead><tbody>";
    for (i, row) in rows.iter().enumerate() {
        match classes.get(i).filter(|c| !c.is_empty()) {
            Some(c) => out += &format!("<tr class='{c}'>"),
            None => out += "<tr>",
        }
        for (j, v) in row.iter().enumerate() {
            let (n, k) = (if numeric.contains(&j) { "num " } else { "" }, if nowrap.contains(&j) { "key " } else { "" });
            out += &format!("<td class='{n}{k}mono'>{}</td>", esc(v));
        }
        out += "</tr>";
    }
    out + "</tbody></table>"
}

/// 2段の見出しを「上の段 / 項目名 [列]」の1段にする
fn header_titles(h: &Header) -> Vec<String> {
    let tops: Vec<&str> = h.top.iter().flat_map(|(t, n)| std::iter::repeat_n(t.as_str(), *n)).collect();
    h.names.iter().enumerate().map(|(i, name)| {
        let top = tops.get(i).copied().unwrap_or("");
        let text = if !top.is_empty() && top != name { format!("{top} / {name}") } else { name.clone() };
        format!("{text} [{}]", h.letters[i])
    }).collect()
}

/// 全部の列を、横に入りきる数ずつ区切って並べる。`keep` の列はどの区切りにも出す
pub fn split_table(h: &Header, rows: &[&Vec<String>], keep: &[usize], classes: &[String]) -> String {
    let titles = header_titles(h);
    let others: Vec<usize> = (0..titles.len()).filter(|i| !keep.contains(i)).collect();
    let chunks: Vec<&[usize]> = others.chunks(COLUMNS_PER_PAGE).collect();
    let nowrap: Vec<usize> = (0..keep.len()).collect();
    chunks.iter().enumerate().map(|(n, part)| {
        let cols: Vec<usize> = keep.iter().chain(part.iter()).copied().collect();
        let lines: Vec<Vec<String>> = rows.iter().map(|r| cols.iter().map(|c| r.get(*c).cloned().unwrap_or_default()).collect()).collect();
        format!("<section class='chunk'><h2>{} / {}　（{} 〜 {} 列）</h2>{}</section>", n + 1, chunks.len(),
                esc(&h.letters[part[0]]), esc(&h.letters[part[part.len() - 1]]),
                table(&cols.iter().map(|c| &titles[*c]).collect::<Vec<_>>(), &lines, &[], &nowrap, classes))
    }).collect()
}

/// 詳細30項目を1件ぶん（フォーム ALoad のまとまりごと）
pub fn detail_card(r: &Row, title: &str) -> String {
    let pack = if r.packs > 1 { format!("・ロットの{}/{}行目", r.pack, r.packs) } else { String::new() };
    let place = format!("{} {}{pack}・{} の {} 行目", r.date(), r.time(), r.file, r.row_no);
    let mut out = format!("<div class='card'><h3>{}　<span class='mono'>{}</span></h3>", esc(title), esc(&place));
    for g in r.detail.as_array().into_iter().flatten() {
        out += &format!("<div class='group'>{}</div><div class='grid'>", esc(s(&g["group"])));
        for f in g["fields"].as_array().into_iter().flatten() {
            let v = esc(s(&f["value"]));
            out += &format!("<div><span>{}</span><b>{}</b></div>", esc(s(&f["label"])), if v.is_empty() { "—" } else { &v });
        }
        out += "</div>";
    }
    out + "</div>"
}

fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn list(v: &Value) -> &[Value] {
    v.as_array().map(Vec::as_slice).unwrap_or(&[])
}

/// なぜなぜシート（記録から言えること・経過・人が書いたこと）
pub fn why_sheet(sheet: &Value) -> String {
    let kv = |items: &Value| -> String {
        let body: String = list(items).iter().map(|i| format!("<dt>{}</dt><dd>{}</dd>", esc(s(&i["label"])), esc(s(&i["value"])))).collect();
        format!("<dl class='kv'>{body}</dl>")
    };
    let a = &sheet["analysis"];
    let whys: String = list(&a["whys"]).iter().enumerate()
        .map(|(i, w)| format!("<h2>なぜ{}</h2><div class='box'>{}</div>", i + 1, esc(s(w)))).collect();
    let steps: String = list(&sheet["steps"]).iter().map(|x| {
        let (b, e) = if x["is_target"] == true { ("<b>", "</b>") } else { ("", "") };
        format!("<li class='mono'>{b}{}{e}</li>", esc(s(&x["text"])))
    }).collect();
    let none = serde_json::json!([{"label": "記録", "value": "例外はありません"}]);
    let cause = if list(&sheet["cause"]).is_empty() { &none } else { &sheet["cause"] };
    format!("<h2>起きたこと</h2>{}<h2>直接の原因</h2>{}<h2>そのときの状態</h2>{}<h2>それまでの経過</h2><ol>{steps}</ol>\
             {whys}<h2>対策</h2><div class='box'>{}</div>\
             <p class='note'>状態: {}　書いた人: {}　書いた日時: {}</p>",
            kv(&sheet["facts"]), kv(cause), kv(&sheet["state"]), esc(s(&a["measure"])), esc(s(&a["status_label"])),
            esc(s(&a["by"])), esc(&s(&a["at"]).replace('T', " ")))
}
