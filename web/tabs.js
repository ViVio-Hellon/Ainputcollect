// 取込・端末ごと・キャンセル一覧／理由付き登録・格納シート（全部）・ロット履歴
import * as D from "./dates.js";
import { el, label, button, entry, show, enable, Table, WideTable, Detail, Combo, DateField, message, openWindow } from "./parts.js";

const NOT_LOADED = "まだ取り込んでいません。「取込」で期間を選んでください。";
const card = (...c) => el("div.card.row", {}, ...c);
/** 決まった列の位置（列の記号で探す） */
const keepOf = (header, letters) => letters.map((x) => header.letters.indexOf(x));

// ---------------------------------------------------------------- 取込
export class ImportTab {
  name = "取込";
  title = "取込";
  constructor(app) {
    Object.assign(this, { app, dates: [], watching: false, shownSpan: "" });
    this.today = D.today();
    const common = { marks: () => this.dates, span: () => [this.start.value(), this.end.value()], big: true, enter: () => this.startSelected() };
    this.start = new DateField({ ...common, value: D.firstOf(this.today), title: "開始日を選ぶ", onChange: (d) => {
      const end = this.end.value();
      if (d && end && end < d) this.end.set(d); // 開始日を終了日より後にしたら、終了日を合わせる
      this.info();
    } });
    this.end = new DateField({ ...common, value: this.today, title: "終了日を選ぶ", onChange: (d) => {
      const start = this.start.value();
      if (d && start && start > d) this.start.set(d);
      this.info();
    } });
    this.go = button("取り込む", () => this.startSelected(), "primary");
    this.spanInfo = label();
    const quick = [["今月", () => [D.firstOf(this.today), this.today]],
      ["先月", () => { const m = D.addMonths(D.firstOf(this.today), -1); return [m, D.endOf(m)]; }],
      ["直近7日", () => [D.addDays(this.today, -6), this.today]],
      ["開始日の月の全部", () => { const b = this.start.value() || this.today; return [D.firstOf(b), D.endOf(b)]; }],
    ].map(([text, f]) => button(text, () => this.setSpan(...f())));
    this.inputs = [this.go, this.start.input, this.start.button, this.end.input, this.end.button, ...quick];
    this.progressText = label();
    this.progressTime = label("", "muted.push");
    this.progress = el("progress", { max: 100 });
    this.progressRow = el("div.stack", { hidden: true }, el("div.row", {}, this.progressText, this.progressTime), this.progress);
    this.result = label();
    this.daysTitle = label("日ごとの内訳", "big");
    this.days = new Table();
    this.days.setColumns([["ファイル", 260], ["シート名", 160], ["行", 60, "e"], ["ﾄｳﾛｸ", 60, "e"], ["続き行", 70, "e"], ["ｷｬﾝｾﾙ", 70, "e"],
      ["理由付き", 80, "e"], ["記録の期間", 260]]);
    this.places = ["元フォルダ（読むだけ）", "対象ファイル", "CSV の保存先", "ログの置き場所", "端末IDマスタ"].map((x) => [label(x, "muted"), label("—")]);
    this.node = el("div.page.import", {},
      el("div.card.stack", {},
        el("div.row", {}, label("期間", "bold"), this.start.node, label("〜", "bold"), this.end.node, this.go, this.spanInfo),
        el("div.row", {}, label("すぐ選ぶ", "muted"), quick),
        label("「▼」でカレンダーを開いて、開始日と終了日を選びます（欄に 2024/07/01 の形で打ち込んでもかまいません）。ファイル名の日付で選びます。"
          + `20240701 のファイルは、記録がおおよそ 06/30 07時〜07/01 07時です。一度に ${app.boot.max_days}日まで。カレンダーの太字の日は、元フォルダに日次ファイルがある日です。`, "muted"),
        this.progressRow, this.result),
      el("div.card.days-card", {}, this.daysTitle, this.days.node),
      el("div.card.stack", {}, el("div.row", {}, label("置き場所", "big"), button("「設定」で変える", () => app.showTab(app.settings), "push")),
        el("div.kv", {}, this.places)));
  }
  setSpan(start, end) { this.start.set(start); this.end.set(end); this.info(); }
  info() {
    const [start, end] = [this.start.value(), this.end.value()];
    if (!start || !end || start > end) { this.spanInfo.textContent = ""; return; }
    const days = D.daysBetween(start, end) + 1, max = this.app.boot.max_days;
    const files = this.dates.filter((d) => start <= d && d <= end).length;
    this.spanInfo.textContent = `${D.spanLabel(start, end)}・${days}日間${this.dates.length ? `・ファイル ${files}件` : ""}${days > max ? `（${max}日を超えています）` : ""}`;
    this.spanInfo.className = days > max || (this.dates.length && !files) ? "t warntext" : "t muted";
  }
  async refresh(v) {
    v.places.forEach((p, i) => { this.places[i][1].textContent = p; });
    this.daysTitle.textContent = v.loaded ? `日ごとの内訳  ${v.span_label}・キャンセル ${v.cancel_count}件・理由付き登録 ${v.reasoned_count}件` : "日ごとの内訳";
    this.days.setRows(v.days.map((d) => [d.file, d.sheet || "—", d.rows, d.registrations, d.continuations, d.cancels, d.reasoned, d.period]));
    if (!v.loaded) { if (this.app.current === this) this.start.input.focus(); }
    else if (String(v.span) !== this.shownSpan) { // 取り込んだ期間を欄に出す（手で変えた欄は消さない）
      this.shownSpan = String(v.span);
      this.setSpan(...v.span);
    }
    this.info();
    this.app.ask("file_dates").then((dates) => { if (dates) { this.dates = dates; this.info(); } }); // 共有は遅いことがあるので待たない
  }
  startSelected() {
    if (this.go.disabled) return;
    this.start.commit();
    this.end.commit();
    return this.begin(this.start.text(), this.end.text());
  }
  startSpan(start, end) { this.setSpan(start, end); return this.begin(D.fmt(start), D.fmt(end)); }
  async begin(start, end) {
    this.result.textContent = "";
    const args = { start, end };
    const r = await this.app.act(`取込を始める（${start || "空"}〜${end || "空"}）`, "import", args, { input: args });
    if (r.ok) return this.watch();
    if (r.kind !== "refused") return this.app.fail(r);
    this.done(false, r.message);
    (r.field === "end" ? this.end : this.start).input.focus();
  }
  async watch() {
    if (this.watching) return;
    this.watching = true;
    enable(this.inputs, false);
    show(this.progressRow, true);
    let job;
    while ((job = await this.app.ask("job"))?.running) {
      const j = job.running;
      this.progress.value = j.pct;
      this.progressText.textContent = j.message || j.label;
      this.progressTime.textContent = `${Math.round(j.elapsed_sec)}秒`;
      this.app.say(j.message || j.label);
      await new Promise((f) => setTimeout(f, this.app.boot.poll_ms));
    }
    this.watching = false;
    enable(this.inputs, true);
    show(this.progressRow, false);
    const last = job?.last;
    if (last) {
      this.done(last.ok, last.ok ? `${last.label}: ${last.summary}` : last.summary || last.error || "取込を止めました。");
      this.app.say(last.ok ? `${last.label}が終わりました` : "取込を止めました");
    }
    await this.app.refresh();
  }
  done(ok, text) {
    this.result.textContent = (ok ? "完了  " : "止めました  ") + text;
    this.result.className = `t box ${ok ? "ok" : "bad"}`;
  }
}

