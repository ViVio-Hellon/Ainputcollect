// 画面を実際に動かし、前の tkinter 版の窓に出ていた言葉（core/tests/golden/ui_texts.json。45場面）と比べる。
//   cargo build --example dev_server（core で）→ node web/test/ui.mjs [写真の置き場]
//   本物の窓で: AINPUT_EXE=…AinputCollect.exe（Windows）
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { call, exe, open, root } from "./open.mjs";

const golden = JSON.parse(readFileSync(join(root, "core/tests/golden/ui_texts.json")));
const source = join(root, "core/tests/golden/fixtures/terminals");
const shots = process.argv[2];
if (shots) mkdirSync(shots, { recursive: true });
const tmp = mkdtempSync(join(tmpdir(), "ui"));
mkdirSync(join(tmp, "master"));
cpSync(join(root, "config/端末IDマスタ.csv"), join(tmp, "master/端末IDマスタ.csv"));
// 見本を取った PC には、CSV の既定の保存先がもうあった。同じ状態から始める
mkdirSync(join(homedir(), process.platform === "win32" ? "Documents" : "", "アイカス実績照会"), { recursive: true });
const at = (name) => join(tmp, name);
const env = { AINPUT_LOCAL_DIR: at("local"), AINPUT_EXPORT_DIR: at("export"), AINPUT_MASTER_DIR: at("master"), AINPUT_SHARED_DIR: at("shared"),
  AINPUT_LOG_DIR: at("logs"), AINPUT_OPEN_LOG: at("opened.txt"), AINPUT_SOURCE_DIR: source, AINPUT_APP_ROOT: root, COMPUTERNAME: "PC-TEST", AINPUT_QUIET: "1" };

const { page, go, ready, ended, stop } = await open(env, () => { // 見本と同じ 2024/07/20 にする
  const Real = Date, shift = new Real(2024, 6, 20, 12).getTime() - Real.now();
  window.Date = class extends Real { constructor(...a) { a.length ? super(...a) : super(Real.now() + shift); } };
});
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => { if (m.type() === "error" && !/favicon/.test(m.text() + m.location().url)) errors.push(m.text()); });

const version = /version = "(.+?)"/.exec(readFileSync(join(root, "core/Cargo.toml")))[1];
// 場所の書き方（\\ と /）と、この PC の既定の場所は、比べる前にそろえる
const slash = (t) => t.replaceAll("\\", "/");
const norm = (t) => slash(t.replaceAll("\u00a0", " ")).replaceAll(slash(source), "<元>").replaceAll(slash(tmp), "<TMP>")
  .replaceAll(slash(root), "<本体>").replaceAll(slash(homedir()), "<自分>").replaceAll("/home/user/Ainputcollect", "<本体>").replaceAll("/root/", "<自分>/").replaceAll("<自分>/Documents/", "<自分>/").replaceAll(version, "<版>")
  .replace(/[EROIWC]\d{4}-\d{4}-[0-9A-Z]{3}/g, "<番号>").replace(/取込 \d{4}\/\d\d\/\d\d \d\d:\d\d/g, "取込 <時刻>")
  .replace(/_\d{8}-\d{6}(_\d+)?\.(csv|html)/g, "_STAMP.$2");
const deep = (v) => (typeof v === "string" ? norm(v) : Array.isArray(v) ? v.map(deep) : v);

/** 見えている言葉を、見本と同じ形で集める */
const collect = (scope) => page.evaluate((scope) => {
  const wins = document.querySelectorAll(".win:not([data-message])");
  const top = scope === "win" ? wins[wins.length - 1] : document.getElementById("app");
  const out = [];
  const walk = (n) => {
    if (n.hidden || getComputedStyle(n).display === "none") return;
    const c = n.classList;
    if (n.table) { out.push(["table", n.table.columns.map((x) => x.text), n.table.rows.map((r) => r.map((x) => String(x ?? "")))]); return; }
    if (n.combo) { out.push(["combo", n.combo.input.value, n.combo.values]); return; }
    if (c.contains("tabs")) { out.push(["tabs", [...n.children].map((b) => b.textContent), ""]); return; }
    if (c.contains("wbar")) return;
    if (n.tagName === "BUTTON") { out.push(["button", n.textContent, n.disabled ? "disabled" : ""]); return; }
    if (n.tagName === "SELECT") { out.push(["combo", n.value, [...n.options].map((o) => o.text)]); return; }
    if (n.tagName === "TEXTAREA") { out.push(["textarea", n.value, ""]); return; }
    if (n.tagName === "INPUT") { if (n.type === "text") out.push(["entry", n.value, ""]); return; }
    if (c.contains("t")) { if (n.textContent) out.push(["text", n.textContent, ""]); return; }
    for (const x of n.children) walk(x);
  };
  walk(top);
  return out;
}, scope);

