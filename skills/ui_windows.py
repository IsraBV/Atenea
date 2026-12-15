"""Inspección de UI de Windows via UI Automation (sin modo visión).

Lee la estructura accesible (ventanas/controles) como dato estructurado.
No ejecuta acciones; el orquestador/modelo deciden qué hacer con el resultado.
"""
from __future__ import annotations

import json
import subprocess  # nosec B404
import sys
from typing import Any

from core.permissions import PermissionDenied, Permisos

_MAX_SALIDA = 12000
_TIMEOUT = 20

# Script PowerShell/.NET: usa UIAutomationClient (incluido en Windows).
# Devuelve JSON con ventanas y, opcionalmente, el árbol de controles.
_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

function Get-Prop($el, $name) {
  try { return $el.GetCurrentPropertyValue([System.Windows.Automation.Automation]::$name) } catch { return $null }
}

function SafeStr($v, $max) {
  if ($null -eq $v) { return '' }
  $s = [string]$v
  if ($s.Length -gt $max) { return $s.Substring(0, $max) }
  return $s
}

function RectObj($r) {
  if ($null -eq $r) { return $null }
  try {
    if ($r.IsEmpty) { return $null }
    $w = [int][Math]::Round($r.Width)
    $h = [int][Math]::Round($r.Height)
    if ($w -le 0 -or $h -le 0) { return $null }
    return @{ x=[int][Math]::Round($r.X); y=[int][Math]::Round($r.Y); w=$w; h=$h }
  } catch { return $null }
}

function IsInteractive($typeName, $isKb, $patterns) {
  $interactive = @('Button','Edit','CheckBox','RadioButton','ComboBox','ListItem','MenuItem','TabItem','Hyperlink','Slider','Spinner','SplitButton','ScrollBar','TreeItem','DataItem')
  if ($interactive -contains $typeName) { return $true }
  if ($isKb) { return $true }
  foreach ($p in $patterns) { if (@('Invoke','Toggle','Value','SelectionItem','ExpandCollapse','Scroll') -contains $p) { return $true } }
  return $false
}

function PatternNames($el) {
  $names = @()
  try {
    foreach ($p in $el.GetSupportedPatterns()) {
      $n = [System.Windows.Automation.Automation]::PatternName($p)
      if ($n) { $names += ($n -replace 'Pattern$','') }
    }
  } catch {}
  return $names
}