// ---------------------------------------------------------------- 端末ごと
export class TerminalsTab {
  name = "端末ごと";
  title = "端末ごと";
  constructor(app) {
    Object.assign(this, { app, items: [] });
    this.count = label("", "muted");
    const pick = button("この端末で絞り込む", () => this.pick(this.table.index), "primary");
    const see = button("この端末の格納シート（全部の行）を見る", () => this.showSheet());
    const csv = button("この表をCSVに保存", async () => app.exported(this, await app.run("端末IDごとの表をCSVに保存", "export", { kind: "terminals" })));
    const print = button("印刷", async () => app.printed(await app.run("端末IDごとの表を印刷", "print_terminals")));
    const splits = [["cancels", "キャンセル一覧"], ["reasoned", "理由付き登録"], ["all", "格納シート"]].map(([k, n]) => button(n, () => this.exportSplit(k, n)));
    this.needs = [pick, see, csv, print, ...splits];
    this.empty = label(NOT_LOADED, "info.box.empty");
    this.table = new Table({ onOpen: (i) => this.pick(i) });
    this.table.setColumns([["ライン", 130], ["端末ID", 70], ["ﾄｳﾛｸ", 70, "e"], ["続き行", 70, "e"], ["ｷｬﾝｾﾙ", 70, "e"], ["理由付き", 80, "e"], ["日数", 60, "e"],
      ["最初の記録", 170], ["最後の記録", 170]]);
    this.note = label("ライン は「設定」の端末IDマスタで端末ID から引きます（マスタに無ければ端末ID のまま）。端末ID は日次ファイルの CZ列（詳細30項目の「端末ID」）。"
      + "続き行（2梱包目以降）は端末ID が空白なので、すぐ上の登録・キャンセルの行の端末ID に数えます。端末ID が空白の登録は「（空白）」。"
      + "行をダブルクリック（または Enter）でも絞り込めます。", "muted");
    this.node = el("div.page", {},
      card(pick, see, this.count, el("span.push"), csv, print, button("端末IDマスタを直す", () => app.settings.showMaster()),
        button("保存先を開く", () => app.openFolder("CSVの保存先を開く", "export"))),
      card(label("端末ごとにCSVに分けて保存", "bold"), splits,
        label("端末IDごとに別のファイル（例 キャンセル一覧_202407_端末ID-HH_….csv）を保存先に書きます", "muted")),
      this.empty, this.table.node, this.note);
  }
  refresh(v) {
    const [app, items] = [this.app, (this.items = v.terminals)];
    enable(this.needs, items.length > 0);
    app.setTitle(this, v.loaded ? `${this.title} (${items.length})` : this.title);
    show(this.empty, !v.loaded);
    show(this.table.node, v.loaded);
    show(this.note, v.loaded);
    this.count.textContent = "";
    if (!v.loaded) return;
    const rows = items.map((t) => [t.name, t.terminal, t.registrations, t.continuations, t.cancels, t.reasoned, t.days, t.first_at || "—", t.last_at || "—"]);
    const total = (x) => items.reduce((a, t) => a + t[x], 0);
    rows.push(["合計", "", total("registrations"), total("continuations"), total("cancels"), total("reasoned"), "", "", ""]);
    this.table.setRows(rows, [...items.map((t) => (t.terminal === app.terminal ? "current" : "")), "total"]);
    const unknown = items.filter((t) => !t.line && t.terminal !== "（空白）").map((t) => t.terminal);
    this.count.textContent = `${v.span_label}・${items.length}台${app.terminal ? `・いま ${app.terminalText(app.terminal)} で絞り込み中` : ""}`
      + (unknown.length ? `・マスタに無い端末ID: ${unknown.join("、")}` : "");
    if (app.terminal) this.table.select(items.findIndex((t) => t.terminal === app.terminal));
  }
  pick(i) {
    if (i === this.items.length) return this.app.setTerminal(""); // 合計の行 = 全部の端末
    if (!this.items[i]) return message("info", this.title, "表から端末IDを1つ選んでください。");
    return this.app.setTerminal(this.items[i].terminal);
  }
  /** 選んだ端末で絞り込んで、格納シート（全部の行）を開く。合計の行なら全部の端末 */
  async showSheet() {
    if (this.table.index >= 0) await this.pick(this.table.index);
    this.app.showTab(this.app.sheet);
  }
  async exportSplit(kind, name) {
    const r = await this.app.run(`${name}を端末ごとにCSVに分けて保存`, "export_by_terminal", { kind }, { input: { kind } });
    if (!r) return;
    this.app.say(`${name}を${r.files.length}つのCSVに分けて保存しました: ${r.folder}`);
    const lines = r.files.map(([t, file, n]) => `${this.app.terminalText(t)}: ${n}行  ${file}`).join("\n");
    await message("info", this.title, `${name}を端末IDごとに ${r.files.length}つのCSVに分けて保存しました。\n${r.folder}\n\n${lines}`);
  }
}

