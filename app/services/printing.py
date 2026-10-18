"""印刷用の紙（HTML）を組み立てる ── ここは文字を作るだけ（ファイルも窓も触らない）

標準ライブラリだけで、日本語・罫線・用紙の向き・改ページを思いどおりに印刷するため、
紙は HTML で作り、Windows の印刷プレビュー（既定のブラウザー＝Edge の印刷の窓）で
印刷する。ブラウザーは**印刷の窓としてだけ**使う（通信もサーバーも無い。開くのは手元のファイル）。

    一覧            … 主な列だけの表（1行1件）
    詳細30項目      … 1件ずつ、フォーム ALoad と同じまとまりで（1件が2ページに割れないように）
    シートと同じ表  … 全部の列。横に入りきらないので列を区切り、ロットNO と日時をどの区切りにも出す

値はすべて HTML の特殊文字を伏せてから入れる（担当者名などに < や & があっても崩れない）。

【紙の端から 5mm 以上内側】（VER2.1.1。ViVio-Hellon/coil-packing-tools の
`modules/packing_material_calculation/coil_tool/printing.py` と同じ決まり）
プリンターは紙の縁から約4mmには刷れない。ブラウザーの印刷プレビューは紙の端まで描くので、
画面で収まって見えても紙では欠ける。そこで文字・罫線はすべて紙の端から `MARGIN_MM`（6mm。
`SAFE_MARGIN_MM` = 5mm より小さくしない）以上内側に置く。

その距離は `@page` の余白ではなく **紙の中（`.paper` の内側の余白）** で取る。`@page` の余白は
印刷の窓の「余白」で上書きされ、「なし」を選ぶと中身が紙の端まで出てしまうため
（VER2.1.0 はこれで紙からはみ出した）。`@page` を 0 にしておけば、余白が「既定」でも「なし」でも
同じ位置に刷れる。紙を2枚以上にまたぐときも、次の紙で同じだけ空ける（`box-decoration-break: clone`）。

もう1つ、**表を紙の幅より広くしない。** VER2.1.0 は全部の列の表で値を折り返さなかったので、
長い値があると表が紙より広くなり、右が切れた。いまは紙の幅に収め、入りきらない値だけ折り返す
（ロットNO・日時は折り返さない）。倍率は 100%（実際のサイズ）のままで刷れる。
"""
from __future__ import annotations

import html
from datetime import datetime
from typing import Optional, Sequence

#: シートと同じ表を区切るとき、1枚に入れる列の数（A4 横）。ロットNO・日時の列は別に足す
COLUMNS_PER_PAGE = 11

#: 紙の端から中身まで、最低これだけ空ける（プリンターは縁の約4mmに刷れない）
SAFE_MARGIN_MM = 5.0
#: 実際に空ける距離（coil-packing-tools の既定と同じ）
MARGIN_MM = 6.0
#: 紙の寸法（短い辺, 長い辺）
PAPER_MM = {"A4": (210.0, 297.0)}

CSS = """
@page { size: A4 %(orientation)s; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font-family: "Yu Gothic UI", "Meiryo UI", "Meiryo", sans-serif; color: #000; font-size: 9pt; }
.paper { padding: %(margin)smm; box-decoration-break: clone; -webkit-box-decoration-break: clone; }
.bar { background: #153247; color: #fff; padding: 8px 14px; gap: 12px; align-items: center; font-size: 10.5pt; }
.bar button { font: inherit; font-weight: bold; padding: 4px 18px; cursor: pointer; }
.hint { max-width: %(width)smm; margin: 8px auto; color: #374151; font-size: 9.5pt; }
h1 { font-size: 13pt; margin: 0 0 2px; }
.sub { color: #333; margin: 0 0 8px; }
h2 { font-size: 10.5pt; margin: 10px 0 4px; break-after: avoid; }
table { border-collapse: collapse; width: 100%%; max-width: 100%%; }
th, td { border: 0.6pt solid #555; padding: 2px 3px; text-align: left; vertical-align: top; word-break: normal; }
/* 値は「入りきらないときだけ」折り返す（短いコードを途中で割らない）。見出しはどこで折り返してもよい */
td { overflow-wrap: break-word; }
th { background: #e8eef2; font-weight: bold; font-size: 7.5pt; overflow-wrap: anywhere; }
td.num { text-align: right; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
td.key { white-space: nowrap; overflow-wrap: normal; }
.mono { font-family: "BIZ UDGothic", "MS Gothic", monospace; }
.parent td { font-weight: bold; background: #f2f6f9; }
.block-start td { border-top: 1.4pt solid #000; }
.card { border: 0.8pt solid #333; padding: 6px 8px; margin: 0 0 8px; break-inside: avoid; }
.card h3 { font-size: 10pt; margin: 0 0 4px; overflow-wrap: anywhere; }
.grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0; }
.grid div { border: 0.4pt solid #999; padding: 1px 4px; min-height: 2.2em; min-width: 0; }
.grid span { display: block; font-size: 7pt; color: #333; }
.grid b { display: block; font-family: "BIZ UDGothic", "MS Gothic", monospace; font-weight: normal; font-size: 9pt;
          overflow-wrap: anywhere; }
.group { font-size: 7.5pt; color: #333; margin: 4px 0 1px; }
.chunk td { font-size: 7.5pt; }
.chunk th { font-size: 6.8pt; }
.chunk { break-before: page; }
.chunk:first-of-type { break-before: auto; }
.kv { display: grid; grid-template-columns: 9em minmax(0, 1fr); gap: 1px 10px; }
.kv dt { color: #333; } .kv dd { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.box { border: 0.6pt solid #555; min-height: 2.4em; padding: 3px 6px; white-space: pre-wrap; overflow-wrap: anywhere; }
.note { color: #333; font-size: 8pt; margin-top: 8px; }
ol { padding-left: 1.6em; margin: 0; } li { overflow-wrap: anywhere; }
/* 画面では紙と同じ幅で見せる（折り返しが紙と同じになる） */
@media screen {
  body { background: #e5e7eb; }
  .bar { display: flex; position: sticky; top: 0; z-index: 1; }
  .paper { width: %(width)smm; min-height: %(height)smm; margin: 0 auto 16px; background: #fff;
           box-shadow: 0 1px 4px rgba(0,0,0,.3); }
}
/* 紙には出さない（coil-packing-tools 0.2.11 と同じく !important。後ろの規則に負けて刷られないように） */
@media print { .bar, .hint { display: none !important; } }
"""

