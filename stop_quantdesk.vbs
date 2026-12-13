' QuantDesk silent stopper (2026-12-13)
' Double-click: stops service and watchdog with no window
' (same as start_quantdesk.ps1 -Stop).
' Keep this file pure ASCII: wscript parses it as ANSI, and non-ASCII
' bytes can cause a "statement unterminated" compile error.

Option Explicit

Dim fso, sh, basePath, ps1
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

basePath = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = basePath & "\start_quantdesk.ps1"

If Not fso.FileExists(ps1) Then
    MsgBox "start_quantdesk.ps1 not found: " & ps1, 16, "QuantDesk"
    WScript.Quit 1
End If

' 0 = hidden window, True = wait for completion
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """ -Stop", 0, True
