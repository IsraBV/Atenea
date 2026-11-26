' Lanzador silencioso de Atenea.
' Siempre pasa por iniciar_atenea.ps1, que comprueba primero si ya hay una
' instancia corriendo y en ese caso solo enfoca la ventana existente.
Option Explicit
Dim WshShell, fso, sDirectorio, sRaiz, sLanzador, sCmd

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

sDirectorio = fso.GetParentFolderName(WScript.ScriptFullName)
sRaiz = fso.GetParentFolderName(sDirectorio)
sLanzador = fso.BuildPath(sDirectorio, "iniciar_atenea.ps1")

sCmd = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & sLanzador & """"
WshShell.CurrentDirectory = sRaiz
WshShell.Run sCmd, 0, False
