// 設定（置き場所・端末IDマスタ）とログ（一覧・なぜなぜシート）
import * as D from "./dates.js";
import { el, label, button, entry, show, enable, fillSelect, Table, DateField, message, openWindow } from "./parts.js";

const LEVEL = { ok: ["使えます", "ok"], warn: ["注意", "warn"], bad: ["使えません", "bad"] };
const WHICH = { source_dir: "source", export_dir: "export", log_dir: "log", master_dir: "master" };

// ---------------------------------------------------------------- 設定
export class SettingsTab {
  name = "設定";
  title = "設定";
  constructor(app) {
    Object.assign(this, { app, fields: {}, checks: {}, busy: false });
    this.problem = label("", "warn.box");
    this.places = el("div.stack");
    this.buttons = [button("確かめる", () => this.check()), button("保存", () => this.save(), "primary")];
    this.file = label("", "muted");
    const page = el("div.page", {},
      label("空にすると既定（config/ainput.json の値・この端末の既定）を使います。「参照…」でフォルダーを選べます。エクスプローラーの「パスのコピー」を貼り付けてもかまいません（引用符は取ります）。", "muted"),
      this.problem, this.places, el("div.row", {}, this.buttons, button("既定に戻す", () => this.reset(), "push")), this.file);
    this.master = new MasterPage(app);
    this.subs = [["置き場所", page], ["端末IDマスタ", this.master.node]].map(([text, node]) => ({ node, button: button(text, () => this.sub(node)) }));
    this.node = el("div.page", {}, el("div.tabs", { style: "margin:0" }, this.subs.map((s) => s.button)), el("div.pages-host", { style: "margin:-8px 0 0" }, page, this.master.node));
    this.placesPage = page;
    this.paintSub(page);
    this.load();
  }
  paintSub(node) {
    for (const s of this.subs) { show(s.node, s.node === node); s.button.classList.toggle("on", s.node === node); }
  }
  sub(node) {
    const was = !node.hidden;
    this.paintSub(node);
    if (was || node !== this.master.node) return;
    this.app.ask("remember", { text: "設定: 端末IDマスタ" });
    this.master.shown();
  }
  showMaster() { this.app.showTab(this); this.sub(this.master.node); }

