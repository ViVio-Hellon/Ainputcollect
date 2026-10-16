"""印刷用の紙（HTML）を組み立てる ── ここは文字を作るだけ（ファイルも窓も触らない）

標準ライブラリだけで、日本語・罫線・用紙の向き・改ページを思いどおりに印刷するため、
紙は HTML で作り、Windows の印刷プレビュー（既定のブラウザー＝Edge の印刷の窓）で
印刷する。ブラウザーは**印刷の窓としてだけ**使う（通信もサーバーも無い。開くのは手元のファイル）。

    一覧            … 主な列だけの表（1行1件）
    詳細30項目      … 1件ずつ、フォーム ALoad と同じまとまりで（1件が2ページに割れないように）
    シートと同じ表  … 全部の列。横に入りきらないので列を区切り、ロットNO と日時をどの区切りにも出す

値はすべて HTML の特殊文字を伏せてから入れる（担当者名などに < や & があっても崩れない）。
"""
from __future__ import annotations

import html
from datetime import datetime
from typing import Optional, Sequence

#: シートと同じ表を区切るとき、1枚に入れる列の数（A4 横・8pt）
COLUMNS_PER_PAGE = 12

CSS = """
@page { size: A4 %(orientation)s; margin: 10mm 9mm 12mm; }
* { box-sizing: border-box; }
body { margin: 0; font-family: "Yu Gothic UI", "Meiryo UI", "Meiryo", sans-serif; color: #000; font-size: 9pt; }
.bar { position: sticky; top: 0; background: #153247; color: #fff; padding: 8px 14px; display: flex; gap: 12px;
       align-items: center; font-size: 10.5pt; }
.bar button { font: inherit; padding: 4px 16px; cursor: pointer; }
.paper { padding: 10px 14px; }
h1 { font-size: 13pt; margin: 0 0 2px; }
.sub { color: #333; margin: 0 0 8px; }
h2 { font-size: 10.5pt; margin: 10px 0 4px; break-after: avoid; }
table { border-collapse: collapse; width: 100%%; }
th, td { border: 0.6pt solid #555; padding: 2px 4px; text-align: left; vertical-align: top; word-break: break-all; }
th { background: #e8eef2; font-weight: bold; font-size: 8pt; }
td.num { text-align: right; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
td.key, th.key { white-space: nowrap; word-break: keep-all; }
.mono { font-family: "BIZ UDGothic", "MS Gothic", monospace; }
.parent td { font-weight: bold; background: #f2f6f9; }
.block-start td { border-top: 1.4pt solid #000; }
.card { border: 0.8pt solid #333; padding: 6px 8px; margin: 0 0 8px; break-inside: avoid; }
.card h3 { font-size: 10pt; margin: 0 0 4px; }
.grid { display: grid; grid-template-columns: repeat(6, 1fr); gap: 0; }
.grid div { border: 0.4pt solid #999; padding: 1px 4px; min-height: 2.2em; }
.grid span { display: block; font-size: 7pt; color: #333; }
.grid b { display: block; font-family: "BIZ UDGothic", "MS Gothic", monospace; font-weight: normal; font-size: 9pt; }
.group { font-size: 7.5pt; color: #333; margin: 4px 0 1px; }
.chunk td { white-space: nowrap; font-size: 7.5pt; }
.chunk th { font-size: 7pt; }
.chunk { break-before: page; }
.chunk:first-of-type { break-before: auto; }
.kv { display: grid; grid-template-columns: 9em 1fr; gap: 1px 10px; }
.kv dt { color: #333; } .kv dd { margin: 0; white-space: pre-wrap; }
.box { border: 0.6pt solid #555; min-height: 2.4em; padding: 3px 6px; white-space: pre-wrap; }
.note { color: #333; font-size: 8pt; margin-top: 8px; }
@media print { .bar { display: none; } .paper { padding: 0; } }
"""

AUTO_PRINT = """
<script>
window.addEventListener("load", function () { setTimeout(function () { window.print(); }, 400); });
</script>
"""


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def page(title: str, subtitle: str, body: str, *, landscape: bool = True,
         printed_at: Optional[datetime] = None, auto_print: bool = True) -> str:
    """印刷の紙1つ。上の帯（画面だけ。印刷には出ない）に［印刷］ボタン。"""
    printed_at = printed_at or datetime.now()
    css = CSS % {"orientation": "landscape" if landscape else "portrait"}
    return (
        "<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
        f"<title>{esc(title)}</title><style>{css}</style></head><body>"
        "<div class='bar'><b>印刷</b><span>印刷の窓が出ないときは Ctrl+P を押してください。"
        "印刷が済んだら、この窓は閉じてかまいません。</span>"
        "<button onclick='window.print()'>印刷する</button></div>"
        f"<div class='paper'><h1>{esc(title)}</h1>"
        f"<p class='sub'>{esc(subtitle)}　印刷 {printed_at:%Y/%m/%d %H:%M}</p>{body}</div>"
        f"{AUTO_PRINT if auto_print else ''}</body></html>")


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
    where = f"{row['date']} {row['time']}・{row['file']} の {row['row']} 行目"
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
