"""共通部品（起動・停止・ログ・進捗・入力の正規化・Web の土台）

python-web-tools（梱包資材総合ツール）の標準ライブラリだけで動く部品を、
このツール用に持ってきたもの。業務の名前やデータ項目はここに書かない。

    app_config    … config/app.json の読み取り（アプリID・表示名・ポート・ローカル領域）
    logging_utils … 日ごとのログ・操作番号・エラー番号とエラー記録
    jobs          … 長い処理（取込）を別スレッドで走らせ、進捗を持つ
    idle_exit     … 画面が無くなったら止める（監視レベル1）
    text_input    … ロットNO を半角大文字の英数字に揃える
    web           … 標準ライブラリ（wsgiref）だけで動く小さな Web の土台

python-web-tools は Flask と waitress が前提のため、Web の土台（web.py）は
ここで新しく書いた。ほかは元の考え方と約束（API の形・戻り値）をそのまま使う。
"""
