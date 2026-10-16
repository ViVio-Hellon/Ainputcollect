// 「設定」タブ ── 置き場所（元フォルダ・CSV の保存先・ログの置き場所）を決める
// 使えるかどうかの判断はサーバー（app/services/places.py）がする。ここは並べて送るだけ。
import { api } from "./api.js";
import { runDiag } from "./diag.js";
import { $, busy, el, showError, toast } from "./ui.js";

let loaded = false;
let onSaved = () => {};
const LEVEL_TEXT = { ok: "使えます", warn: "注意", bad: "使えません" };

function field(key) { return document.querySelector(`.place[data-key="${key}"]`); }

function paintChecks(checks) {
  for (const c of checks || []) {
    const box = field(c.key);
    if (!box) continue;
    const line = box.querySelector(".place-check");
    line.hidden = false;
    line.className = `place-check place-${c.level}`;
    line.replaceChildren(el("b", { text: LEVEL_TEXT[c.level] || c.level }),
      el("span", { text: ` ${c.text}` }), el("span", { class: "mono muted", text: c.is_default ? `（既定: ${c.path}）` : "" }));
  }
}

function paint(data) {
  const box = $("places");
  box.replaceChildren();
  for (const p of data.places) {
    const input = el("input", { class: "input input-path", id: `place-${p.key}`, spellcheck: "false",
      autocomplete: "off", placeholder: `空なら既定: ${p.default}` });
    input.value = p.value;
    const pick = el("button", { type: "button", class: "btn", text: "参照…" });
    pick.addEventListener("click", () => browse(p.key, pick));
    const open = el("button", { type: "button", class: "btn btn-quiet", text: "開く" });
    open.addEventListener("click", () => openFolder(p.key, open));
    const now = el("p", { class: "hint" },
      "いま使っている場所: ", el("span", { class: "mono", text: p.path }),
      el("span", { text: `（${p.origin_label}${p.env ? `・${p.env}` : ""}）` }));
    box.append(el("div", { class: "place card-sub", dataset: { key: p.key } },
      el("label", { class: "label", for: input.id, text: p.label }),
      el("div", { class: "row" }, input, pick, open),
      el("p", { class: "place-check", hidden: true }),
      now));
  }
  $("settings-file").textContent = data.file;
  const status = data.log || {};
  $("log-status").textContent = status.fallback
    ? `ログ: ${status.fallback}。いまはこの端末の ${status.default_dir} へ書いています（5分ごとに元の先を試します）。`
    : "";
  $("log-status").hidden = !status.fallback;
  if (data.problem) toast(data.problem, "bad");
}

function values() {
  const out = {};
  for (const node of document.querySelectorAll(".place")) {
    out[node.dataset.key] = node.querySelector("input").value.trim();
  }
  return out;
}

export async function loadSettings() {
  try {
    paint(await api("GET", "/api/settings"));
    loaded = true;
  } catch (err) { showError(err); }
}

async function browse(key, button) {
  await busy(button, async () => {
    try {
      toast("フォルダーを選ぶ画面を出しました（ほかの窓の裏に出ることがあります）。", "info", 4000);
      const data = await api("POST", "/api/settings/browse", { key, initial: $(`place-${key}`).value });
      if (!data.cancelled) {
        $(`place-${key}`).value = data.path;
        await check();
      }
    } catch (err) { showError(err); }
  });
}

async function openFolder(key, button) {
  const which = { source_dir: "source", export_dir: "export", log_dir: "log" }[key];
  await busy(button, async () => {
    try {
      const data = await api("POST", "/api/open-folder", { which });
      toast(`開きました: ${data.opened}`, "info");
    } catch (err) { showError(err); }
  });
}

async function check() {
  try {
    const data = await api("POST", "/api/settings/check", { values: values() });
    paintChecks(data.checks);
  } catch (err) { showError(err); }
}

async function save(body) {
  try {
    const data = await api("POST", "/api/settings", body);
    paint(data);
    paintChecks(data.checks);
    toast(data.message + (data.changes.length ? `\n${data.changes.join("\n")}` : ""), "ok", 9000);
    onSaved(data);
  } catch (err) {
    const payload = err.payload || {};
    if (payload.checks) paintChecks(payload.checks);
    if (payload.can_force && confirm(`${err.message}\n\n共有フォルダーに一時的に届かないだけなら、このまま保存できます。保存しますか？`)) {
      await save({ ...body, force: true });
      return;
    }
    showError(err);
  }
}

export function startSettings({ saved }) {
  onSaved = saved || onSaved;
  $("settings-check").addEventListener("click", (e) => busy(e.currentTarget, check));
  $("diag-run").addEventListener("click", (e) => busy(e.currentTarget, diag));
  $("settings-save").addEventListener("click", (e) => busy(e.currentTarget, () => save({ values: values() })));
  $("settings-reset").addEventListener("click", (e) => {
    if (!confirm("3つの置き場所を既定（config/ainput.json の値・この端末の既定）に戻しますか？")) return;
    busy(e.currentTarget, () => save({ reset: true }));
  });
}

async function diag() {
  $("diag-summary").textContent = "確かめています…";
  const result = await runDiag();
  const list = $("diag-list");
  list.hidden = !result.checks.length;
  list.replaceChildren(...result.checks.map((c) => el("li", { class: c.ok ? "diag-ok" : "diag-bad" },
    el("b", { text: c.ok ? "届く" : "届かない" }), el("span", { text: ` ${c.name}` }),
    el("span", { class: "mono muted", text: ` ${c.path} — ${c.detail}` }))));
  const bad = result.checks.filter((c) => !c.ok);
  $("diag-summary").textContent = !result.alive ? result.message
    : `${result.message || (bad.length ? `${bad.length}件が届きませんでした` : "すべて届きました")}${result.id ? `（ログの番号 ${result.id}）` : ""}`;
  if (bad.some((c) => c.seen === "not_reached")) {
    toast("一部の要求がアプリに届いていません。ブラウザーの拡張機能（広告ブロックなど）やセキュリティソフトが止めている可能性があります。結果の画面を管理者に見せてください。", "bad");
  }
}

export function settingsShown() { if (!loaded) loadSettings(); }