let said = [], bad = 0, count = 0;
/** 出ている知らせを読んで、押す */
async function answer(want = "OK") {
  const w = page.locator(".win[data-message]").last();
  await w.waitFor();
  const kind = await w.getAttribute("data-message");
  said.push([{ info: "showinfo", warning: "showwarning", question: "askyesno" }[kind], await w.locator(".wbar b").textContent(), norm(await w.locator("p").textContent())]);
  await w.getByRole("button", { name: want, exact: true }).click();
}
// 「確かめる」は、届かない共有フォルダーだと数秒かかる。終わってから読む
const settle = async () => { await page.waitForFunction(() => !window.AINPUT?.settings?.busy).catch(() => {}); await page.waitForLoadState("networkidle"); await page.waitForTimeout(150); };
async function step(name, { scope = "app", ignore = () => false } = {}) {
  await settle();
  const want = golden.find((g) => g.step === name);
  const got = deep(await collect(scope));
  const key = (x) => JSON.stringify(x);
  const rest = deep(want.texts).filter((x) => !ignore(x)).map(key), extra = [];
  for (const g of got.filter((x) => !ignore(x)).map(key)) { const i = rest.indexOf(g); if (i >= 0) rest.splice(i, 1); else extra.push(g); }
  const talk = key(deep(want.said)) === key(said);
  count++;
  if (rest.length || extra.length || !talk) {
    bad++;
    console.log(`● ${name}`);
    for (const x of rest) console.log("   無い  ", x.slice(0, 400));
    for (const x of extra) console.log("   余分  ", x.slice(0, 400));
    if (!talk) console.log("   知らせ 見本", key(want.said), "\n          いま", key(said));
  }
  said = [];
  if (shots) await page.screenshot({ path: join(shots, `${name}.png`) });
}
const must = (ok, text) => { if (!ok) { bad++; console.log(`● ${text}`); } };
const press = (name) => page.locator("#app").getByRole("button", { name, exact: true }).locator("visible=true").click();
const inWin = (name) => page.locator(".win").last().getByRole("button", { name, exact: true }).click();
const tab = (t) => page.evaluate((t) => AINPUT[t].tabButton.click(), t);
const dates = page.locator(".import input.date");
const TABS = [["import", "imports"], ["terminals", "terminals"], ["cancels", "cancels"], ["reasoned", "reasoned"], ["sheet", "sheet"], ["lot", "lot"], ["settings", "settings"]];
const each = async (prefix) => { for (const [n, t] of TABS) { await tab(t); await step(`${prefix}_${n}`); } };
const terminal = (i) => page.locator(".filter select").selectOption({ index: i });
const row = (host, i) => page.locator(`${host} .tr`).nth(i);

