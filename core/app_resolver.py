"""Resolucion local de aplicaciones instaladas en Windows.

Solo lectura: busca en Start Menu y App Paths del registro. No ejecuta nada.
Devuelve candidatos para que el usuario los confirme/agregue a whitelist (R2).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess  # nosec B404
import unicodedata
from pathlib import Path
from typing import Any

ALIAS_COMUNES: dict[str, list[str]] = {
    "calculadora": ["calc", "calculator", "calc.exe"],
    "calc": ["calc", "calculadora", "calculator", "calc.exe"],
    "calculator": ["calc", "calculadora", "calculator", "calc.exe"],
    "bloc_de_notas": ["notepad", "notepad.exe", "bloc de notas"],
    "bloc de notas": ["notepad", "notepad.exe", "bloc de notas"],
    "blocdenotas": ["notepad", "notepad.exe"],
    "notas": ["notepad", "notepad.exe"],
    "explorador": ["explorer", "explorer.exe"],
    "explorador de archivos": ["explorer", "explorer.exe"],
    "archivos": ["explorer", "explorer.exe"],
    "navegador": ["msedge", "chrome", "firefox", "brave", "edge"],
    "internet": ["msedge", "chrome", "firefox"],
    "youtube": ["msedge", "chrome", "firefox", "brave", "edge"],
    "youtube.com": ["msedge", "chrome", "firefox", "brave", "edge"],
    "twitch": ["msedge", "chrome", "firefox", "brave", "edge"],
    "twitch.tv": ["msedge", "chrome", "firefox", "brave", "edge"],
    "musica": ["spotify"],
    "reproductor": ["spotify", "wmplayer"],
    "terminal": ["wt", "powershell", "cmd"],
    "consola": ["wt", "powershell", "cmd"],
    "obs": ["obs64", "obs", "obs studio"],
    "valorant": ["valorant", "valoran", "alorante", "ballorant", "valorante", "valoran t", "valorant.exe"],
    "alorante": ["valorant"],
    "ballorant": ["valorant"],
    "fortnite": ["fortnite", "fortnait", "fornite"],
    "rocket league": ["rocket league", "rocketleague", "rl", "roket league", "rocket lig"],
    "rocketleague": ["rocket league", "rocketleague"],
    "minecraft": ["minecraft", "minecraft launcher"],
    "lol": ["league of legends", "leagueclient"],
    "league of legends": ["league of legends", "leagueclient"],
    "nohboard": ["nohboard", "noh board", "noh-board", r"C:\Users\ifgom\Desktop\kick\NohBoard-ReWrite-v1.3.0\NohBoard.exe"],
    "noh board": ["nohboard", "noh board", "noh-board", r"C:\Users\ifgom\Desktop\kick\NohBoard-ReWrite-v1.3.0\NohBoard.exe"],
    "noh_board": ["nohboard", "noh board", "noh-board", r"C:\Users\ifgom\Desktop\kick\NohBoard-ReWrite-v1.3.0\NohBoard.exe"],
}


def _norm(s: str) -> str:
    base = unicodedata.normalize("NFKD", s or "")
    sin = "".join(c for c in base if not unicodedata.combining(c))
    sin = re.sub(r"[-_®™©.]+", " ", sin)
    return re.sub(r"\s+", " ", sin.lower()).strip()


def _slug(texto: str) -> str:
    limpio = re.sub(r"[^a-z0-9_]+", "_", _norm(texto)).strip("_")
    return limpio[:64]


def es_objetivo_app_valido(ruta: str) -> bool:
    v = str(ruta or "").strip().strip('"')
    if not v:
        return False
    if v.lower().startswith("shell:appsfolder\\"):
        return len(v) > len("shell:AppsFolder\\")
    p = Path(v)
    if p.suffix.lower() != ".exe":
        return False
    try:
        rp = p.resolve(strict=True)
    except OSError:
        return False
    return rp.is_file()


def _resolver_lnk_ps(lnk: str) -> str:
    # Usa PowerShell COM WScript.Shell para leer TargetPath; local, sin red.
    ps = (
        "$s=New-Object -ComObject WScript.Shell;"
        f"$l=$s.CreateShortcut('{lnk.replace("'", "''")}');"
        "$l.TargetPath"
    )
    try:
        cp = subprocess.run(  # nosec B603 B607
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=8, check=False,
        )
    except Exception:
        return ""
    target = (cp.stdout or "").strip().strip('"')
    if target and Path(target).suffix.lower() == ".exe":
        try:
            rp = Path(target).resolve(strict=True)
            if rp.is_file():
                return str(rp)
        except OSError:
            return ""
    return ""


def _buscar_start_menu(nombre: str) -> list[dict[str, str]]:
    consulta = _norm(nombre)
    if not consulta:
        return []
    raices = []
    for env in ("ProgramData", "APPDATA"):
        base = os.environ.get(env)
        if base:
            raices.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    candidatos: list[dict[str, str]] = []
    vistos: set[str] = set()
    for raiz in raices:
        if not raiz.exists():
            continue
        try:
            lnks = list(raiz.rglob("*.lnk"))
        except Exception:
            continue
        for lnk in lnks:
            stem = _norm(lnk.stem)
            if consulta not in stem and stem not in consulta:
                qt = [t for t in consulta.split() if len(t) > 2]
                if not qt or not all(t in stem for t in qt):
                    continue
            target = _resolver_lnk_ps(str(lnk))
            if not target or target.lower() in vistos:
                continue
            vistos.add(target.lower())
            candidatos.append({"id": _slug(lnk.stem) or _slug(nombre), "ejecutable": target, "origen": "start_menu", "nombre": lnk.stem})
            if len(candidatos) >= 8:
                return candidatos
    return candidatos


def _buscar_start_apps(nombre: str) -> list[dict[str, str]]:
    consulta = str(nombre or "").strip()
    if not consulta or os.name != "nt":
        return []
    # Get-StartApps devuelve Name y AppID; AppID se lanza con shell:AppsFolder\AppID
    ps = (
        "Get-StartApps | "
        "Where-Object { $_.Name -like '*" + consulta.replace("'", "''") + "*' } | "
        "Select-Object -First 8 Name,AppID | ConvertTo-Json -Compress"
    )
    try:
        cp = subprocess.run(  # nosec B603 B607
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except Exception:
        return []
    out = (cp.stdout or "").strip()
    if not out:
        return []
    try:
        import json
        data = json.loads(out)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    res = []
    for it in data:
        if not isinstance(it, dict):
            continue
        name = str(it.get("Name") or "").strip()
        appid = str(it.get("AppID") or "").strip()
        if not name or not appid:
            continue
        res.append({"id": _slug(name) or _slug(nombre), "ejecutable": f"shell:AppsFolder\\{appid}", "origen": "start_apps", "nombre": name})
    return res


def _buscar_epic_games(nombre: str) -> list[dict[str, str]]:
    consulta = _norm(nombre)
    if not consulta:
        return []
    base = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")
    if not base.exists():
        return []
    try:
        import json
    except Exception:
        return []
    candidatos: list[dict[str, str]] = []
    vistos: set[str] = set()
    for item in base.glob("*.item"):
        try:
            d = json.loads(item.read_text(encoding="utf-8-sig", errors="ignore"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        dname = str(d.get("DisplayName") or d.get("AppName") or "").strip()
        inst = str(d.get("InstallLocation") or "").strip()
        lex = str(d.get("LaunchExecutable") or "").strip()
        if not dname or not inst or not lex:
            continue
        dn = _norm(dname)
        qt = [t for t in consulta.split() if len(t) > 2]
        if consulta not in dn and dn not in consulta and not (qt and all(t in dn for t in qt)):
            continue
        exe = Path(inst) / lex.replace("/", "\\")
        try:
            rp = exe.resolve(strict=True)
        except OSError:
            continue
        if not rp.is_file() or rp.suffix.lower() != ".exe":
            continue
        k = str(rp).lower()
        if k in vistos:
            continue
        vistos.add(k)
        # preferir .url escritorio (doble click)
        elegido = str(rp)
        try:
            for desk in [Path(os.environ.get('USERPROFILE','')) / 'Desktop', Path(os.environ.get('PUBLIC','')) / 'Desktop']:
                for lnk in desk.glob('*.url'):
                    txt = lnk.read_text(encoding='utf-8', errors='ignore')
                    if 'com.epicgames.launcher://apps/' in txt:
                        stem = _norm(lnk.stem)
                        dn2 = _norm(dname)
                        if dn2 and (dn2 in stem or stem in dn2 or any(t in stem for t in dn2.split() if len(t)>3)):
                            elegido = str(lnk)
                            break
                if elegido.lower().endswith('.url'):
                    break
        except Exception:
            pass
        # Preferir acceso directo .url de escritorio (doble click) si existe
        elegido = str(rp)
        try:
            for desk in [Path(os.environ.get('USERPROFILE','')) / 'Desktop', Path(os.environ.get('PUBLIC','')) / 'Desktop']:
                for lnk in desk.glob('*.url'):
                    txt = lnk.read_text(encoding='utf-8', errors='ignore')
                    if 'com.epicgames.launcher://apps/' in txt:
                        stem = _norm(lnk.stem)
                        dn2 = _norm(dname)
                        if dn2 and (dn2 in stem or stem in dn2 or any(t in stem for t in dn2.split() if len(t)>3)):
                            elegido = str(lnk)
                            break
        except Exception:
            pass
        candidatos.append({"id": _slug(dname) or _slug(nombre), "ejecutable": elegido, "origen": "epic_manifest", "nombre": dname})
        if len(candidatos) >= 8:
            break
    return candidatos


def _buscar_escritorio(nombre: str) -> list[dict[str, str]]:
    consulta = _norm(nombre)
    if not consulta or len(consulta) < 2 or os.name != "nt":
        return []
    desktops = [
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
        Path(os.environ.get("PUBLIC", "")) / "Desktop",
    ]
    tokens = [t for t in re.split(r"[,\s_]+", consulta) if len(t) >= 4 and t not in ("para", "este", "esta", "con", "juego", "abrir", "apps", "programa", "aplicacion")]
    candidatos: list[dict[str, str]] = []
    for d in desktops:
        if not d.is_dir():
            continue
        try:
            for item in d.iterdir():
                if item.suffix.lower() in (".lnk", ".url", ".exe"):
                    stem_norm = _norm(item.stem)
                    coincide = (consulta in stem_norm) or (stem_norm in consulta)
                    if not coincide and tokens:
                        coincide = any(t in stem_norm for t in tokens)
                    if coincide:
                        candidatos.append({
                            "id": _slug(item.stem),
                            "ejecutable": str(item),
                            "origen": "desktop",
                            "nombre": item.stem,
                        })
        except Exception:
            pass
    return candidatos


def _buscar_app_paths(nombre: str) -> list[dict[str, str]]:
    consulta = _norm(nombre)
    if not consulta or os.name != "nt":
        return []
    try:
        import winreg
    except Exception:
        return []
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    candidatos: list[dict[str, str]] = []
    vistos: set[str] = set()
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(hive, sub)
        except Exception:
            continue
        try:
            n = winreg.QueryInfoKey(key)[0]
            for i in range(n):
                try:
                    child = winreg.EnumKey(key, i)
                except Exception:
                    continue
                if not child.lower().endswith(".exe"):
                    continue
                stem = _norm(Path(child).stem)
                if consulta not in stem and stem not in consulta:
                    qt = [t for t in consulta.split() if len(t) > 2]
                    if not qt or not all(t in stem for t in qt):
                        continue
                try:
                    with winreg.OpenKey(key, child) as ck:
                        val, _ = winreg.QueryValueEx(ck, "")
                except Exception:
                    continue
                exe = str(val or "").strip().strip('"')
                if not exe:
                    continue
                try:
                    rp = Path(exe).resolve(strict=True)
                except OSError:
                    continue
                if not rp.is_file() or rp.suffix.lower() != ".exe":
                    continue
                k = str(rp).lower()
                if k in vistos:
                    continue
                vistos.add(k)
                candidatos.append({"id": _slug(Path(child).stem) or _slug(nombre), "ejecutable": str(rp), "origen": "app_paths", "nombre": Path(child).stem})
                if len(candidatos) >= 8:
                    break
        finally:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass
    return candidatos


def _similitud(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def resolver_app(nombre: str) -> dict[str, Any] | None:
    """Resuelve una app instalada localmente. Solo lectura, sin ejecución."""
    nombre = str(nombre or "").strip()
    if not nombre:
        return None

    n_norm = _norm(nombre)
    if n_norm in ("nohboard", "noh board", "noh_board", "noh-board"):
        default_nh = Path(r"C:\Users\ifgom\Desktop\kick\NohBoard-ReWrite-v1.3.0\NohBoard.exe")
        if default_nh.is_file():
            return {
                "id": "nohboard",
                "ejecutable": str(default_nh),
                "origen": "direct_path",
                "nombre": "NohBoard",
            }
    terminos = [nombre]
    # Limpiar prefijos comunes como 'juego de', 'el juego de', 'abrir el juego de', 'app de', etc.
    limpio = re.sub(
        r"^(?:(?:abre|abrir|pon|inicia|iniciar|ejecuta|ejecutar|podrias|podrías)\s+)?(?:(?:el|la|los|las)\s+)?(?:juego|videojuego|app|programa|aplicacion|aplicación)\s+(?:de\s+)?",
        "",
        n_norm,
        flags=re.IGNORECASE,
    ).strip(" ?¿.!¡")
    if limpio and limpio not in terminos:
        terminos.append(limpio)
    # Extraer palabras/tokens clave para juegos o apps compuestas (ej. 'batman', 'arkham', 'god of war', 'cs2')
    sub_tokens = [t for t in re.split(r"[,\s_]+", limpio) if len(t) >= 4 and t not in ("juego", "abrir", "podrias", "este", "para", "silum", "apps", "programa", "aplicacion")]
    for st in sub_tokens:
        if st not in terminos:
            terminos.append(st)
    if "silum" in n_norm or "asylum" in n_norm:
        if "arkham" not in terminos:
            terminos.append("arkham")
        if "batman" not in terminos:
            terminos.append("batman")

    for k, v in ALIAS_COMUNES.items():
        kn = _norm(k)
        if kn == n_norm or kn in n_norm or n_norm in kn or _similitud(n_norm, kn) >= 0.72:
            for alias in [k, *v]:
                if alias not in terminos:
                    terminos.append(alias)
    # tokens solo si son muy específicos (evita falsos positivos)
    for tok in [t for t in re.split(r"\s+", n_norm) if len(t) >= 5]:
        if tok not in terminos:
            terminos.append(tok)

    cands: list[dict[str, str]] = []
    for termino in terminos:
        # 0. Accesos directos y juegos de escritorio
        cands.extend(_buscar_escritorio(termino))
        # 1. Comprobar ruta directa en PATH
        w = shutil.which(termino) or shutil.which(f"{termino}.exe")
        if w and es_objetivo_app_valido(w):
            cands.append({
                "id": _slug(termino),
                "ejecutable": str(Path(w).resolve()),
                "origen": "path",
                "nombre": termino,
            })
        # 2. StartApps, App Paths, Epic manifests y Start Menu
        cands.extend(_buscar_start_apps(termino))
        cands.extend(_buscar_app_paths(termino))
        cands.extend(_buscar_epic_games(termino))
        cands.extend(_buscar_start_menu(termino))

    # dedupe por ejecutable
    uniq: list[dict[str, str]] = []
    seen: set[str] = set()
    for c in cands:
        k = c.get("ejecutable", "").lower()
        if not k or k in seen:
            continue
        seen.add(k)
        uniq.append(c)
    if not uniq:
        return None
    # prefer exact stem/name match
    n = _norm(nombre)
    def score(c: dict[str, str]) -> int:
        sname = _norm(c.get("nombre") or c.get("id") or "")
        exe = str(c.get("ejecutable") or "").lower()
        sc = 0
        sim = _similitud(n, sname)
        if sname == n:
            sc -= 4
        elif n in sname or sname in n:
            sc += 0
        elif sim >= 0.72:
            sc += 2
        else:
            sc += 8
        if "\\windowsapps\\" in exe.lower():
            sc += 3
        if c.get("origen") == "desktop":
            sc -= 3
        if c.get("origen") == "epic_manifest":
            sc -= 2
        if c.get("origen") == "start_menu":
            sc -= 1
        if "launcher" in exe and sim < 0.6:
            sc += 4
        return sc
    uniq.sort(key=score)
    best = dict(uniq[0])
    best_score = score(best)
    sname = _norm(best.get("nombre") or best.get("id") or "")
    sim = _similitud(n, sname)
    if best_score >= 6 and sim < 0.6 and n not in sname and sname not in n:
        return None
    best["candidatos"] = [dict(c) for c in uniq[:5]]
    return best
