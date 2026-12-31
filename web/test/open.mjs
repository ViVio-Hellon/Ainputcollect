// 画面を開く道具。exe を渡せば本物の窓（Windows の WebView2 へつなぐ）、無ければ試験用の入口（core/examples/dev_server）＋ Chromium
import { createRequire } from "node:module";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createServer } from "node:net";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
const { chromium } = createRequire(import.meta.url)("playwright");

export const root = fileURLToPath(new URL("../..", import.meta.url)).replace(/[\\/]$/, "");
export const exe = process.env.AINPUT_EXE || "";
const suffix = process.platform === "win32" ? ".exe" : "";
const wait = (ms) => new Promise((f) => setTimeout(f, ms));

/** 空いているポート（試験のときだけ。製品はポートを開かない） */
const freePort = () => new Promise((f) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => f(port)); }); });

/** 窓の中（WebView2）へつなぐ口を、試験のあいだだけレジストリの方針で開く（環境変数は効かないことがある）。Actions の PC だけで使う */
const POLICY = String.raw`Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments`;
function debugPort(port) {
  for (const hive of ["HKLM", "HKCU"]) {
    const key = `${hive}\\${POLICY}`;
    const r = spawnSync("reg", port ? ["add", key, "/v", "AinputCollect.exe", "/d", `--remote-debugging-port=${port}`, "/f"] : ["delete", key, "/v", "AinputCollect.exe", "/f"], { encoding: "utf8" });
    if (port && r.status) console.log("方針を書けない:", hive, r.stderr);
  }
}

/** exe を呼んで、終了コードと出た文を返す */
export function call(args, env = {}) {
  const r = spawnSync(exe, args, { env: { ...process.env, AINPUT_QUIET: "1", ...env }, encoding: "utf8", timeout: 90000 });
  return { code: r.status, out: r.stdout };
}

/** 開いて {page, stop, ended} を返す。init は画面の中で先に動かす関数 */
export async function open(env, init = () => {}) {
  if (!exe) {
    const server = spawn(join(root, `core/target/debug/examples/dev_server${suffix}`), [], { stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, ...env } });
    const url = await new Promise((f) => server.stdout.once("data", (d) => f(String(d).trim())));
    const browser = await chromium.launch();
    const page = await browser.newPage({ viewport: { width: 1280, height: 820 } });
    await page.addInitScript(init);
    await page.addInitScript(() => { window.__TAURI__ = { core: { invoke: async () => null } }; });
    const go = () => page.goto(url);
    return { page, go, ended: async () => null, stop: async () => { await browser.close(); server.kill(); } };
  }
  if (process.platform !== "win32" || !process.env.CI) throw new Error("本物の窓の試験は、Windows の Actions で流す（レジストリを一時的に変えるため）");
  const port = await freePort();
  debugPort(port);
  const app = spawn(exe, ["--launcher-protocol", "1"], { stdio: ["ignore", "pipe", "inherit"], env: { ...process.env, ...env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${port}` } });
  const end = new Promise((f) => app.once("exit", f));
  let ready = "";
  app.stdout.on("data", (d) => { ready += d; });
  for (let i = 0; i < 120 && !ready.includes("\n"); i++) await wait(500);
  if (!ready.includes('"event":"ready"')) throw new Error(`窓が使えるようにならない: ${ready}`);
  let browser;
  for (let i = 0; !browser; i++) {
    try { browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`); } catch (e) {
      if (i < 20) { await wait(500); continue; }
      const ps = "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | ForEach-Object { $_.CommandLine }";
      console.log("窓の中へつなげない。WebView2 の起動の引数:\n", spawnSync("powershell", ["-NoProfile", "-Command", ps], { encoding: "utf8" }).stdout.slice(0, 3000));
      app.kill();
      debugPort(0);
      throw e;
    }
  }
  const page = browser.contexts()[0].pages()[0];
  await page.addInitScript(init);
  const go = async () => { await page.reload(); };
  return { page, go, ready: JSON.parse(ready.split("\n")[0]), ended: () => Promise.race([end, wait(20000).then(() => "終わらない")]),
    stop: async () => { await browser.close().catch(() => {}); if (app.exitCode === null) app.kill(); debugPort(0); } };
}
export const python = (args, options) => execFileSync(process.platform === "win32" ? "python" : "/usr/bin/python3.12", args, { encoding: "utf8", ...options });
