"""アイカス実績照会のアプリ本体（業務側）

    actions.py     利用者の操作（窓のボタン1つぶん）。窓はここだけを呼ぶ
    services/      集約・キャンセル一覧・理由付き登録・詳細30項目・ロット履歴・置き場所・値の見せ方
    repositories/  日次ファイル（xlsx）の読み取り・CSV の保存
    models/        日次ファイルの列の定義

窓（tkinter）は `desktop/`、起動・停止・記録は `app_core/` と直下の start_app.py /
launch_guard.py / process_manager.py が持つ。
"""
from __future__ import annotations


def connect_event_log() -> None:
    """出来事の記録に、ログの置き場所（「設定」）と取り込んでいた月を渡す。起動のときに1度呼ぶ。"""
    from app_core import event_log

    from . import config
    from .services import state

    def month() -> dict:
        result = state.current()
        return {"month": f"{result.yyyymm[:4]}年{result.yyyymm[4:]}月分"} if result else {}

    event_log.set_dir_provider(lambda: config.load().log_dir)
    event_log.set_extra_provider(month)
    try:
        event_log.purge()
    except Exception:  # noqa: BLE001 - 片付けで止めない
        pass