# 念のための縮め（coil-packing-tools の「縮めて1枚に収める」と同じ考え方）。
# 表が紙の幅より広くなったときだけ、その表を紙の幅まで縮める。ふだんは何もしない。
# 刷れる幅は**紙の寸法から**出す（画面の幅で測ると、印刷のときの幅とずれる）
FIT_WIDTH = """
<script>
(function () {
  var room = %(room_mm)s * 96 / 25.4;   // 刷れる幅(px)。紙の幅 − 両側の余白 − 控え 2mm
  function fit() {
    document.querySelectorAll(".paper table").forEach(function (t) {
      t.style.zoom = "";
      for (var i = 0; i < 3; i++) {     // 縮めると折り返しが変わるので測り直す
        var z = parseFloat(t.style.zoom || "1");
        var wide = t.getBoundingClientRect().width;
        if (wide <= room) break;
        t.style.zoom = String(z * room / wide);
      }
    });
  }
  fit();
  window.addEventListener("load", fit);
  window.addEventListener("beforeprint", fit);
}());
</script>
"""

AUTO_PRINT = """
<script>
window.addEventListener("load", function () { setTimeout(function () { window.print(); }, 400); });
</script>
"""

HINT = ("<p class='hint'>印刷の窓が出ないときは <b>Ctrl+P</b>。余白は「既定」「なし」のどちらでも同じ位置に刷れます"
        "（紙の端から5mm以上内側）。<b>倍率は100%（実際のサイズ）</b>のままにしてください。"
        "網掛けも刷るときは「背景のグラフィック」に印を付けてください。</p>")


def paper_mm(landscape: bool) -> tuple[float, float]:
    """紙の幅と高さ（mm）。"""
    short, long = PAPER_MM["A4"]
    return (long, short) if landscape else (short, long)


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def page(title: str, subtitle: str, body: str, *, landscape: bool = True,
         printed_at: Optional[datetime] = None, auto_print: bool = True,
         margin_mm: float = MARGIN_MM) -> str:
    """印刷の紙1つ。上の帯と案内（画面だけ。紙には出ない）に［印刷する］。"""
    if margin_mm < SAFE_MARGIN_MM:
        raise ValueError(f"紙の端から {SAFE_MARGIN_MM:g}mm 以上空けてください"
                         f"（プリンターは縁の約4mmに刷れません）: {margin_mm}mm")
    printed_at = printed_at or datetime.now()
    width, height = paper_mm(landscape)
    css = CSS % {"orientation": "landscape" if landscape else "portrait", "margin": f"{margin_mm:g}",
                 "width": f"{width:g}", "height": f"{height:g}"}
    return (
        "<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
        f"<title>{esc(title)}</title><style>{css}</style></head><body>"
        "<div class='bar'><button onclick='window.print()'>印刷する</button>"
        "<span>押すと印刷の窓が開きます（Ctrl+P と同じ）。印刷が済んだら、この窓は閉じてかまいません。</span></div>"
        f"{HINT}"
        f"<div class='paper'><h1>{esc(title)}</h1>"
        f"<p class='sub'>{esc(subtitle)}　印刷 {printed_at:%Y/%m/%d %H:%M}</p>{body}</div>"
        f"{FIT_WIDTH % {'room_mm': f'{width - 2 * margin_mm - 2:g}'}}{AUTO_PRINT if auto_print else ''}</body></html>")


