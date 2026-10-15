// アイカス実績照会の画面
// 業務の判断はすべてサーバー（Python）が行う。ここは返ってきた形を並べるだけ。
import { api, ApiError, onStale, toDigits, toNarrowAlnum } from "./api.js";

const APP = window.APP;
const $ = (id) => document.getElementById(id);
const screenId = Math.random().toString(36).slice(2, 10);

let current = null;      // /api/state
let cancels = null;      // /api/cancels
let selectedIndex = -1;  // キャンセル一覧で選んでいる行
let lotShown = "";       // ロット履歴に出しているロット
let stopped = false;     // 終了したあとは心拍を送らない
let problemShown = false;

// ------------------------------------------------------------------
// 小さな部品
// ------------------------------------------------------------------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children) if (child !== null && child !== undefined) node.append(child);
  return node;
}

function toast(text, kind = "info", ms) {
  const box = el("div", { class: `toast toast-${kind}`, role: kind === "bad" ? "alert" : "status" },
    el("span", { text }));
  const close = el("button", { type: "button", "aria-label": "閉じる", text: "×" });
  close.addEventListener("click", () => box.remove());
  box.append(close);
  $("toasts").append(box);
  const life = ms ?? (kind === "bad" ? 0 : kind === "ok" ? 5000 : 6000);
  if (life) setTimeout(() => box.remove(), life);
}

function showError(err) {
  toast(err instanceof ApiError ? err.message : String(err), "bad");
}

async function busy(button, work) {
  // 押したボタンを処理中は押せなくする（二重に送らない）
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try { return await work(); } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

const NUMERIC = /^-?\d+(\.\d+)?$/;

// シートと同じ2段の見出しの表
function renderSheetTable(table, header, rows, rowClass) {
  table.replaceChildren();
  const thead = el("thead");
  const top = el("tr");
  for (const cell of header.top) top.append(el("th", { colspan: cell.span > 1 ? cell.span : null, text: cell.text }));
  const names = el("tr");
  header.names.forEach((name, i) => {
    names.append(el("th", {}, name, el("span", { class: "letter", text: header.letters[i] })));
  });
  thead.append(top, names);
  const tbody = el("tbody");
  for (const row of rows) {
    const tr = el("tr", { class: rowClass ? rowClass(row) : null, title: row.file ? `${row.file} の ${row.row} 行目（シート ${row.sheet}）` : null });
    for (const value of row.values) tr.append(el("td", { class: NUMERIC.test(value) ? "num" : null, text: value }));
    tbody.append(tr);
  }
  table.append(thead, tbody);
}

// ------------------------------------------------------------------
// タブ
// ------------------------------------------------------------------
const TABS = ["collect", "cancels", "lot"];

function showTab(name) {
  for (const key of TABS) {
    const on = key === name;
    $(`tab-${key}`).setAttribute("aria-selected", on ? "true" : "false");
    $(`tab-${key}`).tabIndex = on ? 0 : -1;
    $(`panel-${key}`).hidden = !on;
  }
  try { sessionStorage.setItem("ainput.tab", name); } catch (e) { /* 覚えられなくても動く */ }
}

TABS.forEach((key, i) => {
  const tab = $(`tab-${key}`);
  tab.addEventListener("click", () => showTab(key));
  tab.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const next = TABS[(i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length];
    showTab(next);
    $(`tab-${next}`).focus();
  });
});

// ------------------------------------------------------------------
// いまの状態（上の帯・取込の内訳・置き場所）
// ------------------------------------------------------------------
async function refreshState() {
  current = await api("GET", "/api/state");
  renderState();
  return current;
}

