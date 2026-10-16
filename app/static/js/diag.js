// 「通信の確認」（設定）── この端末のブラウザーから、アプリの各道へ要求が届くかを試す
//
// 「取込」だけが一度も通らず、「通信が途中で切れました（Failed to fetch）」と記録に残った件
// （VER1.2.2）の確かめ用。拡張機能（広告ブロックなど）やセキュリティソフトは URL の言葉で
// 要求を止めることがあるので、道ごとに試す。試すのは**何も変えない要求だけ**
// （年月を空で送る・知らない種類で送る など、アプリが断って終わるもの）。
import { appAlive, explainSeen, headers, newReq, screenId, wasSeen } from "./api.js";

const PROBES = [
  { name: "起動確認", method: "GET", path: "/api/health" },
  { name: "いまの状態", method: "GET", path: "/api/state" },
  { name: "心拍", method: "POST", path: "/api/alive", body: () => ({ screen: screenId, visible: true }) },
  { name: "取込（いまの道）", method: "POST", path: "/api/month/load", body: () => ({ yyyymm: "" }) },
  { name: "取込（前の道 /api/collect）", method: "POST", path: "/api/collect", body: () => ({ yyyymm: "" }) },
  { name: "CSVに保存", method: "POST", path: "/api/export", body: () => ({ kind: "通信の確認" }) },
  { name: "ロット履歴", method: "GET", path: "/api/lot?no=" },
  { name: "置き場所を確かめる", method: "POST", path: "/api/settings/check", body: () => ({ values: {} }) },
  { name: "ログの一覧", method: "GET", path: "/api/log/events?scope=errors" },
];

async function probe(p) {
  const req = newReq();
  const h = headers({ "X-Req": req, "X-Diag": "1" });
  const init = { method: p.method, headers: h, cache: "no-store" };
  if (p.body) {
    h["Content-Type"] = "application/json";
    init.body = JSON.stringify(p.body());
  }
  try {
    const res = await fetch(p.path, init);
    // 断られても（400 など）答えが返れば「届いた」
    return { name: p.name, path: `${p.method} ${p.path}`, ok: true, detail: `届いた（${res.status}）` };
  } catch (e) {
    const why = explainSeen(await wasSeen(req));
    return { name: p.name, path: `${p.method} ${p.path}`, ok: false, detail: `${e && e.message || e} / ${why.text}`, seen: why.code };
  }
}

export async function runDiag() {
  if (!(await appAlive())) {
    return { alive: false, checks: [], message: "アプリ（Python）に繋がりません。Start.vbs で起動し直してから試してください。" };
  }
  const checks = [];
  for (const p of PROBES) checks.push(await probe(p));
  let id = "";
  let message = "";
  try {
    const res = await fetch("/api/diag", { method: "POST", cache: "no-store",
      headers: headers({ "Content-Type": "application/json" }),
      body: JSON.stringify({ checks, agent: navigator.userAgent }) });
    const data = await res.json();
    id = data.id || "";
    message = data.message || "";
  } catch (e) { /* 残せなくても結果は出す */ }
  return { alive: true, checks, id, message };
}
