"""Skill de apertura de aplicaciones (N1).

Solo se ejecutan ejecutables de la lista blanca o detectados en el sistema. Se usa
subprocess con lista de argumentos y sin shell=True (seccion 7.2 del Documento Maestro V5.0).
"""
from __future__ import annotations

import os
import re
import subprocess  # nosec B404
from pathlib import Path
from typing import Any
from urllib.parse import quote

SITIOS_WEB_COMUNES: dict[str, str] = {
    "twitch": "https://www.twitch.tv",
    "twitch.tv": "https://www.twitch.tv",
    "youtube": "https://www.youtube.com",
    "youtube.com": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "google": "https://www.google.com",
    "google.com": "https://www.google.com",
    "twitter": "https://x.com",
    "twitter.com": "https://x.com",
    "x": "https://x.com",
    "x.com": "https://x.com",
    "reddit": "https://www.reddit.com",
    "reddit.com": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "netflix.com": "https://www.netflix.com",
    "github": "https://github.com",
    "github.com": "https://github.com",
    "kick": "https://kick.com",
    "kick.com": "https://kick.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "chatgpt.com": "https://chatgpt.com",
    "facebook": "https://www.facebook.com",
    "facebook.com": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "instagram.com": "https://www.instagram.com",
    "tiktok": "https://www.tiktok.com",
    "tiktok.com": "https://www.tiktok.com",
    "classroom": "https://classroom.google.com",
    "google classroom": "https://classroom.google.com",
    "gmail": "https://mail.google.com",
    "g-mail": "https://mail.google.com",
    "email": "https://mail.google.com",
    "e-mail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "correo": "https://mail.google.com",
    "correos": "https://mail.google.com",
    "mi correo": "https://mail.google.com",
    "mis correos": "https://mail.google.com",
    "el correo": "https://mail.google.com",
    "los correos": "https://mail.google.com",
    "correo electronico": "https://mail.google.com",
    "correo electrónico": "https://mail.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "google docs": "https://docs.google.com",
    "sheets": "https://sheets.google.com",
    "slides": "https://slides.google.com",
    "meet": "https://meet.google.com",
    "calendar": "https://calendar.google.com",
    "notion": "https://www.notion.so",
    "claude": "https://claude.ai",
    "figma": "https://www.figma.com",
    "canva": "https://www.canva.com",
    "espn": "https://www.espn.com.mx",
    "xr animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "xr_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "xranimator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "xerre animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "xerre_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "equis erre animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "equis_erre_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "y quise re animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "y_quise_re_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "y quise re, animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "x r animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "x_r_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "ex r animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "system animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "system_animator": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
    "systemanimatoronline": "http://127.0.0.1:8765/xr-animator/XR_Animator.html",
}


def limpiar_nombre_app_o_web(nombre: str) -> str:
    """Limpia URLs, extensiones .com/.tv y devuelve solo el nombre principal limpio y estético."""
    n = (nombre or "").strip()
    n = re.sub(r"^https?://", "", n, flags=re.IGNORECASE)
    n = re.sub(r"^www\.", "", n, flags=re.IGNORECASE)
    n = re.sub(
        r"\.(?:com|org|net|tv|io|app|ai|co|mx|es|dev|tech|me|live)(?:/.*)?$",
        "",
        n,
        flags=re.IGNORECASE,
    )
    n = n.strip(" /")
    mapeo = {
        "youtube": "YouTube",
        "twitch": "Twitch",
        "spotify": "Spotify",
        "discord": "Discord",
        "github": "GitHub",
        "whatsapp": "WhatsApp",
        "chatgpt": "ChatGPT",
        "facebook": "Facebook",
        "instagram": "Instagram",
        "tiktok": "TikTok",
        "netflix": "Netflix",
        "kick": "Kick",
        "google": "Google",
        "edge": "Edge",
        "chrome": "Chrome",
        "brave": "Brave",
        "firefox": "Firefox",
        "obs": "OBS Studio",
        "nohboard": "NohBoard",
        "classroom": "Google Classroom",
        "google classroom": "Google Classroom",
        "gmail": "Gmail",
        "g-mail": "Gmail",
        "email": "Gmail",
        "e-mail": "Gmail",
        "mail": "Gmail",
        "correo": "Gmail",
        "correos": "Gmail",
        "mi correo": "Gmail",
        "mis correos": "Gmail",
        "drive": "Google Drive",
        "google drive": "Google Drive",
        "notion": "Notion",
        "claude": "Claude",
        "figma": "Figma",
        "canva": "Canva",
        "espn": "ESPN",
        "xr animator": "XR Animator",
        "xr_animator": "XR Animator",
        "xranimator": "XR Animator",
        "xerre animator": "XR Animator",
        "xerre_animator": "XR Animator",
        "y_quise_re_animator": "XR Animator",
        "system animator": "XR Animator",
    }
    if n.lower() in mapeo:
        return mapeo[n.lower()]
    return n.capitalize() if n else "la aplicación"