function renderState() {
  const s = current;
  const chips = $("loaded-state");
  chips.replaceChildren();
  if (s.loaded) {
    chips.append(el("span", { class: "chip", text: s.month_label }));
    chips.append(el("span", { class: "chip", text: `${s.files}ファイル` }));
    if (s.period.first) chips.append(el("span", { class: "chip", text: `記録 ${s.period.first.slice(5, 16)} 〜 ${s.period.last.slice(5, 16)}` }));
    chips.append(el("span", { class: "chip chip-muted", text: `取込 ${s.loaded_at}` }));
  } else {
    chips.append(el("span", { class: "chip chip-muted", text: "まだ取り込んでいません" }));
  }

  $("set-source").textContent = s.settings.source_dir;
  $("set-pattern").textContent = `${s.settings.file_pattern}（シート「${s.settings.sheet_name}」）`;
  $("set-export").textContent = s.settings.export_dir;
  if (s.settings.problem && !problemShown) { problemShown = true; toast(s.settings.problem, "bad"); }

  const stale = s.loaded && s.changed && s.changed.length;
  $("stale").hidden = !stale;
  if (stale) {
    const more = s.changed.length > 3 ? ` ほか${s.changed.length - 3}件` : "";
    $("stale-text").textContent = `取り込んだあとで元のファイルが変わりました: ${s.changed.slice(0, 3).join("、")}${more}。`;
  }

  $("days-card").hidden = !s.loaded;
  if (s.loaded) {
    const tbody = $("days-table").querySelector("tbody");
    tbody.replaceChildren();
    for (const d of s.days) {
      const period = d.first_at ? `${d.first_at.slice(5)} 〜 ${d.last_at.slice(5)}` : (d.has_sheet ? "記録なし" : "シートがありません");
      tbody.append(el("tr", {},
        el("td", { text: d.file }), el("td", { text: d.sheet || "—" }),
        el("td", { class: "num", text: String(d.rows) }), el("td", { class: "num", text: String(d.registrations) }),
        el("td", { class: "num", text: String(d.continuations) }), el("td", { class: "num", text: String(d.cancels) }),
        el("td", { text: period })));
    }
    $("days-summary").textContent = `${s.month_label}・キャンセル ${s.cancel_count}件`;
    if (!$("yyyymm").value) $("yyyymm").value = s.yyyymm;
  }
  if (s.job) watchJob();
}

// ------------------------------------------------------------------
// 取込
// ------------------------------------------------------------------
let watching = false;

function showProgress(job) {
  $("progress").hidden = false;
  $("progress-text").textContent = job.message || job.label;
  $("progress-time").textContent = `${Math.round(job.elapsed_sec)}秒`;
  $("progress-bar").style.width = `${job.pct}%`;
}

function showOutcome(job) {
  const box = $("collect-result");
  box.hidden = false;
  box.className = `notice ${job.ok ? "notice-ok" : "notice-bad"}`;
  box.textContent = job.ok ? `${job.label}: ${job.summary}` : (job.summary || job.error || "取込を止めました。");
}

async function watchJob() {
  if (watching) return;
  watching = true;
  $("collect-btn").disabled = true;
  try {
    for (;;) {
      const data = await api("GET", "/api/jobs");
      if (data.running) {
        showProgress(data.running);
        await new Promise((r) => setTimeout(r, APP.jobPollMs));
        continue;
      }
      $("progress").hidden = true;
      const last = data.recent[0];
      if (last) {
        showOutcome(last);
        toast(last.ok ? `${last.label}が終わりました` : "取込を止めました", last.ok ? "ok" : "bad");
      }
      break;
    }
    await refreshState();
    await loadCancels();
    if (lotShown) await searchLot(lotShown, { quiet: true });
  } catch (err) {
    showError(err);
  } finally {
    watching = false;
    $("collect-btn").disabled = false;
  }
}

$("yyyymm").addEventListener("input", (e) => {
  if (e.isComposing) return;
  const digits = toDigits(e.target.value).slice(0, 6);
  if (digits !== e.target.value) e.target.value = digits;
});
$("yyyymm").addEventListener("compositionend", (e) => { e.target.value = toDigits(e.target.value).slice(0, 6); });

async function startCollect(yyyymm) {
  $("collect-result").hidden = true;
  try {
    const data = await api("POST", "/api/collect", { yyyymm });
    showProgress(data.job);
    await watchJob();
  } catch (err) {
    if (err.code && err.code.startsWith("month")) {
      const box = $("collect-result");
      box.hidden = false;
      box.className = "notice notice-bad";
      box.textContent = err.message;
      $("yyyymm").focus();
    } else {
      showError(err);
    }
  }
}

$("collect-form").addEventListener("submit", (e) => {
  e.preventDefault();
  startCollect(toDigits($("yyyymm").value));
});
$("recollect").addEventListener("click", () => {
  if (current && current.loaded) { showTab("collect"); startCollect(current.yyyymm); }
});

// ------------------------------------------------------------------
// キャンセル一覧（格納シート ＋ フォームの詳細30項目）
// ------------------------------------------------------------------
async function loadCancels() {
  cancels = await api("GET", "/api/cancels");
  renderCancels();
}