// ---------------------------------------------------------------- キャンセル一覧・理由付き登録
const KINDS = {
  cancels: {
    title: "キャンセル一覧", reason: "キャンセル理由", intro: "",
    none: (span) => `${span}にキャンセルはありません（区分が ｷｬﾝｾﾙ の行が0件）。`,
    pick: "一覧から選ぶか、ロットNOを入れると、キャンセルした行の30項目を出します。ロットNO が空欄の行（2梱包目以降など）は上の行と同じロットとして一覧に入れ、「行」に 2/3 のように出します。",
  },
  reasoned: {
    title: "理由付き登録", reason: "",
    none: (span) => `${span}に理由付きの登録はありません（区分が ﾄｳﾛｸ で理由が入った行が0件）。`,
    pick: "一覧から選ぶか、ロットNOを入れると、その登録の30項目を出します。",
    intro: "区分（B列）が ﾄｳﾛｸ で、理由（DB列）が入っている登録の行です。キャンセルではありません（キャンセル一覧には入りません）。同じロットのキャンセルが取り込んだ期間にあれば「直前のキャンセル」に出します。",
  },
};
const fieldOf = (row, name) => row.detail.flatMap((g) => g.fields).find((f) => f.label === name)?.value ?? "";

export class RowsTab {
  constructor(app, kind) {
    this.conf = KINDS[kind];
    this.name = this.title = this.conf.title;
    Object.assign(this, { app, kind, data: null, terminal: "" });
    this.combo = new Combo({ onPick: (v) => this.find(v), onInput: narrowInput });
    this.count = label();
    const sheet = button("格納シートと同じ表（107列）", () => this.openSheet());
    const print = button("印刷…", () => this.printDialog());
    const csv = button("CSVに保存", () => this.export());
    this.needs = [sheet, print, csv];
    this.empty = label("", "info.box.empty");
    this.table = new Table({ onSelect: (i) => this.select(i) });
    const columns = [["年月日", 100], ["時分秒", 80], ["ロットNO", 100], ["行", 60, "center"], ["検査NO", 100], ["端末ID", 70], ["担当者", 130], ["理由", 120]];
    if (kind === "reasoned") columns.push(["直前のキャンセル", 130]);
    this.table.setColumns(columns);
    this.detail = new Detail(this.conf.pick);
    const left = el("div.left", {}, this.table.node);
    this.split = el("div.split", {}, left, el("div.grip", { on: { mousedown: (e) => dragSplit(e, left) } }), this.detail.node);
    this.node = el("div.page", {}, label(this.conf.intro, "muted"),
      card(label("ロットNO", "bold"), this.combo.node, this.count, el("span.push"), sheet, print, csv, button("保存先を開く", () => app.openFolder("CSVの保存先を開く", "export"))),
      this.empty, this.split);
  }
  async refresh(v) {
    const [app, terminal] = [this.app, this.app.terminal];
    const data = await app.ask("rows", { kind: this.kind, terminal });
    if (data === undefined || terminal !== app.terminal || v !== app.view) return; // もう次の絞り込みになった
    Object.assign(this, { data, terminal });
    const has = data?.rows.length > 0;
    app.setTitle(this, data ? `${this.title} (${data.events})` : this.title);
    enable(this.needs, has);
    this.count.textContent = data ? `${data.events}件・${data.rows.length}行${terminal ? `（${app.terminalText(terminal)}）` : ""}` : "";
    this.count.className = terminal ? "t warntext" : "t muted";
    show(this.split, has);
    show(this.empty, !has);
    if (!has) {
      this.empty.textContent = !data ? NOT_LOADED
        : terminal ? `${v.span_label}の${app.terminalText(terminal)} には${this.title}の行がありません（全部の端末なら ${data.every}件）。上の「端末ID」で替えられます。`
          : this.conf.none(v.span_label || "この期間");
      return;
    }
    this.combo.values = data.lots;
    this.table.setRows(data.rows.map((r) => {
      const line = [r.date, r.time, r.lot, r.pack_label, fieldOf(r, "検番"), r.terminal, fieldOf(r, "担当者"), this.conf.reason ? fieldOf(r, this.conf.reason) : r.reason];
      if (this.kind === "reasoned") line.push(r.after_cancel ? r.after_cancel.slice(5) : "—");
      return line;
    }));
    this.detail.show(null);
  }
  select(i) {
    const row = this.data?.rows[i];
    if (row) this.combo.input.value = row.lot;
    this.detail.show(row || null);
  }
  find(text) {
    const value = D.toNarrowAlnum(text);
    this.combo.input.value = value;
    if (!value || !this.data) return;
    const i = this.data.rows.findIndex((r) => r.lot === value);
    this.table.select(i);
    this.detail.show(this.data.rows[i] || null);
    if (i < 0) this.detail.warn(`${value} は${this.title}${this.terminal ? `の${this.app.terminalText(this.terminal)} の行` : ""}にありません。ロット履歴で探せます。`);
  }
  async export() {
    const args = { kind: this.kind, terminal: this.terminal };
    await this.app.exported(this, await this.app.run(`${this.title}をCSVに保存`, "export", args, { input: args }));
  }
  /** 何を印刷するかを選ぶ */
  printDialog() {
    const index = this.table.index;
    const modes = this.app.boot.print_modes;
    const radios = modes.map(([key, text]) => {
      const r = el("input", { type: "radio", name: "mode", value: key, checked: key === (index >= 0 ? "detail_one" : "list"), disabled: key === "detail_one" && index < 0 });
      return el("label", {}, r, " ", label(text));
    });
    const go = () => { const mode = body.querySelector(":checked").value; w.close(); this.print(mode, index); };
    const body = el("div.dialog", {}, label(`${this.title}を印刷`, "big"), label("印刷の窓（プリンターを選ぶ・仕上がりを見る）が開きます。", "mutedbody"), radios,
      el("div.row.right", {}, button("やめる", () => w.close()), button("印刷する", go, "primary")));
    const w = openWindow(`${this.title}を印刷`, body, { onKey: (e, close) => {
      if (e.key === "Escape") return close(), true;
      if (e.key === "Enter" && document.activeElement.tagName !== "BUTTON") return go(), true;
      return false;
    } });
  }
  async print(mode, index) {
    const input = { mode, index, terminal: this.terminal };
    const name = this.app.boot.print_modes.find((m) => m[0] === mode)[1];
    this.app.printed(await this.app.run(`${this.title}を印刷（${name}）`, "print_rows", { kind: this.kind, ...input }, { input }));
  }
  openSheet() {
    if (!this.data) return;
    const where = this.terminal ? `・${this.app.terminalText(this.terminal)}` : "";
    const table = new WideTable({ keep: keepOf(this.data.header, ["C", "DC", "DD"]) }); // ロットNO・年月日・時分秒 ＋ 12列ずつ
    openWindow(`${this.title}（格納シートと同じ表・${this.data.rows.length}件${where}）`, el("div.wide-win", {}, table.node), { width: 1200, height: 560 });
    table.setData({ ...this.data, rows: this.data.rows.map((r) => r.values) });
  }
}
function narrowInput(target) {
  const input = target.input || target;
  const value = D.toNarrowAlnum(input.value);
  if (value !== input.value) input.value = value;
}
function dragSplit(e, left) {
  e.preventDefault();
  const [from, width] = [e.clientX, left.offsetWidth];
  const move = (m) => { left.style.width = `${width + m.clientX - from}px`; };
  const up = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); };
  addEventListener("mousemove", move);
  addEventListener("mouseup", up);
}

