@echo off
rem  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
rem  Everything above the chcp line must stay ASCII (cmd.exe reads a .bat
rem  with the console code page). core/tests/launch_files.rs checks this.
chcp 932 >nul 2>&1
rem ===================================================================
rem  アイカス実績照会 診断起動
rem
rem  ふだんは Start.vbs を使ってください。こちらは「起動しないとき」に
rem  原因を見るためのもので、コンソールを開いたまま経過を表示します。
rem
rem      start.bat                ふつうに起動（コンソール付き）
rem      start.bat --check        環境の確認だけして終わる
rem ===================================================================
setlocal
rem  共有フォルダ（\\サーバー\...）は cd できないので pushd を使う
pushd "%~dp0" || (
    echo [エラー] このフォルダに移動できませんでした: %~dp0
    pause
    exit /b 1
)
title アイカス実績照会 - 診断起動 (この窓は閉じないでください)
set "EXE=%~dp0AinputCollect.exe"
if not exist "%EXE%" (
    echo [エラー] AinputCollect.exe が見つかりません。start.bat と同じフォルダに置いてください。
    pause
    exit /b 1
)
start "" /b /wait "%EXE%" --console %*
echo.
echo 終了コード %errorlevel%   ログ: %LOCALAPPDATA%\AinputCollect\logs の最新のファイル
pause
popd
