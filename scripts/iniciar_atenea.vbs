' Lanzador silencioso de Atenea (ejecuta pythonw directamente sin ventana de consola)
Option Explicit
Dim WshShell, fso, sDirectorio, sRaiz, sPythonw, sCmd

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

sDirectorio = fso.GetParentFolderName(WScript.ScriptFullName)
sRaiz = fso.GetParentFolderName(sDirectorio)
sPythonw = fso.BuildPath(sRaiz, ".venv\Scripts\pythonw.exe")

If Not fso.FileExists(sPythonw) Then
    sPythonw = fso.BuildPath(sRaiz, ".venv\Scripts\python.exe")
End If

sCmd = """" & sPythonw & """ -m app.desktop_app"
WshShell.CurrentDirectory = sRaiz
WshShell.Run sCmd, 0, False
