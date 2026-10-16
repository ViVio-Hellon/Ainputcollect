' ===================================================================
'  アイカス実績照会 起動
'
'  **ふだんはこのファイルをダブルクリックするだけです。**
'  コンソールを出さずに起動するので、出てくるのはアプリの窓だけです。
'  起動しないときは start.bat を使うと原因が表示されます。
'  （基盤仕様書 2.1「利用者向けの通常起動ファイルを1つに絞る」）
'
'  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
'  WSH reads a .vbs with the system ANSI code page (932 on Japanese Windows).
'  tests/test_launch_files.py checks it.
' ===================================================================
Option Explicit

Const APP_NAME = "アイカス実績照会"

Dim shell, fso, here, script, cmd
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(here, "start_app.py")

' 本体が同じフォルダにあるか。pythonw はコンソールを持たないので、無いまま
' 起動すると本当に「何も起きない」。ここで気づけるようにする
If Not fso.FileExists(script) Then
    MsgBox "start_app.py が見つかりません。" & vbCrLf & vbCrLf & _
           "探した場所: " & script & vbCrLf & vbCrLf & _
           "このファイルは、アプリ一式が入ったフォルダの中から" & vbCrLf & _
           "実行してください（ショートカットを作るのは大丈夫です）。", _
           vbCritical, APP_NAME
    WScript.Quit 1
End If

If shell.Run("cmd /c python --version", 0, True) <> 0 Then
    MsgBox "Python が見つかりません。" & vbCrLf & vbCrLf & _
           "詳しい原因を見るには start.bat を実行してください。", _
           vbCritical, APP_NAME
    WScript.Quit 1
End If

If shell.Run("cmd /c pythonw --version", 0, True) <> 0 Then
    MsgBox "pythonw が見つかりません。" & vbCrLf & vbCrLf & _
           "start.bat から起動してください（コンソールが開きます）。", _
           vbCritical, APP_NAME
    WScript.Quit 1
End If

If shell.Run("cmd /c pythonw -c ""import tkinter""", 0, True) <> 0 Then
    MsgBox "Python に tkinter（窓を出す部品）がありません。" & vbCrLf & vbCrLf & _
           "Python を入れ直すとき「tcl/tk and IDLE」に印を付けてください。" & vbCrLf & _
           "詳しい原因を見るには start.bat を実行してください。", _
           vbCritical, APP_NAME
    WScript.Quit 1
End If

' 起動したらすぐ戻る（False）。失敗したときは start_app.py が窓（出せなければブラウザー）に
' 理由を出す。パスは絶対パスで渡す（共有フォルダから実行されることがある）。
' 引数はわざと渡さない（業務ツール統合ランチャーとの約束。docs/運用手順.md）
shell.CurrentDirectory = here
cmd = "pythonw " & Chr(34) & script & Chr(34)
shell.Run cmd, 0, False