  async load() {
    const data = await this.app.ask("settings");
    if (!data) return;
    this.checks = {};
    this.places.replaceChildren(...data.places.map((p) => {
      const input = (this.fields[p.key] = entry("mono.grow", { value: p.value }));
      const check = (this.checks[p.key] = label());
      return el("fieldset.place", {}, el("legend", {}, label(p.label)),
        el("div.row", {}, input, button("参照…", () => this.browse(p.key)), button("開く", () => this.app.openFolder("フォルダーを開く", WHICH[p.key], { which: WHICH[p.key] }))),
        label(`いま使っている場所: ${p.path}（${p.origin_label}${p.env ? `・${p.env}` : ""}）　空のときの既定: ${p.default}`, "muted"), check);
    }));
    const { log } = data;
    const notes = data.problem ? [data.problem] : [];
    if (log.fallback) notes.push(`ログ: ${log.fallback}。いまはこの端末の ${log.default_dir} へ書いています（5分ごとに元の先を試します）。`);
    this.problem.textContent = notes.join("\n");
    this.file.textContent = `この設定は、この端末のこの利用者だけに効きます: ${data.file}\n`
      + `ログは、ログの置き場所の中に「${log.tool}」のフォルダーを作ってその中に書きます（ファイル名も ${log.tool}_ で始まります。ほかのツールのログと混ざらないように）。`
      + "ログの置き場所に共有フォルダーを指すと、どの端末で起きたことも「ログ」の1つの一覧で見られます（ファイルは端末ごとに分けて書きます）。届かないときは、この端末へ書いて5分ごとに試し直します。"
      + "細かい動きの記録（ainput_日付.log）はこの端末に残します。";
  }
  showChecks(checks) {
    for (const c of checks || []) {
      const [word, cls] = LEVEL[c.level];
      this.checks[c.key].textContent = `${word}  ${c.text}${c.is_default ? `（既定: ${c.path}）` : ""}`;
      this.checks[c.key].className = `t box ${cls}`;
    }
  }
  values() { return Object.fromEntries(Object.entries(this.fields).map(([k, f]) => [k, f.value.trim()])); }
  async browse(key) {
    const chosen = await this.app.native("pick_folder", { start: this.fields[key].value.trim().replace(/^"|"$/g, "") });
    if (!chosen) return;
    this.fields[key].value = chosen;
    await this.check();
  }
  /** 確かめる・保存する（共有に届かないと数秒かかるので、その間はボタンを止める） */
  async work(text, call, args, input) {
    if (this.busy) return null;
    this.busy = true;
    enable(this.buttons, false);
    this.app.say(`${text}…`);
    const r = await this.app.act(text, call, args, { input });
    this.busy = false;
    enable(this.buttons, true);
    this.app.say("");
    return r;
  }
  async check() {
    const values = this.values();
    const r = await this.work("置き場所を確かめる", "check_places", values, values);
    if (r?.ok) this.showChecks(r.value);
    else if (r) await this.app.fail(r);
  }
  async save({ force = false, reset = false } = {}) {
    const args = { values: this.values(), force, reset };
    const r = await this.work(reset ? "置き場所を既定に戻す" : "置き場所を保存", "save_places", args, args);
    if (!r) return;
    if (r.kind === "refused") {
      this.showChecks(r.extra.checks);
      if (r.extra.can_force && await message("question", this.title, `${r.message}\n\n共有フォルダーに一時的に届かないだけなら、このまま保存できます。保存しますか？`)) return this.save({ force: true });
      return message("warning", this.title, r.message);
    }
    if (!r.ok) return this.app.fail(r);
    await this.load();
    this.showChecks(r.value.checks);
    await message("info", this.title, [r.value.message, ...r.value.changes].join("\n"));
    await this.app.refresh();
    this.app.logs.loaded = false;
    this.master.loaded = false; // 端末IDマスタの置き場所が変わったかもしれない
  }
  async reset() {
    if (await message("question", this.title, "4つの置き場所を既定（config/ainput.json の値・この端末の既定）に戻しますか？")) await this.save({ reset: true });
  }
}

