// 窓の骨組み ── 上の帯・端末IDの絞り込み・タブ・状態の行・操作の包み・終わり方
import * as P from "./parts.js";
import { ImportTab, TerminalsTab, RowsTab, SheetTab, LotTab } from "./tabs.js";
import { SettingsTab, LogsTab } from "./settings_logs.js";

const { el, label, button, show } = P;
const page = crypto.randomUUID();
const native = (name, args) => window.__TAURI__.core.invoke(name, args);

async function send(call, args = {}, op = {}) {
  const r = await fetch("/api", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ call, args, op }) });
  return r.json();
}

class App {
  constructor(boot) {
    Object.assign(this, { boot, native, view: null, terminal: "", lines: {}, unsaved: new Set(), turn: 0, current: { name: "取込" } });
    this.name = boot.name;
    document.title = `${boot.name} ${boot.version}`;
    this.chips = el("div.chips");
    this.staleText = label("", "grow");
    this.stale = el("div.row.stale", { hidden: true }, this.staleText, button("取り込み直す", () => this.recollect()));
    this.terminalBox = el("select", { on: { change: () => this.setTerminal(this.keys[this.terminalBox.selectedIndex]) } });
    this.terminalClear = button("全部の端末に戻す", () => this.setTerminal(""));
    this.terminalNote = label();
    this.filter = el("div.card.row.filter", { hidden: true }, label("端末ID", "bold"), this.terminalBox, this.terminalClear, this.terminalNote);
    this.status = label("", "muted");

    this.imports = new ImportTab(this);
    this.terminals = new TerminalsTab(this);
    this.cancels = new RowsTab(this, "cancels");
    this.reasoned = new RowsTab(this, "reasoned");
    this.sheet = new SheetTab(this);
    this.lot = new LotTab(this);
    this.settings = new SettingsTab(this);
    this.logs = new LogsTab(this);
    this.tabs = [this.imports, this.terminals, this.cancels, this.reasoned, this.sheet, this.lot, this.settings, this.logs];
    this.tabBar = el("div.tabs", {}, this.tabs.map((t) => (t.tabButton = button(t.title, () => this.showTab(t)))));
    document.getElementById("app").append(
      el("div.bar", {}, label(this.name, "title"), label(boot.version, "muted"), this.chips, button("終了", () => this.askClose())),
      this.stale, this.filter, this.tabBar, el("div.pages-host", {}, this.tabs.map((t) => t.node)), el("div.status", {}, this.status));
    this.current = this.imports;
    this.paintTabs();
  }

  // -- 中身への頼み ----------------------------------------------------
  /** 記録しない読み出し。思わぬエラーは小窓に出して undefined */
  async ask(call, args = {}) {
    const r = await send(call, args, { screen: this.current.name });
    if (r.ok) return r.value;
    await this.fail(r);
    return undefined;
  }
  /** ボタン1つぶんの操作。記録に残す。返すのは {ok, value} か断り・エラー */
  act(text, call, args = {}, { input = {}, quietOk = false } = {}) {
    return send(call, args, { label: text, screen: this.current.name, input, quiet_ok: quietOk });
  }
  /** act ＋ 断りとエラーを窓に出す。できたら結果、できなければ undefined */
  async run(text, call, args, options = {}) {
    const r = await this.act(text, call, args, options);
    if (r.ok) return r.value;
    if (!(options.quiet && r.kind === "refused")) await this.fail(r);
    return undefined;
  }
  async fail(r, title = this.name) {
    if (r.kind === "refused") await P.message("warning", title, r.message);
    else this.errorDialog(r.event_id, r.message);
  }
  /** 書いた CSV を知らせる */
  async exported(tab, r) {
    if (!r) return;
    this.say(`CSVに保存しました（${r.rows}行）: ${r.path}`);
    await P.message("info", tab.title, `CSVに保存しました（${r.rows}行）\n${r.path}`);
  }
  printed(path) { if (path) this.say(`印刷の窓を開きました: ${path}`); }
  async openFolder(text, which, input) {
    const folder = await this.run(text, "open_folder", { which }, { input });
    if (folder) this.say(`開きました: ${folder}`);
  }
  errorDialog(id, text) {
    const go = () => { w.close(); this.gotoLog(id); };
    const body = el("div.dialog", { style: "max-width:520px" }, el("span.t.big", { text: "思わぬエラーが起きました", style: "color:var(--bad)" }),
      label(`エラー番号  ${id}`, "value"), label(text.replace(`（エラー番号 ${id}）`, "")),
      el("div.row.right", {}, button("閉じる", () => w.close()), button("ログで見る", go)));
    const w = P.openWindow("思わぬエラー", body, { onKey: (e, close) => e.key === "Escape" && (close(), true) });
    this.say(`思わぬエラーが起きました（エラー番号 ${id}）`);
  }
  async gotoLog(id) { this.showTab(this.logs); await this.logs.openSheet(id); }

  // -- 見た目 ------------------------------------------------------------
  say(text) { this.status.textContent = text; }
  setTitle(tab, text) { tab.tabButton.textContent = text; }
  paintTabs() {
    for (const t of this.tabs) {
      show(t.node, t === this.current);
      t.tabButton.classList.toggle("on", t === this.current);
    }
  }
  showTab(tab) {
    if (tab === this.current) return;
    this.current = tab;
    this.paintTabs();
    send("remember", { text: `タブ: ${tab.name}` });
    tab.shown?.();
  }
  /** 「端末ID I6（L-1）」。ライン名は端末IDマスタから */
  terminalText(t) { return `端末ID ${t}${this.lines[t] ? `（${this.lines[t]}）` : ""}`; }