def table(headers: Sequence[str], rows: Sequence[Sequence[object]], *,
          numeric: Optional[set] = None, row_classes: Optional[Sequence[str]] = None,
          nowrap: Optional[set] = None) -> str:
    """表。`nowrap` の列（ロットNO・日時など）は折り返さない。"""
    numeric = numeric or set()
    nowrap = nowrap or set()
    head = "".join(f"<th{' class=key' if j in nowrap else ''}>{esc(h)}</th>" for j, h in enumerate(headers))
    lines = []
    for i, row in enumerate(rows):
        cls = f" class='{row_classes[i]}'" if row_classes and row_classes[i] else ""
        cells = "".join(f"<td class='{'num ' if j in numeric else ''}{'key ' if j in nowrap else ''}mono'>"
                        f"{esc(v)}</td>" for j, v in enumerate(row))
        lines.append(f"<tr{cls}>{cells}</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(lines)}</tbody></table>"


def header_titles(header: dict) -> list[str]:
    """2段の見出しを「上の段 / 項目名 [列]」の1段にする。"""
    tops: list[str] = []
    for cell in header["top"]:
        tops.extend([cell["text"]] * max(1, int(cell.get("span", 1) or 1)))
    out = []
    for i, name in enumerate(header["names"]):
        top = tops[i] if i < len(tops) else ""
        text = f"{top} / {name}" if top and top != name else str(name)
        out.append(f"{text} [{header['letters'][i]}]")
    return out


def split_table(header: dict, rows: Sequence[Sequence[object]], *, keep: Sequence[int],
                per_page: int = COLUMNS_PER_PAGE, row_classes: Optional[Sequence[str]] = None) -> str:
    """全部の列を、横に入りきる数ずつ区切って並べる。`keep` の列（ロットNO・日時など）はどの区切りにも出す。"""
    titles = header_titles(header)
    others = [i for i in range(len(titles)) if i not in keep]
    parts = []
    total = max(1, (len(others) + per_page - 1) // per_page)
    for n in range(total):
        cols = list(keep) + others[n * per_page:(n + 1) * per_page]
        first, last = header["letters"][cols[len(keep)]] if len(cols) > len(keep) else "", \
            header["letters"][cols[-1]]
        parts.append(
            f"<section class='chunk'><h2>{n + 1} / {total}　（{esc(first)} 〜 {esc(last)} 列）</h2>"
            + table([titles[c] for c in cols], [[r[c] if c < len(r) else "" for c in cols] for r in rows],
                    row_classes=row_classes, nowrap=set(range(len(keep))))
            + "</section>")
    return "".join(parts)


def detail_card(row: dict, *, title: str) -> str:
    """詳細30項目を1件ぶん（フォーム ALoad のまとまりごと）。"""
    groups = []
    for group in row["detail"]:
        cells = "".join(f"<div><span>{esc(f['label'])}</span><b>{esc(f['value']) or '—'}</b></div>"
                        for f in group["fields"])
        groups.append(f"<div class='group'>{esc(group['group'])}</div><div class='grid'>{cells}</div>")
    pack = f"・ロットの{row['pack']}/{row['packs']}行目" if row.get("packs", 1) > 1 else ""
    where = f"{row['date']} {row['time']}{pack}・{row['file']} の {row['row']} 行目"
    return f"<div class='card'><h3>{esc(title)}　<span class='mono'>{esc(where)}</span></h3>{''.join(groups)}</div>"


def why_sheet(sheet: dict) -> str:
    """なぜなぜシート（記録から言えること・経過・人が書いたこと）。"""
    def kv(items: list) -> str:
        return "<dl class='kv'>" + "".join(f"<dt>{esc(i['label'])}</dt><dd>{esc(i['value'])}</dd>"
                                           for i in items) + "</dl>"
    a = sheet["analysis"]
    whys = "".join(f"<h2>なぜ{i + 1}</h2><div class='box'>{esc(w)}</div>" for i, w in enumerate(a["whys"]))
    steps = "".join(f"<li class='mono'>{'<b>' if s['is_target'] else ''}{esc(s['text'])}"
                    f"{'</b>' if s['is_target'] else ''}</li>" for s in sheet["steps"])
    return (f"<h2>起きたこと</h2>{kv(sheet['facts'])}"
            f"<h2>直接の原因</h2>{kv(sheet['cause'] or [{'label': '記録', 'value': '例外はありません'}])}"
            f"<h2>そのときの状態</h2>{kv(sheet['state'])}"
            f"<h2>それまでの経過</h2><ol>{steps}</ol>"
            f"{whys}<h2>対策</h2><div class='box'>{esc(a['measure'])}</div>"
            f"<p class='note'>状態: {esc(a['status_label'])}　書いた人: {esc(a['by'])}"
            f"　書いた日時: {esc(a['at'].replace('T', ' '))}</p>")
