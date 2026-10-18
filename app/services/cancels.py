"""キャンセル一覧（VBA: 全シート処理 ＋ 時間変換 ＋ 格納シート）

- 日次ファイルの順に、6行目〜DE列の最終行で、**B列が ｷｬﾝｾﾙ と一致する行**を集める
- 写すのは B〜DD列（2〜108列 = 格納の A〜DC列）。見出しは最初のファイルの4〜5行目
- 年月日 → 2024/06/30、時分秒 → 07:06:05（VBA の時間変換）
- ほかの値は元の書式のまま（Q10）
- 1行ごとに詳細30項目を付ける（VBA: コンボで選んだときに表示していたもの）

VBA のコンボは格納の2列目（ロットNO）の一覧で、同じロットが2回キャンセルされると2つ並ぶ。
ここでも行ごとに選べる（どの行かは日付と時刻で分かる）。

【ロットNO が空欄の行】（VER2.3.1。現場の決まり）
**ロットNO（C列）が空欄の行は、上の行と同じロット**（2行空欄なら上の上 ＝ いちばん近い、空欄でない行）。
2梱包目以降の行がこれに当たる（区分も空欄）。キャンセルを抜き出すときはこの決まりで、
キャンセルの行のすぐ下に続く空欄の行も**同じロットのキャンセル**として一覧に入れ、ロットNO を埋める
（VBA は区分が ｷｬﾝｾﾙ の行だけを写していたので、2梱包目以降が落ちていた）。
何梱包目かは `pack` / `packs`。年月日・時分秒は空欄なので、画面では上の行のものを出す（`at`）。
理由付き登録も同じ決まりで抜き出す。

【理由付き登録】（Q16 の回答で足した別の一覧。VBA には無い）
B列が ﾄｳﾛｸ（登録）で、理由（DB列）が入っている行。**キャンセルではない**ので
キャンセル一覧には入れず、同じ形（107列・詳細30項目）の別の一覧にする。
実データでは、キャンセルの直後に同じ理由で登録し直した行がこれに当たる。
同じロットのキャンセルが取り込んだ月の中にあれば、直前のものを添える
（無ければ空。前の月にキャンセルしていたなど、取り込んだ範囲の外のこともある）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.models import columns as C
from app.services import detail, formats, headers, terminals
from app.services.collect import CollectResult

STORE_COLUMNS = list(range(C.STORE_FIRST, C.STORE_LAST + 1))   # 107列


def cell_text(col: int, value) -> str:
    if col == C.COL_DATE:
        return formats.store_date(value)
    if col == C.COL_TIME:
        return formats.store_time(value)
    return formats.raw_text(value)


@dataclass
class CancelRow:
    index: int
    sheet_name: str
    file_name: str
    row_no: int
    lot: str
    values: list[str]
    detail: list[dict] = field(default_factory=list)
    #: 理由付き登録だけ: 同じロットの直前のキャンセル（"2026/10/01 02:31:53"。無ければ空）
    after_cancel: str = ""
    #: 端末ID（CZ列。空白なら「（空白）」。2梱包目以降は上の行のもの）
    terminal: str = ""
    #: 何梱包目か（1 = キャンセル・登録の行そのもの）と、そのロットの梱包の数
    pack: int = 1
    packs: int = 1
    #: 2梱包目以降: 上の行（1梱包目）の年月日・時分秒
    parent_date: str = ""
    parent_time: str = ""

    @property
    def at(self) -> str:
        return f"{self.date} {self.time}"

    @property
    def date(self) -> str:
        """年月日（2梱包目以降は空欄なので上の行のもの）。"""
        return self.values[STORE_COLUMNS.index(C.COL_DATE)].strip() or self.parent_date

    @property
    def time(self) -> str:
        return self.values[STORE_COLUMNS.index(C.COL_TIME)].strip() or self.parent_time

    @property
    def is_first(self) -> bool:
        return self.pack == 1

    def to_json(self) -> dict:
        return {"index": self.index, "sheet": self.sheet_name, "file": self.file_name,
                "row": self.row_no, "lot": self.lot, "values": self.values,
                "date": self.date, "time": self.time,
                "reason": self.values[STORE_COLUMNS.index(C.COL_REASON)],
                "after_cancel": self.after_cancel, "terminal": self.terminal,
                "pack": self.pack, "packs": self.packs,
                "pack_label": f"{self.pack}/{self.packs}",
                "detail": self.detail}


@dataclass
class CancelList:
    header: headers.Header
    rows: list[CancelRow]

    @property
    def events(self) -> int:
        """キャンセル（登録）の回数 ＝ 1梱包目の行の数。"""
        return sum(1 for r in self.rows if r.is_first)

    def lots(self) -> list[str]:
        """コンボの一覧（VBA: 格納2列目。空のものは入れない）。重なりは1つにまとめる。"""
        seen: list[str] = []
        for row in self.rows:
            if row.lot and row.lot not in seen:
                seen.append(row.lot)
        return seen

    def terminals(self) -> list[str]:
        return sorted({r.terminal for r in self.rows}, key=lambda t: (t == terminals.BLANK, t))

    def only(self, terminal: str) -> "CancelList":
        """その端末IDの行だけ（`""` なら全部）。行の index は元のまま。"""
        if not terminal:
            return self
        return CancelList(header=self.header, rows=[r for r in self.rows if r.terminal == terminal])

    def to_json(self) -> dict:
        return {"header": self.header.to_json(), "rows": [r.to_json() for r in self.rows],
                "lots": self.lots(), "count": len(self.rows), "events": self.events}


def extract(result: CollectResult, cancel_text: str) -> CancelList:
    """キャンセル一覧。B列が `cancel_text` と一致する行（VBA と同じ判定）。"""
    return _pick(result, lambda kubun, _reason: kubun == cancel_text)


def is_reasoned(kubun, reason, register_text: str = "ﾄｳﾛｸ") -> bool:
    """理由付き登録か。B列は後ろに空白が付く（'ﾄｳﾛｸ '）ので空白を除いて比べる。"""
    return formats.raw_text(kubun).strip() == register_text \
        and bool(formats.raw_text(reason).strip())


def extract_reasoned(result: CollectResult, register_text: str = "ﾄｳﾛｸ",
                     cancels: "CancelList | None" = None) -> CancelList:
    """理由付き登録の一覧。`cancels` を渡すと、同じロットの直前のキャンセルを添える。"""
    found = _pick(result, lambda kubun, reason: is_reasoned(kubun, reason, register_text),
                  relabel={"キャンセル理由": "理由"})
    if cancels is not None:
        by_lot: dict[str, list[str]] = {}
        for row in cancels.rows:
            if row.is_first:
                by_lot.setdefault(row.lot, []).append(row.at)
        for row in found.rows:
            earlier = [at for at in by_lot.get(row.lot, []) if at <= row.at]
            row.after_cancel = max(earlier) if earlier else ""
    return found


def _pick(result: CollectResult, match, *, relabel: "dict[str, str] | None" = None) -> CancelList:
    """`match(区分, 理由)` に合う行と、そのすぐ下に続くロットNO 空欄の行（同じロット）を集める。"""
    first = result.header_sheet()
    header = headers.build(first.sheet if first else None, STORE_COLUMNS)
    rows: list[CancelRow] = []
    lot_col = STORE_COLUMNS.index(C.COL_LOT)
    for day in result.days:
        if day.sheet is None:
            continue
        owner: "CancelRow | None" = None      # いま続いているロットの1梱包目（合う行でなければ None）
        owner_lot = ""                        # いちばん近い、ロットNO が空欄でない行のロットNO
        group: list[CancelRow] = []
        for row_no in day.rows():
            def value_of(col: int, _row=row_no, _day=day):
                return _day.value(_row, col)

            blank = C.is_blank_lot(value_of(C.COL_LOT))
            kubun, reason = value_of(C.COL_KUBUN), value_of(C.COL_REASON)
            if not blank:
                _close(group)
                group = []
                owner_lot = formats.raw_text(value_of(C.COL_LOT))
                owner = None
                if not match(kubun, reason):
                    continue
            elif owner is None and not match(kubun, reason):
                continue                      # 合わない行の2梱包目以降
            row = CancelRow(
                index=len(rows), sheet_name=day.sheet_name, file_name=day.file_name,
                row_no=row_no, lot=owner_lot,
                values=[cell_text(col, value_of(col)) for col in STORE_COLUMNS],
                detail=_relabel(detail.build(value_of), relabel),
                terminal=terminals.key_of(value_of(C.COL_TERMINAL)))
            if blank:
                row.values[lot_col] = owner_lot          # 空欄のロットNO を上の行のもので埋める
                if owner is not None:
                    row.pack = len(group) + 1
                    row.parent_date, row.parent_time = owner.date, owner.time
                    row.terminal = owner.terminal
                    group.append(row)
                else:                                    # 区分がキャンセルの、空欄のロットNO の行
                    _close(group)
                    owner, group = row, [row]
            else:
                owner, group = row, [row]
            rows.append(row)
        _close(group)
    return CancelList(header=header, rows=rows)


def _close(group: list[CancelRow]) -> None:
    for row in group:
        row.packs = len(group)


def _relabel(groups: list[dict], names: "dict[str, str] | None") -> list[dict]:
    if names:
        for group in groups:
            for item in group["fields"]:
                item["label"] = names.get(item["label"], item["label"])
    return groups