  paintFilter() {
    const v = this.view;
    show(this.filter, v.loaded);
    if (!v.loaded) return;
    this.keys = ["", ...v.terminals.map((t) => t.terminal)];
    if (!this.keys.includes(this.terminal)) this.terminal = "";
    this.lines = Object.fromEntries(v.terminals.map((t) => [t.terminal, t.line]));
    P.fillSelect(this.terminalBox, ["全部の端末", ...v.terminals.map((t) => `${t.line ? `${t.name}（${t.terminal}）` : t.terminal}  ﾄｳﾛｸ ${t.registrations}・ｷｬﾝｾﾙ ${t.cancels}・理由付き ${t.reasoned}`)],
      this.keys.indexOf(this.terminal));
    this.terminalClear.disabled = !this.terminal;
    this.terminalNote.textContent = this.terminal
      ? `キャンセル一覧・理由付き登録・格納シート・ロット履歴を、${this.terminalText(this.terminal)} の行だけにしています`
      : "選ぶと、キャンセル一覧・理由付き登録・格納シート（全部の行）・ロット履歴をその端末IDの行だけにします";
    this.terminalNote.className = this.terminal ? "t warntext" : "t muted";
  }
  /** 端末IDで絞る（"" で全部の端末） */
  async setTerminal(terminal) {
    if (terminal === this.terminal) return this.paintFilter();
    this.terminal = terminal;
    send("remember", { text: `端末ID: ${terminal || "全部"}` });
    this.paintFilter();
    // 描き直しを待たずに出す（待つと、そのあいだに押した次の操作の知らせを上書きする）
    this.say(terminal ? `${this.terminalText(terminal)} の行だけにしました` : "全部の端末に戻しました");
    await Promise.all([this.terminals, this.cancels, this.reasoned, this.sheet, this.lot].map((t) => t.refresh(this.view)));
  }

  // -- 状態 ----------------------------------------------------------------
  /** 取り込んである期間が変わったら、全部のタブを描き直す */
  async refresh() {
    const turn = ++this.turn;
    const v = await this.ask("state");
    if (!v || turn !== this.turn) return;
    this.view = v;
    this.chips.replaceChildren(...v.chips.map((c, i) => label(c, !v.loaded || i === v.chips.length - 1 ? "chip.off" : "chip")));
    const more = v.changed.length > 3 ? ` ほか${v.changed.length - 3}件` : "";
    this.staleText.textContent = `取り込んだあとで元のファイルが変わりました: ${v.changed.slice(0, 3).join("、")}${more}。`;
    show(this.stale, v.loaded && v.changed.length > 0);
    if (v.load_error) this.say(`【注意】${v.load_error}`);
    this.paintFilter();
    await Promise.all(this.tabs.map((t) => t.refresh?.(v)));
  }
  recollect() {
    if (!this.view?.loaded) return;
    this.showTab(this.imports);
    this.imports.startSpan(...this.view.span);
  }

  // -- 止めてよいか・終わる --------------------------------------------------
  /** 保存していない変更の印（停止の頼みを断る理由になる） */
  setUnsaved(what, on) {
    if (this.unsaved.has(what) === on) return;
    on ? this.unsaved.add(what) : this.unsaved.delete(what);
    this.report();
  }
  report(closed = false) {
    return send("client_state", { page, dirty: this.unsaved.size > 0, hidden: document.hidden, closed }).catch(() => {});
  }
  /** 窓の × と「終了」 */
  async askClose() {
    if (this.closing) return;
    this.closing = true;
    const { busy } = (await this.ask("job")) || { busy: [] };
    const what = busy.join("、");
    if (busy.length && !(await P.message("question", this.name, `${what}の途中です。中断して終了しますか？\n（取り込んだ途中のものは残りません）`))) {
      this.closing = false;
      return;
    }
    await this.native("quit", { reason: busy.length ? `窓を閉じた（${what}を中断）` : "窓を閉じた" });
  }
}

/** 拾われなかった画面のエラー。番号を付けて残し、窓に出す（窓は落とさない） */
let telling = false;
async function uncaught(message, stack) {
  if (telling || /ResizeObserver/.test(message)) return;
  telling = true;
  try {
    const r = await send("client_error", { message, stack }, { screen: window.AINPUT?.current?.name || "" });
    window.AINPUT?.errorDialog(r.event_id, r.message);
  } catch { /* 知らせる先が無い */ }
  telling = false;
}
addEventListener("error", (e) => uncaught(String(e.message), e.error?.stack || ""));
addEventListener("unhandledrejection", (e) => uncaught(String(e.reason?.message || e.reason), e.reason?.stack || ""));

// 読み直し・ページの印刷・右クリックの一覧は、ブラウザーの働きなので止める（文字の欄の右クリックは残す）
addEventListener("keydown", (e) => {
  if (e.key === "F5" || (e.ctrlKey && ["r", "p", "s", "j", "u", "g", "f"].includes(e.key.toLowerCase()))) e.preventDefault();
}, true);
addEventListener("contextmenu", (e) => { if (!e.target.closest("input, textarea") && !String(getSelection())) e.preventDefault(); });
for (const name of ["dragover", "drop"]) addEventListener(name, (e) => e.preventDefault());

const boot = (await send("boot")).value;
const app = (window.AINPUT = new App(boot));
window.AINPUTDesktop = { closeRequested: () => { native("close_ack"); app.askClose(); } };
await app.refresh();
app.report();
setInterval(() => app.report(), 20000);
document.addEventListener("visibilitychange", () => app.report());
