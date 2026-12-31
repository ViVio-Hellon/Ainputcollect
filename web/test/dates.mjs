// 画面側の日付・文字の計算を、前の Python 版の見本（core/tests/golden/cases.json）と比べる。 node web/test/dates.mjs
import { readFileSync } from "node:fs";
import * as D from "../dates.js";
const cases = JSON.parse(readFileSync(new URL("../../core/tests/golden/cases.json", import.meta.url)));
const calls = {
  parse_day: ([t]) => D.parseDay(t),
  month_cells: ([y, m]) => D.monthCells(y, m),
  add_months: ([d, n]) => D.addMonths(d, n),
  to_narrow_alnum: ([t]) => D.toNarrowAlnum(t),
  normalize_id: ([t]) => D.normalizeId(t),
};
let n = 0, bad = 0;
const same = (what, want, got) => { n++; if (JSON.stringify(want) !== JSON.stringify(got)) { bad++; console.log("違い", what, "見本", want, "いま", got); } };
for (const c of cases) {
  if (calls[c.call]) same(`${c.call} ${JSON.stringify(c.args)}`, c.result, calls[c.call](c.args));
  if (c.call === "span" && c.result) {
    const r = c.result;
    same(`span ${r.start}`, [r.label, r.days], [D.spanLabel(r.start, r.end), D.daysBetween(r.start, r.end) + 1]);
  }
}
console.log(`${n} 件中 ${bad} 件が違います`);
process.exit(bad || n < 50 ? 1 : 0);
