# Inicia llama-server (llama.cpp) para Atenea en 127.0.0.1:1234.
# Usa los GGUF copiados en C:\Users\ifgom\Atenea\models.
param(
  [ValidateSet("qwen36","normal")]
  [string]$Perfil = "qwen36"
)

$ErrorActionPreference = "Stop"
$base = Join-Path $env:LOCALAPPDATA "Atenea\llama.cpp-qwen4"
if (-not (Test-Path $base)) { $base = Join-Path $env:LOCALAPPDATA "Atenea\llama.cpp" }
$exe = Get-ChildItem -Path $base -Recurse -Filter "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
if (-not $exe) { throw "No se encontró llama-server.exe en $base" }

$models = "C:\Users\ifgom\Atenea\models"
$model_qwen = Join-Path $models "Qwen4\Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf"
$es_qwen = $true
$model = $model_qwen
$mmproj = $null
$alias = "qwen4-35b-a3b"
$ctx = 8192

if (-not (Test-Path $model)) { throw "Modelo no encontrado: $model" }

# Cerrar llama-server previo en puerto 1234
Get-NetTCPConnection -LocalPort 1234 -ErrorAction SilentlyContinue | ForEach-Object {
  try { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } catch {}
}
Start-Sleep -Milliseconds 500

$raiz = Split-Path -Parent $PSScriptRoot
$pyVenv = Join-Path $raiz ".venv\Scripts\python.exe"
$llamaArgs = $null

if (Test-Path $pyVenv) {
  try {
    $jsonArgs = & $pyVenv -c "import json, sys; from pathlib import Path; sys.path.insert(0, r'$raiz'); from core import config_panel; from app.desktop_app import construir_args_llama_server; cfg = config_panel.leer_llm(); mm = Path(r'C:\Users\ifgom\Atenea\models\Qwen4\mmproj-Qwen4-35B-A3B-Q8_0.gguf'); ruta = str(cfg.get('ruta_modelo') or ''); modelo = Path(ruta) if ruta and Path(ruta).is_file() else Path(r'$model_qwen'); print(json.dumps(construir_args_llama_server(Path(r'$exe'), modelo, mm, cfg)[1:]))" 2>$null
    if ($LASTEXITCODE -eq 0 -and $jsonArgs) {
      $llamaArgs = ($jsonArgs | ConvertFrom-Json)
    }
  } catch {}
}

if (-not $llamaArgs) {
  $llamaArgs = @(
    "-m", $model,
    "--device", "CUDA0",
    "--split-mode", "none",
    "-ngl", "99",
    "--fit", "off",
    "--cpu-moe",
    "--moe-cache-mib", "4096",
    "--host", "127.0.0.1",
    "--port", "1234",
    "-c", "$ctx",
    "--parallel", "1",
    "-b", "2048",
    "-ub", "2048",
    "--flash-attn", "on",
    "--threads", "8",
    "--threads-batch", "8",
    "--alias", $alias,
    "--reasoning-format", "deepseek",
    "--reasoning", "off",
    "--reasoning-budget", "0",
    "--no-reasoning-preserve",
    "--cache-type-k", "q8_0",
    "--cache-type-v", "q8_0",
    "--jinja",
    "--temp", "0.7",
    "--top-p", "0.80",
    "--top-k", "20",
    "--min-p", "0",
    "--presence-penalty", "1.5",
    "--repeat-penalty", "1.0"
  )
  $mmproj_qwen = Join-Path $models "Qwen4\mmproj-Qwen4-35B-A3B-Q8_0.gguf"
  if (Test-Path $mmproj_qwen) {
    $llamaArgs += @("--mmproj", $mmproj_qwen, "--image-min-tokens", "1024")
  }
}

Write-Host "Iniciando llama-server: $alias"
Write-Host $exe
Start-Process -FilePath $exe -ArgumentList $llamaArgs -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden
