/*
  errors.js — 画面（ブラウザー）で起きたこと・繋がらなかったことを、サーバーの記録へ届ける
  （ViVio-Hellon/vba-daily-report-python-migration の errors.js と同じ考え方）

  1. 直前に押したもの・選んだものを15件だけ覚えておく（パンくず）
     ── なぜなぜの「その前に何をしていたか」。**打った値は覚えない**（押したボタンの名前だけ）
  2. JS の例外・拾われなかった失敗を、パンくずを添えて /api/log/client へ送る
  3. **アプリに繋がらなかったとき**（「取り込む」で接続できない など）は、その場では
     送れないので、この端末のブラウザーに覚えておき、次に繋がったときに送る。
     起きた時刻のまま送るので、記録の経過には「アプリの終了 → 繋がらなかった」の順に並ぶ。
     覚えておく先は **127.0.0.1 のクッキー**（localStorage はポートごとに分かれるので、
     起動し直してポートが 8733 → 8734 に変わると読めなくなる。クッキーはポートで分かれない）
*/
import { currentScreen, headers, screenId } from "./api.js";

const KEEP = 15;
const crumbs = [];
const MAX_SEND = 20;
const PENDING_COOKIE = "ainput_pending";
const PENDING_MAX = 4;          // クッキーは4KBまで。1件はおよそ600字に収める
let sent = 0;
const recent = new Map();
const HARMLESS = [/ResizeObserver loop/i, /^Script error\.?$/i];

// サーバーと同じ形の「この端末の時刻」（タイムゾーンを付けない）
export function localStamp(d = new Date()) {
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}

function nameOf(node) {
  if (!node) return "";
  const text = (node.getAttribute("aria-label") || node.textContent || node.value || "")
    .replace(/\s+/g, " ").trim().slice(0, 30);
  return [text, node.id ? `#${node.id}` : ""].filter(Boolean).join(" ");
}

export function remember(what) {
  crumbs.push(`${localStamp().slice(11, 19)} ${what}`);
  if (crumbs.length > KEEP) crumbs.shift();
}

export function trail() { return crumbs.slice(); }

// サーバーへ送る。api() を使わない（送れなかったときにまた送ろうとしないように）
async function post(body) {
  const res = await fetch("/api/log/client", {
    method: "POST", cache: "no-store",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ screen: currentScreen(), tab: screenId, crumbs: trail(),
      version: (window.APP && window.APP.version) || "", ...body }),
  });
  if (!res.ok) throw new Error(String(res.status));
  const data = await res.json();
  return (data && data.id) || "";
}

// 通信が途中で切れた（アプリは動いている）。番号を返す
export async function reportCut(what, detail, info = {}) {
  const reached = info.seen === "not_reached" ? "要求がアプリに届いていない" : "通信が途中で切れた";
  try {
    return await post({ kind: reached, label: `${what}（${reached}）`,
      message: `${what}の途中で通信が切れました（アプリは動いていました）: ${detail}`,
      where: info.method && info.path ? `${info.method} ${info.path}（要求の番号 ${info.req}）` : "",
      at: localStamp() });
  } catch (e) { return ""; }
}

function encode(list) {
  const bytes = new TextEncoder().encode(JSON.stringify(list));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function decode(text) {
  const bin = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0))));
}

function readPending() {
  try {
    const hit = document.cookie.split("; ").find((c) => c.startsWith(`${PENDING_COOKIE}=`));
    const list = hit ? decode(hit.slice(PENDING_COOKIE.length + 1)) : [];
    return Array.isArray(list) ? list : [];
  } catch (e) { return []; }
}

function writePending(list) {
  try {
    if (!list.length) {
      document.cookie = `${PENDING_COOKIE}=; Max-Age=0; Path=/; SameSite=Strict`;
      return;
    }
    let keep = list.slice(-PENDING_MAX);
    let value = encode(keep);
    while (value.length > 3800 && keep.length > 1) { keep = keep.slice(1); value = encode(keep); }
    document.cookie = `${PENDING_COOKIE}=${value}; Max-Age=${7 * 86400}; Path=/; SameSite=Strict`;
  } catch (e) { /* 覚えられなくても動く */ }
}

// アプリが居なかった。**次に繋がったときに送る**ので、ブラウザーに覚えておく
export function rememberDown(what, message) {
  const list = readPending();
  // 同じ画面で続けて押しても1件にする（心拍のたびに積もらないように）
  if (list.some((x) => x.tab === screenId && x.label === what)) return;
  list.push({ kind: "アプリに繋がらない", label: what, at: localStamp(), tab: screenId,
    screen: currentScreen(), crumbs: trail().slice(-6),
    message: String(message || `${what}のとき、アプリ（Python）に繋がりませんでした（止まっていました）`).slice(0, 200),
    version: (window.APP && window.APP.version) || "", origin: location.host });
  writePending(list);
}

// 前に送れなかったものを送る（画面を開いたとき）。送れた数を返す
export async function flushPending() {
  const list = readPending();
  if (!list.length) return 0;
  let done = 0;
  const left = [];
  for (const item of list) {
    try {
      const res = await fetch("/api/log/client", { method: "POST", cache: "no-store",
        headers: headers({ "Content-Type": "application/json" }), body: JSON.stringify(item) });
      if (res.ok) done += 1; else left.push(item);
    } catch (e) { left.push(item); }
  }
  writePending(left);
  return done;
}

async function report(kind, message, where, stack, onNumber) {
  if (sent >= MAX_SEND) return;
  if (HARMLESS.some((re) => re.test(message))) return;
  const key = `${message}@${where}`;
  if (Date.now() - (recent.get(key) || 0) < 10_000) return;
  recent.set(key, Date.now());
  sent += 1;
  try {
    const id = await post({ kind, message, where, stack: String(stack || "").slice(0, 6000), at: localStamp() });
    if (id && onNumber) onNumber(id);
  } catch (e) { /* 送れなくても何もしない */ }
}

export function startErrorReport(onNumber) {
  document.addEventListener("click", (event) => {
    const node = event.target.closest && event.target.closest("button, a, [role=tab], summary, input[type=checkbox]");
    if (node) remember(`押した: ${nameOf(node)}`);
  }, true);
  document.addEventListener("submit", (event) => remember(`送った: #${event.target.id || "form"}`), true);
  let shown = false;
  const once = (id) => { if (!shown) { shown = true; onNumber(id); } };
  window.addEventListener("error", (event) => {
    const target = event.target;
    if (target && target !== window && (target.src || target.href)) {
      report("load", `読めなかった: ${target.src || target.href}`, "", "", once);
      return;
    }
    const where = event.filename ? `${event.filename.replace(location.origin, "")}:${event.lineno}:${event.colno}` : "";
    report("error", String(event.message || event.error || "エラー"), where, event.error && event.error.stack, once);
  }, true);
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    if (reason && reason.name === "ApiError") return;   // サーバーがもう残している
    report("rejection", String((reason && reason.message) || reason || "失敗"), "", reason && reason.stack, once);
  });
}
