@echo off
rem  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
rem  Everything above the chcp line must stay ASCII (cmd.exe reads a .bat
rem  with the console code page). core/tests/launch_files.rs checks this.
chcp 932 >nul 2>&1
rem  アイカス実績照会  起動確認の入口（ランチャー用）。0 = 使える / 2 = 準備中 / 1 = 動いていない
rem  中身は exe の呼び出しだけ。exe の終了コードをそのまま返す（止めて待つ行は置かない。連携契約 v1 §8）
setlocal
set "EXE=%~dp0AinputCollect.exe"
if not exist "%EXE%" (
    echo AinputCollect.exe が見つかりません: %~dp0
    exit /b 1
)
start "" /b /wait "%EXE%" --status --text
exit /b %errorlevel%
