# Lanzador del icono de escritorio para la app nativa.
# Levanta la API en segundo plano solo si no está corriendo.
$ErrorActionPreference = "Stop"

# Misma identidad para el icono fijado y la ventana: asi la rayita azul de la
# barra de tareas aparece en el icono en que se hizo clic, no en otro a lado.
. (Join-Path $PSScriptRoot "identidad_barra.ps1")
$atajoEscritorio = Join-Path ([Environment]::GetFolderPath("Desktop")) "Atenea.lnk"
[void](Set-AteneaAumidEnAtajo -Ruta $atajoEscritorio)
[void](Set-AteneaAumidEnFijados)

$raiz = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $raiz ".venv\Scripts\pythonw.exe"
$python = if (Test-Path $pythonw) { $pythonw } else { Join-Path $raiz ".venv\Scripts\python.exe" }
$pythonConsola = Join-Path $raiz ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonConsola)) { $pythonConsola = $python }
$puerto = 8765
$directorioDatos = Join-Path $env:LOCALAPPDATA "Atenea"
$salida = Join-Path $directorioDatos "servidor.log"
$errores = Join-Path $directorioDatos "servidor.err.log"

if (-not (Test-Path $python)) {
    throw "No encuentro el entorno virtual en $python"
}
$appDesktopPy = Join-Path $raiz "app\desktop_app.py"
if (-not (Test-Path $appDesktopPy)) {
    throw "No encuentro la aplicación nativa en $appDesktopPy"
}

New-Item -ItemType Directory -Path $directorioDatos -Force | Out-Null

# Opciones de Spotify fuera del repo: %LOCALAPPDATA%\Atenea\spotify.env.
# Solo se leen estas tres claves; el resto del archivo se ignora.
$archivoEntorno = Join-Path $directorioDatos "spotify.env"
if (Test-Path $archivoEntorno) {
    Get-Content $archivoEntorno | ForEach-Object {
        $linea = $_.Trim()
        if (-not $linea -or $linea.StartsWith("#")) { return }
        $separador = $linea.IndexOf("=")
        if ($separador -le 0) { return }
        $clave = $linea.Substring(0, $separador).Trim()
        $valor = $linea.Substring($separador + 1).Trim().Trim('"').Trim("'")
        if ($clave -match '^ATENEA_(SPOTIFY_CLIENT_ID|SPOTIFY_HABILITADO|INTERNET_HABILITADO)$') {
            [Environment]::SetEnvironmentVariable($clave, $valor, "Process")
        }
    }
}

# La clave se crea si falta: se configura una sola vez y nunca se imprime.
Push-Location $raiz
try {
    & $pythonConsola -c "from core.config_panel import crear_token_local; crear_token_local()"
    if ($LASTEXITCODE -ne 0) { throw "No pude preparar la clave local." }
} finally {
    Pop-Location
}

function Test-AteneaActiva {
    $cliente = New-Object System.Net.Sockets.TcpClient
    try {
        $cliente.Connect("127.0.0.1", $puerto)
        return $true
    } catch {
        return $false
    } finally {
        $cliente.Close()
    }
}

function Test-AteneaYaArrancada {
    # Comprobar ANTES de lanzar nada. Cuentan la API, la GUI y el overlay;
    # llama-server solo no cuenta: se reutiliza si la app se abre despues.
    if (Test-AteneaActiva) { return $true }
    # Solo cuentan procesos Python de Atenea: un PowerShell de diagnostico que
    # mencione "-m app.desktop_app" en su comando no es una instancia de la app.
    $procesos = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^(python|pythonw)\.exe$' -and
        [string]$_.CommandLine -match '(-m\s+app\.desktop_app|-m\s+api\.local_server|overlay_local\.py)'
    })
    return ($procesos.Count -gt 0)
}

if (Test-AteneaYaArrancada) {
    # Ya hay una instancia: no se inicia ni la API ni otra ventana. Primero se
    # despierta la ventana existente vía HTTP local (incluso si estaba en bandeja)
    # y luego se trae al frente en Windows.
    $archivoToken = Join-Path $directorioDatos "token.txt"
    if (Test-Path $archivoToken) {
        $tokLocal = (Get-Content $archivoToken -Raw -ErrorAction SilentlyContinue)
        if ($tokLocal) {
            $tokLocal = $tokLocal.Trim()
            try {
                Invoke-RestMethod -Uri "http://127.0.0.1:$puerto/app/mostrar" -Method Post `
                    -Headers @{ "X-Atenea-Token" = $tokLocal } -TimeoutSec 2 -ErrorAction SilentlyContinue | Out-Null
                Start-Sleep -Milliseconds 140
            } catch { }
        }
    }
    $ventana = Get-Process | Where-Object {
        $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -eq "Atenea"
    } | Select-Object -First 1
    if ($ventana) {
        Initialize-AteneaBarra
        [void](Set-AteneaAumidEnVentana -Handle $ventana.MainWindowHandle)
        [void][AteneaBarra.Nativo]::ShowWindow($ventana.MainWindowHandle, 9)
        if (-not [AteneaBarra.Nativo]::SetForegroundWindow($ventana.MainWindowHandle)) {
            try { (New-Object -ComObject WScript.Shell).AppActivate($ventana.Id) | Out-Null }
            catch { }
        }
    }
    return
}

if (-not (Test-AteneaActiva)) {
    Start-Process -FilePath $python -ArgumentList @("-m", "api.local_server") `
        -WorkingDirectory $raiz -WindowStyle Hidden `
        -RedirectStandardOutput $salida -RedirectStandardError $errores

    $levanto = $false
    for ($intento = 0; $intento -lt 20; $intento++) {
        Start-Sleep -Milliseconds 500
        if (Test-AteneaActiva) { $levanto = $true; break }
    }
    if (-not $levanto) {
        throw "La API no respondió en el puerto $puerto. Revisa $errores"
    }
}

$env:ATENEA_DESKTOP = "1"
Start-Process -FilePath $pythonw -ArgumentList "-m", "app.desktop_app" `
    -WorkingDirectory $raiz -WindowStyle Hidden
