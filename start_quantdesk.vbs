' QuantDesk silent launcher (2026-12-13)
' Double-click: starts service + watchdog with NO window at all.
' Why .vbs: wscript has no console, and Run(..., 0, False) starts the
' PowerShell launcher with a hidden window, so no console box ever flashes.
' Keep this file pure ASCII: wscript parses it as ANSI, and non-ASCII
' bytes can cause a "statement unterminated" compile error.
' To stop the service, double-click stop_quantdesk.vbs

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

' 0 = hidden window, False = do not wait
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps1 & """", 0, False