// ---------------------------------------------------------------- 端末IDマスタ
class MasterPage {
  title = "端末IDマスタ";
  constructor(app) {
    Object.assign(this, { app, rows: [], stamp: "", dirty: false, busy: false, loaded: false, unknown: [] });
    this.where = label("", "muted");
    this.problem = label("", "warn.box");
    this.table = new Table({ onSelect: (i) => { this.id.value = this.rows[i].id; this.line.value = this.rows[i].name; } });
    this.table.setColumns([["端末ID", 90], ["ライン名", 220]]);
    this.id = entry("w10.mono");
    this.line = entry("w24", { on: { keydown: (e) => { if (e.key === "Enter") this.put(); } } });
    this.unknownBox = el("div.unknown");
    this.buttons = [button("保存", () => this.save(), "primary"), button("読み直す", () => this.load(true))];
    this.state = label("", "muted");
    this.node = el("div.page", {},
      label("端末ID（日次ファイルの CZ列）とライン名の対応です。「端末ごと」タブと上の「端末ID」の絞り込みで、端末ID の代わりにライン名を出します（マスタに無い端末ID はそのまま）。直したら「保存」を押してください。", "muted"),
      this.where, this.problem,
      el("div.master", {}, el("div.left", {}, this.table.node), el("div.card", {},
        el("div.form", {}, label("端末ID", "bold"), this.id, label("ライン名", "bold"), this.line),
        el("div.row", { style: "margin:12px 0" }, button("追加・変更", () => this.put(), "primary"), button("削除", () => this.remove()), button("欄を空にする", () => this.clear())),
        label("同じ端末IDを入れると、ライン名を変えます。表で選ぶと欄に入ります。\n全角で入れても半角の大文字にそろえます（ｉ６→I6）。", "muted"), this.unknownBox)),
      el("div.row", {}, this.buttons, this.state, button("置き場所を開く", () => app.openFolder("端末IDマスタの置き場所を開く", "master"), "push")));
  }
  shown() { if (!this.loaded) this.load(); }
  setBusy(on, text) { this.busy = on; enable(this.buttons, !on); if (text) this.app.say(text); }
  async load(ask = false) {
    if (this.busy) return;
    if (ask && this.dirty && !(await message("question", this.title, "保存していない変更があります。捨てて読み直しますか？"))) return;
    this.setBusy(true, "読んでいます…");
    const data = await this.app.ask("master");
    this.setBusy(false);
    if (data) this.paint(data);
  }
  paint(data) {
    Object.assign(this, { loaded: true, rows: data.entries, stamp: data.stamp, unknown: data.unknown });
    this.where.textContent = `置き場所: ${data.path}${data.exists ? "" : "（まだありません。アプリに入れてある最初のマスタを出しています。保存するとここに作ります）"}`
      + "　置き場所は「置き場所」の「端末IDマスタの置き場所」で変えられます（共有フォルダーにすると全部の端末で同じマスタ）。";
    this.problem.textContent = data.error;
    this.changed(false);
  }
  /** 直した（on）・読んだ（off）あとの描き直し */
  changed(on, selectId = "") {
    this.dirty = on;
    this.app.setUnsaved("master", on);
    this.table.setRows(this.rows.map((r) => [r.id, r.name]));
    if (selectId) this.table.select(this.rows.findIndex((r) => r.id === selectId));
    this.state.textContent = `${this.rows.length}台${on ? "・保存していない変更があります" : ""}`;
    this.state.className = on ? "t warn box" : "t muted";
    const missing = this.unknown.filter((t) => !this.rows.some((r) => r.id === t));
    this.unknownBox.replaceChildren(...(missing.length ? [label("取り込んだデータにあって、マスタに無い端末ID:", "warntext"),
      ...missing.slice(0, 10).map((t) => button(t, () => { this.id.value = t; this.line.value = ""; this.line.focus(); }, "small"))] : []));
  }
  clear() { this.id.value = this.line.value = ""; this.table.select(-1); this.id.focus(); }
  async put() {
    const [id, name] = [D.normalizeId(this.id.value), this.line.value.trim()];
    if (!id || !name) {
      await message("warning", this.title, "端末ID とライン名の両方を入れてください。");
      return (id ? this.line : this.id).focus();
    }
    const row = this.rows.find((r) => r.id === id);
    if (row?.name === name) return;
    if (row) row.name = name;
    else this.rows.push({ id, name });
    this.id.value = id;
    this.changed(true, id);
    this.app.say(`端末ID ${id} を ${name} にしました（まだ保存していません）`);
  }
  async remove() {
    const id = D.normalizeId(this.id.value);
    const i = this.rows.findIndex((r) => r.id === id);
    if (i < 0) return message("warning", this.title, "削除する端末ID を表で選んでください。");
    if (!(await message("question", this.title, `端末ID ${id}（${this.rows[i].name}）を削除しますか？`))) return;
    this.rows.splice(i, 1);
    this.clear();
    this.changed(true);
  }
  async save() {
    if (this.busy) return;
    const count = this.rows.length;
    this.setBusy(true, "保存しています…");
    const r = await this.app.act("端末IDマスタを保存", "save_master", { rows: this.rows, stamp: this.stamp }, { input: { count } });
    this.setBusy(false);
    if (!r.ok) return this.app.fail(r, this.title);
    this.paint(r.value);
    this.app.say(`端末IDマスタを保存しました（${count}台）: ${r.value.path}`);
    await message("info", this.title, `保存しました（${count}台）。\n${r.value.path}`);
    await this.app.refresh();
  }
}

// ---------------------------------------------------------------- ログ
const ALL = "全部の端末";

