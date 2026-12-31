// 前の版（Python 版 VER2.6.3 = ブランチ before-rust）が残したデータを、そのまま引き継げるか。
//   AINPUT_OLD=<before-rust を取り出した場所> node web/test/handover.mjs   （AINPUT_EXE があれば本物の exe で）
// 1. 前の版の処理で 設定・端末IDマスタ・エラー・なぜなぜ を作る  2. 前の版が動いている間は始めない・止められる
// 3. Python の無い PATH で起動して、全部が見える  4. 前の版が書いたファイルを変えない
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { call, exe, open, python } from "./open.mjs";

const old = process.env.AINPUT_OLD;
const tmp = mkdtempSync(join(tmpdir(), "handover"));
const at = (name) => join(tmp, name);
for (const d of ["書き出し先", "マスタ", "共有ログ", "元"]) mkdirSync(at(d));
const env = { AINPUT_LOCAL_DIR: at("local"), AINPUT_SHARED_DIR: at("shared"), AINPUT_OPEN_LOG: at("opened.txt"), COMPUTERNAME: "PC-TEST", AINPUT_QUIET: "1",
  PYTHONUTF8: "1", PYTHONDONTWRITEBYTECODE: "1" };
if (process.platform !== "win32") Object.assign(env, { DISPLAY: process.env.DISPLAY || ":92" });
let bad = 0;
const must = (ok, text) => { console.log(ok ? "合" : "●違い", text); if (!ok) bad++; };
const files = (dir) => readdirSync(dir, { recursive: true }).map((f) => join(dir, String(f))).filter((f) => statSync(f).isFile());

const made = python(["-c", `
import json, sys
from app_core import app_config, event_log, ops
from app import actions
app_config.ensure_local_dirs()
v = json.loads(sys.argv[1])
actions.save_places(v, force=True)
m = actions.master_view()
rows = [dict(r) for r in m["entries"]] + [{"id": "ZZ", "name": "引き継ぎ試験"}]
actions.save_master(rows, m["stamp"])
e = event_log.note("前の版のエラー", kind="error", label="前の版の操作", screen="取込")
actions.save_analysis(e["id"], {"whys": ["前の版で書いた理由"], "measure": "前の版の対策", "status": "doing", "by": ""})
event_log.flush(5)
print(e["id"])
`, JSON.stringify({ source_dir: at("元"), export_dir: at("書き出し先"), log_dir: at("共有ログ"), master_dir: at("マスタ") })], { cwd: old, env: { ...process.env, ...env } });
const id = made.trim().split(/\s+/).at(-1);
console.log("前の版が残したエラー番号", id);
console.log("前の版が書いたログ:", [...files(at("共有ログ")), ...files(at("local"))].map((f) => f.slice(tmp.length)).join(" "));

if (exe) { // 前の版が動いている間
  const lock = at("local/runtime/app.lock");
  const app = spawn(process.platform === "win32" ? "python" : "/usr/bin/python3.12", [join(old, "start_app.py")], { cwd: old, env: { ...process.env, ...env }, stdio: "ignore" });
  const end = new Promise((f) => app.once("exit", f));
  for (let i = 0; i < 80 && !(existsSync(lock) && /"ready":\s*true/.test(readFileSync(lock, "utf8"))); i++) await new Promise((f) => setTimeout(f, 500));
  must(existsSync(lock), "前の版が動いた");
  const second = call(["--launcher-protocol", "1"], env);
  must(second.code === 2 && second.out.includes("already_running_other_mode"), `前の版が動いている間は始めない: ${second.code} ${second.out.trim()}`);
  const stopped = call(["--stop"], env);
  must(stopped.code === 0, `--stop で前の版を止める: ${stopped.code} ${stopped.out.trim()}`);
  await Promise.race([end, new Promise((f) => setTimeout(f, 15000))]);
  must(app.exitCode !== null, "前の版が終わった");
  if (app.exitCode === null) app.kill();
}
const watched = [...files(at("local/logs")), ...files(at("共有ログ")), ...files(at("マスタ")), at("local/settings.json")];
const before = watched.map((f) => readFileSync(f));

// Python の無い PATH で
const sep = process.platform === "win32" ? ";" : ":";
const path = (process.env.PATH || process.env.Path).split(sep).filter((d) => !/python/i.test(d) && !["python.exe", "py.exe"].some((n) => existsSync(join(d, n)))).join(sep);
const { page, go, stop } = await open({ ...env, PATH: path, Path: path });
try {
  await go();
  await page.waitForFunction(() => window.AINPUT?.view);
  const tab = (t) => page.evaluate((t) => AINPUT[t].tabButton.click(), t);
  const text = () => page.evaluate(() => document.getElementById("app").innerText);
  await page.waitForTimeout(800);
  const t = await text();
  must([at("元"), at("書き出し先"), at("共有ログ"), at("マスタ")].every((p) => t.includes(p)), "4つの置き場所を引き継ぐ");
  await page.evaluate(() => AINPUT.settings.showMaster());
  await page.waitForFunction(() => AINPUT.settings.master.loaded);
  must(await page.evaluate(() => AINPUT.settings.master.rows.some((r) => r.id === "ZZ" && r.name === "引き継ぎ試験")), "端末IDマスタを引き継ぐ");
  await tab("logs");
  await page.waitForFunction(() => AINPUT.logs.loaded);
  must(await page.evaluate((id) => AINPUT.logs.rows.some((r) => r.id === id && r.message.includes("前の版のエラー") && r.status_label), id), "前の版のエラーと状態が一覧に出る");
  await page.evaluate((id) => AINPUT.logs.openSheet(id), id);
  await page.locator(".why").waitFor();
  const sheet = await page.evaluate(() => [...document.querySelectorAll(".why textarea")].map((x) => x.value).join("|"));
  must(sheet.includes("前の版で書いた理由") && sheet.includes("前の版の対策"), "前の版のなぜなぜが読める");
} catch (e) { bad++; console.log("止まりました:", e.message); }
await stop();
// ログは追記だけ（前の版が書いた行はそのまま先頭に残る）
watched.forEach((f, i) => must(existsSync(f) && readFileSync(f).subarray(0, before[i].length).equals(before[i]), `そのまま残る: ${f.slice(dirname(tmp).length)}`));
rmSync(tmp, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
console.log(`引き継ぎ: 違い ${bad}`);
process.exit(bad ? 1 : 0);
