"""日次ファイル「Aインプットログ」の列（A〜DE の109列）

列番号は Excel と同じ1始まり。VBA のコードに出てくる番号をそのまま名前にしてある。
見出し（4〜5行目）は日次ファイルから読むが、ファイルに見出しが無いときと試験のために、
サンプル（2024年7月）と同じものをここにも持つ。
"""
from __future__ import annotations

TOTAL_COLUMNS = 109

# --- 行 ---------------------------------------------------------------
HEADER_TOP_ROW = 4       # 見出し（大）。VBA: HEADER_START_ROW
HEADER_ROW = 5           # 見出し（項目名）。VBA: HEADER_END_ROW
DATA_START_ROW = 6       # VBA: DATA_START_ROW

# --- 判定に使う列 -----------------------------------------------------
COL_SEQ = 1              # A SEQ
COL_KUBUN = 2            # B 区分（ﾄｳﾛｸ / ｷｬﾝｾﾙ / 空白5文字 = 続き行）
COL_LOT = 3              # C ロットNO（続き行は空白7文字）
COL_KENSA = 4            # D 検査NO
COL_TERMINAL = 104       # CZ 端末ID（2文字。続き行は空白）
COL_STAFF = 105          # DA 担当者
COL_REASON = 106         # DB 理由（キャンセルの理由。登録し直しの行にも入る）
COL_DATE = 107           # DC 修正日付 年月日（'0YYMMDD'）
COL_TIME = 108           # DD 修正日付 時分秒（'0HHMMSS'）
COL_RECORD = 109         # DE レコード番号。最終行はこの列で決める（VBA: END_COL + 1）

# 格納・摘出に写す列の範囲（VBA: START_COL=2 〜 END_COL=108。摘出は 1〜108）
STORE_FIRST, STORE_LAST = 2, 108
EXTRACT_FIRST, EXTRACT_LAST = 1, 108
# 摘出で消す列（VBA: Columns("E:AA").Delete）
EXTRACT_DELETED = range(5, 28)

# 続き行の C列（VBA: = "       "）
CONTINUATION_LOT = " " * 7


# ロットごとの列（1行目にだけ入り、続きの行では必ず空欄）。実データの続きの行 643行で確かめた:
# A〜AB（SEQ・区分・ロットNO・検査NO・ロット情報）と CZ〜DD（端末ID・担当者・理由・年月日・時分秒）。
# 続きの行に入るのは、梱包ごとの値（AI〜CA）・オーダー情報（AC〜AH）・不良BOX（CE〜CY）だけ
LOT_LEVEL_COLUMNS = frozenset(list(range(1, 29)) + list(range(104, 109)))


def is_blank_lot(value) -> bool:
    """ロットNO（C列）が空欄か。**空欄の行は上の行と同じロット**（2行空欄なら上の上。VER2.3.1 の現場の決まり）。

    日次ファイルでは空白7文字だが、空のセル・空白の数が違うものも同じに扱う。
    """
    return value is None or str(value).strip() == ""


def letter(col: int) -> str:
    """列番号 → 列記号（1 → A、109 → DE）。"""
    name = ""
    while col > 0:
        col, rest = divmod(col - 1, 26)
        name = chr(65 + rest) + name
    return name


def extract_columns() -> list[int]:
    """摘出に残る85列（A〜D と AB〜DD）。"""
    return [c for c in range(EXTRACT_FIRST, EXTRACT_LAST + 1) if c not in EXTRACT_DELETED]


# --- 見出し（サンプルと同じ）-------------------------------------------
# 4行目。結合されたセルは先頭だけに文字がある
REFERENCE_TOP: list = [
    None, None, None, None, None, 'ロット戻し', None, None, '検入', None, None, None, None, None,
    'ロット総重量', None, None, 'ロット残重量', None, None, 'ロットTP', None, '中精度',
    'ロットTP枚数', None, None, 'ロット', None, None, 'オーダー情報', None, None, None, None,
    '引当', None, '梱包', '引当', '梱包', None, '梱包実績情報', None, None, None, None, None, None,
    None, None, '包みＢＯＸ：1', None, '包みＢＯＸ：2', None, '包みＢＯＸ：3', None,
    '重量ＢＯＸ：1', None, '重量ＢＯＸ：2', None, '重量ＢＯＸ：3', None, '梱包TP', None, None,
    '正味', '風袋', '梱包', 'EX', 'EX風袋', None, None, None, '積み合わせ', None, 'コイル', None,
    None, None, None, '梱包外寸', None, None, '不良', 'BOX:1', None, 'BOX:2', None, 'BOX:3', None,
    'BOX:4', None, 'BOX:5', None, 'BOX:6', None, 'BOX:7', None, 'BOX:8', None, 'BOX:9', None,
    'BOX:10', None, None, None, 'キャンセル', '修正日付', None, 'レコード']

# 5行目（項目名）
REFERENCE_NAMES: list = [
    'SEQ', '区分', 'ロットNO', '検査NO', '形状', '高さ', '枚数', '重量', '高さ1', '山数1', '高さ2',
    '山数2', '高さ3', '山数3', 1, 2, 3, 1, 2, 3, 'TP枚数', 'TP重量', '枚数', 1, 2, 3, '検入本数',
    '引当数', '引当NO', '材質', '調質', '板厚', '板巾', '板丈', 'BOXNO', '検査法', 'NO', 'コード',
    '枚数', '数量', '厚１', '巾１', '丈１', '厚２', '巾２', '丈２', '厚３', '巾３', '丈３', '枚数',
    '数量', '枚数', '数量', '枚数', '数量', '総重量', '残重量', '総重量', '残重量', '総重量',
    '残重量', 1, 2, 3, '重量', '重量', 'コード', 'ｹ-ｽNo', 1, 2, 3, 'EXグロス重量', 'コード',
    '相手梱包NO', '長さ', '内径', '肉厚', '本数', '巻数', '厚', '巾', '丈', 'コード', '枚数', '高さ',
    '枚数', '高さ', '枚数', '高さ', '枚数', '高さ', '枚数', '高さ', '枚数', '高さ', '枚数', '高さ',
    '枚数', '高さ', '枚数', '高さ', '枚数', '高さ', '端末ID', '担当者', '理由', '年月日', '時分秒',
    '番号']

# 4行目で結合されている範囲（開始列, 終了列）
REFERENCE_TOP_MERGES: list[tuple[int, int]] = [
    (6, 8), (9, 14), (15, 17), (18, 20), (21, 22), (24, 26), (30, 34), (39, 40), (41, 49),
    (50, 51), (52, 53), (54, 55), (56, 57), (58, 59), (60, 61), (62, 64), (69, 71), (73, 74),
    (75, 79), (80, 82), (84, 85), (86, 87), (88, 89), (90, 91), (92, 93), (94, 95), (96, 97),
    (98, 99), (100, 101), (102, 103), (107, 108)]
