# Configuración única de Atenea en este equipo.
# La ejecuta Israel una vez: crea la clave, la protege y deja el icono en el escritorio.
$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "identidad_barra.ps1")

$raiz = Split-Path -Parent $PSScriptRoot
$python = Join-Path $raiz ".venv\Scripts\python.exe"
$directorioDatos = Join-Path $env:LOCALAPPDATA "Atenea"
$rutaToken = Join-Path $directorioDatos "token.txt"
$lanzador = Join-Path $PSScriptRoot "iniciar_atenea.ps1"
$icono = Join-Path $raiz "app\assets\icon-atenea.ico"

if (-not (Test-Path $python)) {
    throw "No encuentro el entorno virtual en $python"
}
if (-not (Test-Path $lanzador)) {
    throw "No encuentro el lanzador en $lanzador"
}

New-Item -ItemType Directory -Path $directorioDatos -Force | Out-Null

Push-Location $raiz
try {
    # El helper del proyecto crea el token solo si no existe; nunca lo imprime.
    & $python -c 'from core.config_panel import crear_token_local; crear_token_local()'
    if ($LASTEXITCODE -ne 0) { throw "No pude crear la clave local." }
} finally {
    Pop-Location
}

# Solo el usuario actual puede leer o escribir la clave; queda fuera del repositorio.
$usuario = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls $rutaToken /inheritance:r /grant "${usuario}:(R,W)" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "No pude restringir los permisos de $rutaToken" }

# Acceso directo del escritorio: siempre entra por iniciar_atenea.ps1, que
# comprueba primero si Atenea ya esta arrancada y evita duplicar procesos.
$escritorio = [Environment]::GetFolderPath("Desktop")
$acceso = Join-Path $escritorio "Atenea.lnk"
$shell = New-Object -ComObject WScript.Shell
$atajo = $shell.CreateShortcut($acceso)
$atajo.TargetPath = (Join-Path $env:WINDIR "System32\WindowsPowerShell\v1.0\powershell.exe")
$atajo.Arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$lanzador`""
$atajo.WorkingDirectory = $raiz
$atajo.WindowStyle = 1
if (Test-Path $icono) { $atajo.IconLocation = $icono }
$atajo.Description = "Abrir Atenea"
$atajo.Save()

# El icono fijado y el del escritorio comparten identidad con la ventana.
# Si ya habia un icono fijado, este script lo actualiza sin crear otro.
[void](Set-AteneaAumidEnAtajo -Ruta $acceso)
[void](Set-AteneaAumidEnFijados)

Write-Host "Listo. Abre el icono «Atenea» del escritorio para iniciarla."
Write-Host "La clave quedó en $rutaToken y la app nativa la usará automáticamente."