export class LogsTab {
  name = "ログ";
  title = "ログ";
  constructor(app) {
    Object.assign(this, { app, rows: [], loaded: false, loading: false });
    const today = D.today();
    const common = { span: () => [this.start.value(), this.end.value()], onChange: () => this.load() };
    this.start = new DateField({ ...common, value: D.addDays(today, -6), title: "ログの期間（はじめ）" });
    this.end = new DateField({ ...common, value: today, title: "ログの期間（おわり）" });
    this.scope = el("select", { on: { change: () => this.load() } });
    fillSelect(this.scope, app.boot.scopes.map((s) => s[1]));
    this.terminal = el("select", { on: { change: () => this.load() } });
    fillSelect(this.terminal, [ALL]);
    this.text = entry("w16", { on: { keydown: (e) => { if (e.key === "Enter") this.load(); } } });
    this.reload = button("読み直す", () => this.load());
    this.where = label("", "muted.grow");
    this.goto = entry("w18.mono", { on: { keydown: (e) => { if (e.key === "Enter") this.openSheet(this.goto.value); } } });
    this.fallback = label("", "warn.box");
    this.counts = label("", "muted");
    this.table = new Table({ onOpen: (i) => this.openSheet(this.rows[i].id) });
    this.table.setColumns([["日時", 120], ["番号", 140], ["種類", 90], ["端末", 120], ["画面", 100], ["操作", 220], ["何と出た", 460], ["なぜなぜ", 80]]);
    this.node = el("div.page", {},
      el("div.card.row", { style: "flex-wrap:wrap" }, label("期間"), this.start.node, label("〜"), this.end.node, label("見る範囲"), this.scope, label("端末"), this.terminal, this.text, this.reload,
        button("CSVに書き出す", () => this.export(), "push"), button("置き場所を開く", () => app.openFolder("ログの置き場所を開く", "log"))),
      el("div.row", {}, this.where, label("番号で開く"), this.goto, button("開く", () => this.openSheet(this.goto.value))),
      this.fallback, this.counts, this.table.node, label("行をダブルクリック（または Enter）で、なぜなぜシートを開きます。", "muted"));
  }
  filters() {
    const day = (f) => f.value() || f.text();
    return { start: day(this.start), end: day(this.end), scope: this.app.boot.scopes[this.scope.selectedIndex][0],
      terminal: this.terminal.value === ALL ? "" : this.terminal.value, text: this.text.value.trim() };
  }
  shown() { if (!this.loaded) return this.load(); }
  refresh() { this.app.ask("open_errors").then((n) => this.badge(n)); } // 共有は遅いことがあるので待たない
  badge(n) { this.app.setTitle(this, n ? `${this.title} (${n})` : this.title); }
  async load() {
    if (this.loading) return;
    this.loading = true;
    this.reload.disabled = true;
    this.counts.textContent = "読んでいます…";
    const data = await this.app.ask("log_list", this.filters());
    this.loading = this.reload.disabled = false;
    this.counts.textContent = "";
    if (data) this.paint(data);
  }
  paint(data) {
    this.loaded = true;
    this.rows = data.rows;
    const s = data.status, c = data.counts;
    this.where.textContent = `ログの置き場所: ${s.tool_dir}（${s.tool} のフォルダー。ファイル名も ${s.tool}_ で始まる）`;
    this.fallback.textContent = s.fallback ? `${s.fallback} ── いまはこの端末の ${s.default_dir} へ書いています。届けば元の先へ戻ります。` : "";
    const names = [ALL, ...data.terminals];
    fillSelect(this.terminal, names, Math.max(0, names.indexOf(this.terminal.value)));
    this.start.set(data.start);
    this.end.set(data.end);
    this.counts.textContent = `${data.start} 〜 ${data.end}: エラー ${c.errors}件 / エラー・警告・断り ${c.problems}件 / 全部 ${c.all}件 ── ${this.rows.length}件を表示`;
    this.table.setRows(this.rows.map((r) => [r.at, r.id, r.kind_label + (r.count ? " ＋" : ""), r.terminal, r.screen, r.label, r.message,
      r.status_label || (["error", "client"].includes(r.kind) ? "未" : "")]), this.rows.map((r) => ({ warn: "warnrow", info: "inforow" })[r.kind] || r.kind));
    this.badge(data.open_errors);
  }
  async openSheet(text) {
    const id = String(text || "").trim().toUpperCase();
    if (!id) return;
    const sheet = await this.app.run("なぜなぜシートを開く", "log_sheet", { id }, { input: { id }, quietOk: true });
    if (sheet) openWhy(this.app, sheet, () => this.load());
  }
  async export() {
    const filters = this.filters();
    const r = await this.app.run("ログをCSVに書き出す", "export_log_csv", filters, { input: filters });
    if (!r) return;
    this.app.say(`${r.rows}件をCSVに書き出しました: ${r.path}`);
    await message("info", this.title, `${r.rows}件をCSVに書き出しました。\n${r.path}`);
  }
}