function ReadNode($el, $depth, $maxDepth, $maxChildren, $interactiveOnly, $ref) {
  $ct = $null
  try { $ct = $el.Current.ControlType.ProgrammaticName -replace 'ControlType.','' } catch { $ct = '' }
  $name = SafeStr $el.Current.Name 160
  $aid = SafeStr $el.Current.AutomationId 120
  $cls = SafeStr $el.Current.ClassName 120
  $isOff = $false
  try { $isOff = [bool]$el.Current.IsOffscreen } catch {}
  $isEnabled = $true
  try { $isEnabled = [bool]$el.Current.IsEnabled } catch {}
  $isKb = $false
  try { $isKb = [bool]$el.Current.IsKeyboardFocusable } catch {}
  $hasKb = $false
  try { $hasKb = [bool]$el.Current.HasKeyboardFocus } catch {}
  $rect = RectObj $el.Current.BoundingRectangle
  $patterns = PatternNames $el
  $interactive = IsInteractive $ct $isKb $patterns

  $value = $null
  try {
    $vp = $null
    $ok = $el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)
    if ($ok -and $vp) { $value = SafeStr ($vp.Current.Value) 200 }
  } catch {}
  if ($null -eq $value) {
    try {
      $rp = $null
      $ok2 = $el.TryGetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern, [ref]$rp)
      if ($ok2 -and $rp) { $value = [string]$rp.Current.Value }
    } catch {}
  }

  $node = [ordered]@{
    ref = $ref.Value
    type = $ct
    name = $name
  }
  $ref.Value = $ref.Value + 1
  if ($aid) { $node.automation_id = $aid }
  if ($cls) { $node.class = $cls }
  if ($rect) { $node.rect = $rect }
  if ($interactive) { $node.interactive = $true }
  if (-not $isEnabled) { $node.enabled = $false }
  if ($isOff) { $node.offscreen = $true }
  if ($hasKb) { $node.focused = $true }
  if ($patterns.Count -gt 0) { $node.patterns = $patterns }
  if ($null -ne $value -and $value -ne '') { $node.value = $value }

  $childrenOut = @()
  if ($depth -lt $maxDepth) {
    $cond = [System.Windows.Automation.Condition]::TrueCondition
    $children = $null
    try { $children = $el.FindAll([System.Windows.Automation.TreeScope]::Children, $cond) } catch { $children = @() }
    $count = 0
    foreach ($ch in $children) {
      if ($count -ge $maxChildren) { break }
      $childNode = ReadNode $ch ($depth + 1) $maxDepth $maxChildren $interactiveOnly $ref
      if ($null -eq $childNode) { continue }
      # filtrar ruido: si interactiveOnly, conserva nodos interactivos o con hijos relevantes
      if ($interactiveOnly) {
        $ci = $false
        if ($childNode.Contains('interactive') -and $childNode.interactive) { $ci = $true }
        $hasKids = ($childNode.Contains('children') -and $childNode.children -and $childNode.children.Count -gt 0)
        $hasName = ($childNode.name -and $childNode.name.Length -gt 0)
        $hasVal = ($childNode.Contains('value') -and $childNode.value)
        $hasFocus = ($childNode.Contains('focused') -and $childNode.focused)
        $isControl = (@('Edit','Document','Text','List','Tree','Menu','ToolBar','Tab','Header','StatusBar','TitleBar') -contains $childNode.type)
        $clsOk = ($childNode.Contains('class') -and $childNode.class -and $childNode.class -match 'Edit|RichEdit|Document|Button|Combo|List|Tree|Menu|Chrome|Input')
        $keepNamed = ($hasName -and $childNode.type -ne 'Pane' -and $childNode.type -ne 'Group' -and $childNode.type -ne 'Custom')
        if (-not ($ci -or $hasKids -or $hasVal -or $hasFocus -or $isControl -or $clsOk -or $keepNamed)) {
          continue
        }
      }
      $childrenOut += $childNode
      $count++
    }
  }
  if ($childrenOut.Count -gt 0) { $node.children = $childrenOut }

  # si interactiveOnly y este nodo no aporta nada, devolver null (excepto ra?z depth 0)
  if ($interactiveOnly -and $depth -gt 0) {
    $ci = $false
    if ($node.Contains('interactive') -and $node.interactive) { $ci = $true }
    $hasKids = ($node.Contains('children') -and $node.children -and $node.children.Count -gt 0)
    $hasName = ($node.name -and $node.name.Length -gt 0)
    $hasVal = ($node.Contains('value') -and $node.value)
    $hasFocus = ($node.Contains('focused') -and $node.focused)
    $isControl = (@('Edit','Document','Text','List','Tree','Menu','ToolBar','Tab','Header','StatusBar','TitleBar') -contains $node.type)
    $clsOk = ($node.Contains('class') -and $node.class -and $node.class -match 'Edit|RichEdit|Document|Button|Combo|List|Tree|Menu|Chrome|Input')
    $keepNamed = ($hasName -and $node.type -ne 'Pane' -and $node.type -ne 'Group' -and $node.type -ne 'Custom')
    if (-not ($ci -or $hasKids -or $hasVal -or $hasFocus -or $isControl -or $clsOk -or $keepNamed)) { return $null }
  }
  return $node
}

$modo = $env:ATENEA_UI_MODE
$filtro = $env:ATENEA_UI_FILTRO
$maxDepth = [int]$env:ATENEA_UI_DEPTH
$maxChildren = [int]$env:ATENEA_UI_MAXCH
$maxWindows = [int]$env:ATENEA_UI_MAXWIN
$interactiveOnly = ($env:ATENEA_UI_INTERACTIVE -eq '1')

$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = [System.Windows.Automation.Condition]::TrueCondition
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $cond)

$result = @()
$ref = [ref]1
foreach ($w in $wins) {
  $name = SafeStr $w.Current.Name 200
  $cls = SafeStr $w.Current.ClassName 120
  $isOff = $false
  try { $isOff = [bool]$w.Current.IsOffscreen } catch {}
  if ($isOff) { continue }
  $rect = RectObj $w.Current.BoundingRectangle
  if ($null -eq $rect) { continue }
  if ($filtro) {
    $hay = ($name -like "*${filtro}*") -or ($cls -like "*${filtro}*")
    if (-not $hay) { continue }
  }
  $procId = 0
  try { $procId = [int]$w.Current.ProcessId } catch {}
  $handle = 0
  try { $handle = [int]$w.Current.NativeWindowHandle } catch {}
  $winObj = [ordered]@{
    name = $name
    class = $cls
    pid = $procId
    handle = $handle
    rect = $rect
  }
  if ($modo -eq 'tree') {
    $tree = ReadNode $w 0 $maxDepth $maxChildren $interactiveOnly $ref
    if ($tree -and $tree.Contains('children')) { $winObj.children = $tree.children }
  }
  $result += $winObj
  if ($result.Count -ge $maxWindows) { break }
}