// ---------------------------------------------------------------- 格納シート（全部）
const KIND_LABELS = [["register", "ﾄｳﾛｸ"], ["reasoned", "理由付き登録"], ["cancel", "ｷｬﾝｾﾙ"], ["continued", "続きの行"], ["other", "そのほか"]];

export class SheetTab {
  name = "格納シート";
  title = "格納シート（全部）";
  constructor(app) {
    Object.assign(this, { app, dirty: true, view: null, rows: 0 });
    this.count = label("", "muted");
    this.needs = [button("印刷（全部の列）", () => this.print()), button("CSVに保存", () => this.export())];
    this.empty = label(NOT_LOADED, "info.box.empty");
    this.table = new WideTable({ keep: [0, 1, 2, 106, 107] }); // 端末・区分・ロットNO・年月日・時分秒 ＋ 12列ずつ
    this.node = el("div.page", {}, card(this.count, el("span.push"), this.needs, button("保存先を開く", () => app.openFolder("CSVの保存先を開く", "export"))),
      label("キャンセル・理由付き登録に関係なく、取り込んだ全部の行です（登録・キャンセル・続きの行）。上の「端末ID」で選ぶと、その端末IDの行だけになります（続きの行は1行目の端末ID）。"
        + "ロットNO が空欄の行は、上の行のロットNO で埋めています。色: 赤＝ｷｬﾝｾﾙ・茶＝理由付き登録・灰＝続きの行。", "muted"),
      this.empty, this.table.node);
  }
  /** 開いているときだけ描く（行が多いので） */
  refresh(v) {
    Object.assign(this, { view: v, dirty: true });
    if (!v.loaded) this.app.setTitle(this, this.title);
    return this.app.current === this ? this.paint() : undefined;
  }
  shown() { if (this.dirty) return this.paint(); }
  async paint() {
    this.dirty = false;
    const [app, v, terminal] = [this.app, this.view, this.app.terminal];
    const loaded = Boolean(v?.loaded);
    show(this.empty, !loaded);
    show(this.table.node, loaded);
    if (!loaded) { this.count.textContent = ""; enable(this.needs, false); return; }
    const data = await app.ask("sheet", { terminal });
    if (!data || terminal !== app.terminal || v !== app.view) return;
    this.table.setData(data, data.kinds);
    this.rows = data.rows.length;
    const parts = KIND_LABELS.map(([k, text]) => [text, data.kinds.filter((x) => x === k).length]).filter((p) => p[1]).map((p) => p.join(" "));
    this.count.textContent = `${v.span_label}・${terminal ? app.terminalText(terminal) : "全部の端末"}: ${this.rows}行（${parts.join("・") || "0行"}）`;
    this.count.className = terminal ? "t warntext" : "t muted";
    app.setTitle(this, `${this.title} (${this.rows})`);
    enable(this.needs, this.rows > 0);
  }
  async export() {
    const args = { kind: "all", terminal: this.app.terminal };
    await this.app.exported(this, await this.app.run("格納シートをCSVに保存", "export", args, { input: args }));
  }
  async print() {
    const { terminal } = this.app;
    if (this.rows > 500 && !(await message("question", this.title, `${this.rows}行あります。紙が多くなります（全部の列を12列ずつ区切るので、行の数の約9倍の量）。印刷の窓を開きますか？\n上の「端末ID」で絞ると少なくなります。`))) return;
    this.app.printed(await this.app.run("格納シートを印刷", "print_rows", { kind: "all", mode: "sheet", index: -1, terminal }, { input: { terminal } }));
  }
}

