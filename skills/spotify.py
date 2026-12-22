"""Modulo opt-in de Spotify (Web API con PKCE), apagado por defecto.

Solo se usa si Israel activo ``spotify.habilitado`` e ``internet_habilitado``.
El token vive fuera del repositorio, nunca se escribe en la auditoria y no se
usa ningun LLM de terceros. Las pruebas sustituyen ``_http_json``: no hacen red.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import subprocess  # nosec B404
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

try:
    from core.env_local import cargar_env
    cargar_env()
except Exception:
    pass

_AUTH = "https://accounts.spotify.com"
_API = "https://api.spotify.com/v1"
_NOMBRE = re.compile(r"^[A-Za-z0-9áéíóúÁÉÍÓÚñÑüÜ _\-&']{1,120}$")
_TIMEOUT = 8


class ErrorSpotify(RuntimeError):
    """Fallo de red, de autorizacion o de playlist."""


def _limpiar_termino(termino: str) -> str:
    """Evita que 'en Spotify' se cuele dentro del artista o de la canción."""
    t = str(termino or "").strip()
    t = re.sub(r"\s+(?:en|de)\s+la\s+app\s+de\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+en\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    return t.strip(" .!?¿¡")


def _directorio() -> Path:
    explicit = os.environ.get("ATENEA_SPOTIFY_TOKEN_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve().parent
    local = os.environ.get("LOCALAPPDATA", "")
    base = Path(local) if local else Path.home() / ".atenea"
    return (base / "Atenea").resolve()


def _ruta_tokens() -> Path:
    explicit = os.environ.get("ATENEA_SPOTIFY_TOKEN_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    return _directorio() / "spotify_token.json"


def _ruta_respaldo_tokens() -> Path:
    """Ubicacion de tokens de versiones anteriores, solo para migracion de lectura."""
    explicit = os.environ.get("ATENEA_SPOTIFY_TOKEN_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    raiz = Path(__file__).resolve().parents[1]
    return raiz / "data" / "spotify_token.json"


def _ruta_pendiente() -> Path:
    return _directorio() / "spotify_pending.json"


def _escribir(ruta: Path, datos: dict[str, Any]) -> None:
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(datos), encoding="utf-8")
    except (OSError, TypeError, ValueError) as exc:
        raise ErrorSpotify("no se pudo guardar el estado local de Spotify") from exc
    try:
        ruta.chmod(0o600)
    except OSError:
        pass  # Windows no soporta chmod POSIX; el archivo sigue fuera del repo


def _leer(ruta: Path) -> dict[str, Any]:
    if ruta.exists():
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            if isinstance(datos, dict) and datos:
                return datos
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    # Fallback al respaldo si no se encontró en la ruta primaria
    if ruta.name == "spotify_token.json":
        respaldo = _ruta_respaldo_tokens()
        if respaldo != ruta and respaldo.exists():
            try:
                datos = json.loads(respaldo.read_text(encoding="utf-8"))
                if isinstance(datos, dict) and datos:
                    _escribir(ruta, datos)
                    return datos
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
    return {}


def _http_json(
    url: str,
    *,
    metodo: str = "GET",
    datos: bytes | None = None,
    cabeceras: dict[str, str] | None = None,
    permitir_vacio: bool = False,
) -> dict[str, Any]:
    peticion = Request(url, data=datos, headers=cabeceras or {}, method=metodo)
    try:
        with urlopen(peticion, timeout=_TIMEOUT) as respuesta:  # nosec B310 - URLs fijas
            cuerpo = respuesta.read()
    except HTTPError as exc:
        # Incluir el motivo real (p. ej. invalid_grant) sin exponer tokens.
        causa = ""
        try:
            cuerpo = exc.read().decode("utf-8", errors="replace")
            datos_err = json.loads(cuerpo)
            if isinstance(datos_err, dict):
                causa = str(
                    datos_err.get("error")
                    or datos_err.get("message")
                    or datos_err.get("error_description", "")
                ).strip()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            pass
        sufijo = f" ({causa[:200]})" if causa else ""
        raise ErrorSpotify(f"Spotify devolvio {exc.code}{sufijo}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ErrorSpotify(f"no se pudo contactar a Spotify: {exc}") from exc
    if permitir_vacio and not cuerpo.strip():
        return {}
    try:
        resultado = json.loads(cuerpo)
    except ValueError as exc:
        if permitir_vacio:
            return {}
        raise ErrorSpotify("no pude leer la respuesta de Spotify") from exc
    return resultado if isinstance(resultado, dict) else {}


def url_autorizacion(client_id: str, redirect_uri: str) -> str:
    """Crea el enlace PKCE y guarda el estado/verificador fuera del repo."""
    if not client_id or not redirect_uri.startswith("http://127.0.0.1:8765/"):
        raise ErrorSpotify("client_id o redirect_uri invalidos")
    verificador = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    reto = base64.urlsafe_b64encode(
        hashlib.sha256(verificador.encode()).digest()
    ).rstrip(b"=").decode()
    estado = secrets.token_urlsafe(24)
    _escribir(
        _ruta_pendiente(),
        {"verificador": verificador, "estado": estado, "emitido": time.time()},
    )
    consulta = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "scope": "playlist-read-private playlist-read-collaborative user-read-playback-state user-modify-playback-state",
            "redirect_uri": redirect_uri,
            "state": estado,
            "code_challenge_method": "S256",
            "code_challenge": reto,
        }
    )
    return f"{_AUTH}/authorize?{consulta}"


def intercambiar_codigo(
    codigo: str, estado: str, client_id: str, redirect_uri: str
) -> str:
    """Canjea el codigo por tokens y los guarda fuera del repositorio."""
    pendiente = _leer(_ruta_pendiente())
    if not pendiente or pendiente.get("estado") != estado:
        raise ErrorSpotify("el codigo no corresponde a una autorizacion reciente")
    if time.time() - float(pendiente.get("emitido", 0)) > 600:
        raise ErrorSpotify("la autorizacion expiro; genera un enlace nuevo")
    if not re.fullmatch(r"[A-Za-z0-9._\-]+", codigo):
        raise ErrorSpotify("codigo de autorizacion invalido")

    cuerpo = urlencode(
        {
            "grant_type": "authorization_code",
            "code": codigo,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": str(pendiente["verificador"]),
        }
    ).encode()
    tokens = _http_json(
        f"{_AUTH}/api/token",
        metodo="POST",
        datos=cuerpo,
        cabeceras={"Content-Type": "application/x-www-form-urlencoded"},
    )
    acceso = tokens.get("access_token")
    if not isinstance(acceso, str) or not acceso:
        raise ErrorSpotify("Spotify no devolvio un token de acceso")
    refresco = tokens.get("refresh_token") or _leer(_ruta_tokens()).get("refresh_token", "")
    _escribir(
        _ruta_tokens(),
        {
            "access_token": acceso,
            "refresh_token": refresco,
            "expira": time.time() + float(tokens.get("expires_in", 3600)),
            "client_id": client_id,
        },
    )
    _ruta_pendiente().unlink(missing_ok=True)
    # Invalidar cache de estado para que la siguiente consulta refleje el token nuevo.
    _cache_estado.update({"ts": 0.0, "valor": None})
    return "Spotify quedo autorizado en este equipo."


def _token(client_id: str = "") -> str:
    datos = _leer(_ruta_tokens())
    acceso = datos.get("access_token")
    if isinstance(acceso, str) and acceso and float(datos.get("expira", 0)) > time.time() + 60:
        return acceso
    refresco = datos.get("refresh_token")
    if not isinstance(refresco, str) or not refresco:
        raise ErrorSpotify("Spotify no esta autorizado en este equipo")
    cid = (
        client_id
        or str(datos.get("client_id", ""))
        or os.environ.get("ATENEA_SPOTIFY_CLIENT_ID", "")
    ).strip()
    if not cid:
        raise ErrorSpotify("falta el client_id de Spotify para renovar la sesion")
    cuerpo = urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresco,
            "client_id": cid,
        }
    ).encode()
    try:
        tokens = _http_json(
            f"{_AUTH}/api/token",
            metodo="POST",
            datos=cuerpo,
            cabeceras={"Content-Type": "application/x-www-form-urlencoded"},
        )
    except ErrorSpotify as exc:
        texto = str(exc).lower()
        if "invalid_grant" in texto or "revoked" in texto or "expired" in texto:
            raise ErrorSpotify(
                "La conexion de Spotify se revoco o expiro; vuelve a conectarlo desde Ajustes > Integraciones. " + str(exc)
            ) from exc
        raise
    nuevo = tokens.get("access_token")
    if not isinstance(nuevo, str) or not nuevo:
        raise ErrorSpotify("no se pudo renovar el token de Spotify")
    datos["access_token"] = nuevo
    datos["expira"] = time.time() + float(tokens.get("expires_in", 3600))
    if tokens.get("refresh_token"):
        datos["refresh_token"] = tokens["refresh_token"]
    if cid:
        datos["client_id"] = cid
    _escribir(_ruta_tokens(), datos)
    return nuevo


def esta_reproduciendo() -> bool:
    """True si Spotify tiene reproducción activa (para desambiguar un «pausa»)."""
    try:
        token = _token()
    except Exception:
        return False
    try:
        datos = _http_json(
            f"{_API}/me/player",
            cabeceras={"Authorization": f"Bearer {token}"},
        )
        return bool(datos.get("is_playing"))
    except Exception:
        return False


def control_reproduccion(accion: str) -> bool:
    """Pausa/reanuda/cambia de pista SOLO en Spotify, sin tocar otros reproductores.

    Se usa como respaldo cuando no hay ventana de Spotify visible (minimizada a
    la bandeja). Devuelve False si no hay sesion autorizada o si Spotify no
    tiene un dispositivo activo: nunca lanza una tecla multimedia global.
    """
    rutas: dict[str, tuple[str, str]] = {
        "pausar": ("PUT", "/me/player/pause"),
        "reanudar": ("PUT", "/me/player/play"),
        "siguiente": ("POST", "/me/player/next"),
        "anterior": ("POST", "/me/player/previous"),
    }
    if accion not in rutas:
        return False
    try:
        token = _token()
    except Exception:
        return False
    metodo, ruta = rutas[accion]
    try:
        _http_json(
            f"{_API}{ruta}",
            metodo=metodo,
            datos=b"",
            cabeceras={"Authorization": f"Bearer {token}"},
            permitir_vacio=True,
        )
        return True
    except Exception:
        return False


_CACHE_PLAYLISTS_LOCALES: list[dict[str, str]] = []
_TIEMPO_CACHE_PLAYLISTS: float = 0.0


def obtener_playlists_locales() -> list[dict[str, str]]:
    """Extrae las playlists del usuario desde la base de datos local de Spotify (LevelDB)."""
    global _CACHE_PLAYLISTS_LOCALES, _TIEMPO_CACHE_PLAYLISTS
    ahora = time.time()
    if _CACHE_PLAYLISTS_LOCALES and (ahora - _TIEMPO_CACHE_PLAYLISTS) < 60.0:
        return _CACHE_PLAYLISTS_LOCALES

    playlists: list[dict[str, str]] = []
    rutas = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Packages",
        Path(os.environ.get("APPDATA", "")) / "Spotify",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Spotify",
    ]
    ldb_dirs: list[Path] = []
    for base in rutas:
        if not base.exists():
            continue
        if "Packages" in str(base):
            for pkg in base.glob("*Spotify*"):
                users_dir = pkg / "LocalState" / "Spotify" / "Users"
                if users_dir.exists():
                    for udir in users_dir.iterdir():
                        ldb = udir / "primary.ldb"
                        if ldb.exists():
                            ldb_dirs.append(ldb)
        else:
            users_dir = base / "Users"
            if users_dir.exists():
                for udir in users_dir.iterdir():
                    ldb = udir / "primary.ldb"
                    if ldb.exists():
                        ldb_dirs.append(ldb)

    # 1. Mapeo preliminar de tracks de inicio para cada playlist
    pl_tracks: dict[str, str] = {}
    for ldb in ldb_dirs:
        files = sorted(ldb.glob("*.ldb"), key=lambda x: x.stat().st_mtime, reverse=True)
        for f in files:
            try:
                data = f.read_bytes()
                for m in re.finditer(rb"!cit#pl#'spotify:playlist:([a-zA-Z0-9]{22})", data):
                    pid = m.group(1).decode()
                    if pid not in pl_tracks:
                        chunk = data[m.end():m.end() + 250]
                        m_tr = re.search(rb"track:([a-zA-Z0-9]{22})", chunk)
                        if m_tr:
                            pl_tracks[pid] = m_tr.group(1).decode()
            except Exception:
                pass

    # 2. Extracción de playlists de la biblioteca del usuario
    vistos: set[str] = set()
    for ldb in ldb_dirs:
        files = sorted(ldb.glob("*.ldb"), key=lambda x: x.stat().st_mtime, reverse=True)
        for f in files:
            try:
                data = f.read_bytes()
                for m in re.finditer(rb"!pl#slc#'spotify:playlist:([a-zA-Z0-9]{22})", data):
                    pl_id = m.group(1).decode()
                    uri = "spotify:playlist:" + pl_id
                    if uri in vistos:
                        continue
                    chunk = data[m.end():m.end() + 350]
                    m_nombre = re.search(rb"\n([\x01-\x40])([^\x00-\x1f\x7f-\x9f]{1,40}?)(?:[\x12\x1a]|$)", chunk)
                    if m_nombre:
                        try:
                            nom = m_nombre.group(2).decode("utf-8").strip()
                            if len(nom) >= 2 and not nom.startswith("http") and not uri.endswith(nom):
                                trk = pl_tracks.get(pl_id, "")
                                if not trk:
                                    m_tr = re.search(rb"track:([a-zA-Z0-9]{22})", chunk)
                                    if m_tr:
                                        trk = m_tr.group(1).decode()
                                playlists.append({"nombre": nom, "uri": uri, "track": trk})
                                vistos.add(uri)
                        except UnicodeDecodeError:
                            pass
            except Exception:
                pass

    # 3. Fallback de tracks para playlists de usuario sin track mapeado
    for p in playlists:
        if not p.get("track") and not p["uri"].startswith("spotify:playlist:37i"):
            pl_id_b = p["uri"].replace("spotify:playlist:", "").encode()
            for ldb in ldb_dirs:
                files = sorted(ldb.glob("*.ldb"), key=lambda x: x.stat().st_mtime, reverse=True)
                for f in files:
                    try:
                        d = f.read_bytes()
                        pos = d.find(pl_id_b)
                        if pos != -1:
                            m_tr = re.search(rb"track:([a-zA-Z0-9]{22})", d[pos:pos + 1200])
                            if m_tr:
                                p["track"] = m_tr.group(1).decode()
                                break
                    except Exception:
                        pass
                if p.get("track"):
                    break

    if playlists:
        _CACHE_PLAYLISTS_LOCALES = playlists
        _TIEMPO_CACHE_PLAYLISTS = ahora
    return playlists


def _normalizar(nombre: str) -> str:
    base = unicodedata.normalize("NFKD", nombre)
    return "".join(c for c in base if not unicodedata.combining(c)).lower().strip()


def levenshtein(s1: str, s2: str) -> int:
    """Calcula la distancia de Levenshtein entre dos cadenas para tolerancia a erratas."""
    if len(s1) < len(s2):
        return levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            ins = prev[j + 1] + 1
            dele = curr[j] + 1
            subs = prev[j] + (0 if c1 == c2 else 1)
            curr.append(min(ins, dele, subs))
        prev = curr
    return prev[-1]


def buscar_mejor_playlist(buscado: str, biblioteca: list[dict[str, str]]) -> list[dict[str, str]]:
    """Encuentra y ordena las playlists por relevancia para el término buscado.
    
    Prioriza:
    1. Playlists personales del usuario sobre las editoriales de Spotify (37i...).
    2. Coincidencia exacta de nombre (incluyendo soporte sin prefijos como 'i-').
    3. Nombre que empieza con el término buscado.
    4. Coincidencia de palabra completa.
    5. Subcadena en el nombre (menor diferencia de longitud).
    6. Distancia de edición (Levenshtein) para errores tipográficos ('bada' -> 'banda').
    """
    b = _normalizar(buscado)
    if not b:
        return []
    b = re.sub(r"\s+guion\s+bajo\s+", "_", b)
    b = re.sub(r"\s*_\s*", "_", b)
    b_sin_prefijo = b[2:].strip() if b.startswith(("i-", "i ")) else b
    scored = []
    for p in biblioteca:
        nom = _normalizar(p.get("nombre", ""))
        if not nom:
            continue
        nom_sin_prefijo = nom[2:].strip() if nom.startswith(("i-", "i ")) else nom
        is_user = not p.get("uri", "").startswith("spotify:playlist:37i")
        user_bonus = 0 if is_user else 1

        if nom == b or nom_sin_prefijo == b or nom == b_sin_prefijo or nom_sin_prefijo == b_sin_prefijo:
            score = (user_bonus, 0, 0, 0)
        elif nom.startswith(b) or nom_sin_prefijo.startswith(b):
            score = (user_bonus, 1, len(nom) - len(b), 0)
        elif f" {b} " in f" {nom} " or f" {b_sin_prefijo} " in f" {nom_sin_prefijo} ":
            score = (user_bonus, 2, abs(len(nom) - len(b)), 0)
        elif b in nom or b_sin_prefijo in nom_sin_prefijo:
            score = (user_bonus, 3, abs(len(nom) - len(b)), 0)
        else:
            dist = levenshtein(b, nom)
            tokens_dist = min([levenshtein(b, tok) for tok in nom.split()] or [99])
            best_dist = min(dist, tokens_dist)
            max_allowed = 1 if len(b) <= 3 else 2
            if best_dist <= max_allowed:
                score = (user_bonus, 4, best_dist, abs(len(nom) - len(b)))
            else:
                continue
        scored.append((score, p))
    scored.sort(key=lambda x: x[0])
    return [p for _, p in scored]


def listar_playlists(client_id: str) -> list[dict[str, str]]:
    if client_id:
        try:
            resultados: list[dict[str, str]] = []
            url: str | None = f"{_API}/me/playlists?limit=50&offset=0"
            while url:
                datos = _http_json(url, cabeceras={"Authorization": f"Bearer {_token(client_id)}"})
                items = datos.get("items")
                if isinstance(items, list):
                    for item in items:
                        if not isinstance(item, dict) or not item.get("uri"):
                            continue
                        owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
                        pl_data: dict[str, str] = {
                            "nombre": str(item.get("name", "")),
                            "uri": str(item.get("uri", "")),
                        }
                        dueno = str(owner.get("id") or owner.get("display_name") or "").strip()
                        if dueno:
                            pl_data["owner"] = dueno
                        resultados.append(pl_data)
                nxt = datos.get("next")
                url = str(nxt) if isinstance(nxt, str) and nxt.startswith("https://") else None
                if len(resultados) >= 200:
                    break
            if resultados:
                return resultados
        except Exception:
            pass
    locales = obtener_playlists_locales()
    if locales:
        return locales
    raise ErrorSpotify("no se pudo leer tu biblioteca de Spotify")


def buscar_playlist_api(nombre: str, client_id: str) -> dict[str, str] | None:
    """Busca playlist por nombre en biblioteca del usuario y, si no, en Spotify search."""
    buscado = _normalizar(nombre)
    # 1) biblioteca del usuario (paginada)
    try:
        biblioteca = listar_playlists(client_id)
    except Exception:
        biblioteca = []
    coincidencias = buscar_mejor_playlist(buscado, biblioteca)
    if coincidencias:
        return coincidencias[0]
    # 2) search API de Spotify (playlists públicas/catálogo)
    try:
        q = quote(nombre.strip())
        datos = _http_json(
            f"{_API}/search?q={q}&type=playlist&limit=10",
            cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
        )
        items = ((datos.get("playlists") or {}).get("items") or []) if isinstance(datos, dict) else []
        candidatos: list[dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            uri = str(item.get("uri") or "")
            nom = str(item.get("name") or "")
            owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
            owner_id = str(owner.get("id") or "")
            if uri.startswith("spotify:playlist:") and nom:
                candidatos.append({"nombre": nom, "uri": uri, "owner": owner_id})
        mejor = buscar_mejor_playlist(buscado, candidatos)
        if mejor:
            return mejor[0]
    except Exception:
        pass
    return None


def _abrir_uri_local(uri: str, reproducir_auto: bool = False, track: str = "") -> None:
    try:
        if hasattr(os, "startfile"):
            os.startfile(uri)  # nosec B606
        else:
            subprocess.Popen(["explorer.exe", uri], shell=False)  # nosec B603
    except Exception:
        pass

    # No inyectar teclas/media commands: en Windows 11 puede abrir Configuración o hacer toggle.
    # Si la Web API no pudo reproducir, abrimos la URI y el usuario da Play.

def reproducir_playlist(nombre: str, client_id: str, solo_abrir: bool = False) -> str:
    """Busca la playlist en la biblioteca del usuario (API) y la reproduce por Web API."""
    from brain.rules import limpiar_nombre_playlist
    nombre_limpio = limpiar_nombre_playlist(nombre)
    if not _NOMBRE.fullmatch(nombre_limpio):
        raise ErrorSpotify("nombre de playlist no valido")

    mejor = buscar_playlist_api(nombre_limpio, client_id) if client_id else None
    if not mejor:
        # fallback local offline/cache
        biblioteca = obtener_playlists_locales()
        coincidencias = buscar_mejor_playlist(_normalizar(nombre_limpio), biblioteca)
        mejor = coincidencias[0] if coincidencias else None
    if not mejor:
        raise ErrorSpotify("no encontre esa playlist en tu biblioteca ni en Spotify")

    uri = str(mejor.get("uri", ""))
    nombre_playlist = str(mejor.get("nombre", nombre_limpio))
    track = str(mejor.get("track", ""))

    if not uri.startswith("spotify:playlist:") or not re.fullmatch(
        r"spotify:playlist:[A-Za-z0-9]{22}", uri
    ):
        raise ErrorSpotify("URI de playlist no valida")

    if solo_abrir:
        _abrir_uri_local(uri, reproducir_auto=False)
        return f"Abrí la playlist {nombre_playlist} en Spotify."

    try:
        # Activar dispositivo si hay uno disponible; evita 404 "No active device".
        try:
            devs = _http_json(f"{_API}/me/player/devices", cabeceras={"Authorization": f"Bearer {_token(client_id)}"})
            devices = devs.get("devices", []) if isinstance(devs, dict) else []
            device_id = ""
            if isinstance(devices, list):
                activo = next((d for d in devices if isinstance(d, dict) and d.get("is_active")), None)
                elegido = activo or next((d for d in devices if isinstance(d, dict) and d.get("id")), None)
                if isinstance(elegido, dict):
                    device_id = str(elegido.get("id") or "")
            if device_id:
                try:
                    _http_json(
                        f"{_API}/me/player",
                        metodo="PUT",
                        datos=json.dumps({"device_ids": [device_id], "play": False}).encode(),
                        cabeceras={"Authorization": f"Bearer {_token(client_id)}", "Content-Type": "application/json"},
                    )
                    time.sleep(0.3)
                except Exception:
                    pass
        except Exception:
            device_id = ""

        ruta = f"{_API}/me/player/play" + (f"?device_id={quote(device_id)}" if device_id else "")
        try:
            _http_json(
                ruta,
                metodo="PUT",
                datos=json.dumps({"context_uri": uri, "position_ms": 0}).encode(),
                cabeceras={
                    "Authorization": f"Bearer {_token(client_id)}",
                    "Content-Type": "application/json",
                },
            )
        except ErrorSpotify as exc:
            # 404/no active device: reintentar abriendo app local y esperando a que aparezca el dispositivo Connect
            if "404" in str(exc) or "no active device" in str(exc).lower() or "not found" in str(exc).lower():
                _abrir_uri_local(uri, reproducir_auto=False)
                device_id2 = device_id
                for _ in range(3):
                    time.sleep(1.5)
                    try:
                        devs2 = _http_json(f"{_API}/me/player/devices", cabeceras={"Authorization": f"Bearer {_token(client_id)}"})
                        devices2 = devs2.get("devices", []) if isinstance(devs2, dict) else []
                        elegido2 = next((d for d in devices2 if isinstance(d, dict) and d.get("is_active")), None) or next((d for d in devices2 if isinstance(d, dict) and d.get("id")), None)
                        if isinstance(elegido2, dict) and elegido2.get("id"):
                            device_id2 = str(elegido2.get("id"))
                            break
                    except Exception:
                        pass
                try:
                    if device_id2:
                        _http_json(
                            f"{_API}/me/player",
                            metodo="PUT",
                            datos=json.dumps({"device_ids": [device_id2], "play": False}).encode(),
                            cabeceras={"Authorization": f"Bearer {_token(client_id)}", "Content-Type": "application/json"},
                        )
                        time.sleep(0.4)
                    ruta2 = f"{_API}/me/player/play" + (f"?device_id={quote(device_id2)}" if device_id2 else "")
                    _http_json(
                        ruta2,
                        metodo="PUT",
                        datos=json.dumps({"context_uri": uri, "position_ms": 0}).encode(),
                        cabeceras={"Authorization": f"Bearer {_token(client_id)}", "Content-Type": "application/json"},
                    )
                    return f"Puse la playlist {nombre_playlist}."
                except Exception:
                    _abrir_uri_local(uri, reproducir_auto=True, track=track)
                    return f"Abrí la playlist {nombre_playlist} en Spotify."
            raise
        return f"Puse la playlist {nombre_playlist}."
    except Exception:
        _abrir_uri_local(uri, reproducir_auto=True, track=track)
        return f"Abrí la playlist {nombre_playlist} en Spotify."


def buscar_canciones(consulta: str, client_id: str, limite: int = 3) -> list[dict[str, str]]:
    """Busca canciones en Spotify y devuelve opciones para que el usuario elija."""
    texto = (consulta or "").strip()
    if not texto:
        raise ErrorSpotify("especifica el nombre de la cancion o artista")
    q = quote(texto)
    lim = max(1, min(int(limite or 3), 10))
    datos = _http_json(
        f"{_API}/search?q={q}&type=track&limit={lim}",
        cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
    )
    items = datos.get("tracks", {}).get("items", []) if isinstance(datos, dict) else []
    out: list[dict[str, str]] = []
    for track in items:
        if not isinstance(track, dict):
            continue
        uri = str(track.get("uri", ""))
        if not uri.startswith("spotify:track:"):
            continue
        nombre = str(track.get("name", "Cancion"))
        artistas = [str(a.get("name", "")) for a in track.get("artists", []) if isinstance(a, dict) and a.get("name")]
        artista = ", ".join(artistas) if artistas else "Desconocido"
        out.append({"uri": uri, "nombre": nombre, "artista": artista})
    if not out:
        raise ErrorSpotify(f"no encontre la cancion '{texto}' en Spotify")
    return out


def _elegir_mejor_track(
    candidatos: list[dict[str, str]], cancion: str, artista: str = ""
) -> dict[str, str]:
    """Elige entre varios resultados el track cuyo título/artista realmente coincida."""
    if len(candidatos) <= 1 or not cancion:
        return candidatos[0]
    c_norm = _normalizar(cancion)
    a_norm = _normalizar(artista)
    palabras_c = set(c_norm.split())

    def puntaje(t: dict[str, str]) -> tuple[int, int]:
        nom = _normalizar(t.get("nombre", ""))
        art = _normalizar(t.get("artista", ""))
        score = 0
        if nom == c_norm:
            score += 100
        elif c_norm and c_norm in nom:
            score += 60
        elif palabras_c:
            score += 20 * len(palabras_c & set(nom.split()))
        if a_norm and a_norm in art:
            score += 25
        return (score, -len(nom))

    return max(candidatos, key=puntaje)


def buscar_cancion(consulta: str, client_id: str, *, cancion: str = "", artista: str = "") -> dict[str, str]:
    """Devuelve la coincidencia más precisa para una canción y artista."""
    if cancion and artista:
        try:
            estructurada = buscar_canciones(
                f"track:{cancion} artist:{artista}", client_id, limite=5
            )
            if estructurada:
                return _elegir_mejor_track(estructurada, cancion, artista)
        except ErrorSpotify:
            pass
    candidatos = buscar_canciones(consulta, client_id, limite=5)
    return _elegir_mejor_track(candidatos, cancion or consulta, artista)


def reproducir_cancion(cancion: str, artista: str, client_id: str) -> str:
    """Busca una canción (opcionalmente con artista) y la reproduce de inmediato."""
    cancion = _limpiar_termino(cancion)
    artista = _limpiar_termino(artista)
    consulta = f"{cancion} {artista}".strip()
    track = buscar_cancion(consulta, client_id, cancion=cancion, artista=artista)
    try:
        _http_json(
            f"{_API}/me/player/play",
            metodo="PUT",
            datos=json.dumps({"uris": [track["uri"]]}).encode(),
            cabeceras={
                "Authorization": f"Bearer {_token(client_id)}",
                "Content-Type": "application/json",
            },
        )
        return f"Reproduciendo {track['nombre']} de {track['artista']} en Spotify."
    except ErrorSpotify as exc:
        if "404" in str(exc) or "dispositivo" in str(exc).lower():
            _abrir_uri_local(track["uri"], reproducir_auto=True)
            return f"Reproduciendo {track['nombre']} de {track['artista']}. Abre Spotify si no inicia la reproducción."
        raise

def _elegir_device_id(client_id: str) -> str:
    """Obtiene el device_id activo (o el primero disponible) en Spotify Connect."""
    try:
        devs = _http_json(
            f"{_API}/me/player/devices",
            cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
        )
        devices = devs.get("devices", []) if isinstance(devs, dict) else []
        if not isinstance(devices, list):
            return ""
        activo = next((d for d in devices if isinstance(d, dict) and d.get("is_active")), None)
        elegido = activo or next((d for d in devices if isinstance(d, dict) and d.get("id")), None)
        return str(elegido.get("id") or "") if isinstance(elegido, dict) else ""
    except Exception:
        return ""


def _uri_busqueda_spotify(termino: str) -> str:
    """Construye spotify:search:<termino> conservando espacios literales.

    En Windows, Spotify Desktop convierte '%20' en signos '+' visibles en la barra de búsqueda;
    conservar el espacio literal evita los '+' al buscar.
    """
    limpio = re.sub(r"[\r\n\t]+", " ", str(termino or "")).strip()
    limpio = re.sub(r"\s{2,}", " ", limpio)
    return f"spotify:search:{quote(limpio, safe=' ')}"


def agregar_cola(cancion: str, artista: str, client_id: str) -> str:
    """Busca una canción y la añade al final de la cola de reproducción actual."""
    cancion = _limpiar_termino(cancion)
    artista = _limpiar_termino(artista)
    consulta = f"{cancion} {artista}".strip()
    track = buscar_cancion(consulta, client_id, cancion=cancion, artista=artista)
    uri_param = quote(track["uri"])
    device_id = _elegir_device_id(client_id)
    ruta = f"{_API}/me/player/queue?uri={uri_param}" + (f"&device_id={quote(device_id)}" if device_id else "")
    try:
        _http_json(
            ruta,
            metodo="POST",
            datos=b"",
            cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
            permitir_vacio=True,
        )
    except ErrorSpotify as exc:
        msg_err = str(exc).lower()
        if "404" in msg_err or "no active device" in msg_err or "not found" in msg_err:
            # Despertar dispositivo disponible y reintentar una vez
            if not device_id:
                _abrir_uri_local("spotify:", reproducir_auto=False)
                for _ in range(3):
                    time.sleep(1.2)
                    device_id = _elegir_device_id(client_id)
                    if device_id:
                        break
            if device_id:
                try:
                    _http_json(
                        f"{_API}/me/player",
                        metodo="PUT",
                        datos=json.dumps({"device_ids": [device_id], "play": False}).encode(),
                        cabeceras={
                            "Authorization": f"Bearer {_token(client_id)}",
                            "Content-Type": "application/json",
                        },
                    )
                    time.sleep(0.4)
                except Exception:
                    pass
                ruta2 = f"{_API}/me/player/queue?uri={uri_param}&device_id={quote(device_id)}"
                _http_json(
                    ruta2,
                    metodo="POST",
                    datos=b"",
                    cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
                    permitir_vacio=True,
                )
            else:
                raise
        else:
            raise
    return f"Agregué {track['nombre']} de {track['artista']} a la cola de Spotify."


def reproducir(parametros: Any, permisos: Any) -> str:
    """Skill del orquestador: los permisos ya comprobaron los flags."""
    client_id = str(getattr(permisos.config, "spotify_client_id", ""))
    cola = bool(getattr(parametros, "cola", False))
    solo_abrir = bool(getattr(parametros, "solo_abrir", False))
    cancion = _limpiar_termino(getattr(parametros, "cancion", "") or "")
    artista = _limpiar_termino(getattr(parametros, "artista", "") or "")
    playlist = _limpiar_termino(getattr(parametros, "playlist", "") or "")
    if playlist:
        from brain.rules import limpiar_nombre_playlist
        playlist = limpiar_nombre_playlist(playlist)
    cancion_norm = cancion.lower().strip(" .!?")
    if cancion_norm in (
        "el album", "el álbum", "album", "álbum", "el disco", "disco",
        "musica", "música", "la musica", "la música", "tu musica", "tu música",
        "cancion", "canción", "la cancion", "la canción",
        "play", "dale play", "reproduce", "reproducir", "reanudala", "reanudalo", "continua"
    ):
        cancion = ""

    if not cola and not cancion and not artista and not playlist:
        try:
            if client_id:
                _http_json(
                    f"{_API}/me/player/play",
                    metodo="PUT",
                    cabeceras={"Authorization": f"Bearer {_token(client_id)}"},
                )
                return "Reanudé la música en Spotify."
        except Exception:
            pass
        try:
            from skills.multimedia import _enviar_tecla
            _enviar_tecla(0xB3)  # VK_MEDIA_PLAY_PAUSE
            return "Reanudé la reproducción de música."
        except Exception:
            pass
        return "Le di a reproducir la música."

    try:
        if cola:
            return agregar_cola(cancion or playlist, artista, client_id)
        if cancion or artista:
            return reproducir_cancion(cancion, artista, client_id)
        if playlist:
            return reproducir_playlist(playlist, client_id, solo_abrir=solo_abrir)
    except ErrorSpotify as exc:
        if cola:
            raise ErrorSpotify(f"No pude agregar la canción a la cola de Spotify: {exc}") from exc
        consulta = f"{cancion} {artista}".strip() or playlist
        if consulta:
            if playlist:
                m = buscar_playlist_api(playlist, client_id) if client_id else None
                if not m:
                    locales = obtener_playlists_locales()
                    coincidencias = buscar_mejor_playlist(_normalizar(playlist), locales)
                    m = coincidencias[0] if coincidencias else None
                if m and str(m.get("uri", "")).startswith("spotify:playlist:"):
                    if solo_abrir:
                        _abrir_uri_local(m["uri"], reproducir_auto=False)
                        return f"Abrí la playlist {m['nombre']} en Spotify."
                    _abrir_uri_local(m["uri"], reproducir_auto=True, track=str(m.get("track", "")))
                    return f"Abrí la playlist {m['nombre']} en Spotify."
                _abrir_uri_local(_uri_busqueda_spotify(playlist))
                return f"No pude reproducirla por API. Abrí la búsqueda de '{playlist}' en Spotify."
            _abrir_uri_local(_uri_busqueda_spotify(consulta))
            return f"Abrí la búsqueda de '{consulta}' en la app de Spotify."
        raise
    try:
        from skills.multimedia import _enviar_tecla
        _enviar_tecla(0xB3)  # VK_MEDIA_PLAY_PAUSE
        return "Reanudé la reproducción de música."
    except Exception:
        pass
    return "Le di a reproducir la música."


_cache_estado: dict[str, Any] = {"ts": 0.0, "valor": None}


def estado(client_id: str = "") -> dict[str, Any]:
    """Estado real de Spotify para Integraciones.

    No basta con que exista un refresh_token: Spotify puede revocarlo. Validamos
    renovando el token, con cache corta para no golpear la API en cada carga.
    """
    datos = _leer(_ruta_tokens())
    cid = (
        client_id
        or str(datos.get("client_id", ""))
        or os.environ.get("ATENEA_SPOTIFY_CLIENT_ID", "")
    ).strip()
    tiene_acceso = bool(datos.get("access_token"))
    tiene_refresco = bool(datos.get("refresh_token"))
    expira_en = float(datos.get("expira", 0)) - time.time()
    expirado = expira_en <= 0

    ahora = time.time()
    cache = _cache_estado.get("valor")
    if isinstance(cache, dict) and ahora - float(_cache_estado.get("ts", 0)) < 60:
        return dict(cache)

    if expirado or expira_en < 300:
        if tiene_refresco and cid:
            try:
                _token(cid)
                datos = _leer(_ruta_tokens())
                expira_en = float(datos.get("expira", 0)) - time.time()
                expirado = expira_en <= 0
                tiene_acceso = bool(datos.get("access_token"))
            except ErrorSpotify as exc:
                valor = {
                    "autorizado": False,
                    "expirado": True,
                    "sesion_guardada": False,
                    "error": str(exc),
                }
                _cache_estado["ts"] = ahora
                _cache_estado["valor"] = valor
                return dict(valor)
        elif tiene_refresco and not cid:
            valor = {
                "autorizado": False,
                "expirado": True,
                "sesion_guardada": False,
                "error": "Falta el client_id de Spotify para renovar la sesion; vuelve a conectarlo desde Ajustes > Integraciones.",
            }
            _cache_estado["ts"] = ahora
            _cache_estado["valor"] = valor
            return dict(valor)

    autorizado = (tiene_acceso and not expirado) or (tiene_refresco and not expirado)
    valor = {
        "autorizado": autorizado,
        "expirado": False if autorizado else expirado,
        "sesion_guardada": autorizado,
    }
    _cache_estado["ts"] = ahora
    _cache_estado["valor"] = valor
    return dict(valor)


def desvincular() -> bool:
    eliminado = False
    for r in (_ruta_tokens(), _ruta_pendiente()):
        try:
            if r.exists():
                r.unlink()
                eliminado = True
        except OSError:
            pass
    return eliminado
