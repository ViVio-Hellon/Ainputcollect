// サーバーとのやりとりの窓口（python-web-tools の api.js と同じ約束）
// - 鍵（X-Tool-Token）を付ける。どの画面・どのタブからかを X-Screen / X-Tab で伝える
//   （出来事の記録の「どの画面」「それまでの経過」に使う）
// - 断られたら、サーバーの文言（error.message）をそのまま持った ApiError を投げる
// - 画面が古くなった（サーバーが再起動した）ときは onStale を呼ぶ
// - **繋がらなかったときは、すぐ /api/health で確かめて理由を言い分ける**
//     アプリは動いている → 通信が途中で切れた（その場で記録へ送る）
//     アプリが居ない     → 止まっている（帯を出す。記録は次に繋がったときに送る）

export class ApiError extends Error {
  constructor(message, status, code, payload) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.payload = payload;
    this.eventId = (payload && (payload.event_id || (payload.error && payload.error.event_id))) || "";
  }
}

// この画面（タブ）の番号。サーバーは画面ごとに心拍を数え、記録はこの番号で経過を絞る
export const screenId = Math.random().toString(36).slice(2, 10);
let screenName = "";
export function setScreen(name) { screenName = name; }
export function currentScreen() { return screenName; }

let staleHandler = () => {};
export function onStale(handler) { staleHandler = handler; }
let downHandler = () => {};
export function onDown(handler) { downHandler = handler; }
let cutReporter = async () => "";
let downRecorder = () => {};
export function onConnectionTrouble({ cut, down }) {
  if (cut) cutReporter = cut;
  if (down) downRecorder = down;
}

export function headers(extra = {}) {
  return {
    "X-Tool-Token": window.APP.token,
    // 見出しには ASCII しか載らないので、画面の名前（日本語）は % で包む
    "X-Screen": encodeURIComponent(screenName),
    "X-Tab": screenId,
    ...extra,
  };
}

// アプリが動いているか（3秒で見切る）
export async function appAlive() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 3000);
  try {
    const res = await fetch("/api/health", { cache: "no-store", signal: ctrl.signal });
    return res.ok;
  } catch (e) {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

const OP_NAMES = {
  "POST /api/collect": "取込",
  "POST /api/export": "CSVに保存",
  "GET /api/lot": "ロット履歴を探す",
  "POST /api/settings": "置き場所を保存",
};

export async function api(method, path, body, { quiet = false } = {}) {
  const h = headers();
  if (body !== undefined) h["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(path, {
      method, headers: h, cache: "no-store",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    if (quiet) throw new ApiError("アプリ（Python）に繋がりません。", 0, "offline", null);
    const what = OP_NAMES[`${method} ${path.split("?")[0]}`] || `${method} ${path.split("?")[0]}`;
    if (await appAlive()) {
      const id = await cutReporter(what, String(e && e.message || e));
      const err = new ApiError(`通信が途中で切れました（アプリは動いています）。もう一度押してください。${id ? `（番号 ${id}）` : ""}`,
        0, "cut", { event_id: id });
      throw err;
    }
    downRecorder(what);
    downHandler();
    throw new ApiError("アプリ（Python）が止まっています。Start.vbs で起動し直してから、上の帯の［画面を読み込み直す］を押してください。",
      0, "offline", null);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok) {
    const err = (data && data.error) || {};
    if (data && data.reload) staleHandler();
    const message = err.message || (data && data.message) || `エラーが起きました（${res.status}）`;
    throw new ApiError(message, res.status, err.code || (data && data.reason) || "", data);
  }
  return data;
}

// ロットNO を半角大文字の英数字に揃える（Python の app_core/text_input.to_narrow_alnum と同じ）
export function toNarrowAlnum(text) {
  let out = "";
  for (const ch of text || "") {
    const code = ch.codePointAt(0);
    let c = ch;
    if (code >= 0xff10 && code <= 0xff19) c = String.fromCharCode(code - 0xff10 + 48);
    else if (code >= 0xff21 && code <= 0xff3a) c = String.fromCharCode(code - 0xff21 + 65);
    else if (code >= 0xff41 && code <= 0xff5a) c = String.fromCharCode(code - 0xff41 + 65);
    c = c.toUpperCase();
    if (/^[0-9A-Z]$/.test(c)) out += c;
  }
  return out;
}

// 年月の欄: 全角の数字も半角にして、数字だけ残す
export function toDigits(text) {
  let out = "";
  for (const ch of text || "") {
    const code = ch.codePointAt(0);
    const c = code >= 0xff10 && code <= 0xff19 ? String.fromCharCode(code - 0xff10 + 48) : ch;
    if (/^[0-9]$/.test(c)) out += c;
  }
  return out;
}
