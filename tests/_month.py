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
