' ===================================================================
'  アイカス実績照会 起動
'
'  **ふだんはこのファイルをダブルクリックするだけです。**
'  出てくるのはアプリの窓だけです（同じフォルダの AinputCollect.exe を起こします）。
'  起動しないときは start.bat を使うと原因が表示されます。
'
'  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
'  WSH reads a .vbs with the system ANSI code page (932 on Japanese Windows).
' ===================================================================
Option Explicit

Const APP_NAME = "アイカス実績照会"

Dim shell, fso, here, exe
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
exe = fso.BuildPath(here, "AinputCollect.exe")

If Not fso.FileExists(exe) Then
    MsgBox "AinputCollect.exe が見つかりません。" & vbCrLf & vbCrLf & _
           "探した場所: " & exe & vbCrLf & vbCrLf & _
           "このファイルは、アプリ一式が入ったフォルダの中から" & vbCrLf & _
           "実行してください（ショートカットを作るのは大丈夫です）。", _
           vbCritical, APP_NAME
    WScript.Quit 1
End If

' 引数はわざと渡さない（業務ツール統合ランチャーとの約束。ランチャーは exe を直接起動する）
shell.CurrentDirectory = here
shell.Run Chr(34) & exe & Chr(34), 1, False
