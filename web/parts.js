// 窓の部品 ── 表・列の多い表・詳細30項目・カレンダー・小窓・知らせ
import * as D from "./dates.js";

/** 要素を作る。el("div.card", {text, on:{click}}, 子…) */
export function el(spec, props = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const node = document.createElement(tag || "div");
  if (classes.length) node.className = classes.join(" ");
  for (const [k, v] of Object.entries(props)) {
    if (k === "text") node.textContent = v;
    else if (k === "on") for (const [name, f] of Object.entries(v)) node.addEventListener(name, f);
    else if (k === "style") node.style.cssText = v;
    else node[k] = v;
  }
  node.append(...children.flat(Infinity).filter((c) => c != null));
  return node;
}
/** 文字の札（空なら場所を取らない） */
export const label = (text = "", cls = "") => el(`span.t${cls ? `.${cls}` : ""}`, { text });
export const button = (text, click, cls = "") => el(`button${cls ? `.${cls}` : ""}`, { type: "button", text, on: { click } });
export const entry = (cls = "", props = {}) => el(`input${cls ? `.${cls}` : ""}`, { type: "text", spellcheck: false, autocomplete: "off", ...props });
export const show = (node, on) => { node.hidden = !on; };
export const enable = (nodes, on) => nodes.forEach((n) => { n.disabled = !on; });
/** 選ぶだけの一覧。values は文字の並び（続いた空白は1つに縮められるので、縮まない空白にする） */
export function fillSelect(select, values, index = 0) {
  select.replaceChildren(...values.map((v) => el("option", { text: v.replaceAll("  ", "\u00a0 ") })));
  select.selectedIndex = index;
}

// ---------------------------------------------------------------- 表
const ROW = 25;

/** 表。列は [見出し, 幅, 寄せ]、行は文字の並び。見えている行だけを描く（何万行でも軽い） */
export class Table {
  constructor({ onSelect, onOpen, cls = "" } = {}) {
    Object.assign(this, { onSelect, onOpen, columns: [], rows: [], tags: null, index: -1 });
    this.head = el("div.thead");
    this.body = el("div.tbody");
    this.node = el(`div.table${cls ? `.${cls}` : ""}`, { tabIndex: 0 }, this.head, this.body);
    this.node.table = this;
    this.node.addEventListener("scroll", () => this.paint());
    this.node.addEventListener("keydown", (e) => this.key(e));
    this.body.addEventListener("mousedown", (e) => { const i = this.at(e); if (i >= 0) this.pick(i); });
    this.body.addEventListener("dblclick", (e) => { if (this.at(e) >= 0) this.open(); });
    new ResizeObserver(() => this.paint()).observe(this.node);
  }
  at(e) { const r = e.target.closest(".tr"); return r ? r.index : -1; }
  setColumns(columns) {
    this.columns = columns.map(([text, width, align]) => ({ text, width, align: align || "w" }));
    this.head.replaceChildren(...this.columns.map((c) => {
      const grip = el("i", { on: { mousedown: (e) => this.resize(e, c) } });
      return el(`div.th.${c.align}`, { title: c.text }, el("b", { text: c.text }), grip);
    }));
    this.widths();
  }
  widths() {
    const total = this.columns.reduce((a, c) => a + c.width, 0);
    this.node.style.setProperty("--cols", this.columns.map((c) => `${c.width}px`).join(" "));
    this.head.style.width = this.body.style.width = `${total}px`;
  }
  resize(e, column) {
    e.preventDefault();
    const [from, width] = [e.clientX, column.width];
    const move = (m) => { column.width = Math.max(40, width + m.clientX - from); this.widths(); };
    const up = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  }
  setRows(rows, tags = null) {
    Object.assign(this, { rows, tags, index: -1 });
    this.body.style.height = `${rows.length * ROW}px`;
    this.node.scrollTop = 0;
    this.paint();
  }
  paint() {
    const first = Math.max(0, Math.floor(this.node.scrollTop / ROW) - 8);
    const last = Math.min(this.rows.length, first + Math.ceil(this.node.clientHeight / ROW) + 16);
    this.body.replaceChildren(...Array.from({ length: Math.max(0, last - first) }, (_, k) => {
      const i = first + k;
      const row = el(`div.tr${this.tags?.[i] ? `.${this.tags[i]}` : ""}${i === this.index ? ".on" : ""}`, { style: `top:${i * ROW}px` },
        this.columns.map((c, x) => el(`div.td.${c.align}`, { text: this.rows[i][x] ?? "" })));
      row.index = i;
      return row;
    }));
  }
  /** 選ぶ（-1 で外す）。notify なら選んだときの動きもする */
  select(index, notify = false) {
    this.index = index >= 0 && index < this.rows.length ? index : -1;
    if (this.index >= 0) {
      const top = this.index * ROW, view = this.node.clientHeight - ROW - 16;
      if (top < this.node.scrollTop) this.node.scrollTop = top;
      else if (top + ROW > this.node.scrollTop + view) this.node.scrollTop = Math.max(0, top + ROW - view);
    }
    this.paint();
    if (notify && this.index >= 0) this.onSelect?.(this.index);
  }
  pick(i) { if (i !== this.index) this.select(i, true); }
  open() { if (this.index >= 0) this.onOpen?.(this.index); }
  key(e) {
    if (e.ctrlKey || e.altKey) return;
    const page = Math.max(1, Math.floor(this.node.clientHeight / ROW) - 2);
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: page, PageUp: -page, Home: -Infinity, End: Infinity }[e.key];
    if (e.key === "Enter") this.open();
    else if (step === undefined || !this.rows.length) return;
    else this.pick(Math.max(0, Math.min(this.rows.length - 1, this.index + step)));
    e.preventDefault();
  }
}