// ---------------------------------------------------------------- ロット履歴
export class LotTab {
  name = "ロット履歴";
  title = "ロット履歴";
  constructor(app) {
    Object.assign(this, { app, shownNo: "", terminal: "" });
    this.no = entry("w14.mono", { on: { input: () => narrowInput(this.no), keydown: (e) => { if (e.key === "Enter") this.search(); } } });
    this.summary = label("", "muted");
    const args = () => ({ no: this.shownNo, terminal: this.terminal });
    this.needs = [button("印刷", async () => app.printed(await app.run(`ロット履歴を印刷（${this.shownNo}）`, "print_lot", args(), { input: args() }))),
      button("CSVに保存", async () => app.exported(this, await app.run("ロット履歴をCSVに保存", "export", { kind: "lot", ...args() }, { input: args() })))];
    enable(this.needs, false);
    this.empty = label("ロットNOを入れて「探す」を押すと、取り込んだ期間の全部の日から、登録・キャンセル・2梱包目以降の行を新しい順に並べます。", "info.box.empty");
    this.table = new WideTable({ keep: [0, 1, 2, 83, 84] }); // SEQ・区分・ロットNO・年月日・時分秒 ＋ 12列ずつ
    show(this.table.node, false);
    this.node = el("div.page", {}, card(label("ロットNO", "bold"), this.no, button("探す", () => this.search(), "primary"), this.summary, el("span.push"), this.needs,
      button("保存先を開く", () => app.openFolder("CSVの保存先を開く", "export"))), this.empty, this.table.node);
  }
  refresh() { return this.shownNo ? this.search(this.shownNo, true) : undefined; }
  async search(value = "", quiet = false) {
    const [app, terminal] = [this.app, this.app.terminal];
    const no = D.toNarrowAlnum(value || this.no.value);
    const args = { no, terminal };
    const data = await app.run(`ロット履歴を探す（${no || "空"}）`, "lot", args, { input: args, quiet, quietOk: quiet });
    if (!data || terminal !== app.terminal) return;
    Object.assign(this, { shownNo: data.keyword, terminal });
    this.no.value = data.keyword;
    enable(this.needs, data.count > 0);
    show(this.empty, !data.count);
    show(this.table.node, data.count > 0);
    if (!data.count) {
      this.summary.textContent = "";
      this.empty.textContent = terminal && data.all_blocks
        ? `${data.keyword} は${app.terminalText(terminal)} では見つかりません（全部の端末なら 登録 ${data.all_blocks}回）。上の「端末ID」で替えられます。`
        : `${data.keyword} は${app.view?.loaded ? app.view.span_label : "取り込んだ期間"}の日次ファイルに見つかりません。`;
      return;
    }
    this.summary.textContent = `登録 ${data.blocks}回・${data.count}行（新しい順）${terminal ? `・${app.terminalText(terminal)} だけ（全部の端末なら ${data.all_blocks}回）` : ""}`;
    this.summary.className = terminal ? "t warntext" : "t muted";
    this.table.setData({ ...data, rows: data.rows.map((r) => r.values) }, data.rows.map((r) => (r.parent ? "parent" : r.block % 2 ? "odd" : "")));
  }
}
