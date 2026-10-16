// 行の一覧 ＋ 詳細30項目 ＋ シートと同じ表（107列）
// 「キャンセル一覧」（VBA の格納シート）と「理由付き登録」（Q16 で足した別の一覧）が同じ形で使う。
// どの行を一覧に入れるかはサーバー（app/services/cancels.py）が決める。ここは並べるだけ。
import { api } from "./api.js";
import { $, el } from "./ui.js";

const NUMERIC = /^-?\d+(\.\d+)?$/;

// シートと同じ2段の見出しの表
export function renderSheetTable(table, header, rows, rowClass) {
  table.replaceChildren();
  const thead = el("thead");
  const top = el("tr");
  for (const cell of header.top) top.append(el("th", { colspan: cell.span > 1 ? cell.span : null, text: cell.text }));
  const names = el("tr");
  header.names.forEach((name, i) => {
    names.append(el("th", {}, name, el("span", { class: "letter", text: header.letters[i] })));
  });
  thead.append(top, names);
  const tbody = el("tbody");
  for (const row of rows) {
    const tr = el("tr", { class: rowClass ? rowClass(row) : null, title: row.file ? `${row.file} の ${row.row} 行目（シート ${row.sheet}）` : null });
    for (const value of row.values) tr.append(el("td", { class: NUMERIC.test(value) ? "num" : null, text: value }));
    tbody.append(tr);
  }
  table.append(thead, tbody);
}

function fieldOf(row, label) {
  for (const g of row.detail) for (const f of g.fields) if (f.label === label) return f.value;
  return "";
}

function normalize(input, toNarrowAlnum) {
  const value = toNarrowAlnum(input.value);
  if (value !== input.value) input.value = value;
  return value;
}

/*
  cfg:
    prefix   … 画面の部品の id の頭（"cancel" / "reason"）
    path     … 読む API
    name     … 一覧の呼び名（「キャンセル一覧」）
    noneText … 0件のときの文（月の名前を受け取る）
    columns  … 一覧の列 [{ head, value(row) }]
    pickText … 何も選んでいないときの文
    monthLabel() … いま取り込んでいる月の名前
*/
export function makeRowList(cfg, toNarrowAlnum) {
  const id = (name) => $(`${cfg.prefix}-${name}`);
  let data = null;
  let selected = -1;

  function renderDetail(row) {
    const body = id("detail-body");
    body.replaceChildren();
    id("detail-where").textContent = row ? `${row.date} ${row.time}・${row.file} の ${row.row} 行目` : "";
    if (!row) {
      body.append(el("p", { class: "muted", text: cfg.pickText }));
      return;
    }
    for (const group of row.detail) {
      const grid = el("div", { class: "detail-grid" });
      for (const f of group.fields) {
        grid.append(el("div", { title: `${f.control}（元の ${f.letter} 列）` }, el("span", { text: f.label }), el("b", { text: f.value })));
      }
      body.append(el("section", { class: "detail-group" }, el("h3", { text: group.group }), grid));
    }
  }

  function select(index, { setInput = false } = {}) {
    selected = index;
    for (const tr of id("list").querySelectorAll("tbody tr")) {
      tr.setAttribute("aria-selected", Number(tr.dataset.index) === index ? "true" : "false");
    }
    const row = index >= 0 && data ? data.rows[index] : null;
    id("detail-missing").hidden = true;
    if (setInput && row) id("lot").value = row.lot;
    renderDetail(row);
  }

  function render() {
    const c = data;
    const badge = id("badge");
    badge.hidden = !(c && c.loaded);
    badge.textContent = c && c.loaded ? String(c.count) : "";
    const has = c && c.loaded && c.count > 0;
    id("main").hidden = !has;
    id("full").hidden = !has;
    id("empty").hidden = has;
    id("count").textContent = c && c.loaded ? `${c.count}件` : "";
    if (!c || !c.loaded) {
      id("empty").textContent = "まだ取り込んでいません。「取込」で年月を指定してください。";
      return;
    }
    if (!has) {
      id("empty").textContent = cfg.noneText(cfg.monthLabel());
      return;
    }
    id("lots").replaceChildren(...c.lots.map((lot) => el("option", { value: lot })));
    const thead = id("list").querySelector("thead tr");
    thead.replaceChildren(...cfg.columns.map((col) => el("th", { text: col.head })));
    const tbody = id("list").querySelector("tbody");
    tbody.replaceChildren();
    for (const row of c.rows) {
      const tr = el("tr", { "data-index": row.index, tabindex: "0", "aria-selected": "false", title: `${row.file} の ${row.row} 行目` },
        ...cfg.columns.map((col) => el("td", { text: col.value(row, (label) => fieldOf(row, label)) })));
      tr.addEventListener("click", () => select(row.index, { setInput: true }));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(row.index, { setInput: true }); } });
      tbody.append(tr);
    }
    renderSheetTable(id("table"), c.header, c.rows);
    if (selected >= c.count) selected = -1;
    select(selected);
  }

  const input = id("lot");
  input.addEventListener("input", (e) => {
    if (e.isComposing) return;
    normalize(input, toNarrowAlnum);
    if (!data || !data.rows) return;
    const hit = data.rows.find((r) => r.lot === input.value);
    if (hit) select(hit.index);
  });
  input.addEventListener("compositionend", () => normalize(input, toNarrowAlnum));
  input.addEventListener("change", () => {
    const value = normalize(input, toNarrowAlnum);
    if (!value || !data || !data.rows) return;
    const hit = data.rows.find((r) => r.lot === value);
    if (hit) { select(hit.index); return; }
    select(-1);
    id("detail-missing").hidden = false;
    id("detail-missing").textContent = `${value} は${cfg.name}にありません。ロット履歴で探せます。`;
  });

  return {
    async load() { data = await api("GET", cfg.path); render(); },
  };
}