def reemplazar_urls_por_nombre_natural(texto: str) -> str:
    """Reemplaza URLs y enlaces técnicos (youtube.com/watch?v=..., https://...) por el nombre natural del sitio."""
    if not isinstance(texto, str) or not texto:
        return ""
    mapeo = {
        "youtube": "YouTube",
        "twitch": "Twitch",
        "spotify": "Spotify",
        "discord": "Discord",
        "github": "GitHub",
        "whatsapp": "WhatsApp",
        "chatgpt": "ChatGPT",
        "facebook": "Facebook",
        "instagram": "Instagram",
        "tiktok": "TikTok",
        "netflix": "Netflix",
        "kick": "Kick",
        "google": "Google",
        "reddit": "Reddit",
        "twitter": "Twitter/X",
        "x": "X",
        "espn": "ESPN",
    }

    def _repl(m: re.Match) -> str:
        sitio = m.group(1).lower()
        return mapeo.get(sitio, m.group(1).capitalize())

    # Reemplazar URLs completas con o sin protocolo, comillas o backticks
    patron_url = re.compile(
        r'[`"\'\\]?(?:https?://)?(?:www\.)?([a-zA-Z0-9-]+)\.(?:com|org|net|tv|io|co|mx|es|app|ai|dev|live)(?:/[^\s`"\'\\]*)?[`"\'\\]?',
        re.IGNORECASE,
    )
    resultado = patron_url.sub(_repl, texto)
    # Limpiar frases robóticas sobre la URL
    resultado = re.sub(
        r'(?:,\s*)?(?:y\s+)?(?:la|tu)?\s*URL\s+(?:es|dice(?:\s+claramente)?)\s*(?:en\s+|de\s+)?\w*',
        '',
        resultado,
        flags=re.IGNORECASE,
    )
    return resultado


