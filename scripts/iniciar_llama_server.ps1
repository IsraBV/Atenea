# Inicia llama-server (llama.cpp) para Atenea en 127.0.0.1:1234.
# Usa los GGUF copiados en C:\Users\ifgom\Atenea\models.
param(
  [ValidateSet("qwen36","normal")]
  [string]$Perfil = "qwen36"
)

$ErrorActionPreference = "Stop"
$base = Join-Path $env:LOCALAPPDATA "Atenea\llama.cpp"
$exe = Get-ChildItem -Path $base -Recurse -Filter "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
if (-not $exe) { throw "No se encontró llama-server.exe en $base" }

$models = "C:\Users\ifgom\Atenea\models"
$model_qwen = Join-Path $models "Qwen\Qwen3.6-35B-A3B-Q4_K_M.gguf"
$es_qwen = $true
$model = $model_qwen
$mmproj = $null
$alias = "qwen3.6-35b-a3b"
$ctx = 8192

if (-not (Test-Path $model)) { throw "Modelo no encontrado: $model" }

# Cerrar llama-server previo en puerto 1234
Get-NetTCPConnection -LocalPort 1234 -ErrorAction SilentlyContinue | ForEach-Object {
  try { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } catch {}
}
Start-Sleep -Milliseconds 500

$args = @(
  "-m", $model,
  "--host", "127.0.0.1",
  "--port", "1234",
  "-c", "$ctx",
  "--parallel", "1",
  "-b", "512",
  "-ub", "128",
  "--flash-attn", "on",
  "--threads", "8",
  "--threads-batch", "16",
  "--alias", $alias,
  "--reasoning-format", "deepseek",
  "--reasoning", "off",
  "--reasoning-budget", "0"
)

if ($es_qwen) {
  # Optimización MoE: capas base en VRAM (<=4GB) y expertos en 64GB RAM
  $args += @(
    "-ngl", "99",
    "--cpu-moe",
    "--moe-cache-mib", "0",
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
  $mmproj_qwen = Join-Path $models "Qwen\mmproj-Qwen_Qwen3.6-35B-A3B-bf16.gguf"
  if (Test-Path $mmproj_qwen) {
    $args += @("--mmproj", $mmproj_qwen)
  }
} else {
  $args += @("-ngl", "999")
  if ($mmproj -and (Test-Path $mmproj)) { $args += @("--mmproj", $mmproj) }
}

Write-Host "Iniciando llama-server: $alias"
Write-Host $exe
Start-Process -FilePath $exe -ArgumentList $args -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden
