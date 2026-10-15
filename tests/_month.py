"""試験用の1か月分（ｷｬﾝｾﾙ行を含む）を作る"""
from pathlib import Path

from tests import _xlsx_factory as F


def make_month(folder: Path) -> Path:
    """202407 の4ファイル（データありの日・キャンセルのある日・データなしの日・対象外の月）。"""
    folder = Path(folder)
    # 07/01: ロット A を登録（3梱包）、ロット B を登録
    F.write_day(folder, "20240701", [
        F.record(1, lot="A000001", kensa="K000001", date="0240630", time="0080000",
                 AO="  1.961", AP="1249.5", AQ="   0.0", BD=" 2380", BP="00001"),
        F.continuation(2, AO="  1.954"),
        F.continuation(3, AO="  1.950"),
        F.record(4, lot="B000002", kensa="K000002", date="0240630", time="0090000"),
    ])
    # 07/02: ロット A をキャンセル（00時台）→ 登録し直し（不良BOX1 に値あり）
    F.write_day(folder, "20240702", [
        F.record(5, kubun="ｷｬﾝｾﾙ", lot="A000001", kensa="K000001", date="0240702", time="0000350",
                 CZ="ID", DA="ｶﾝﾘｼｬ         ", DB="ｺﾝﾎﾟｳｶ        ",
                 AJ="M-6", AK=" 1", AL="0", AM="      1", AY="  0", BD=" 2323", BO="99999",
                 AO="  4.514", AR="  4.517", AU="  0.000", AP="1060.0", AS="1060.000", AV="   0.00",
                 AQ="   0.0", AT="   0.0", AW="   0.0", BQ="  0", BR="  0", BS="  0",
                 BV="          ", BP="00001", CB="    ", CC="    ", CD="    ", AC="40628085"),
        F.continuation(6, AO="  4.600"),
        F.record(7, lot="A000001", kensa="K000001", date="0240702", time="0101500", CF="  9", CG="    0"),
        F.continuation(8),
        F.record(9, kubun="ｷｬﾝｾﾙ", lot="C000003", kensa="K000003", date="0240702", time="0130000"),
    ])
    F.write_day(folder, "20240703", [F.x_row()])           # データなしの日
    F.write_day(folder, "20240801", [F.record(1, lot="Z999999", date="0240731", time="0080000")])
    (folder / "~$Aインプット履歴一覧_20240704.xlsx").write_bytes(b"lock")   # Excel のロックファイル
    return folder


def make_real_pattern(folder: Path) -> Path:
    """受け取った実データ（20261001）と同じ並び: 登録 → キャンセル → 理由付きで登録し直し。

    3行とも1梱包（続き行なし）で、不良BOX1（84・85列）は空白。担当者名は仮のもの。
    """
    folder = Path(folder)
    common = dict(lot="L7033R0", kensa="N690996", AC="60918030", AJ="S  ", AK=" 1", AL="0",
                  AM="      1", AN="  6058.0", AO="  0.297", AP="1260.0", AQ="   0.0",
                  AR="  0.302", AS="1260.000", AT="   0.0", AY="  0", BD=" 6574", BO="99999",
                  BP="     ", BQ="  0", CF="   ", CG="     ", CZ="ID", date="0261001")
    F.write_day(folder, "20261001", [
        F.record(170, seq=" 73", time="0022810", DA="               ", DB="              ", **common),
        F.record(171, seq=" 74", kubun="ｷｬﾝｾﾙ", time="0023153", DA="ｶﾘﾒｲ ﾀﾛｳ       ",
                 DB="ｺﾝﾎﾟｳｶ        ", **common),
        F.record(172, seq=" 75", time="0023211", DA="ｶﾘﾒｲ ﾀﾛｳ       ", DB="ｺﾝﾎﾟｳｶ        ", **common),
    ])
    return folder