def limpiar_jerga_prohibida(texto: str) -> str:
    """Elimina definitivamente palabras prohibidas como 'compa', 'bro', 'carnal', 'socio' de cualquier respuesta."""
    if not isinstance(texto, str) or not texto:
        return ""
    t = texto
    # Saludos o llamados directos con jerga: "Mira compa", "Hola bro", "Qué onda compa"
    t = re.sub(
        r"\b(mira|oye|hola|qué\s+onda|que\s+onda|buenas|va)\s*,\s*(?:compa|compita|bro|carnal(?:ito)?|socio|pana)\b",
        r"\1, Israel",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(
        r"\b(mira|oye|hola|qué\s+onda|que\s+onda|buenas|va)\s+(?:compa|compita|bro|carnal(?:ito)?|socio|pana)\b",
        r"\1, Israel",
        t,
        flags=re.IGNORECASE,
    )
    # Sueltos precedidos de coma: ", compa." -> ", Israel."
    t = re.sub(
        r",\s*(?:compa|compita|bro|carnal(?:ito)?|socio|pana)\b",
        ", Israel",
        t,
        flags=re.IGNORECASE,
    )
    # Cualquier ocurrencia restante de jerga masculina en cualquier posición
    t = re.sub(
        r"\b(?:compa|compita|carnal(?:ito)?|socio|pana)\b",
        "Israel",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\bbro\b", "Israel", t, flags=re.IGNORECASE)
    # Limpiar duplicaciones accidentales como 'Israel Israel' o 'Israel, Israel'
    t = re.sub(r"\bIsrael(?:,\s*|\s+)Israel\b", "Israel", t, flags=re.IGNORECASE)
    return t


_RE_EVENTOS_VOZ = re.compile(
    r"\s*\[(?:laugh|chuckle|sigh|gasp|risa|risita|suspiro)\]\s*",
    re.IGNORECASE,
)

# El modelo a veces se escapa a caracteres CJK (ej. "以色列" = Israel) y se
# ven como símbolos raros en el chat y en la voz. Se normalizan aquí, en el
# único punto por el que pasa TODO texto antes de mostrarse o hablarse.
_MAPA_CJK = {
    "以色列": "Israel",
    "以色列人": "israelí",
    "中国": "China",
    "日本": "Japón",
    "韩国": "Corea",
    "美国": "Estados Unidos",
}
_RE_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+")


def _limpiar_cjk(t: str) -> str:
    for orig, dest in _MAPA_CJK.items():
        t = t.replace(orig, dest)
    # Cualquier resto de ideograma/hiragana/hangul suelto se descarta para que
    # nunca aparezca un "símbolo rarísimo" en pantalla ni se lo trague el TTS.
    t = _RE_CJK.sub("", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def sanitizar_texto_salida(texto: str, *, conservar_eventos_voz: bool = False) -> str:
    """Sanitiza todo texto devuelto por Atenea: reemplaza URLs por nombres limpios y elimina jerga prohibida.

    Si ``conservar_eventos_voz=False`` (defecto para chat y subtítulos), también filtra
    las marcas paralingüísticas ``[laugh]``, ``[chuckle]``, ``[sigh]`` y ``[gasp]``.
    Si ``conservar_eventos_voz=True`` (para el motor TTS), las preserva intactas.
    """
    if not isinstance(texto, str) or not texto:
        return ""
    # Retirar etiquetas de control interno: [emocion: alegre:0.5], [gesto:...], [anim:...], [efecto:...], [mirada:...], [cuarto:...], [spotify_play:...], [youtube_play:...], [orbe: ...], [CAPTURA ANTERIOR ...]
    t_limpio = re.sub(
        r"\[(?:emocion|gesto|anim|animacion|animaci[oó]n|mirada|efecto|fx|estado|cuarto|room|escenario|mueble|spotify_play|spotify_cola|youtube_play|orbe(?:_(?:pos|mover|tamano|esfera|deriva))?):\s*[^\]]+\]"
        r"|\[(?:alegre|feliz|serena|neutral|triste|enojada|enfadada|pensativa|curiosa|sorpresa|sorprendida|tierna|orgullosa|nerviosa|firme|emocionada|divertida|juguetona|sarc[aá]stica)\]"
        r"|\[CAPTURA\s+(?:ANTERIOR|FRESCA)[^\]]*\]",
        "",
        texto,
        flags=re.IGNORECASE,
    ).strip()
    if not conservar_eventos_voz:
        t_limpio = _RE_EVENTOS_VOZ.sub(" ", t_limpio)
        t_limpio = re.sub(r"[ \t]{2,}", " ", t_limpio)
        t_limpio = re.sub(r"\s+([,.;:!?])", r"\1", t_limpio).strip()
    res = reemplazar_urls_por_nombre_natural(t_limpio)
    res = limpiar_jerga_prohibida(res)
    return _limpiar_cjk(res)


def resolver_url(objetivo: str) -> str:
    obj = (objetivo or "").strip()
    if not obj:
        return ""
    if obj.startswith("http://") or obj.startswith("https://"):
        return obj
    if obj.startswith("www."):
        return f"https://{obj}"
    # Quitar posesivos y artículos comunes en peticiones por voz (ej: "mi youtube", "mis correos", "el twitch")
    limpio = re.sub(r"^(?:(?:mis?|el|la|los|las|tus?|sus?)\s+)", "", obj, flags=re.IGNORECASE).strip()
    clave_esp = limpio.lower()
    clave = clave_esp.replace(" ", "_")
    if clave in SITIOS_WEB_COMUNES:
        return SITIOS_WEB_COMUNES[clave]
    if clave_esp in SITIOS_WEB_COMUNES:
        return SITIOS_WEB_COMUNES[clave_esp]
    # Si parece un dominio web con extensión conocida (.com, .tv, .io, .org, .net, etc.)
    partes = limpio.split("/")
    host = partes[0].lower()
    tlds = (".com", ".net", ".org", ".tv", ".io", ".app", ".ai", ".co", ".mx", ".es", ".dev", ".edu", ".tech", ".me", ".live")
    if any(host.endswith(tld) for tld in tlds) and not host.endswith(".exe"):
        return f"https://{limpio}"
    return ""


def abrir_aplicacion(parametros: Any, permisos: Any) -> str:
    app_val = getattr(parametros, "app", "")
    if isinstance(app_val, list):
        app_id = str(app_val[0] if app_val else "").strip().lower()
    else:
        app_id = str(app_val or "").strip().lower()

    arg_val = getattr(parametros, "argumento", "")
    if isinstance(arg_val, list):
        lista_args = [str(x).strip() for x in arg_val if str(x).strip()]
        argumento = " ".join(lista_args)
    else:
        argumento = str(arg_val or "").strip()
        lista_args = [argumento] if argumento else []

    # Si se pide abrir múltiples URLs (ej: ["https://twitch.tv", "https://youtube.com"])
    urls_multiples = [
        (resolver_url(a) or a) for a in lista_args
        if (isinstance(a, str) and (resolver_url(a) or a.startswith("http://") or a.startswith("https://") or a.startswith("www.")))
    ]
    if len(urls_multiples) > 1:
        import webbrowser
        urls_validas = []
        for u in urls_multiples:
            url_formateada = u if (u.startswith("http://") or u.startswith("https://")) else f"https://{u}"
            urls_validas.append(url_formateada)
            try:
                webbrowser.open(url_formateada)
            except Exception:
                pass
        return f"Abriendo {len(urls_validas)} pestañas en el navegador"

    # Caso especial Spotify con argumento: búsqueda nativa directa limpia
    if app_id == "spotify" and argumento:
        from brain.rules import limpiar_nombre_playlist
        arg_limpio = limpiar_nombre_playlist(argumento)
        arg_busqueda = re.sub(
            r"^(?:(?:el|la|los|las)\s+)?(?:album|álbum|disco|cancion|canción|musica|música)\s+(?:de\s+)?",
            "",
            arg_limpio or argumento,
            flags=re.IGNORECASE,
        ).strip(" .!?")
        arg_final = arg_busqueda or arg_limpio or argumento
        from skills.spotify import (
            obtener_playlists_locales,
            _normalizar,
            buscar_mejor_playlist,
            _abrir_uri_local,
        )
        buscado = _normalizar(arg_final)
        locales = obtener_playlists_locales()
        matches = buscar_mejor_playlist(buscado, locales)
        if matches:
            match = matches[0]
            nom_norm = _normalizar(match["nombre"])
            es_usuario = not match.get("uri", "").startswith("spotify:playlist:37i")
            if (
                any(palabra in argumento.lower() for palabra in ("playlist", "lista", "biblioteca"))
                or buscado == nom_norm
                or (es_usuario and (buscado in nom_norm or nom_norm in buscado))
                or (nom_norm.startswith(buscado) and len(buscado) >= 3)
            ):
                _abrir_uri_local(match["uri"], reproducir_auto=True, track=match.get("track", ""))
                return f"Puse la playlist {match['nombre']}."

        if any(palabra in argumento.lower() for palabra in ("playlist", "lista", "biblioteca")):
            _abrir_uri_local(f"spotify:search:playlist:{quote(arg_final, safe=' ')}")
            return f"Abriendo tu playlist '{arg_final}' en Spotify"
        else:
            _abrir_uri_local(f"spotify:search:{quote(arg_final, safe=' ')}")
            return f"Abriendo {arg_final} en Spotify"

    # Si la app es un navegador web o se pide investigar/buscar en la web
    es_navegador = app_id in ("edge", "chrome", "firefox", "brave", "navegador", "browser", "internet")
    url_sitio = resolver_url(app_id)

    # Si parece app instalada (aunque STT la escribió mal), no convertir a búsqueda web.
    app_instalada = None
    if not es_navegador:
        try:
            from core.app_resolver import resolver_app
            app_instalada = resolver_app(app_id)
        except Exception:
            app_instalada = None

    if es_navegador or (url_sitio and not app_instalada):
        url_dest = resolver_url(argumento) or argumento or url_sitio
        if url_dest and not url_dest.startswith("http://") and not url_dest.startswith("https://"):
            url_dest = f"https://www.google.com/search?q={quote(argumento)}"

        # Si hay URL destino y el usuario pidió el navegador por defecto (o un sitio directo),
        # usar os.startfile(url_dest) para abrir en una pestaña nueva del navegador ya abierto
        # en lugar de lanzar una ventana duplicada.
        if url_dest and (not es_navegador or app_id in ("navegador", "browser", "internet", "edge")):
            try:
                if hasattr(os, "startfile"):
                    os.startfile(url_dest)  # nosec B606
                else:
                    import webbrowser
                    webbrowser.open(url_dest)
                if "search?q=" in url_dest:
                    return f"Investigando '{argumento}' en el navegador"
                return limpiar_nombre_app_o_web(argumento or app_id)
            except Exception:
                pass

        # Intentar ejecutar con el ejecutable del navegador si está configurado en permisos
        ejecutable = None
        try:
            target_app = app_id if es_navegador else "edge"
            ejecutable = permisos.ejecutable_de(target_app)
        except Exception:
            try:
                ejecutable = permisos.ejecutable_de("edge")
            except Exception:
                pass

        if ejecutable and not str(ejecutable).lower().startswith("shell:appsfolder\\"):
            cmd = [ejecutable]
            if url_dest:
                cmd.append(url_dest)
            subprocess.Popen(cmd, shell=False)
            if "search?q=" in (url_dest or ""):
                return f"Investigando '{argumento}' en el navegador"
            return limpiar_nombre_app_o_web(argumento or app_id)

        if url_dest:
            try:
                if hasattr(os, "startfile"):
                    os.startfile(url_dest)  # nosec B606
                else:
                    import webbrowser
                    webbrowser.open(url_dest)
            except Exception:
                import webbrowser
                webbrowser.open(url_dest)
            if "search?q=" in url_dest:
                return f"Investigando '{argumento}' en el navegador"
            return limpiar_nombre_app_o_web(argumento or app_id)

    ejecutable = permisos.ejecutable_de(app_id)
    nombre = str(getattr(parametros, "app", "") or "").strip() or app_id
    url_dest = resolver_url(argumento) or argumento
    # No abrir URLs arbitrarias al lanzar apps instaladas; solo pasar argumento si es URL explícita.
    if not (isinstance(url_dest, str) and (url_dest.startswith("http://") or url_dest.startswith("https://") or url_dest.startswith("www."))):
        url_dest = ""

    # AppsFolder (StartApps / UWP) en Windows
    if str(ejecutable).lower().startswith("shell:appsfolder\\"):
        try:
            if hasattr(os, "startfile") and not url_dest:
                os.startfile(ejecutable)  # nosec B606
            elif url_dest:
                if hasattr(os, "startfile"):
                    os.startfile(url_dest)  # nosec B606
                else:
                    import webbrowser
                    webbrowser.open(url_dest)
            else:
                cmd = ["explorer.exe", ejecutable]
                subprocess.Popen(cmd, shell=False)  # nosec B603
        except Exception:
            if hasattr(os, "startfile"):
                os.startfile(ejecutable)  # nosec B606
            else:
                cmd = ["explorer.exe", ejecutable]
                subprocess.Popen(cmd, shell=False)  # nosec B603

        if url_dest:
            return limpiar_nombre_app_o_web(argumento or url_dest)
        return limpiar_nombre_app_o_web(nombre or app_id)

    # Accesos directos (.url/.lnk): abrir como doble click
    ruta = Path(ejecutable)
    if ruta.suffix.lower() in {'.url', '.lnk'} and ruta.exists():
        try:
            if hasattr(os, 'startfile'):
                os.startfile(str(ruta))  # nosec B606
            else:
                subprocess.Popen(['cmd', '/c', 'start', '', str(ruta)], shell=False)  # nosec B603
            return f"Abriendo {nombre or ruta.stem}"
        except Exception:
            pass

    # Ejecutables estándar (.exe)
    ruta = Path(ejecutable)

    # Epic Games: preferir .url de escritorio / protocolo oficial; evita relanzar bootstrapper directo.
    try:
        ej_norm = str(ruta).replace('/', '\\').lower()
        if '\\epic games\\' in ej_norm and ruta.suffix.lower() == '.exe':
            import json
            manifests = Path(r'C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests')
            display = str(nombre or app_id or '')
            if manifests.exists():
                for item in manifests.glob('*.item'):
                    try:
                        d = json.loads(item.read_text(encoding='utf-8-sig', errors='ignore'))
                    except Exception:
                        continue
                    inst = str(d.get('InstallLocation') or '').strip()
                    lex = str(d.get('LaunchExecutable') or '').strip()
                    if not inst or not lex:
                        continue
                    try:
                        full = (Path(inst) / lex.replace('/', '\\')).resolve()
                    except Exception:
                        continue
                    if str(full).lower() == str(ruta.resolve()).lower():
                        display = str(d.get('DisplayName') or display)
                        # 1) si hay acceso directo .url en escritorio con protocolo epic, usarlo (como doble click)
                        for desk in [Path(os.environ.get('USERPROFILE','')) / 'Desktop', Path(os.environ.get('PUBLIC','')) / 'Desktop']:
                            try:
                                for lnk in desk.glob('*.url'):
                                    txt = lnk.read_text(encoding='utf-8', errors='ignore')
                                    if 'com.epicgames.launcher://apps/' in txt and display.lower().split()[0] in lnk.stem.lower():
                                        if hasattr(os, 'startfile'):
                                            os.startfile(str(lnk))  # nosec B606
                                        else:
                                            subprocess.Popen(['cmd','/c','start','',str(lnk)], shell=False)  # nosec B603
                                        return f'Abriendo {display}'
                            except Exception:
                                pass
                        # 2) protocolo desde manifiesto (si hay AppName/CatalogItemId útil)
                        app_name = str(d.get('CatalogItemId') or d.get('AppName') or '').strip()
                        # Fortnite/otros a veces usan formato fn:... en .url; si no lo sabemos, no adivinar.
                        if app_name and ':' not in app_name and app_name.lower() not in ('sugar', 'fortnite'):
                            uri = f'com.epicgames.launcher://apps/{quote(app_name, safe="")}?action=launch&silent=true'
                            if hasattr(os, 'startfile'):
                                os.startfile(uri)  # nosec B606
                            else:
                                subprocess.Popen(['cmd','/c','start','',uri], shell=False)  # nosec B603
                            return f'Abriendo {display}'
                        break
    except Exception:
        pass

    # Soporte para Discord / Squirrel Updater en Windows
    if "discord" in str(ejecutable).lower() or "discord" in str(app_id).lower():
        upd = Path(os.environ.get("LOCALAPPDATA", "")) / "Discord" / "Update.exe"
        if upd.is_file():
            cmd = [str(upd), "--processStart", "Discord.exe"]
            subprocess.Popen(cmd, shell=False)
            return "Abriendo Discord"

    cwd = str(ruta.parent) if ruta.is_absolute() else None
    cmd = [ejecutable]
    if url_dest:
        cmd.append(url_dest)
    subprocess.Popen(cmd, shell=False, cwd=cwd)  # nosec B603

    if url_dest:
        return limpiar_nombre_app_o_web(argumento or url_dest)
    return limpiar_nombre_app_o_web(nombre or ruta.stem or ejecutable)


def abrir_pestanas_skill(parametros: Any, permisos: Any = None) -> str:
    from core.browser_automation import abrir_pestanas
    urls = list(getattr(parametros, "urls", []) or [])
    abiertas = abrir_pestanas(urls)
    return f"Abriendo {abiertas} pestañas en el navegador"

