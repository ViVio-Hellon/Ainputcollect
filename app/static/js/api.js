// サーバーとのやりとりの窓口（python-web-tools の api.js と同じ約束）
// - 鍵（X-Tool-Token）を付ける
// - 断られたら、サーバーの文言（error.message）をそのまま持った ApiError を投げる
// - 画面が古くなった（サーバーが再起動した）ときは onStale を呼ぶ

export class ApiError extends Error {
  constructor(message, status, code, payload) {
    super(message);
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

let staleHandler = () => {};
export function onStale(handler) { staleHandler = handler; }

export async function api(method, path, body) {
  const headers = { "X-Tool-Token": window.APP.token };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(path, {
      method, headers, cache: "no-store",
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    throw new ApiError("アプリ（Python）に接続できません。画面の上の帯を確かめてください。", 0, "offline", null);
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