/** 列の多い表。決まった列 ＋ 12列ずつを、◀ ▶・一覧・「列を探す」で切り替える */
export class WideTable {
  constructor({ keep = [], perPage = 12, cls = "" } = {}) {
    Object.assign(this, { keep, perPage, pages: [], page: 0, data: null, tags: null });
    this.prev = button("◀", () => this.showPage(this.page - 1), "small");
    this.next = button("▶", () => this.showPage(this.page + 1), "small");
    this.pick = el("select.pages", { on: { change: () => this.showPage(this.pick.selectedIndex) } });
    this.word = entry("w14", { on: { keydown: (e) => { if (e.key === "Enter") this.find(); } } });
    this.note = label("", "muted");
    this.table = new Table({ cls });
    this.node = el("div.wide", {},
      el("div.row", {}, label("列"), this.prev, this.pick, this.next, label("列を探す"), this.word, button("探す", () => this.find()), this.note),
      this.table.node);
    this.table.node.addEventListener("keydown", (e) => {
      const step = e.ctrlKey && { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (step) { e.preventDefault(); this.showPage(this.page + step); }
    });
  }
  /** data = {header, columns, rows}（rows は値の並び） */
  setData(data, tags = null) {
    Object.assign(this, { data, tags });
    const { names, letters, top } = data.header;
    this.tops = top.flatMap((c) => Array(Math.max(1, c.span || 1)).fill(c.text));
    const others = names.map((_, i) => i).filter((i) => !this.keep.includes(i));
    this.pages = [];
    for (let i = 0; i < others.length; i += this.perPage) this.pages.push(others.slice(i, i + this.perPage));
    if (!this.pages.length) this.pages.push([]);
    fillSelect(this.pick, this.pages.map((cols) => {
      if (!cols.length) return "—";
      const groups = [...new Set(cols.map((c) => this.tops[c]).filter(Boolean))];
      return `${letters[cols[0]]}〜${letters[cols.at(-1)]}  ${groups.slice(0, 3).join("・")}${groups.length > 3 ? "…" : ""}`.trimEnd();
    }));
    this.showPage(Math.min(this.page, this.pages.length - 1));
  }
  showPage(page) {
    if (!this.pages.length) return;
    this.page = Math.max(0, Math.min(page, this.pages.length - 1));
    const cols = [...this.keep, ...this.pages[this.page]];
    const [index, top] = [this.table.index, this.table.node.scrollTop];
    this.table.setColumns(cols.map((c) => this.data.columns[c]));
    this.table.setRows(this.data.rows.map((r) => cols.map((c) => r[c] ?? "")), this.tags);
    this.table.node.scrollTop = top;
    if (index >= 0) this.table.select(index);
    this.pick.selectedIndex = this.page;
    this.prev.disabled = this.page === 0;
    this.next.disabled = this.page === this.pages.length - 1;
    this.note.textContent = `${this.page + 1} / ${this.pages.length}（全部で${this.data.header.names.length}列。Ctrl+← → でも替わる）`;
  }
  find() {
    const word = this.word.value.trim();
    if (!word) return;
    const { names, letters } = this.data.header;
    const hit = (c) => `${this.tops[c] ?? ""} ${names[c]} ${letters[c]}`.toUpperCase().includes(word.toUpperCase());
    const page = this.pages.findIndex((cols) => cols.some(hit));
    if (page >= 0) this.showPage(page);
    else this.note.textContent = `「${word}」の列はありません`;
  }
}

// ---------------------------------------------------------------- 詳細30項目
export class Detail {
  constructor(emptyText) {
    this.emptyText = emptyText;
    this.where = label("", "muted");
    this.note = label("", "warn.box");
    this.body = el("div.scroll");
    this.node = el("div.card.detail", {}, label("詳細", "big"), this.where, this.note, this.body);
    this.show(null);
  }
  warn(text) { this.note.textContent = text; }
  show(row) {
    this.warn("");
    this.where.textContent = "";
    this.body.scrollTop = 0;
    if (!row) return this.body.replaceChildren(label(this.emptyText, "mutedbody"));
    const pack = row.packs > 1 ? `・ロットの${row.pack}/${row.packs}行目` : "";
    this.where.textContent = `${row.date} ${row.time}${pack}・${row.file} の ${row.row} 行目`;
    this.body.replaceChildren(...row.detail.flatMap((g) => [label(g.group, "muted.group"), el("div.fields", {},
      g.fields.map((f) => el("div.field", {}, label(f.label, "muted"), label(f.value || "—", f.value ? "value" : "value.none"))))]));
  }
}

/** 打ち込めて、一覧からも選べる欄 */
export class Combo {
  constructor({ onPick, onInput }) {
    this.values = [];
    this.input = entry("w14.mono", { on: {
      input: () => onInput?.(this),
      keydown: (e) => {
        if (e.key === "Enter") { this.close(); onPick(this.input.value); }
        else if (e.key === "Escape") this.close();
        else if (e.key === "ArrowDown") { e.preventDefault(); this.open(); }
      },
      blur: () => setTimeout(() => this.close(), 150),
    } });
    this.list = el("div.droplist", { hidden: true });
    this.onPick = onPick;
    this.node = el("span.combo", {}, this.input, button("▼", () => { const was = this.list.hidden; this.input.focus(); was ? this.open() : this.close(); }, "drop"), this.list);
    this.node.combo = this;
  }
  open() {
    this.list.replaceChildren(...this.values.map((v) => el("div", { text: v, on: { mousedown: (e) => {
      e.preventDefault(); this.close(); this.input.value = v; this.onPick(v);
    } } })));
    show(this.list, this.values.length > 0);
  }
  close() { show(this.list, false); }
}

// ---------------------------------------------------------------- 小窓・知らせ
const front = () => document.querySelectorAll(".win, .veil").length + 10;

/** 窓の中の小窓。題の帯で動かし、右下で大きさを変えられる。modal なら後ろを押せない */
export function openWindow(title, body, { width, height, modal = false, onClose, onKey, at } = {}) {
  const close = () => {
    if (!frame.isConnected) return;
    (veil || frame).remove();
    before?.focus?.();
    onClose?.();
  };
  const before = document.activeElement;
  const bar = el("div.wbar", {}, el("b", { text: title }), el("button.x", { type: "button", title: "閉じる", on: { click: close } }));
  const frame = el("div.win", { tabIndex: -1 }, bar, body);
  frame.windowTitle = title;
  if (width) frame.style.width = `min(${width}px, 98vw)`;
  if (height) { frame.style.height = `min(${height}px, 96vh)`; frame.classList.add("sized"); }
  const veil = modal ? el("div.veil", {}, frame) : null;
  (veil || frame).style.zIndex = front();
  document.body.append(veil || frame);
  const box = frame.getBoundingClientRect();
  let x = (innerWidth - box.width) / 2, y = (innerHeight - box.height) / 3;
  if (at) {
    x = Math.min(at.left, innerWidth - box.width - 8);
    y = at.bottom + 2 + box.height > innerHeight ? at.top - box.height - 2 : at.bottom + 2;
  }
  const place = () => { frame.style.left = `${Math.max(0, x)}px`; frame.style.top = `${Math.max(0, y)}px`; };
  place();
  bar.addEventListener("mousedown", (e) => {
    if (e.target.closest(".x")) return;
    e.preventDefault();
    const [dx, dy] = [e.clientX - x, e.clientY - y];
    const move = (m) => { x = Math.min(m.clientX - dx, innerWidth - 80); y = Math.min(m.clientY - dy, innerHeight - 40); place(); };
    const up = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });
  if (!modal) frame.addEventListener("mousedown", () => { if (frame.nextElementSibling?.classList.contains("win")) frame.style.zIndex = front() + 1; });
  frame.addEventListener("keydown", (e) => {
    if (onKey?.(e, close)) e.preventDefault();
    if (modal) {
      if (e.key === "Tab") keepFocus(e, frame);
      e.stopPropagation();
    }
  });
  frame.focus();
  return { frame, close };
}
function keepFocus(e, frame) {
  const all = [...frame.querySelectorAll("button:not(:disabled):not(.x), input:not(:disabled), select, textarea")];
  const i = all.indexOf(document.activeElement);
  e.preventDefault();
  all[(i + (e.shiftKey ? -1 : 1) + all.length) % all.length]?.focus();
}

/** 知らせ（info / warning / question）。question は はい・いいえ の答えを返す */
export function message(kind, title, text) {
  return new Promise((done) => {
    let answer = false;
    const yes = button(kind === "question" ? "はい" : "OK", () => { answer = true; w.close(); }, "primary");
    const no = kind === "question" ? button("いいえ", () => w.close()) : null;
    const body = el("div.msg", {}, el("div.msgrow", {}, el(`i.${kind}`, { text: { info: "i", warning: "!", question: "?" }[kind] }), el("p", { text })),
      el("div.row.right", {}, yes, no));
    const w = openWindow(title, body, { modal: true, onClose: () => done(answer),
      onKey: (e, close) => { if (e.key === "Escape") { close(); return true; } return false; } });
    w.frame.dataset.message = kind;
    yes.focus();
  });
}

// ---------------------------------------------------------------- カレンダー
const WEEK = ["日", "月", "火", "水", "木", "金", "土"];

/** 日付の欄 ＋「▼」。値は value()（読めなければ null）、文字は text() */
export class DateField {
  constructor({ value, onChange, marks = () => [], span, title, big = false, enter }) {
    Object.assign(this, { onChange, marks, span, title, last: value });
    this.input = entry(`date${big ? ".bigfont" : ""}`, { value: D.fmt(value), on: {
      blur: () => this.commit(),
      dblclick: () => this.open(),
      keydown: (e) => {
        if (e.key === "Enter") { this.commit(); enter?.(); }
        else if (e.key === "F4" || (e.altKey && e.key === "ArrowDown")) { e.preventDefault(); this.open(); }
      },
    } });
    this.button = button("▼", () => this.open(), "small");
    this.node = el("span.datefield", {}, this.input, this.button);
  }
  value() { return D.parseDay(this.input.value); }
  text() { return this.input.value.trim(); }
  set(day, notify = false) {
    this.input.value = D.fmt(day);
    const changed = day !== this.last;
    this.last = day;
    if (notify && changed) this.onChange?.(day);
  }
  /** 打ち込んだ文字を 2024/07/01 の形にそろえる（読めない文字は残し、取込のときに断る） */
  commit() { const day = this.value(); if (day) this.set(day, true); }
  open() { if (!this.input.disabled) openCalendar(this); }
}

function openCalendar(field) {
  const now = D.today(), selected = field.value(), marks = new Set(field.marks());
  let cursor = selected || now, shown = D.firstOf(cursor);
  const caption = label("", "bold.caption");
  const grid = el("div.days", {}, WEEK.map((w, i) => label(w, i === 0 ? "sun" : i === 6 ? "sat" : "mutedbody")));
  const cells = Array.from({ length: 42 }, () => {
    const c = el("span.t.day", { on: { click: () => pick(c.day), mousemove: () => { if (c.day !== cursor && c.day.slice(0, 7) === shown.slice(0, 7)) { cursor = c.day; paint(); } } } });
    grid.append(c);
    return c;
  });
  const move = (n) => { shown = D.addMonths(shown, n); cursor = D.addMonths(cursor, n); paint(); };
  const go = (day) => { cursor = day; shown = D.firstOf(day); paint(); };
  const pick = (day) => { w.close(); field.set(day, true); };
  const small = (text, n) => button(text, () => move(n), "small");
  const legend = [...(marks.size ? ["太字の日＝日次ファイルあり・薄い日＝なし"] : []), "← → ↑ ↓ で動かして Enter・Esc で閉じる"].join("\n");
  const body = el("div.cal", { on: { wheel: (e) => { e.preventDefault(); move(e.deltaY < 0 ? -1 : 1); } } },
    el("div.row", {}, small("«", -12), small("◀", -1), caption, small("▶", 1), small("»", 12)), grid,
    el("div.row", {}, label(legend, "mutedbody.grow"), button(`今日（${now.slice(5, 7)}/${now.slice(8)}）`, () => pick(now)), button("閉じる", () => w.close())));
  function paint() {
    const month = shown.slice(0, 7), [year, m] = D.split(shown);
    const inMonth = [...marks].filter((d) => d.startsWith(month)).length;
    caption.textContent = `${year}年${m}月${marks.size ? `（ファイル ${inMonth}件）` : ""}`;
    const [start, end] = (field.span?.() || []).slice().sort((a, b) => (a && b ? a.localeCompare(b) : 0));
    D.monthCells(year, m).forEach((day, i) => {
      const inside = day.startsWith(month), c = cells[i], file = marks.has(day), wd = i % 7;
      c.day = day;
      c.textContent = Number(day.slice(8));
      const cls = ["t", "day"];
      if (!inside) cls.push("out");
      else {
        cls.push(marks.size && !file ? "nofile" : wd === 0 ? "sun" : wd === 6 ? "sat" : "");
        if (file || !marks.size) cls.push("bold");
        if (start && end && start <= day && day <= end) cls.push("between");
        if ([start, end, selected].includes(day)) cls.push("picked");
        if (day === cursor) cls.push("cursor");
      }
      if (day === now) cls.push("today");
      c.className = cls.filter(Boolean).join(" ");
    });
  }
  const keys = { ArrowLeft: () => go(D.addDays(cursor, -1)), ArrowRight: () => go(D.addDays(cursor, 1)), ArrowUp: () => go(D.addDays(cursor, -7)),
    ArrowDown: () => go(D.addDays(cursor, 7)), PageUp: () => move(-1), PageDown: () => move(1), Home: () => go(now), Escape: () => w.close() };
  paint();
  const w = openWindow(field.title, body, { modal: true, at: field.input.getBoundingClientRect(), onKey: (e) => {
    if (e.key === "Enter" && document.activeElement.tagName !== "BUTTON") pick(cursor);
    else if (keys[e.key]) keys[e.key]();
    else return false;
    return true;
  } });
}
