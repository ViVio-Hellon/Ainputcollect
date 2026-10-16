// 画面の小さな部品（どのタブからも使う）
import { ApiError } from "./api.js";

export const $ = (id) => document.getElementById(id);

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children) if (child !== null && child !== undefined) node.append(child);
  return node;
}

// 知らせ。action = { label, run } を渡すとボタンを付ける（「ログで見る」など）
export function toast(text, kind = "info", ms, action) {
  const box = el("div", { class: `toast toast-${kind}`, role: kind === "bad" ? "alert" : "status" },
    el("span", { text }));
  if (action) {
    const go = el("button", { type: "button", class: "toast-action", text: action.label });
    go.addEventListener("click", () => { box.remove(); action.run(); });
    box.append(go);
  }
  const close = el("button", { type: "button", "aria-label": "閉じる", text: "×" });
  close.addEventListener("click", () => box.remove());
  box.append(close);
  $("toasts").append(box);
  const life = ms ?? (kind === "bad" ? 0 : kind === "ok" ? 5000 : 6000);
  if (life) setTimeout(() => box.remove(), life);
}

// エラー番号を持っていれば「ログで見る」を付ける（なぜなぜシートへ）
let openLog = null;
export function onOpenLog(handler) { openLog = handler; }

export function showError(err) {
  const message = err instanceof ApiError ? err.message : String(err && err.message ? err.message : err);
  const id = err && err.eventId;
  toast(message, "bad", undefined, id && openLog ? { label: "ログで見る", run: () => openLog(id) } : undefined);
}

export async function busy(button, work) {
  // 押したボタンを処理中は押せなくする（二重に送らない）
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try { return await work(); } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}
