Attribute VB_Name = "比較用CSV出力"
Option Explicit
' ===================================================================
'  アイカス実績照会（Python 版）との突き合わせ用
'
'  アイカス実績.xlsm に取り込んで使う（VBE の［ファイル］→［ファイルのインポート］）。
'  取込（と摘出）をしたあとで、マクロ「比較用CSV出力」を実行すると、
'  格納シートと摘出シートを、このブックと同じフォルダに CSV で書き出す。
'
'      比較用_格納.csv   … 格納シート（1～2行目が見出し、3行目から）
'      比較用_摘出.csv   … 摘出シート（同上。摘出したロットのもの）
'
'  書き出した CSV を tools/compare_with_vba.py に渡すと、Python 版と1セルずつ比べる。
'  シートの値（.Value）をそのまま書く。日付・時刻の値は yyyy/mm/dd・hh:mm:ss にする。
'
'  --- keep this file in CP932 (Shift-JIS) with CRLF line endings ---
' ===================================================================

Public Sub 比較用CSV出力()
    Dim folder As String
    folder = ThisWorkbook.Path & "\"
    書き出し "格納", folder & "比較用_格納.csv"
    書き出し "摘出", folder & "比較用_摘出.csv"
    MsgBox "書き出しました。" & vbCrLf & folder, vbInformation, "比較用CSV出力"
End Sub

Private Sub 書き出し(ByVal sheetName As String, ByVal filePath As String)
    Dim ws As Worksheet
    Dim lastRow As Long, lastCol As Long, r As Long, c As Long
    Dim fileNo As Integer, lineText As String

    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(sheetName)
    On Error GoTo 0
    If ws Is Nothing Then Exit Sub

    lastRow = ws.UsedRange.Row + ws.UsedRange.Rows.Count - 1
    lastCol = ws.UsedRange.Column + ws.UsedRange.Columns.Count - 1

    fileNo = FreeFile
    Open filePath For Output As #fileNo
    For r = 1 To lastRow
        lineText = ""
        For c = 1 To lastCol
            If c > 1 Then lineText = lineText & ","
            lineText = lineText & CsvField(TextOf(ws.Cells(r, c).Value))
        Next c
        Print #fileNo, lineText
    Next r
    Close #fileNo
End Sub

Private Function TextOf(ByVal v As Variant) As String
    If IsError(v) Then
        TextOf = "#ERR"
    ElseIf VarType(v) = vbDate Then
        If Int(v) = 0 Then
            TextOf = Format(v, "hh:mm:ss")
        ElseIf v = Int(v) Then
            TextOf = Format(v, "yyyy/mm/dd")
        Else
            TextOf = Format(v, "yyyy/mm/dd hh:mm:ss")
        End If
    Else
        TextOf = CStr(v)
    End If
End Function

Private Function CsvField(ByVal s As String) As String
    If InStr(s, ",") > 0 Or InStr(s, """") > 0 Or InStr(s, vbLf) > 0 Or InStr(s, vbCr) > 0 Then
        CsvField = """" & Replace(s, """", """""") & """"
    Else
        CsvField = s
    End If
End Function
