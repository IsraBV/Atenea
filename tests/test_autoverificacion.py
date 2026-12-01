"""Regresiones de autoverificación, diagnóstico y reparación local."""
from __future__ import annotations

from core import autoverificacion, visor_solicitud
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos


def _orquestador(tmp_path, ejecutor):
    return Orquestador(
        permisos=Permisos(Config(modo_estricto=True)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=ejecutor,
    )


def test_artefacto_existente_pasa_la_verificacion(tmp_path):
    archivo = tmp_path / "modelo.glb"
    archivo.write_bytes(b"glTF")

    informe = autoverificacion.verificar(
        "generar_modelo_3d", {}, {"ruta_archivo": str(archivo)}
    )

    assert informe.ok is True
    assert informe.hallazgos == []


def test_artefacto_inexistente_se_detecta_y_se_diagnostica(tmp_path):
    datos = {"ruta_archivo": str(tmp_path / "no-existe.glb"), "mensaje": "Listo"}

    informe = autoverificacion.verificar("generar_modelo_3d", {}, datos)
    diagnostico = autoverificacion.diagnosticar("generar_modelo_3d", {}, datos, informe)

    assert informe.ok is False
    assert informe.hallazgos[0].tipo == "archivo"
    assert "no existe" in informe.hallazgos[0].detalle
    assert "no existe" in diagnostico


def test_archivo_vacio_tambien_se_detecta(tmp_path):
    archivo = tmp_path / "vacio.glb"
    archivo.write_bytes(b"")

    informe = autoverificacion.verificar(
        "generar_modelo_3d", {}, {"ruta_archivo": str(archivo)}
    )

    assert informe.ok is False
    assert "vacío" in informe.hallazgos[0].detalle


def test_dependencia_de_skill_faltante_es_fallo_y_exige_paso_autorizado():
    datos = {
        "status": "dependencia_faltante",
        "skill": "video_maker",
        "modulo": "ffmpeg_python",
        "mensaje": "Falta ffmpeg_python.",
    }

    informe = autoverificacion.verificar("ejecutar_skill", {}, datos)
    mensaje = autoverificacion.mensaje_para_usuario(datos, informe)

    assert informe.ok is False
    assert "dependencia_faltante" in informe.hallazgos[0].detalle
    assert "ffmpeg_python" in mensaje
    assert "permiso explícito" in mensaje


def test_adaptador_no_valido_no_se_reporta_como_skill_correcta():
    datos = {
        "status": "instalada",
        "validacion": {
            "adaptador_sintaxis_ok": False,
            "prueba_funcional_ejecutada": False,
        },
    }

    informe = autoverificacion.verificar("instalar_skill", {}, datos)
    mensaje = autoverificacion.mensaje_para_usuario(datos, informe)

    assert informe.ok is False
    assert informe.hallazgos[0].tipo == "adaptador"
    assert "Modo Seguro" in mensaje


def test_error_de_accion_incluye_el_detalle_original_en_la_respuesta():
    datos = {
        "status": "error",
        "error": "el archivo cambió desde que se mostró el diff: main.py",
    }

    informe = autoverificacion.verificar("aplicar_cambios_proyecto", {}, datos)
    mensaje = autoverificacion.mensaje_para_usuario(datos, informe)

    assert informe.ok is False
    assert datos["error"] in mensaje


def test_proponer_no_verifica_rutas_del_diff_como_artefactos():
    datos = {
        "plan_id": "rep_prueba",
        "informe": "--- a/app/ui/overlay_dock.py\n+++ b/app/ui/overlay_dock.py",
        "archivos": ["app/ui/overlay_dock.py"],
    }

    informe = autoverificacion.verificar("proponer_autorreparacion", {}, datos)

    assert informe.ok is True
    assert informe.hallazgos == []


def test_el_orquestador_repara_reintentando_una_vez(tmp_path):
    destino = tmp_path / "salida.txt"
    llamadas: list[object] = []

    def ejecutar(accion, parametros, permisos):
        llamadas.append(parametros)
        if len(llamadas) == 1:
            return {
                "status": "completado",
                "ruta_archivo": str(destino),
                "mensaje": "Listo",
            }
        destino.write_text("contenido real", encoding="utf-8")
        return {
            "status": "completado",
            "ruta_archivo": str(destino),
            "mensaje": "Listo",
        }

    resultado = _orquestador(tmp_path, ejecutar).ejecutar_propuesta(
        {
            "accion": "generar_modelo_3d",
            "parametros": {"imagen": "x.png", "abrir_visor": False},
        },
        confirmador=lambda *_: "si",
    )

    assert resultado.ok is True
    assert resultado.decision == "aceptada"
    assert len(llamadas) == 2
    assert "Verifiqué" in resultado.mensaje
    assert resultado.verificacion["reintentos"] == 1
    assert resultado.verificacion["reparacion"]


def test_no_se_reintenta_una_accion_no_segura(tmp_path):
    llamadas: list[object] = []

    def ejecutar(accion, parametros, permisos):
        llamadas.append(accion)
        return {
            "status": "error",
            "ruta_archivo": str(tmp_path / "no-existe.glb"),
            "mensaje": "Fallo",
        }

    datos, informe = autoverificacion.procesar(
        "spotify_reproducir", {}, ejecutar("spotify_reproducir", {}, None), ejecutor=ejecutar
    )

    assert informe.ok is False
    assert informe.reintentos == 0
    assert llamadas == ["spotify_reproducir"]
    assert "No hay reparación automática segura" in informe.reparacion


def test_visor_sin_confirmacion_de_ventana_se_repara_por_el_relevo(tmp_path, monkeypatch):
    archivo = tmp_path / "modelo.glb"
    archivo.write_bytes(b"glTF")
    enviados: list[str] = []
    monkeypatch.setattr(
        visor_solicitud, "solicitar", lambda ruta: enviados.append(str(ruta)) or "id"
    )
    monkeypatch.setattr(
        autoverificacion, "_esperar_apertura", lambda ruta, espera=2.0: bool(enviados)
    )
    datos = {
        "status": "completado",
        "ruta_archivo": str(archivo),
        "visor_abierto": True,
        "mensaje": "Listo",
    }

    nuevos, informe = autoverificacion.procesar(
        "generar_modelo_3d", {}, datos, ejecutor=lambda *_: datos
    )

    assert informe.ok is True
    assert nuevos is datos
    assert enviados == [str(archivo)]
    assert "visor" in informe.reparacion.lower()


def test_mensaje_honesto_cuando_no_puede_reparar():
    informe = autoverificacion.Informe(
        accion="generar_modelo_3d",
        ok=False,
        hallazgos=[
            autoverificacion.Hallazgo("archivo", "dice que dejó 'x.glb' pero no existe")
        ],
        diagnostico="la ruta indicada no existe",
    )

    mensaje = autoverificacion.mensaje_para_usuario({"mensaje": "Listo"}, informe)

    assert "Algo salió mal" in mensaje
    assert "no existe" in mensaje
    assert "No pude arreglarlo automáticamente" in mensaje


def test_sin_artefactos_la_respuesta_no_se_toca():
    datos, informe = autoverificacion.procesar("consultar_hora", {}, "14:30:00")

    assert datos == "14:30:00"
    assert informe.ok is True
    assert autoverificacion.mensaje_para_usuario(datos, informe) == "14:30:00"


def test_diagnostico_de_excepcion_detecta_dependencia_faltante():
    diagnostico = autoverificacion.diagnosticar_error(
        "generar_modelo_3d", ModuleNotFoundError("No module named 'tripo_sr'")
    )

    assert "dependencia local" in diagnostico


def test_informes_quedan_disponibles_para_inspeccion(tmp_path):
    autoverificacion.ULTIMOS_INFORMES.clear()
    informe = autoverificacion.Informe(accion="consultar_hora")
    autoverificacion.registrar(informe)

    informes = autoverificacion.ultimos_informes()

    assert len(informes) == 1
    assert informes[0]["accion"] == "consultar_hora"
    assert "t" in informes[0]


def test_repara_intencion_3d_que_no_llego_a_despacharse():
    """Regresión: 'transformes la imagen en un modelo' quedó en conversación."""
    autoverificacion.ULTIMOS_INFORMES.clear()
    imagen = "data:image/jpeg;base64,abc"

    propuesta = autoverificacion.reparar_intencion_sin_accion(
        "Usando la skill de modelado 3D quiero que transformes la imagen en un modelo",
        imagen,
    )

    assert propuesta is not None
    assert propuesta.accion == "generar_modelo_3d"
    assert propuesta.parametros["imagen"] == imagen
    assert propuesta.parametros["abrir_visor"] is True
    informes = autoverificacion.ultimos_informes()
    assert len(informes) == 1
    assert informes[0]["accion"] == "generar_modelo_3d"
    assert informes[0]["hallazgos"][0]["tipo"] == "accion_no_despachada"
    assert "Reenrutado" in informes[0]["reparacion"]


def test_no_repara_una_pregunta_sobre_la_skill():
    autoverificacion.ULTIMOS_INFORMES.clear()

    assert (
        autoverificacion.reparar_intencion_sin_accion(
            "¿Para qué es tu skill de TripoSR?", "data:image/jpeg;base64,abc"
        )
        is None
    )
    assert autoverificacion.ultimos_informes() == []


def test_no_repara_sin_imagen_ni_intencion():
    imagen = "data:image/jpeg;base64,abc"
    frase = "Usando la skill de modelado 3D quiero que transformes la imagen en un modelo"

    assert autoverificacion.reparar_intencion_sin_accion(frase, None) is None
    assert autoverificacion.reparar_intencion_sin_accion("Hola, Tania.", imagen) is None
    assert autoverificacion.reparar_intencion_sin_accion("¿Qué contiene esta imagen?", imagen) is None
    assert (
        autoverificacion.reparar_intencion_sin_accion(
            "Usa tu skill de modelado para explicarme esta imagen", imagen
        )
        is None
    )


def test_repara_la_frase_de_la_prueba_en_vivo():
    autoverificacion.ULTIMOS_INFORMES.clear()
    imagen = "data:image/jpeg;base64,abc"

    propuesta = autoverificacion.reparar_intencion_sin_accion(
        "Quiero testear si puedes usar tu skill para hacer de una imagen a un modelo 3D.",
        imagen,
    )

    assert propuesta is not None
    assert propuesta.accion == "generar_modelo_3d"
    assert propuesta.parametros["imagen"] == imagen


def test_repara_cuando_la_intencion_vino_en_el_turno_anterior():
    autoverificacion.ULTIMOS_INFORMES.clear()
    imagen = "data:image/jpeg;base64,abc"
    contexto = (
        "Israel: Quiero testear si puedes usar tu skill para hacer de una imagen "
        "a un modelo 3D."
    )

    propuesta = autoverificacion.reparar_intencion_sin_accion(
        "Mira esta es la imagen", imagen, contexto
    )

    assert propuesta is not None
    assert propuesta.accion == "generar_modelo_3d"
    assert propuesta.parametros["imagen"] == imagen
    assert (
        autoverificacion.reparar_intencion_sin_accion(
            "¿Qué contiene esta imagen?", imagen, contexto
        )
        is None
    )
