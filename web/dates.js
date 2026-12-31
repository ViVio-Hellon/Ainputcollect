// 日付と入力文字の扱い（部品に触らない計算だけ。日付は「2024-07-01」の文字で持つ）

const pad = (n, w = 2) => String(n).padStart(w, "0");
const iso = (y, m, d) => `${pad(y, 4)}-${pad(m)}-${pad(d)}`;
const utc = (y, m, d) => { const t = new Date(Date.UTC(2000, m - 1, d)); t.setUTCFullYear(y, m - 1, d); return t; };
const ofUtc = (t) => iso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
export const split = (day) => day.split("-").map(Number);

export const today = () => { const t = new Date(); return iso(t.getFullYear(), t.getMonth() + 1, t.getDate()); };
export const fmt = (day) => (day ? day.replaceAll("-", "/") : "");
export const addDays = (day, n) => { const [y, m, d] = split(day); return ofUtc(utc(y, m, d + n)); };
export const lastDay = (y, m) => utc(y, m + 1, 0).getUTCDate();
export const firstOf = (day) => `${day.slice(0, 8)}01`;
export const endOf = (day) => { const [y, m] = split(day); return iso(y, m, lastDay(y, m)); };
export const weekday = (day) => { const [y, m, d] = split(day); return utc(y, m, d).getUTCDay(); };
export const daysBetween = (a, b) => Math.round((utc(...split(b)) - utc(...split(a))) / 86400000);

export function addMonths(day, n) {
  const [y, m, d] = split(day);
  const index = y * 12 + m - 1 + n;
  const [year, month] = [Math.floor(index / 12), ((index % 12) + 12) % 12 + 1];
  return iso(year, month, Math.min(d, lastDay(year, month)));
}

/** 日曜始まり 6週ぶん（42日）。前後の月の日も入る */
export function monthCells(year, month) {
  const first = iso(year, month, 1);
  const start = addDays(first, -weekday(first));
  return Array.from({ length: 42 }, (_, i) => addDays(start, i));
}

const digits = (text) => text.replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0));

/** 2024/07/01・2024-7-1・20240701・２０２４年７月１日 → 2024-07-01。読めなければ null */
export function parseDay(text) {
  const v = digits((text || "").trim()).replaceAll("／", "/").replaceAll("－", "-").replaceAll(" ", "");
  const m = /^(\d{4})[/\-.年]?(\d{1,2})[/\-.月]?(\d{1,2})日?$/.exec(v);
  if (!m) return null;
  const [y, mo, d] = m.slice(1).map(Number);
  return y > 0 && mo >= 1 && mo <= 12 && d >= 1 && d <= lastDay(y, mo) ? iso(y, mo, d) : null;
}

/** 期間の名前（2024年07月分 / 2024/07/01〜2024/07/15 / 2024/07/01） */
export function spanLabel(start, end) {
  if (start === firstOf(start) && end === endOf(start)) return `${start.slice(0, 4)}年${start.slice(5, 7)}月分`;
  return start === end ? fmt(start) : `${fmt(start)}〜${fmt(end)}`;
}

const narrow = (text) => (text || "")
  .replace(/[０-９Ａ-Ｚａ-ｚ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0)).replace(/[a-z]/g, (c) => c.toUpperCase());
/** 半角の大文字にそろえ、英数字だけ残す（ロットNO の欄） */
export const toNarrowAlnum = (text) => narrow(text).replace(/[^0-9A-Z]/g, "");
/** 前後の空白を除き、全角の英数字を半角の大文字に（端末ID） */
export const normalizeId = (text) => narrow((text || "").trim());