$payload = [ordered]@{
  ok = $true
  modo = $modo
  ventanas = $result
  total = $result.Count
}
$payload | ConvertTo-Json -Depth 40 -Compress
"""


def _ejecutar_uia(
    *,
    modo: str,
    filtro: str,
    profundidad: int,
    max_hijos: int,
    max_ventanas: int,
    solo_interactivos: bool,
) -> dict[str, Any]:
    if sys.platform != "win32":
        raise RuntimeError("La inspección UIA solo está disponible en Windows.")

    env = {
        **dict(__import__("os").environ),
        "ATENEA_UI_MODE": modo,
        "ATENEA_UI_FILTRO": filtro,
        "ATENEA_UI_DEPTH": str(profundidad),
        "ATENEA_UI_MAXCH": str(max_hijos),
        "ATENEA_UI_MAXWIN": str(max_ventanas),
        "ATENEA_UI_INTERACTIVE": "1" if solo_interactivos else "0",
    }
    cp = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_SCRIPT],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
        env=env,
        check=False,
    )
    salida = (cp.stdout or "").strip()
    if cp.returncode != 0 or not salida:
        err = (cp.stderr or "").strip() or f"código {cp.returncode}"
        raise RuntimeError(f"No pude leer la UI de Windows: {err[:400]}")
    # PowerShell a veces emite líneas extra; tomar la última línea JSON válida.
    for linea in reversed(salida.splitlines()):
        linea = linea.strip()
        if linea.startswith("{"):
            return json.loads(linea)
    raise RuntimeError("La inspección UI devolvió una respuesta no válida.")


def _recortar(payload: dict[str, Any]) -> dict[str, Any]:
    texto = json.dumps(payload, ensure_ascii=False)
    if len(texto) <= _MAX_SALIDA:
        return payload
    # Reducir progresivamente: quitar children profundos de ventanas del final
    ventanas = payload.get("ventanas") or []
    while len(json.dumps(payload, ensure_ascii=False)) > _MAX_SALIDA and len(ventanas) > 1:
        ventanas.pop()
        payload["ventanas"] = ventanas
        payload["total"] = len(ventanas)
        payload["recortado"] = True
    texto = json.dumps(payload, ensure_ascii=False)
    if len(texto) > _MAX_SALIDA:
        # último recurso: compactar a resumen de ventanas
        resumen = []
        for v in ventanas:
            resumen.append({
                "name": v.get("name", ""),
                "class": v.get("class", ""),
                "pid": v.get("pid"),
                "handle": v.get("handle"),
                "rect": v.get("rect"),
                "children_omitidos": True,
            })
        payload["ventanas"] = resumen
        payload["recortado"] = True
        payload["nota"] = "Árbol recortado por tamaño; pide una ventana específica con 'filtro'."
    return payload


def inspeccionar_ui(parametros: Any, permisos: Permisos) -> dict[str, Any]:
    """Lista ventanas o el árbol UIA de controles accesibles (solo lectura)."""
    _ = permisos
    modo = str(getattr(parametros, "modo", "ventanas") or "ventanas").strip().lower()
    if modo not in {"ventanas", "arbol"}:
        modo = "ventanas"
    filtro = str(getattr(parametros, "filtro", "") or "").strip()
    # saneo filtro (evita inyección en script): solo caracteres razonables
    filtro_limpio = "".join(ch for ch in filtro if ch.isalnum() or ch in " ._-()[]#")[:80].strip()

    profundidad = int(getattr(parametros, "profundidad", 4) or 4)
    profundidad = max(1, min(8, profundidad))
    max_hijos = int(getattr(parametros, "max_hijos", 40) or 40)
    max_hijos = max(5, min(120, max_hijos))
    max_ventanas = int(getattr(parametros, "max_ventanas", 12) or 12)
    max_ventanas = max(1, min(30, max_ventanas))
    solo_interactivos = bool(getattr(parametros, "solo_interactivos", True))

    payload = _ejecutar_uia(
        modo="tree" if modo == "arbol" else "windows",
        filtro=filtro_limpio,
        profundidad=profundidad,
        max_hijos=max_hijos,
        max_ventanas=max_ventanas,
        solo_interactivos=solo_interactivos,
    )
    payload["filtro"] = filtro_limpio
    payload["solo_interactivos"] = solo_interactivos
    return _recortar(payload)