function renderCancels() {
  const c = cancels;
  const badge = $("cancel-badge");
  badge.hidden = !(c && c.loaded);
  badge.textContent = c && c.loaded ? String(c.count) : "";
  const empty = $("cancel-empty");
  const has = c && c.loaded && c.count > 0;
  $("cancel-main").hidden = !has;
  $("cancel-full").hidden = !has;
  empty.hidden = has;
  $("cancel-count").textContent = c && c.loaded ? `${c.count}件` : "";
  if (!c || !c.loaded) {
    empty.textContent = "まだ取り込んでいません。「取込」で年月を指定してください。";
    return;
  }
  if (!has) {
    empty.textContent = `${current ? current.month_label : "この月"}にキャンセルはありません（区分が ｷｬﾝｾﾙ の行が0件）。`;
    return;
  }
  const list = $("cancel-lots");
  list.replaceChildren(...c.lots.map((lot) => el("option", { value: lot })));

  const tbody = $("cancel-list").querySelector("tbody");
  tbody.replaceChildren();
  for (const row of c.rows) {
    const field = (label) => {
      for (const g of row.detail) for (const f of g.fields) if (f.label === label) return f.value;
      return "";
    };
    const tr = el("tr", { "data-index": row.index, tabindex: "0", "aria-selected": "false",
      title: `${row.file} の ${row.row} 行目` },
      el("td", { text: row.date }), el("td", { text: row.time }), el("td", { text: row.lot }),
      el("td", { text: field("検番") }), el("td", { text: field("端末ID") }),
      el("td", { text: field("担当者") }), el("td", { text: field("キャンセル理由") }));
    tr.addEventListener("click", () => selectCancel(row.index, { setInput: true }));
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectCancel(row.index, { setInput: true }); } });
    tbody.append(tr);
  }
  renderSheetTable($("cancel-table"), c.header, c.rows);
  if (selectedIndex >= c.count) selectedIndex = -1;
  selectCancel(selectedIndex);
}

function selectCancel(index, { setInput = false } = {}) {
  selectedIndex = index;
  for (const tr of $("cancel-list").querySelectorAll("tbody tr")) {
    tr.setAttribute("aria-selected", Number(tr.dataset.index) === index ? "true" : "false");
  }
  const row = index >= 0 && cancels ? cancels.rows[index] : null;
  $("detail-missing").hidden = true;
  if (setInput && row) $("cancel-lot").value = row.lot;
  renderDetail(row);
}

function renderDetail(row) {
  const body = $("detail-body");
  body.replaceChildren();
  $("detail-where").textContent = row ? `${row.date} ${row.time}・${row.file} の ${row.row} 行目` : "";
  if (!row) {
    body.append(el("p", { class: "muted", text: "一覧から選ぶか、ロットNOを入れると、キャンセルした行の30項目を出します。" }));
    return;
  }
  for (const group of row.detail) {
    const grid = el("div", { class: "detail-grid" });
    for (const f of group.fields) {
      grid.append(el("div", { title: `${f.control}（元の ${f.letter} 列）` }, el("span", { text: f.label }), el("b", { text: f.value })));
    }
    body.append(el("section", { class: "detail-group" }, el("h3", { text: group.group }), grid));
  }
}

function normalizeLotInput(input) {
  const value = toNarrowAlnum(input.value);
  if (value !== input.value) input.value = value;
  return value;
}

function bindLotInput(input) {
  // IME の変換中は欄を書き換えない（python-web-tools で文字が重なった不具合の対策）
  input.addEventListener("input", (e) => { if (!e.isComposing) normalizeLotInput(input); });
  input.addEventListener("compositionend", () => normalizeLotInput(input));
}

bindLotInput($("cancel-lot"));
bindLotInput($("lot-no"));

$("cancel-lot").addEventListener("input", (e) => {
  if (e.isComposing || !cancels || !cancels.rows) return;
  const value = $("cancel-lot").value;
  const hit = cancels.rows.find((r) => r.lot === value);
  if (hit) selectCancel(hit.index);
});
$("cancel-lot").addEventListener("change", () => {
  const value = normalizeLotInput($("cancel-lot"));
  if (!value || !cancels || !cancels.rows) return;
  const hit = cancels.rows.find((r) => r.lot === value);
  if (hit) { selectCancel(hit.index); return; }
  selectCancel(-1);
  const box = $("detail-missing");
  box.hidden = false;
  box.textContent = `${value} はキャンセル一覧にありません。ロット履歴で探せます。`;
});

