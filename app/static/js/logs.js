// 「ログ」タブ ── エラーの一覧・なぜなぜシート・CSV（ViVio-Hellon/vba-daily-report-python-migration の views/logs.js と同じ考え方）
// 何を一覧に出すか・経過をどこまで拾うか・シートの形はサーバー（app_core/event_rules.py）が決める。
// CSV は**ダウンロードしない**。ログの置き場所の「書き出し」に保存して、場所を知らせる。
import { api } from "./api.js";
import { $, busy, el, showError, toast } from "./ui.js";

let loaded = false;
let openId = "";

function isoDay(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function filters() {
  return { start: $("log-start").value, end: $("log-end").value, scope: $("log-scope").value || "errors",
    terminal: $("log-terminal").value, q: $("log-q").value.trim() };
}

function fillSelect(select, items, keep) {
  const before = keep ?? select.value;
  select.replaceChildren(...items.map(([value, label]) => {
    const opt = el("option", { value, text: label });
    if (value === before) opt.selected = true;
    return opt;
  }));
}

const KIND_CLASS = { error: "kind-bad", client: "kind-bad", warn: "kind-warn", refused: "kind-warn", info: "kind-info", op: "" };

function paintList(body) {
  const status = body.status || {};
  $("log-dir").textContent = status.dir || "";
  $("log-fallback").hidden = !status.fallback;
  $("log-fallback").textContent = status.fallback
    ? `${status.fallback} ── いまはこの端末の ${status.default_dir} へ書いています。届けば元の先へ戻ります。` : "";
  fillSelect($("log-scope"), (body.scopes || []).map((s) => [s.key, s.label]), body.filters && body.filters.scope);
  fillSelect($("log-terminal"), [["", "全部の端末"], ...(body.terminals || []).map((t) => [t, t])],
    body.filters && body.filters.terminal);
  const c = body.counts || {};
  $("log-counts").textContent = `${body.start} 〜 ${body.end}: エラー ${c.errors ?? 0}件 / エラー・警告・断り ${c.problems ?? 0}件 / 全部 ${c.all ?? 0}件 ── ${(body.rows || []).length}件を表示`;
  setBadge(body.open_errors);
  const tbody = $("log-rows");
  const rows = body.rows || [];
  if (!rows.length) {
    tbody.replaceChildren(el("tr", {}, el("td", { colspan: "8", class: "muted", text: "この期間・この絞り込みでは記録がありません。" })));
    return;
  }
  tbody.replaceChildren(...rows.map((row) => {
    const state = row.status_label
      ? el("span", { class: `chip ${row.status === "done" ? "chip-ok" : "chip-warn"}`, text: row.status_label })
      : (row.kind === "error" || row.kind === "client") ? el("span", { class: "chip chip-warn", text: "未" }) : "";
    const tr = el("tr", { tabindex: "0", dataset: { id: row.id }, "aria-selected": row.id === openId ? "true" : "false",
      title: `${row.id} のなぜなぜシートを開く` },
      el("td", { text: row.at }), el("td", {}, el("code", { text: row.id })),
      el("td", {}, el("span", { class: `kind ${KIND_CLASS[row.kind] || ""}`, text: row.kind_label }), row.count ? el("span", { class: "muted", title: row.count, text: " ＋" }) : ""),
      el("td", { text: row.terminal }), el("td", { text: row.screen }), el("td", { text: row.label }),
      el("td", { class: "log-message", title: row.message, text: row.message }), el("td", {}, state));
    return tr;
  }));
}

export function setBadge(count) {
  const badge = $("log-badge");
  badge.hidden = !count;
  badge.textContent = count ? String(count) : "";
  badge.title = count ? `まだなぜなぜを済ませていないエラー（この2日）: ${count}件` : "";
}

export async function loadList() {
  const query = new URLSearchParams(Object.entries(filters()).filter(([, v]) => v)).toString();
  try {
    paintList(await api("GET", `/api/log/events?${query}`));
    loaded = true;
  } catch (err) { showError(err); }
}

function kv(box, items) {
  box.replaceChildren(...items.flatMap((item) => [el("dt", { text: item.label }), el("dd", { text: item.value })]));
}

function paintSheet(sheet, body = {}) {
  openId = sheet.id;
  $("log-sheet").hidden = false;
  $("ls-id").textContent = sheet.id;
  kv($("ls-facts"), sheet.facts || []);
  kv($("ls-cause"), sheet.cause && sheet.cause.length ? sheet.cause : [{ label: "記録", value: "例外はありません（断り・警告・記録）" }]);
  kv($("ls-state"), sheet.state || []);
  $("ls-steps").replaceChildren(...(sheet.steps || []).map((step) =>
    el("li", { class: `step step-${step.kind}${step.is_target ? " is-target" : ""}`, text: step.text })));
  const input = Object.entries(sheet.input || {});
  $("ls-input-box").hidden = !input.length;
  kv($("ls-input"), input.map(([label, value]) => ({ label, value })));
  const crumbs = sheet.crumbs || [];
  $("ls-crumbs-box").hidden = !crumbs.length;
  $("ls-crumbs").replaceChildren(...crumbs.map((c) => el("li", { text: c })));
  $("ls-trace-box").hidden = !sheet.trace;
  $("ls-trace").textContent = sheet.trace || "";
  $("ls-hint").textContent = sheet.hint ? `手がかり（記録から）: ${sheet.hint}` : "";
  const a = sheet.analysis || {};
  const count = body.why_count || (a.whys || []).length || 5;
  $("ls-whys").replaceChildren(...Array.from({ length: count }, (_, i) => {
    const id = `ls-why-${i}`;
    const area = el("textarea", { id, rows: "2", maxlength: "400", class: "input input-note", "data-why": String(i) });
    area.value = (a.whys || [])[i] || "";
    return el("li", {}, el("label", { for: id, class: "label",
      text: i === 0 ? "なぜ1 ── なぜそれが起きたか" : `なぜ${i + 1} ── なぜ${i}の答えは、なぜそうなったか` }), area);
  }));
  $("ls-measure").value = a.measure || "";
  if (body.statuses) fillSelect($("ls-status"), body.statuses.map((s) => [s.key, s.label]), a.status || "open");
  $("ls-status").value = a.status || "open";
  $("ls-by").value = a.by || "";
  $("ls-saved").textContent = a.at ? `前に残したもの: ${a.at.replace("T", " ")}（${a.terminal || ""}）` : "まだ書いていません";
  for (const tr of $("log-rows").querySelectorAll("tr[data-id]")) {
    tr.setAttribute("aria-selected", tr.dataset.id === openId ? "true" : "false");
  }
}

export async function openSheet(id) {
  try {
    const body = await api("GET", `/api/log/event/${encodeURIComponent(id)}`);
    paintSheet(body.sheet, body);
    $("log-sheet").scrollIntoView({ block: "start" });
  } catch (err) { showError(err); }
}

async function saveSheet() {
  if (!openId) return;
  const whys = [...document.querySelectorAll("#ls-whys [data-why]")].map((t) => t.value);
  try {
    const body = await api("POST", `/api/log/event/${encodeURIComponent(openId)}/analysis`, {
      whys, measure: $("ls-measure").value, status: $("ls-status").value, by: $("ls-by").value });
    paintSheet(body.sheet);
    toast(body.message, "ok");
    loadList();
  } catch (err) { showError(err); }
}

async function exportCsv() {
  try {
    const body = await api("POST", "/api/log/csv", filters());
    toast(body.message, "ok", 12000);
  } catch (err) { showError(err); }
}

export function startLogs() {
  const today = new Date();
  const from = new Date(today);
  from.setDate(today.getDate() - 6);
  $("log-start").value = isoDay(from);
  $("log-end").value = isoDay(today);
  $("log-reload").addEventListener("click", (e) => busy(e.currentTarget, loadList));
  for (const id of ["log-scope", "log-terminal", "log-start", "log-end"]) $(id).addEventListener("change", loadList);
  $("log-q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) loadList(); });
  $("log-csv").addEventListener("click", (e) => busy(e.currentTarget, exportCsv));
  $("log-open").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    try { const d = await api("POST", "/api/open-folder", { which: "log" }); toast(`開きました: ${d.opened}`, "info"); }
    catch (err) { showError(err); }
  }));
  $("log-goto").addEventListener("submit", (e) => {
    e.preventDefault();
    const id = $("log-id").value.trim().toUpperCase();
    if (id) openSheet(id);
  });
  $("log-rows").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-id]");
    if (tr) openSheet(tr.dataset.id);
  });
  $("log-rows").addEventListener("keydown", (e) => {
    const tr = e.target.closest("tr[data-id]");
    if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openSheet(tr.dataset.id); }
  });
  $("ls-close").addEventListener("click", () => {
    $("log-sheet").hidden = true;
    openId = "";
    for (const tr of $("log-rows").querySelectorAll("tr[data-id]")) tr.setAttribute("aria-selected", "false");
  });
  $("ls-save").addEventListener("click", (e) => busy(e.currentTarget, saveSheet));
}

export function logsShown() { if (!loaded) loadList(); }
export function logsDirty() { loaded = false; }