try {
  await go();
  await page.waitForFunction(() => window.AINPUT?.view);
  await page.evaluate(() => { // 押したものを控え、フォルダー選びだけ代わりに答える
    const real = AINPUT.native;
    window.native = [];
    AINPUT.native = async (name, args) => { window.native.push([name, args]); return name === "pick_folder" ? window.nativeAnswer ?? null : real(name, args); };
  });
  if (exe) must(ready.app_id === "nlm.ainput-collect" && ready.mode === "desktop" && !ready.reused, "ready の形");
  await each("before");
  await tab("imports");
  await dates.nth(0).fill("2024/07/01");
  await dates.nth(1).fill("");
  await press("取り込む");
  await step("refused_import", { ignore: (x) => x[0] === "entry" }); // 見本は欄を変えずに空を渡した場面
  must(await dates.nth(1).evaluate((n) => n === document.activeElement), "断ったあと、終了日の欄に移る");
  await press("先月");
  await step("quick_last_month");
  await dates.nth(0).fill("2024/7/1");
  await dates.nth(0).press("Tab");
  await dates.nth(1).fill("２０２４０７０３");
  await dates.nth(1).press("Enter");
  await page.waitForFunction(() => AINPUT.view.loaded && !AINPUT.imports.watching);
  await each("loaded");
  await tab("imports");
  await page.locator(".import .datefield button").nth(1).click();
  await step("calendar", { scope: "win" });
  for (const k of ["ArrowLeft", "ArrowUp", "PageUp", "PageDown", "ArrowDown"]) await page.keyboard.press(k);
  await page.keyboard.press("Enter");
  must((await dates.nth(1).inputValue()) === "2024/07/02", "カレンダーを矢印と Enter で選べる");
  await dates.nth(1).press("F4");
  await page.locator(".cal .day", { hasText: /^3$/ }).first().click();
  must((await dates.nth(1).inputValue()) === "2024/07/03", "カレンダーを押して選べる");

  await tab("cancels");
  await row(".split", 0).click();
  await step("cancel_detail");
  const lot = page.locator(".combo input").first();
  await lot.fill("ｚｚｚ-9");
  await lot.press("Enter");
  await step("cancel_missing");
  await press("格納シートと同じ表（107列）");
  await step("sheet_window", { scope: "win" });
  for (let i = 0; i < 4; i++) await inWin("▶");
  await step("sheet_window_page5", { scope: "win" });
  await page.locator(".win .x").click();
  await row(".split", 0).click();
  await press("印刷…");
  await step("print_dialog", { scope: "win" });
  await inWin("印刷する");
  await settle();
  must(existsSync(join(tmp, "opened.txt")), "印刷の紙を開く");
  await press("CSVに保存");
  await answer();
  await step("cancel_csv");
  await tab("terminals");
  await press("キャンセル一覧");
  await answer();
  await step("split_csv");
  await tab("lot");
  const no = page.locator("#app input.mono:visible").first();
  const search = async (t) => { await no.fill(t); await no.press("Enter"); };
  await search("a000001");
  await step("lot_found");
  await search("NOTHING1");
  await step("lot_missing");
  await search("A000001");
  await settle();
  await terminal(1); // HH
  await each("filtered");
  await terminal(3); // （空白）
  await tab("cancels");
  await step("filtered_empty_cancels");
  await tab("lot");
  await step("filtered_empty_lot");
  await press("全部の端末に戻す");
  await tab("terminals");
  await press("端末IDマスタを直す");
  await step("master", { ignore: (x) => x[1] === "全部の端末に戻しました" });

  const id = page.locator(".form input").nth(0), line = page.locator(".form input").nth(1);
  // 見本は「選んだあとの欄」が Tk の都合で空のまま断られた場面。ここでは同じ断りを、空の欄で確かめる
  await line.fill("L-9");
  await press("追加・変更");
  await answer();
  await row(".master", 0).click();
  await step("master_dirty");
  await id.fill("hh");
  await line.fill("新しい");
  await press("追加・変更");
  await step("master_added");
  const state = () => JSON.parse(readFileSync(join(tmp, "local/runtime/state.json"))).state;
  await page.waitForTimeout(400);
  must(state() === "busy", "直しかけの間は、止める頼みを断れる（busy）");
  if (exe) { const r = call(["--stop"], env); must(r.code === 3, `直しかけの間の --stop は 3: ${r.code} ${r.out}`); }
  await press("保存");
  await answer();
  await step("master_saved");
  await page.waitForTimeout(400);
  must(state() === "ready", "保存したら ready に戻る");

  await press("置き場所");
  await press("確かめる");
  await step("settings_checked");
  const places = page.locator(".place input");
  await places.nth(1).fill("相対");
  await press("保存");
  await answer();
  await step("settings_refused");
  await places.nth(1).fill("");
  await press("保存");
  await answer("はい");
  await answer();
  await step("settings_saved");
  await page.evaluate((v) => { window.nativeAnswer = v; }, at("export"));
  await press("参照…").catch(() => page.locator(".place button", { hasText: "参照…" }).nth(1).click());
  await settle();
  must((await places.nth(1).inputValue()) === at("export"), "参照… で選んだ場所が欄に入る");
  await places.nth(1).fill("");

  // 思わぬエラー → 番号 → ログ → なぜなぜ
  await page.evaluate(() => { AINPUT.run("試しの操作", "無い頼み"); });
  await step("error_dialog", { scope: "win" });
  await page.keyboard.press("Escape");
  await tab("logs");
  const range = page.locator("#app input.date:visible");
  const real = (n) => { const t = new Date(Date.now() + n * 86400000); return `${t.getFullYear()}/${String(t.getMonth() + 1).padStart(2, "0")}/${String(t.getDate()).padStart(2, "0")}`; };
  await settle();
  await range.nth(1).fill(real(0));
  await range.nth(1).press("Enter");
  await settle();
  await range.nth(0).fill(real(-6));
  await range.nth(0).press("Enter");
  await settle();
  // 日付・件数・エラーの文は走らせるたびに違うので、それ以外を比べる
  await step("logs", { ignore: (x) => x[0] === "table" || /^\d{4}[/-]\d\d[/-]\d\d/.test(x[1]) });
  must((await page.locator(".tr.error:visible").count()) >= 1, "ログの一覧にエラーが出る");
  await row(".pages-host > .page:not([hidden])", 0).dblclick();
  await page.locator(".why").waitFor();
  const own = ["例外", "コードの場所", "かかった時間", "そのときの状態", "取り込んでいた期間", "版", "要求の番号", "それまでの経過（同じ窓の前30分・後5分。起動・終了・取込の結果も並びます）"];
  const labels = deep(await collect("win")).map((x) => x[1]);
  const names = golden.find((g) => g.step === "why_sheet").texts.filter((x) => x[0] !== "text" || own.includes(x[1]) || /^(なぜ|対策|状態|書いた人|直接|起きた|その前|トレース|まだ|何|いつ|種類|どの|番号)/.test(x[1])).filter((x) => x[0] !== "textarea");
  for (const x of names) must(labels.includes(x[1]), `why_sheet に「${x[1]}」が無い`);
  count++;
  if (shots) await page.screenshot({ path: join(shots, "why_sheet.png") });
  await page.locator(".why textarea:not(.trace)").first().fill("試し");
  await inWin("残す");
  await answer();
  must(/なぜなぜを残しました/.test(said.pop()[2]), "なぜなぜを残せる");
  await settle();
  await page.locator(".win .x").click();
  must(readdirSync(join(tmp, "logs/AinputCollect")).length > 0, "ログの置き場所に書く");
  await press("CSVに書き出す");
  await answer();
  must(/件をCSVに書き出しました/.test(said.pop()[2]), "ログを CSV に書き出せる");

  // 拾われなかった画面のエラーも番号が付く
  await page.evaluate(() => { setTimeout(() => { throw new Error("試し"); }, 0); });
  await page.getByText("思わぬエラーが起きました", { exact: true }).waitFor();
  must(errors.length === 1 && errors.pop().includes("試し"), `画面のエラー: ${errors}`);
  await page.keyboard.press("Escape");
  // 列を探す・Ctrl+→・絞り込みの替わり・終了
  await tab("sheet");
  await settle();
  const find = page.locator("#app .wide:visible input");
  await find.fill("DB");
  await find.press("Enter");
  must((await page.locator("#app .wide:visible .th").last().textContent()).includes("[DB]"), "列を探せる");
  await row("#app .wide:visible", 0).click();
  await page.keyboard.press("Control+ArrowLeft");
  must((await page.locator("#app .wide:visible .row").textContent()).includes("8 / 9"), "Ctrl+← で列の組が替わる");
  must(!errors.length, `画面のエラー: ${errors}`);
  await press("終了").catch(() => {}); // 本物の窓は、押した返事の前に閉じることがある
  if (exe) must((await ended()) === 0, "「終了」で終わる（終了コード 0）");
  else await settle();
  if (!exe) must((await page.evaluate(() => native.at(-1)[0])) === "quit", "終了を頼む");
} catch (e) {
  bad++;
  console.log("止まりました:", e.message);
  if (shots) await page.screenshot({ path: join(shots, "stopped.png") }).catch(() => {});
}
await stop();
rmSync(tmp, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
console.log(`${count} 場面・違い ${bad}`);
process.exit(bad || count !== golden.length ? 1 : 0);