/** なぜなぜシート ── 記録から言えること（上）と、人が書くこと（下） */
function openWhy(app, sheet, saved) {
  const { id, analysis: a } = sheet, key = {};
  const kv = (title, items) => [label(title, "head"), el("div.kv", {}, items.flatMap((x) => [label(x.label, "mutedbody"), label(x.value)]))];
  const touched = () => app.setUnsaved(key, true);
  const area = (value) => el("textarea", { rows: 2, value, on: { input: touched } });
  const whys = Array.from({ length: app.boot.why_count }, (_, i) => area(a.whys[i] || ""));
  const measure = area(a.measure);
  const status = el("select", { on: { change: touched } });
  fillSelect(status, app.boot.status.map((s) => s[1]), Math.max(0, app.boot.status.findIndex((s) => s[0] === a.status)));
  const by = entry("w16", { value: a.by, on: { input: touched } });
  const state = label(a.at ? `前に残したもの: ${a.at.replace("T", " ")}（${a.terminal}）` : "まだ書いていません", "mutedbody");
  const save = async () => {
    const body = { whys: whys.map((w) => w.value.trim()), measure: measure.value.trim(), status: app.boot.status[status.selectedIndex][0], by: by.value.trim() };
    const r = await app.run(`なぜなぜを残す（${id}）`, "save_analysis", { id, body }, { input: { id, status: body.status } });
    if (!r) return;
    app.setUnsaved(key, false);
    state.textContent = `残しました: ${r.analysis.at.replace("T", " ")}（${r.analysis.status_label}）`;
    await message("info", "なぜなぜシート", `${id} のなぜなぜを残しました`);
    saved();
  };
  const print = async () => app.printed(await app.run(`なぜなぜシートを印刷（${id}）`, "print_sheet", { id }, { input: { id } }));
  const input = Object.entries(sheet.input).map(([k, v]) => ({ label: k, value: v }));
  const body = el("div.why", {}, label(`なぜなぜシート  ${id}`, "title"), kv("起きたこと", sheet.facts),
    kv("直接の原因", sheet.cause.length ? sheet.cause : [{ label: "記録", value: "例外はありません（断り・警告・記録）" }]), kv("そのときの状態", sheet.state),
    label("それまでの経過（同じ窓の前30分・後5分。起動・終了・取込の結果も並びます）", "head"),
    sheet.steps.map((s) => label(s.text, `step${s.is_target ? ".target" : s.kind === "info" ? ".inforow" : ""}`)),
    input.length ? kv("送った中身", input) : [],
    sheet.crumbs.length ? [label("その前にしたこと", "head"), ...sheet.crumbs.map((c) => label(c, "step"))] : [],
    sheet.trace ? [label("トレースバック（開発者向け）", "head"), el("textarea.trace", { rows: 8, readOnly: true, value: sheet.trace })] : [],
    label("なぜなぜ（人が書く）", "head"), label(sheet.hint ? `手がかり（記録から）: ${sheet.hint}` : "", "mutedbody"),
    whys.flatMap((w, i) => [label(i ? `なぜ${i + 1} ── なぜ${i}の答えは、なぜそうなったか` : "なぜ1 ── なぜそれが起きたか", "ask"), w]),
    label("対策", "ask"), measure,
    el("div.row", { style: "margin-top:12px;flex-wrap:wrap" }, label("状態"), status, label("書いた人"), by, button("残す", save, "primary"), state,
      button("印刷", print, "push"), button("閉じる", () => w.close())));
  const w = openWindow(`なぜなぜシート ${id}`, body, { width: 980, height: 760, onClose: () => app.setUnsaved(key, false) });
}
