@echo off
rem  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
rem  Keep everything above the chcp line ASCII; see start.bat for why.
chcp 932 >nul 2>&1
rem ===================================================================
rem  アイカス実績照会 停止
rem
rem  このアプリだけを止めます。同じPCで動く別の Python アプリは
rem  影響を受けません（基盤仕様書 2.8）。
rem
rem  戻り値は process_manager.py の値をそのまま返す（業務ツール統合ランチャーが読む）
rem      0 = 止めた・動いていない / 1 = 止められなかった
rem      2 = 止めなかった: 取込の途中。--force で中断して止める
rem ===================================================================
setlocal

pushd "%~dp0" || (
    echo [エラー] このフォルダに移動できませんでした: %~dp0
    pause
    exit /b 1
)
title アイカス実績照会 - 停止

set "RC=1"
python --version >nul 2>&1
if errorlevel 1 (
    echo [エラー] Python が見つかりません。
    goto :failed
)

python "%~dp0process_manager.py" %*
set "RC=%errorlevel%"
if not "%RC%"=="0" (
    echo.
    echo 止めなかったもの・止められなかったものがあります。上のメッセージを確認してください。
    echo 取込の途中で、中断してよければ次を実行してください:
    echo     stop.bat --force
    echo.
    goto :failed
)
popd
endlocal
exit /b 0

:failed
pause
popd
endlocal & exit /b %RC%