async function saveCsv(button, body) {
  await busy(button, async () => {
    try {
      const data = await api("POST", "/api/export", body);
      toast(`CSVに保存しました（${data.rows}行）\n${data.path}`, "ok", 9000);
    } catch (err) { showError(err); }
  });
}

async function openFolder(button) {
  await busy(button, async () => {
    try {
      const data = await api("POST", "/api/open-folder");
      toast(`保存先を開きました: ${data.opened}`, "info");
    } catch (err) { showError(err); }
  });
}

$("cancel-csv").addEventListener("click", (e) => saveCsv(e.currentTarget, { kind: "cancels" }));
$("cancel-folder").addEventListener("click", (e) => openFolder(e.currentTarget));
$("lot-folder").addEventListener("click", (e) => openFolder(e.currentTarget));

// ------------------------------------------------------------------
// ロット履歴（摘出シート）
// ------------------------------------------------------------------
async function searchLot(value, { quiet = false } = {}) {
  try {
    const data = await api("GET", `/api/lot?no=${encodeURIComponent(value)}`);
    lotShown = data.keyword;
    $("lot-no").value = data.keyword;
    $("lot-empty").hidden = data.count > 0;
    $("lot-result").hidden = data.count === 0;
    $("lot-csv").disabled = data.count === 0;
    if (data.count === 0) {
      $("lot-summary").textContent = "";
      $("lot-empty").textContent = `${data.keyword} は${current ? current.month_label : "取り込んだ月"}の日次ファイルに見つかりません。`;
      return;
    }
    $("lot-summary").textContent = `登録 ${data.blocks}回・${data.count}行（新しい順）`;
    let last = 0;
    renderSheetTable($("lot-table"), data.header, data.rows, (row) => {
      const cls = [row.parent ? "parent" : "", row.block !== last ? "block-start" : ""].join(" ").trim();
      last = row.block;
      return cls || null;
    });
  } catch (err) {
    if (!quiet) showError(err);
  }
}

$("lot-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.isComposing) return;
  searchLot(normalizeLotInput($("lot-no")));
});
$("lot-csv").addEventListener("click", (e) => saveCsv(e.currentTarget, { kind: "lot", no: lotShown }));

// ------------------------------------------------------------------
// 終了
// ------------------------------------------------------------------
$("quit").addEventListener("click", async (e) => {
  await busy(e.currentTarget, async () => {
    try {
      await api("POST", "/api/shutdown", { reason: "画面の［終了］" });
      document.body.replaceChildren(el("main", { class: "panel" },
        el("div", { class: "empty", text: "終了しました。このタブは閉じてかまいません。" })));
      stopped = true;
    } catch (err) {
      showError(err);
    }
  });
});

// ------------------------------------------------------------------
// 心拍と接続の見張り
// ------------------------------------------------------------------
let failures = 0;

function beat(extra = {}) {
  if (stopped) return;
  api("POST", "/api/alive", { screen: screenId, visible: document.visibilityState === "visible", ...extra }).catch(() => {});
}

onStale(() => {
  $("offline").hidden = false;
  $("offline-text").textContent = "アプリが起動し直したので、この画面は古くなりました。";
});

async function checkHealth() {
  if (stopped) return;
  try {
    const res = await fetch("/api/health", { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    failures = 0;
    if ($("offline-text").textContent.startsWith("アプリ（Python）")) $("offline").hidden = true;
  } catch (e) {
    failures += 1;
    if (failures >= 2) {
      $("offline").hidden = false;
      $("offline-text").textContent = "アプリ（Python）に接続できません。Start.vbs で起動し直してから、画面を読み込み直してください。";
    }
  }
}

$("reload").addEventListener("click", () => location.reload());
document.addEventListener("visibilitychange", () => beat());
window.addEventListener("pagehide", () => {
  if (stopped) return;
  const body = JSON.stringify({ screen: screenId, leaving: true, token: APP.token });
  navigator.sendBeacon("/api/alive", new Blob([body], { type: "application/json" }));
});
setInterval(beat, APP.heartbeatMs);
setInterval(checkHealth, APP.healthPollMs);

// ------------------------------------------------------------------
// はじめ
// ------------------------------------------------------------------
(async function boot() {
  let tab = "collect";
  try { tab = sessionStorage.getItem("ainput.tab") || "collect"; } catch (e) { /* なくてよい */ }
  showTab(TABS.includes(tab) ? tab : "collect");
  beat();
  try {
    await refreshState();
    await loadCancels();
  } catch (err) {
    showError(err);
  }
  if (!current || !current.loaded) $("yyyymm").focus();
})();
