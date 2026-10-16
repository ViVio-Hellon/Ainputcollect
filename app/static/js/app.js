// アイカス実績照会の画面
// 業務の判断はすべてサーバー（Python）が行う。ここは返ってきた形を並べるだけ。
import { api, appAlive, onConnectionTrouble, onDown, onStale, screenId, setScreen, toDigits, toNarrowAlnum } from "./api.js";
import { flushPending, rememberDown, reportCut, startErrorReport } from "./errors.js";
import { loadList, logsDirty, logsShown, openSheet, setBadge, startLogs } from "./logs.js";
import { settingsShown, startSettings } from "./settings.js";
import { makeRowList, renderSheetTable } from "./rowlist.js";
import { $, busy, el, onOpenLog, showError, toast } from "./ui.js";

const APP = window.APP;

let current = null;      // /api/state
let lotShown = "";       // ロット履歴に出しているロット
let stopped = false;     // 終了したあとは心拍を送らない
let problemShown = false;

// ------------------------------------------------------------------
// タブ
// ------------------------------------------------------------------
const TABS = ["collect", "cancels", "reasoned", "lot", "settings", "logs"];
const TAB_NAMES = { collect: "取込", cancels: "キャンセル一覧", reasoned: "理由付き登録", lot: "ロット履歴", settings: "設定", logs: "ログ" };

function showTab(name) {
  setScreen(TAB_NAMES[name] || name);
  if (name === "settings") settingsShown();
  if (name === "logs") logsShown();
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
  $("set-log").textContent = s.settings.log_dir;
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
        el("td", { class: "num", text: String(d.reasoned ?? 0) }),
        el("td", { text: period })));
    }
    $("days-summary").textContent = `${s.month_label}・キャンセル ${s.cancel_count}件・理由付き登録 ${s.reasoned_count}件`;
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
    const data = await api("POST", "/api/month/load", { yyyymm });
    showProgress(data.job);
    await watchJob();
  } catch (err) {
    if (err.code === "cut") {
      // 通信は切れたが、アプリは動いている。取込が始まっていれば、その進み具合を見に行く
      showError(err);
      try { await watchJob(); } catch (e) { /* 見に行けなくてもよい */ }
      return;
    }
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
// 理由付き登録（Q16。B列が ﾄｳﾛｸ で理由が入った行。キャンセルではないので別の一覧）
// ------------------------------------------------------------------
const monthLabel = () => (current && current.month_label) || "この月";
const cancelView = makeRowList({
  prefix: "cancel", path: "/api/cancels", name: "キャンセル一覧", monthLabel,
  noneText: (month) => `${month}にキャンセルはありません（区分が ｷｬﾝｾﾙ の行が0件）。`,
  pickText: "一覧から選ぶか、ロットNOを入れると、キャンセルした行の30項目を出します。",
  columns: [
    { head: "年月日", value: (r) => r.date }, { head: "時分秒", value: (r) => r.time },
    { head: "ロットNO", value: (r) => r.lot }, { head: "検査NO", value: (r, f) => f("検番") },
    { head: "端末ID", value: (r, f) => f("端末ID") }, { head: "担当者", value: (r, f) => f("担当者") },
    { head: "理由", value: (r, f) => f("キャンセル理由") },
  ],
}, toNarrowAlnum);
const reasonView = makeRowList({
  prefix: "reason", path: "/api/reasoned", name: "理由付き登録", monthLabel,
  noneText: (month) => `${month}に理由付きの登録はありません（区分が ﾄｳﾛｸ で理由が入った行が0件）。`,
  pickText: "一覧から選ぶか、ロットNOを入れると、その登録の30項目を出します。",
  columns: [
    { head: "年月日", value: (r) => r.date }, { head: "時分秒", value: (r) => r.time },
    { head: "ロットNO", value: (r) => r.lot }, { head: "検査NO", value: (r, f) => f("検番") },
    { head: "端末ID", value: (r, f) => f("端末ID") }, { head: "担当者", value: (r, f) => f("担当者") },
    { head: "理由", value: (r) => r.reason },
    { head: "直前のキャンセル", value: (r) => (r.after_cancel ? r.after_cancel.slice(5) : "—") },
  ],
}, toNarrowAlnum);

async function loadCancels() {
  await Promise.all([cancelView.load(), reasonView.load()]);
}

function normalizeLotInput(input) {
  const value = toNarrowAlnum(input.value);
  if (value !== input.value) input.value = value;
  return value;
}

// IME の変換中は欄を書き換えない（python-web-tools で文字が重なった不具合の対策）
$("lot-no").addEventListener("input", (e) => { if (!e.isComposing) normalizeLotInput($("lot-no")); });
$("lot-no").addEventListener("compositionend", () => normalizeLotInput($("lot-no")));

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
      const data = await api("POST", "/api/open-folder", { which: "export" });
      toast(`保存先を開きました: ${data.opened}`, "info");
    } catch (err) { showError(err); }
  });
}

