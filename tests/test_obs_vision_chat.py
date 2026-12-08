"""Pruebas unitarias para cambio de escena en OBS, control de stream, chat de stream y visión en overlay."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from brain.rules import CerebroReglas
from core.ack import acuse_para
from core.schemas import nivel_de, validar
from skills.obs import _buscar_mejor_escena, cambiar_escena
from skills.stream_chat import (
    _BUFFER_CHAT,
    _procesar_push_kick,
    leer_chat_stream,
    obtener_mensajes_recientes,
    registrar_mensaje_chat,
)


def test_esquema_y_nivel_obs_y_stream():
    """Valida los contratos de esquemas y niveles para OBS y stream chat."""
    assert nivel_de("obs_cambiar_escena") == 1
    assert nivel_de("obs_control") == 1
    assert nivel_de("leer_chat_stream") == 0

    p_escena = validar("obs_cambiar_escena", {"escena": "Juego"})
    assert p_escena.escena == "Juego"

    p_ctrl = validar("obs_control", {"accion": "iniciar_directo"})
    assert p_ctrl.accion == "iniciar_directo"

    p_chat = validar("leer_chat_stream", {"canal": "israel_stream"})
    assert p_chat.canal == "israel_stream"


def test_reglas_clasifican_cambio_escena_obs():
    """Valida que los comandos de voz y texto identifiquen cambio de escena en OBS."""
    cerebro = CerebroReglas()
    p1 = cerebro.interpretar("cambiar escena juego")
    assert p1.accion == "obs_cambiar_escena"
    assert "juego" in p1.parametros["escena"].lower()

    p2 = cerebro.interpretar("pon la escena charla")
    assert p2.accion == "obs_cambiar_escena"
    assert "charla" in p2.parametros["escena"].lower()

    p3 = cerebro.interpretar("cambia a la escena pantalla completa")
    assert p3.accion == "obs_cambiar_escena"
    assert "pantalla completa" in p3.parametros["escena"].lower()

    p4 = cerebro.interpretar("escena camara grande")
    assert p4.accion == "obs_cambiar_escena"
    assert "camara grande" in p4.parametros["escena"].lower()


def test_reglas_clasifican_control_stream_y_chat():
    """Valida que se clasifique el inicio/fin de directo y la lectura de chat."""
    cerebro = CerebroReglas()
    p_iniciar = cerebro.interpretar("iniciar directo")
    assert p_iniciar.accion == "obs_control"
    assert p_iniciar.parametros["accion"] == "iniciar_directo"

    p_detener = cerebro.interpretar("detener stream")
    assert p_detener.accion == "obs_control"
    assert p_detener.parametros["accion"] == "detener_directo"

    p_chat = cerebro.interpretar("Atenea lee el chat del stream")
    assert p_chat.accion == "leer_chat_stream"

    p_chat2 = cerebro.interpretar("qué dice el chat")
    assert p_chat2.accion == "leer_chat_stream"


def test_fuzzy_matching_escenas_obs():
    """Prueba la búsqueda flexible de escenas por similitud o alias."""
    escenas = ["Escena Principal", "Juego - Valorant", "Charla / BRB", "Cámara Grande", "Final del Stream"]

    assert _buscar_mejor_escena("juego", escenas) == "Juego - Valorant"
    assert _buscar_mejor_escena("charla", escenas) == "Charla / BRB"
    assert _buscar_mejor_escena("camara", escenas) == "Cámara Grande"
    assert _buscar_mejor_escena("final", escenas) == "Final del Stream"
    assert _buscar_mejor_escena("principal", escenas) == "Escena Principal"


def test_skill_cambiar_escena_obs_exitoso():
    """Simula una llamada exitosa a obs-websocket v5."""
    permisos = SimpleNamespace(
        config=SimpleNamespace(
            obs_host="127.0.0.1",
            obs_puerto=4455,
            obs_password_env="ATENEA_OBS_PASSWORD",
            obs_timeout=2.0,
        )
    )
    parametros = SimpleNamespace(escena="juego")

    with patch("skills.obs._obs_solicitar") as mock_sol:
        mock_sol.side_effect = [
            {"scenes": [{"sceneName": "Principal"}, {"sceneName": "Juego - Pantalla"}]},
            {},
        ]
        res = cambiar_escena(parametros, permisos)
        assert "cambié la escena de OBS a 'Juego - Pantalla'" in res
        assert mock_sol.call_count == 2
        mock_sol.assert_called_with(
            "127.0.0.1",
            4455,
            "ATENEA_OBS_PASSWORD",
            2.0,
            "SetCurrentProgramScene",
            datos_peticion={"sceneName": "Juego - Pantalla"},
        )


def test_skill_cambiar_escena_obs_error_amigable():
    """Verifica que si OBS está cerrado o falla el socket, responda con mensaje amigable sin explotar."""
    permisos = SimpleNamespace(
        config=SimpleNamespace(
            obs_host="127.0.0.1",
            obs_puerto=4455,
            obs_password_env="ATENEA_OBS_PASSWORD",
            obs_timeout=2.0,
        )
    )
    parametros = SimpleNamespace(escena="juego")

    with patch("skills.obs._obs_solicitar", side_effect=RuntimeError("Conexión rechazada")):
        res = cambiar_escena(parametros, permisos)
        assert "No se pudo cambiar la escena en OBS Studio" in res
        assert "Asegúrate de tener OBS abierto" in res


def test_stream_chat_registro_y_lectura():
    """Prueba el búfer de mensajes y la generación de respuesta del chat."""
    _BUFFER_CHAT.clear()
    registrar_mensaje_chat("gamer123", "¡Qué buena partida!")
    registrar_mensaje_chat("viewer_pro", "¿A qué hora juegas?")

    recientes = obtener_mensajes_recientes(limite=5)
    assert len(recientes) == 2
    assert recientes[0]["usuario"] == "gamer123"

    permisos = SimpleNamespace(config=SimpleNamespace())
    parametros = SimpleNamespace(canal="test_stream")
    resp = leer_chat_stream(parametros, permisos)
    assert "gamer123" in resp
    assert "¡Qué buena partida!" in resp


def test_entradas_tiktok_y_color_estable_por_usuario():
    """Las entradas al directo se distinguen y cada usuario recibe su color."""
    _BUFFER_CHAT.clear()
    mensaje = registrar_mensaje_chat("Ana", "hola", plataforma="tiktok")
    entrada = registrar_mensaje_chat(
        "Luis", "se unió al directo", plataforma="tiktok", tipo="entrada"
    )
    repetido = registrar_mensaje_chat("Ana", "otra vez", plataforma="tiktok")
    raro = registrar_mensaje_chat("X", "y", tipo="desconocido")

    assert mensaje["tipo"] == "mensaje"
    assert entrada["tipo"] == "entrada"
    assert raro["tipo"] == "mensaje"
    assert mensaje["color_usuario"].startswith("hsl(")
    assert entrada["color_usuario"].startswith("hsl(")
    assert mensaje["color_usuario"] != entrada["color_usuario"]
    assert repetido["color_usuario"] == mensaje["color_usuario"]


def test_extrae_usuario_e_id_de_eventos_tiktok():
    """JoinEvent y CommentEvent exponen el usuario en distintas variantes."""
    from skills.stream_chat import _id_tiktok, _usuario_tiktok

    evento = SimpleNamespace(
        user=SimpleNamespace(nickname="Ana", unique_id="ana_123", id=42)
    )
    assert _usuario_tiktok(evento) == "Ana"
    assert _id_tiktok(evento) == "ana_123"

    solo_id = SimpleNamespace(user=SimpleNamespace(unique_id="", uniqueId="luis_9"))
    assert _usuario_tiktok(solo_id) == "luis_9"
    assert _id_tiktok(solo_id) == "luis_9"


def test_kick_centrifugo_push_se_registra():
    """Un push de Centrifugo (formato nuevo de Kick) debe entrar al búfer unificado."""
    import json

    _BUFFER_CHAT.clear()
    interior = json.dumps({
        "content": "hola desde kick",
        "sender": {"username": "kick_viewer"},
    })
    paquete = {
        "push": {
            "channel": "chatrooms.38497196.v2",
            "pub": {
                "data": {
                    "event": "App\\Events\\ChatMessageEvent",
                    "data": interior,
                },
                "tags": {"event": "App\\Events\\ChatMessageEvent"},
            },
        }
    }
    _procesar_push_kick(paquete)

    recientes = obtener_mensajes_recientes(limite=5)
    assert len(recientes) == 1
    assert recientes[0]["plataforma"] == "kick"
    assert recientes[0]["usuario"] == "kick_viewer"
    assert recientes[0]["texto"] == "hola desde kick"

    # Eventos que no son mensajes de chat no deben agregar nada al búfer.
    _procesar_push_kick({
        "push": {
            "pub": {
                "data": {
                    "event": "App\\Events\\ChatMessageDeletedEvent",
                    "data": json.dumps({"id": "x"}),
                }
            }
        }
    })
    assert len(obtener_mensajes_recientes(limite=5)) == 1


def test_acuse_para_obs_y_stream():
    """Verifica que se generen acuses de voz antes de ejecutar acciones de OBS y chat."""
    ac_escena = acuse_para("obs_cambiar_escena", {"escena": "Juego"})
    assert "OBS" in ac_escena
    assert "Juego" in ac_escena

    ac_ctrl = acuse_para("obs_control", {"accion": "iniciar_directo"})
    assert "OBS" in ac_ctrl

    ac_chat = acuse_para("leer_chat_stream", {})
    assert "chat" in ac_chat.lower()


def test_overlay_vision_toggle():
    """Verifica que el toggle de visión de pantalla en el overlay cambie de estado correctamente."""
    from app.voz.overlay_local import OverlayLocal

    from app.voz import vision_local
    vision_local.fijar_monitores_visibles([])
    overlay = OverlayLocal()
    assert overlay._vision_activa is False

    mock_btn = MagicMock()
    overlay._btn_vision = mock_btn

    # Abrir el subpanel NO autoriza a mirar la pantalla
    overlay._toggle_vision()
    assert overlay._vision_expandido is True
    assert overlay._vision_activa is False
    assert "Visión" in mock_btn.config.call_args[1].get("text", "")

    # Solo un monitor en verde activa la visión real
    vision_local.fijar_monitores_visibles([0])
    overlay._actualizar_boton_vision()
    assert overlay._vision_activa is True

    # Desactivar visión
    vision_local.fijar_monitores_visibles([])
    overlay._actualizar_boton_vision()
    assert overlay._vision_activa is False


def test_gemma_personalidad_femenina_y_sin_compa():
    """Verifica que el sistema de conversación exija voz femenina, prohíba 'compa' y tenga visión de pantalla."""
    from brain.conversacion.llm_local import SISTEMA
    from brain.gemma import _SISTEMA_CONVERSA

    for s in (_SISTEMA_CONVERSA, SISTEMA):
        # Tono femenino
        assert "IDENTIDAD Y TONO FEMENINO" in s
        assert "femenin" in s.lower()
        # Prohibición de jerga masculina 'compa', 'bro', etc.
        assert "PROHIBIDO terminantemente llamar a Israel 'compa'" in s
        # Visión declarada como skill, pero condicionada a evidencia real
        assert "VISIÓN DE PANTALLA" in s
        assert "CAPTURA FRESCA AUTORIZADA" in s
        assert "No veo tu escritorio" in s or "no veo tu escritorio" in s


def test_gemma_max_tokens_optimizados_latencia():
    """Verifica que la generación esté acotada, pero sin cortar respuestas por voz a mitad de frase."""
    from brain.conversacion.llm_local import ConfigLLM
    from brain.gemma import CerebroGemma

    cfg = ConfigLLM(habilitado=True, max_tokens=1024)
    cliente = MagicMock()
    cliente.config = cfg
    cerebro = CerebroGemma(cliente=cliente)

    with patch.object(cerebro, "_texto_respuesta_detalle", return_value={"texto": "Hola Israel"}) as mock_detalle:
        cerebro.conversar_detalle("Hola", origen_voz=False)
        assert mock_detalle.called
        # max_tokens para chat casual debe estar acotado (<= 450)
        _, args, kwargs = mock_detalle.mock_calls[0]
        max_tokens_pasado = args[3]
        assert max_tokens_pasado <= 450

    with patch.object(cerebro, "_texto_respuesta_detalle", return_value={"texto": "Hola"}) as mock_detalle_voz:
        cerebro.conversar_detalle("Hola", origen_voz=True)
        _, args, kwargs = mock_detalle_voz.mock_calls[0]
        max_tokens_voz = args[3]
        # Antes era 160 (y una versión anterior del test exigía 90): recortaba
        # respuestas normales. Debe haber presupuesto para cerrar la idea.
        assert 320 <= max_tokens_voz <= 2048


def test_overlay_dock_limpio_y_altura_obs():
    """Verifica que el overlay no tenga botones de música/chat/mic y que la altura de OBS sea suficiente (>= 140px)."""
    from app.voz.overlay_local import OverlayLocal

    overlay = OverlayLocal()
    assert overlay._obs_height >= 140
    assert overlay._btn_mic is None
    assert getattr(overlay, "_btn_chat", None) is None
    assert getattr(overlay, "_btn_spot", None) is None


def test_spotify_no_interrumpe_conversacion_con_numeros():
    """Verifica que decir 'tres monitores' o números casuales NO active canciones en Spotify."""
    cerebro = CerebroReglas()

    # Caso real del usuario con typo y mención de "tres monitores"
    p1 = cerebro.interpretar("No, de momento mi computadora va super bien. ¿Pues ver mis tres monitores?")
    assert p1.accion != "spotify_reproducir"
    assert p1.accion == "conversacion"

    p2 = cerebro.interpretar("tengo dos pantallas en mi setup")
    assert p2.accion != "spotify_reproducir"

    p3 = cerebro.interpretar("abre tres ventanas de chrome")
    assert p3.accion != "spotify_reproducir"

    # Pero comandos de selección explícita sí deben funcionar
    p_sel1 = cerebro.interpretar("pon la 1")
    assert p_sel1.accion == "spotify_reproducir"
    assert p_sel1.parametros.get("opcion") == "1"

    p_sel2 = cerebro.interpretar("reproduce la tercera")
    assert p_sel2.accion == "spotify_reproducir"
    assert p_sel2.parametros.get("opcion") == "3"

    p_sel3 = cerebro.interpretar("opcion 2")
    assert p_sel3.accion == "spotify_reproducir"
    assert p_sel3.parametros.get("opcion") == "2"


def test_vision_pantalla_detecta_typos_y_plural():
    """Verifica que las expresiones sobre monitores, pantallas y typos activen la visión de pantalla."""
    import re

    re_pantalla = re.compile(
        r"\b(?:puedes\s+ver|pues\s+ver|ves|mira|mirar|observa|revisa|echa(?:le)?\s+un\s+ojo)\s+(?:a\s+)?(?:mi|mis|el|los)?\s*(?:\w+\s+)?(?:pantalla|pantallas|monitor|monitores|escritorio)\b"
        r"|\b(?:que|qué)\s+(?:ves|hay)\s+(?:en\s+)?(?:mi|mis|el|los)?\s*(?:\w+\s+)?(?:pantalla|pantallas|monitor|monitores|escritorio)\b"
        r"|\bcomenta\s+(?:mi\s+)?(?:partida|juego|pantalla|stream)\b"
        r"|\b(?:que|qué)\s+estoy\s+(?:jugando|haciendo|viendo)\b"
        r"|\b(?:que|qué)\s+tengo\s+abierto\b"
        r"|\b(?:puedes|pues)\s+ver\s+(?:mi\s+|mis\s+)?(?:pantalla|pantallas|monitor|monitores)\b",
        re.IGNORECASE,
    )

    assert bool(re_pantalla.search("No, de momento mi computadora va super bien. ¿Pues ver mis tres monitores?"))
    assert bool(re_pantalla.search("puedes ver mi pantalla"))
    assert bool(re_pantalla.search("ves mis pantallas"))
    assert bool(re_pantalla.search("mira mi monitor"))
    assert bool(re_pantalla.search("que ves en mis pantallas"))
    assert bool(re_pantalla.search("comenta mi partida"))


def test_qwen_cerebro_principal_sin_bloqueo_de_reglas():
    """Verifica que el LLM (Qwen) sea el cerebro principal sin ser bloqueado por reglas rígidas."""
    import json
    from brain.gemma import CerebroGemma

    # 1. Fast path para atajos secos
    cerebro_offline = CerebroGemma(cliente=None)
    p_pausa = cerebro_offline.interpretar("pausa")
    assert p_pausa.accion == "control_multimedia"

    # 2. Con LLM activo: Qwen interpreta directo sin que las reglas tapen la intención
    mock_cliente = MagicMock()
    mock_cliente.config.habilitado = True
    mock_cliente.config.modelo = "qwen3.6-35b-a3b"
    mock_cliente._peticion.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps({
                        "accion": "conversacion",
                        "parametros": {"texto": "No, de momento mi computadora va super bien. ¿Pues ver mis tres monitores?"}
                    })
                }
            }
        ]
    }
    cerebro_qwen = CerebroGemma(cliente=mock_cliente)
    p = cerebro_qwen.interpretar("No, de momento mi computadora va super bien. ¿Pues ver mis tres monitores?")
    assert p.accion == "conversacion"
    assert mock_cliente._peticion.called


def test_modo_stream_schema_y_registro():
    from core.schemas import ACCIONES, Nivel, MODELOS, ParamModoStream, validar
    from skills import REGISTRO
    from core.ack import acuse_para

    assert "modo_stream" in ACCIONES
    assert ACCIONES["modo_stream"] == Nivel.N1
    assert MODELOS["modo_stream"] == ParamModoStream
    assert "modo_stream" in REGISTRO

    val = validar("modo_stream", {"accion": "ejecutar"})
    assert isinstance(val, ParamModoStream)
    assert val.accion == "ejecutar"

    # Acuse
    ac_prog = acuse_para("modo_stream", {"accion": "programar"})
    assert "configurar" in ac_prog.lower()
    ac_ej = acuse_para("modo_stream", {"accion": "ejecutar"})
    assert "iniciando" in ac_ej.lower()


def test_nohboard_resolver_directo():
    from core.app_resolver import resolver_app

    res = resolver_app("nohboard")
    assert res is not None
    assert "NohBoard.exe" in res["ejecutable"]
    assert "kick" in res["ejecutable"].lower()

    res_espacio = resolver_app("noh board")
    assert res_espacio is not None
    assert "NohBoard.exe" in res_espacio["ejecutable"]


def test_skills_stream_mode_programar_y_ejecutar(monkeypatch):
    from skills.stream_mode import modo_stream
    from core.schemas import ParamModoStream
    from unittest.mock import MagicMock

    # 1. Programar pregunta qué se hará si no trae detalles
    res_prog = modo_stream(ParamModoStream(accion="programar"), permisos=MagicMock())
    assert "¿Qué se hará" in res_prog or "qué aplicaciones" in res_prog.lower()

    # 2. Programar con detalles confirma la programación
    res_prog_det = modo_stream(
        ParamModoStream(accion="programar", detalles="quiero que abras Obs, spotify y NohBoard"),
        permisos=MagicMock(),
    )
    assert "programado" in res_prog_det.lower()

    # 3. Ejecutar abre las aplicaciones (mockeadas)
    popen_calls = []

    def mock_popen(cmd, *args, **kwargs):
        popen_calls.append((cmd, kwargs))
        m = MagicMock()
        return m

    monkeypatch.setattr("subprocess.Popen", mock_popen)
    mock_permisos = MagicMock()
    mock_permisos.ejecutable_de.side_effect = lambda app: f"C:\\Program Files\\{app}\\{app}.exe"

    res_ej = modo_stream(ParamModoStream(accion="ejecutar"), permisos=mock_permisos)
    assert "activado" in res_ej.lower()
    assert "OBS" in res_ej
    assert "Spotify" in res_ej
    assert "NohBoard" in res_ej


def test_cerebro_qwen_universal():
    from brain.qwen import CerebroQwen, crear_cerebro_qwen
    from brain.rules import CerebroReglas

    # Instanciación y nombre
    cerebro = CerebroQwen(cliente=None)
    assert cerebro.nombre == "qwen35b"
    assert crear_cerebro_qwen() is not None

    # Reglas offline de modo stream
    reglas = CerebroReglas()
    p_prog = reglas.interpretar("Atenea programa el modo stream")
    assert p_prog.accion == "modo_stream"
    assert p_prog.parametros.get("accion") == "programar"

    p_ej = reglas.interpretar("activa modo stream")
    assert p_ej.accion == "modo_stream"
    assert p_ej.parametros.get("accion") == "ejecutar"


def test_ver_monitor_no_graba_pantalla():
    from brain.rules import CerebroReglas
    import re

    reglas = CerebroReglas()
    frases = [
        "Ahora te puedes ver mi monitor.",
        "puedes ver mi pantalla",
        "ves mis tres monitores",
        "mira lo que tengo en pantalla",
        "a ver mi monitor",
    ]
    for f in frases:
        prop = reglas.interpretar(f)
        assert prop.accion == "conversacion", f"Falló en: {f}"
        assert prop.accion != "grabar_pantalla"

    _re_pantalla = re.compile(
        r"\b(?:te\s+)?(?:puedes|pues|podrias|podrías)?\s*(?:ver|mirar|observar|checar|revisar|echar(?:le)?\s+un\s+ojo)\b.*?\b(?:pantalla|pantallas|monitor|monitores|escritorio)\b"
        r"|\b(?:ves|miras|observas|checas)\b.*?\b(?:pantalla|pantallas|monitor|monitores|escritorio)\b"
        r"|\b(?:pantalla|pantallas|monitor|monitores|escritorio)\b.*?\b(?:ver|ves|mira|mirar|observa|checa)\b"
        r"|\b(?:que|qué)\s+(?:ves|hay|tengo)\b.*?\b(?:pantalla|pantallas|monitor|monitores|escritorio|abierto)\b"
        r"|\bcomenta\s+(?:mi\s+)?(?:partida|juego|pantalla|stream|jugada)\b"
        r"|\b(?:que|qué)\s+estoy\s+(?:jugando|haciendo|viendo)\b",
        re.IGNORECASE,
    )
    for f in frases:
        assert bool(_re_pantalla.search(f)), f"Regex no capturó: {f}"


def test_cerebro_configura_modo_stream_no_es_obs_escena():
    from brain.qwen import CerebroQwen
    from unittest.mock import MagicMock
    import json

    # 1. Sin LLM o fast path
    cerebro = CerebroQwen(cliente=None)
    p = cerebro.interpretar("Atenea, Configura el modo stream.")
    assert p.accion == "modo_stream"
    assert p.parametros.get("accion") == "programar"

    # 2. Con mock de Qwen devolviendo obs_cambiar_escena por alucinación
    mock_cliente = MagicMock()
    mock_cliente.config.habilitado = True
    mock_cliente.config.modelo = "qwen3.6-35b-a3b"
    mock_cliente._peticion.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps({
                        "accion": "obs_cambiar_escena",
                        "parametros": {"escena": "modo stream"}
                    })
                }
            }
        ]
    }
    cerebro_mock = CerebroQwen(cliente=mock_cliente)
    p2 = cerebro_mock.interpretar("Atenea, Configura el modo stream.")
    assert p2.accion == "modo_stream"
    assert p2.parametros.get("accion") == "programar"


def test_detener_audio_tts():
    from app.voz.tts_local import detener_audio, _calcular_speed_factor

    # No debe levantar excepciones
    detener_audio()

    # Factores de velocidad para XTTS/F5
    assert _calcular_speed_factor(0) == 1.0
    assert _calcular_speed_factor(3) == 1.36
    assert _calcular_speed_factor(5) == 1.60
    assert _calcular_speed_factor(-2) == 0.80


def test_respuesta_directa_conversacion_un_solo_paso():
    from core.orchestrator import Orquestador
    from core.schemas import Propuesta
    from unittest.mock import MagicMock

    orch = Orquestador()
    # Mockear _responder_conversacion para verificar que NUNCA se llame si hay respuesta_directa
    orch._responder_conversacion = MagicMock(return_value="Respuesta de respaldo")

    prop = Propuesta(
        accion="conversacion",
        parametros={"texto": "¿Cómo estás?", "respuesta_directa": "¡Súper bien Israel!"},
        confianza=0.9,
    )
    res = orch.ejecutar_propuesta(prop)
    assert res.ok is True
    assert res.mensaje == "¡Súper bien Israel!"
    assert not orch._responder_conversacion.called


def test_abrir_aplicacion_lista_urls():
    from unittest.mock import patch
    from core.schemas import ParamAbrirAplicacion
    from core.permissions import Permisos
    from skills.apps import abrir_aplicacion

    param = ParamAbrirAplicacion(
        app="chrome",
        argumento=["https://www.twitch.tv/", "https://twitter.com/"],
    )
    assert isinstance(param.argumento, list)
    assert len(param.argumento) == 2

    perm = Permisos()
    with patch("webbrowser.open") as mock_open:
        res = abrir_aplicacion(param, perm)
        assert "Abriendo 2 pestañas en el navegador" in res
        assert mock_open.call_count == 2


def test_config_sistema_minimizar_al_cerrar(tmp_path):
    from core.config_panel import leer_sistema, guardar_sistema
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "settings.toml").write_text("[sistema]\nminimizar_al_cerrar = true\n", encoding="utf-8")

    sis = leer_sistema(cfg_dir)
    assert sis["minimizar_al_cerrar"] is True

    guardar_sistema({"minimizar_al_cerrar": False}, dir_config=cfg_dir)
    sis2 = leer_sistema(cfg_dir)
    assert sis2["minimizar_al_cerrar"] is False


def test_iniciar_atenea_vbs_script_presente():
    from pathlib import Path
    vbs = Path(__file__).resolve().parent.parent / "scripts" / "iniciar_atenea.vbs"
    assert vbs.exists()
    contenido = vbs.read_text(encoding="utf-8", errors="ignore")
    assert "WshShell.Run" in contenido
    assert ", 0, False" in contenido


def test_investigar_y_abrir_schema_y_ejecucion():
    from unittest.mock import patch
    from core.schemas import ACCIONES, Nivel, validar, ParamInvestigarYAbrir
    from skills.research_and_open import investigar_y_abrir

    assert ACCIONES["investigar_y_abrir"] == Nivel.N1
    assert ACCIONES["research_and_open"] == Nivel.N1

    param_dict = {
        "query": "repositorios para agentes locales con Ollama",
        "open_results": True,
        "max_results": 3,
    }
    p = validar("research_and_open", param_dict)
    assert isinstance(p, ParamInvestigarYAbrir)

    with patch("skills.research_and_open.buscar_repositorios_github") as mock_gh, \
         patch("skills.research_and_open.abrir_pestanas") as mock_open:
        mock_gh.return_value = [
            {"titulo": "CherryHQ/cherry-studio", "url": "https://github.com/CherryHQ/cherry-studio", "estrellas": 50000, "descripcion": "Local AI workspace"},
            {"titulo": "patlopes/local-ai-agent", "url": "https://github.com/patlopes/local-ai-agent", "estrellas": 120, "descripcion": "Local agent with ollama"},
        ]
        mock_open.return_value = 2
        res = investigar_y_abrir(p)
        assert "cherry" in res.lower()
        assert mock_open.called


def test_guardar_nota_skill():
    from core.schemas import validar, ParamGuardarNota
    from skills.notes import guardar_nota
    from skills.memory import memoria_actual

    p = validar("guardar_nota", {"titulo": "Idea stream", "contenido": "Jugar Valorant y mostrar Atenea"})
    assert isinstance(p, ParamGuardarNota)

    res = guardar_nota(p)
    assert "Guardé tu nota" in res
    assert memoria_actual().consultar("nota:Idea stream") == "Jugar Valorant y mostrar Atenea"


def test_reglas_investigar_repos_y_abrir():
    from brain.rules import CerebroReglas
    reglas = CerebroReglas()
    prop = reglas.interpretar("Atenea, investígame repositorios de agentes locales con ollama y ábrelos")
    assert prop.accion == "investigar_y_abrir"
    assert "ollama" in prop.parametros.get("query", "").lower()
    assert prop.parametros.get("open_results") is True


def test_streaming_keyframe_en_vivo(monkeypatch):
    from app.voz import vision_local

    monkeypatch.setattr(vision_local, "cargar_monitores_visibles", lambda: {0})
    monkeypatch.setattr(vision_local, "capturar_b64", lambda *args, **kwargs: "base64keyframe123")

    kf = vision_local.actualizar_stream_keyframe()
    assert kf is not None
    assert kf["b64"] == "base64keyframe123"

    rec = vision_local.obtener_ultimo_stream_keyframe(max_antiguedad_seg=5.0)
    assert rec is not None
    assert rec["b64"] == "base64keyframe123"


def test_capturar_chat_pantalla_lg_detecta_monitor_lg(monkeypatch):
    from app.voz import vision_local

    telemetria_mock = {
        "monitores": [
            {"nombre": "LG TV", "device": "\\\\.\\DISPLAY1", "left": -1366, "top": 149, "right": 0, "bottom": 917},
            {"nombre": "MSI MAG 244F", "device": "\\\\.\\DISPLAY3", "left": 0, "top": 0, "right": 1920, "bottom": 1080},
        ],
        "ventanas_por_monitor": {},
        "activa": "",
    }
    monkeypatch.setattr(vision_local, "obtener_telemetria", lambda: telemetria_mock)
    monkeypatch.setattr(vision_local, "disponible", lambda: True)

    from app.voz import ocr_local
    monkeypatch.setattr(
        ocr_local,
        "extraer_texto_region",
        lambda bbox, max_lineas: ["@Viewer1: Hola Atenea", "@Viewer2: Saludos desde Monterrey", "@Gamer: Qué buen stream"],
    )

    res = vision_local.capturar_chat_pantalla_lg()
    assert res["encontrado"] is True
    assert "LG" in res["monitor"]
    assert len(res["lineas_ocr"]) == 3
    assert "@Viewer1: Hola Atenea" in res["lineas_ocr"]


def test_leer_chat_stream_utiliza_pantalla_lg(monkeypatch):
    from skills.stream_chat import leer_chat_stream, _BUFFER_CHAT
    from app.voz import vision_local

    _BUFFER_CHAT.clear()
    monkeypatch.setattr(
        vision_local,
        "capturar_chat_pantalla_lg",
        lambda: {
            "encontrado": True,
            "monitor": "LG TV",
            "lineas_ocr": ["@Viewer1: Hola Atenea", "@Viewer2: Saludos"],
        },
    )

    class DummyParams:
        canal = ""
        monitor = "LG"

    salida = leer_chat_stream(DummyParams(), None)
    assert "LG" in salida
    assert "Viewer1" in salida or "Viewer2" in salida


def test_seguridad_chat_seguidores_bloquea_acciones():
    from core.orchestrator import Orquestador
    from core.schemas import Propuesta

    orch = Orquestador()

    # 1. Intento de abrir aplicación por un seguidor del chat -> DEBE SER RECHAZADA/DENEGADA
    prop_abrir = Propuesta(
        accion="abrir_aplicacion",
        parametros={"app": "chrome", "argumento": "https://malicious.link"},
        confianza=0.99,
    )
    res_abrir = orch.ejecutar_propuesta(prop_abrir, es_chat_seguidores=True)
    assert res_abrir.ok is False
    assert res_abrir.decision == "denegada"
    assert "seguidores del chat no tienen permisos" in res_abrir.mensaje

    # 2. Intento de ejecutar comando o acción multimedia por seguidor -> DEBE SER RECHAZADA
    prop_cmd = Propuesta(
        accion="spotify_reproducir",
        parametros={"cancion": "cancion_random"},
        confianza=0.95,
    )
    res_cmd = orch.ejecutar_propuesta(prop_cmd, es_chat_seguidores=True)
    assert res_cmd.ok is False
    assert res_cmd.decision == "denegada"

    # 3. Conversación y plática de seguidores -> PERMITIDA
    prop_conv = Propuesta(
        accion="conversacion",
        parametros={"texto": "Hola seguidores, ¿cómo están?", "respuesta_directa": "¡Saludos al stream!"},
        confianza=0.99,
    )
    res_conv = orch.ejecutar_propuesta(prop_conv, es_chat_seguidores=True)
    assert res_conv.ok is True
    assert res_conv.mensaje == "¡Saludos al stream!"


def test_reglas_hablar_con_seguidores_chat_lg():
    from brain.rules import CerebroReglas
    reglas = CerebroReglas()

    p1 = reglas.interpretar("habla con los seguidores")
    assert p1.accion == "leer_chat_stream"

    p2 = reglas.interpretar("saluda al chat en la pantalla lg")
    assert p2.accion == "leer_chat_stream"

    p3 = reglas.interpretar("qué dicen los seguidores")
    assert p3.accion == "leer_chat_stream"


def test_continuidad_tarea_afirmacion_asmelo():
    from brain.qwen import CerebroQwen, es_trabajo_o_tarea_compleja
    from unittest.mock import MagicMock

    historial_previo = [
        {"role": "user", "content": "Tengo que hacer una tarea de speaking sobre causativos en inglés con imágenes"},
        {"role": "assistant", "content": "Tranquilo, te armo un guion para el speaking de causativos..."},
    ]

    # Verifica que "A ver, pues ásmelo" se reconozca como tarea compleja de alta prioridad por el historial
    assert es_trabajo_o_tarea_compleja("A ver, pues ásmelo.", historial_previo) is True

    cerebro = CerebroQwen()
    mock_cliente = MagicMock()
    mock_cliente.config.habilitado = True
    mock_cliente.config.max_tokens = 2048
    mock_cliente.config.temperatura = 0.7
    cerebro._cliente_activo = MagicMock(return_value=mock_cliente)
    cerebro._texto_respuesta_detalle = MagicMock(return_value={"texto": "Aquí tienes el guion completo..."})

    cerebro.conversar_detalle(
        "A ver, pues ásmelo.",
        historial=historial_previo,
    )
    mensajes_pasados = cerebro._texto_respuesta_detalle.call_args[0][1]
    sistema_final = mensajes_pasados[0]["content"]

    # Debe contener la instrucción estricta de continuidad para no preguntar de qué tema se trata
    assert "INSTRUCCIÓN CRÍTICA DE CONTINUIDAD" in sistema_final
    assert "PROHIBIDO terminantemente preguntar de qué tema se trata" in sistema_final