$("cancel-csv").addEventListener("click", (e) => saveCsv(e.currentTarget, { kind: "cancels" }));
$("cancel-folder").addEventListener("click", (e) => openFolder(e.currentTarget));
$("reason-csv").addEventListener("click", (e) => saveCsv(e.currentTarget, { kind: "reasoned" }));
$("reason-folder").addEventListener("click", (e) => openFolder(e.currentTarget));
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
// 裏に回った・止められる（freeze）・閉じた の合図は sendBeacon で送る。fetch はタブが
// 止められる瞬間に届かないことがあり、届かないとアプリは「表で心拍が途切れた」と数える
let failures = 0;
let downSince = "";

function beat(extra = {}) {
  if (stopped) return;
  api("POST", "/api/alive", { screen: screenId, visible: document.visibilityState === "visible", ...extra },
    { quiet: true }).catch(() => {});
}

function beacon(extra) {
  if (stopped) return;
  const body = JSON.stringify({ screen: screenId, token: APP.token, ...extra });
  try { navigator.sendBeacon("/api/alive", new Blob([body], { type: "application/json" })); } catch (e) { /* 送れなくてよい */ }
}

function showDown() {
  $("offline").hidden = false;
  $("offline-text").textContent = "アプリ（Python）が止まっています。Start.vbs で起動し直してから、［画面を読み込み直す］を押してください。止まった理由は、起動し直したあと「ログ」で見られます。";
}

onStale(() => {
  $("offline").hidden = false;
  $("offline-text").textContent = "アプリが起動し直したので、この画面は古くなりました。";
});
onDown(showDown);
onConnectionTrouble({ cut: reportCut, down: (what) => rememberDown(what) });

async function checkHealth() {
  if (stopped) return;
  if (await appAlive()) {
    failures = 0;
    if (downSince) {
      // 止まっていたアプリが戻った ＝ 起動し直した（鍵が変わっている）。読み込み直してもらう
      $("offline").hidden = false;
      $("offline-text").textContent = "アプリが起動し直しました。［画面を読み込み直す］を押してください。";
    }
    downSince = "";
    return;
  }
  failures += 1;
  if (failures >= 2) {
    if (!downSince) {
      downSince = new Date().toLocaleTimeString();
      // 画面を開いたままアプリが居なくなった。次に繋がったときに記録へ送る
      rememberDown("画面を開いていた", `画面を開いているあいだに、アプリ（Python）に繋がらなくなりました（${downSince} ごろ気づいた）`);
    }
    showDown();
  }
}

$("reload").addEventListener("click", () => location.reload());
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") beacon({ visible: false });
  else { beat({ visible: true }); checkHealth(); }
});
document.addEventListener("freeze", () => beacon({ visible: false, frozen: true }));
document.addEventListener("resume", () => { beat({ visible: true }); checkHealth(); });
window.addEventListener("pagehide", () => beacon({ leaving: true }));
setInterval(beat, APP.heartbeatMs);
setInterval(checkHealth, APP.healthPollMs);

// ------------------------------------------------------------------
// はじめ
// ------------------------------------------------------------------
function goLog(id) {
  showTab("logs");
  openSheet(id);
}
onOpenLog(goLog);

(async function boot() {
  let tab = "collect";
  try { tab = sessionStorage.getItem("ainput.tab") || "collect"; } catch (e) { /* なくてよい */ }
  startErrorReport((id) => toast(`画面でエラーが起きました（番号 ${id}）。動きがおかしいときは、この番号を管理者に伝えてください。`,
    "bad", undefined, { label: "ログで見る", run: () => goLog(id) }));
  startSettings({ saved: async () => { logsDirty(); try { await refreshState(); } catch (e) { showError(e); } } });
  startLogs();
  showTab(TABS.includes(tab) ? tab : "collect");
  beat({ visible: document.visibilityState === "visible" });
  try {
    await refreshState();
    await loadCancels();
  } catch (err) {
    showError(err);
  }
  // 前にアプリが止まっていて送れなかったものを、いま送る
  try {
    const late = await flushPending();
    if (late) toast(`前にアプリ（Python）に繋がらなかったことを、ログに${late}件残しました。理由は「ログ」で見られます。`,
      "info", 9000, { label: "ログで見る", run: () => { showTab("logs"); loadList(); } });
  } catch (e) { /* 送れなくてよい */ }
  try { setBadge((await api("GET", "/api/log/open")).open_errors); } catch (e) { /* 出せなくてよい */ }
  if (!current || !current.loaded) $("yyyymm").focus();
})();
