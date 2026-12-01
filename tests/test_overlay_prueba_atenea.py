"""Regresión de la prueba real que Atenea falló: quitar "ATENEA" del overlay.

El fallo no fue visual: el mensaje nunca entró al bucle agéntico. Caía en la
respuesta conversacional y el modelo decía "ya casi está... listo" sin tocar
ningún archivo. Estas pruebas fijan que ese pedido (y su "hazlo" posterior)
sí abre herramientas, que el archivo sugerido es el del dock y que el bloque
leído sirve literalmente para construir un plan en Modo Seguro.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from core import autoreparacion, intencion_agente
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta
from skills import autoreparacion_skill as skills_autorep


def ejecutor_con_lectura_real(accion: str, parametros: Any, permisos: Any) -> Any:
    if accion == "leer_codigo_app":
        return skills_autorep.leer_codigo_app(parametros)
    if accion == "proponer_autorreparacion":
        return skills_autorep.proponer_autorreparacion(parametros)
    return "Simulado."


PEDIDO = "Quita el texto ATENEA del overlay y deja solo la esfera"
# Reporte real del usuario. No está metido en el código: sirve solo como
# ejemplo de que cualquier cambio de la app, con cualquier objeto, abre tools.
PEDIDO_LOCAL = (
    "Oye podrias eliminar la palabra Local y la ruta 127 con los demas "
    "numeros de tu app de atenea?"
)

# Copia aislada del bloque real del dock. Estas regresiones no deben depender de
# que el archivo de la app siga teniendo la etiqueta: justo lo que se quiere
# verificar es que, cuando Atenea la quita, el código queda coherente.
BLOQUE_ETIQUETA = (
    '        self.lbl_brand = QLabel("ATENEA")\n'
    '        self.lbl_brand.setStyleSheet(\n'
    '            "color: white; font-size: 12px;"\n'
    '        )\n'
    '        self.lbl_brand.setToolTip("Abrir Atenea")\n'
    '        self.lbl_brand.setCursor(Qt.CursorShape.PointingHandCursor)\n'
    '        self.lbl_brand.mousePressEvent = self._al_clic_brand_label\n'
    '        bp_lay.addWidget(self.lbl_brand)\n'
)


@pytest.fixture
def dock_con_etiqueta(tmp_path: Path, monkeypatch):
    """Raíz de app temporal con la etiqueta visible, sin tocar la app real."""
    app_dir = tmp_path / "AteneaApp"
    modulo = app_dir / "app" / "ui" / "overlay_dock.py"
    modulo.parent.mkdir(parents=True)
    modulo.write_text(
        "class OverlayDock:\n"
        "    def build(self):\n"
        + BLOQUE_ETIQUETA
        + "        self.orbe = AteneaOrbWidget(26, interactivo=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", app_dir)
    return app_dir
OFERTA = (
    'Veo la barra con el texto "ATENEA" junto al orbe. Para quitarlo y dejar '
    "solo la esfera, puedo editar la configuración del overlay. "
    "¿Te parece bien si procedo con esa modificación?"
)


class CerebroSoloProsa:
    """Imita al modelo sin herramientas: contesta texto, nunca emite JSON."""

    nombre = "solo_prosa"

    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(accion="conversacion", parametros={"texto": texto})

    def decidir_paso_agente(self, texto: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "tipo": "respuesta",
            "razonamiento": "Sin herramientas visibles.",
            "respuesta": "Ya casi está... listo.",
        }


@pytest.fixture
def cliente(tmp_path: Path, monkeypatch):
    # Aislar los chats: si no, el /chat lee la conversación real de Atenea y un
    # "overlay" viejo puede parecer una oferta pendiente.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    settings = tmp_path / "settings.toml"
    settings.write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    return TestClient(crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path)), orch


def test_el_pedido_del_overlay_entra_al_agente_aunque_venga_con_imagen():
    assert intencion_agente.es_modificacion_app(PEDIDO) is True
    assert intencion_agente.requiere_agente(PEDIDO) is True
    assert intencion_agente.requiere_agente(PEDIDO, imagenes=True) is True
    assert intencion_agente.requiere_agente(PEDIDO, es_chat_seguidores=True) is False
    assert intencion_agente.terminos_busqueda(PEDIDO)[0] == "ATENEA"
    assert intencion_agente.ruta_sugerida(PEDIDO) == "app/ui/overlay_dock.py"


def test_el_overlay_local_de_voz_no_se_confunde_con_el_dock():
    pedido_voz = "Quita el texto ATENEA del overlay local de voz (Tkinter)"
    assert intencion_agente.es_modificacion_app(pedido_voz) is True
    assert intencion_agente.ruta_sugerida(pedido_voz) == "app/voz/overlay_local.py"
    assert intencion_agente.ruta_sugerida(PEDIDO) == "app/ui/overlay_dock.py"


def test_el_hazlo_de_la_segunda_respuesta_tambien_entra_al_agente():
    assert intencion_agente.es_confirmacion_de_agente("hazlo", OFERTA) is True
    assert intencion_agente.es_confirmacion_de_agente("sí, hazlo", OFERTA) is True
    assert intencion_agente.requiere_agente("hazlo", seguimiento_agente=True) is True
    assert intencion_agente.es_confirmacion_de_agente("hola", OFERTA) is False


def test_no_se_secuestra_charla_ni_multimedia():
    assert intencion_agente.requiere_agente("Hola Atenea, ¿cómo estás?") is False
    assert intencion_agente.requiere_agente("Baja el volumen al 20%") is False
    assert intencion_agente.es_modificacion_app("Cambia el volumen de Spotify") is False


@pytest.mark.parametrize("pedido", [
    PEDIDO_LOCAL,
    "Elimina el número de puerto que aparece en mi app",
    "Cambia el texto de bienvenida de Atenea",
    "Borra lo que dice la etiqueta secundaria de tu interfaz",
    "Quita la ruta IP de tu app",
])
def test_cualquier_cambio_de_la_app_entra_al_agente(pedido):
    """No hay lista de componentes ni frases: manda la intención genérica."""
    assert intencion_agente.es_modificacion_app(pedido) is True
    assert intencion_agente.requiere_agente(pedido) is True


def test_el_descubrimiento_encuentra_el_archivo_sin_ruta_escrita_en_el_prompt():
    """El archivo lo decide la búsqueda en código, no un case especial."""
    assert any(
        r.endswith("main_window.py")
        for r in Orquestador._rutas_descubiertas(PEDIDO_LOCAL)
    )
    terminos = intencion_agente.terminos_busqueda(PEDIDO_LOCAL)
    assert "Local" in terminos
    assert any("127" in t for t in terminos)


def test_el_bloque_local_no_deja_la_variable_huerfana():
    """Vale para variables locales, no solo para atributos self."""
    bloque = Orquestador._bloque_visible("app/ui/main_window.py", ["Local"])
    assert bloque is not None
    contenido, termino = bloque
    assert termino == "Local"
    assert 'u_sub = QLabel("Local · 127.0.0.1")' in contenido
    assert "u_col.addWidget(u_sub)" in contenido
    assert "sb_lay.addWidget(self.card_usuario)" not in contenido


@pytest.mark.parametrize("respuesta", [
    "Ya lo ajusté. Edité el código y borré la etiqueta.",
    "Listo, ya lo hice: modifiqué el archivo.",
    "Ya está aplicado el cambio.",
    "Sí, ya lo arreglé en tu proyecto.",
])
def test_se_detecta_el_falso_exito_en_prosa(respuesta):
    assert intencion_agente.es_afirmacion_edicion(respuesta) is True


@pytest.mark.parametrize("respuesta", [
    "No hice ningún cambio; todavía no ejecuté nada.",
    "Voy a revisarlo y te propongo el cambio en Modo Seguro.",
    "Ya leí el código relevante, pero no modifiqué nada.",
])
def test_no_se_confunde_una_respuesta_honesta(respuesta):
    assert intencion_agente.es_afirmacion_edicion(respuesta) is False


def test_orquestador_fuerza_lectura_con_el_literal_del_pedido(
    tmp_path: Path, monkeypatch, dock_con_etiqueta
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=ejecutor_con_lectura_real,
        origen="api",
    )
    res = orch.ejecutar_agente(PEDIDO, max_pasos=2)

    assert res["pasos"]
    assert res["pasos"][0]["accion"] == "leer_codigo_app"
    assert "Ya casi está" not in str(res.get("respuesta") or "")


def test_el_agente_propone_plan_aunque_el_modelo_no_sepa_hacerlo(
    tmp_path: Path, monkeypatch, dock_con_etiqueta
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=ejecutor_con_lectura_real,
        origen="api",
    )
    res = orch.ejecutar_agente(PEDIDO, max_pasos=3)

    assert res["estado"] == "pendiente_permiso_reparacion"
    assert any(p["accion"] == "proponer_autorreparacion" for p in res["pasos"])
    plan = autoreparacion.cargar_plan(str(res["plan_id"]))
    assert plan is not None
    assert plan.cambios[0].ruta_relativa == "app/ui/overlay_dock.py"
    assert 'QLabel("ATENEA")' in plan.cambios[0].buscar
    assert "self.lbl_brand.setStyleSheet" in plan.cambios[0].buscar
    assert "bp_lay.addWidget(self.lbl_brand)" in plan.cambios[0].buscar
    assert plan.pruebas_validar == ["tests/test_overlay_prueba_atenea.py"]
    assert autoreparacion.listar_planes()[0]["estado"] == "pendiente_permiso"


def test_el_plan_no_deja_el_dock_roto_al_quitar_la_etiqueta(
    tmp_path, monkeypatch, dock_con_etiqueta
):
    """El bloque borrado incluye todos los usos del QLabel, no solo su creación."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=ejecutor_con_lectura_real,
        origen="api",
    )
    res = orch.ejecutar_agente(PEDIDO, max_pasos=3)
    plan = autoreparacion.cargar_plan(str(res["plan_id"]))

    _, final = autoreparacion._simular_cambio(
        plan.cambios[0], raiz=dock_con_etiqueta
    )

    assert 'QLabel("ATENEA")' not in final
    assert "self.lbl_brand" not in final
    assert "self.orbe = AteneaOrbWidget" in final


def test_el_validador_no_trata_descripciones_como_argumentos_pytest(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    plan = autoreparacion.proponer_plan(
        titulo="Sin cambios",
        que_fallo="Descripciones humanas no son rutas.",
        que_hara="Ignorarlas.",
        cambios=[{
            "ruta_relativa": "banco.py",
            "operacion": "crear",
            "descripcion": "Archivo temporal de prueba",
            "contenido_nuevo": "VALOR = 1\n",
        }],
        pruebas_validar=[
            "py_compile del archivo editado",
            "pytest tests/que_no_existe.py",
        ],
        raiz=tmp_path,
    )
    (tmp_path / "banco.py").write_text("VALOR = 1\n", encoding="utf-8")
    ok, errores = autoreparacion._validar_post_cambios(plan, raiz=tmp_path)
    assert ok is True
    assert errores == []


def test_el_fallback_tkinter_quita_solo_la_etiqueta(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    app_dir = tmp_path / "AteneaApp"
    modulo = app_dir / "app" / "voz" / "overlay_local.py"
    modulo.parent.mkdir(parents=True)
    modulo.write_text(
        "def construir_dock():\n"
        "    tk.Label(\n"
        "        brand_frame,\n"
        '        text="ATENEA",\n'
        "        bg=BG_CARD,\n"
        '    ).pack(side="left")\n'
        '    dot = tk.Label(brand_frame, text="●")\n'
        "    return dot\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", app_dir)
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=ejecutor_con_lectura_real,
        origen="api",
    )
    res = orch.ejecutar_agente(
        "Quita el texto ATENEA del overlay local de voz (Tkinter)",
        max_pasos=3,
    )

    plan = autoreparacion.cargar_plan(str(res["plan_id"]))
    assert plan.cambios[0].ruta_relativa == "app/voz/overlay_local.py"
    assert plan.cambios[0].buscar.strip() == 'text="ATENEA",'
    _, final = autoreparacion._simular_cambio(plan.cambios[0], raiz=app_dir)
    assert 'text="ATENEA"' not in final
    assert "tk.Label(" in final
    assert "●" in final


def test_la_validacion_no_filtra_el_estado_real_al_subproceso(tmp_path, monkeypatch):
    """Un pytest/import hijo no debe poder revertir la transacción en curso."""
    entornos_vistos: list[str] = []

    class Proceso:
        returncode = 0
        stdout = ""
        stderr = ""

    def falso_run(cmd, **kwargs):
        entornos_vistos.append(str(kwargs.get("env", {}).get("LOCALAPPDATA", "")))
        return Proceso()

    monkeypatch.setattr(autoreparacion.subprocess, "run", falso_run)
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", tmp_path)
    pruebas = tmp_path / "tests" / "test_dummy.py"
    pruebas.parent.mkdir()
    pruebas.write_text("def test_dummy():\n    assert True\n", encoding="utf-8")
    plan = autoreparacion.proponer_plan(
        titulo="Aislamiento",
        que_fallo="El subproceso heredaba LOCALAPPDATA.",
        que_hara="Aislar el entorno de validación.",
        cambios=[{
            "ruta_relativa": "modulo.py",
            "operacion": "crear",
            "contenido_nuevo": "VALOR = 1\n",
        }],
        pruebas_validar=["pytest tests/test_dummy.py"],
        raiz=tmp_path,
    )
    (tmp_path / "modulo.py").write_text("VALOR = 1\n", encoding="utf-8")

    ok, errores = autoreparacion._validar_post_cambios(plan, raiz=tmp_path)

    assert ok is True, errores
    assert len(entornos_vistos) == 2  # import smoke-test + pytest
    assert all(path and path != os.environ.get("LOCALAPPDATA") for path in entornos_vistos)


def test_el_bloque_leido_es_crudo_y_serve_para_el_plan(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    app_dir = tmp_path / "AteneaApp"
    modulo = app_dir / "app" / "ui" / "overlay_dock.py"
    modulo.parent.mkdir(parents=True)
    modulo.write_text(
        'class OverlayDock:\n'
        '    lbl_brand = QLabel("ATENEA")\n'
        '    orbe = OrbeWidget()\n',
        encoding="utf-8",
    )

    leido = autoreparacion.leer_codigo_app(
        "app/ui/overlay_dock.py", buscar="ATENEA", raiz=app_dir
    )
    assert leido["coincidencias"] == [2]
    assert "2:" not in leido["contenido"]
    assert 'lbl_brand = QLabel("ATENEA")' in leido["contenido"]

    bloque = next(
        linea for linea in leido["contenido"].splitlines() if "ATENEA" in linea
    )
    plan = autoreparacion.proponer_plan(
        titulo="Quitar ATENEA del overlay",
        que_fallo="La barra muestra el nombre además de la esfera.",
        que_hara="Quitar la etiqueta y dejar solo el orbe.",
        cambios=[{
            "ruta_relativa": "app/ui/overlay_dock.py",
            "operacion": "editar",
            "descripcion": "Eliminar la etiqueta ATENEA",
            "buscar": bloque,
            "reemplazo": "",
        }],
        raiz=app_dir,
    )
    assert plan.cambios[0].buscar == bloque
    assert '-    lbl_brand = QLabel("ATENEA")' in plan.diffs_previos["app/ui/overlay_dock.py"]


def test_chat_expone_el_plan_al_panel(cliente, monkeypatch):
    client, orch = cliente
    vistos: dict[str, Any] = {}

    def falso_agente(texto: str, **kwargs: Any) -> dict[str, Any]:
        vistos["texto"] = texto
        vistos["seguimiento"] = kwargs.get("seguimiento_agente")
        return {
            "ok": True,
            "estado": "pendiente_permiso_reparacion",
            "plan_id": "rep_prueba_1234",
            "informe": "### Informe de Modo Seguro\n¿Me das permiso?",
            "respuesta": "### Informe de Modo Seguro\n¿Me das permiso?",
            "pasos": [{"accion": "proponer_autorreparacion", "ok": True}],
        }

    monkeypatch.setattr(orch, "ejecutar_agente", falso_agente)
    r = client.post(
        "/chat",
        json={"texto": PEDIDO},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["reparacion"]["plan_id"] == "rep_prueba_1234"
    assert cuerpo["reparacion"]["estado"] == "pendiente_permiso"
    assert vistos["texto"] == PEDIDO
    assert vistos["seguimiento"] is False


def test_el_hazlo_aplica_el_plan_pendiente_con_permiso_explicito(cliente, monkeypatch):
    """El 'hazlo' de la prueba de Atenea ejecuta el plan, no inventa un 'listo'."""
    client, orch = cliente
    creado = client.post(
        "/chats",
        json={"titulo": "Prueba overlay"},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()["chat"]
    cid = str(creado["id"])
    client.post(
        "/chat/mensaje_asistente",
        json={"chat_id": cid, "mensaje": OFERTA},
        headers={"X-Atenea-Token": "tok-123"},
    )

    vistos: dict[str, Any] = {}
    monkeypatch.setattr(
        autoreparacion,
        "listar_planes",
        lambda limite=5: [{"plan_id": "rep_ok", "estado": "pendiente_permiso"}],
    )

    def falso_ejecutar(plan_id: str, permiso_explicito: bool = False):
        vistos["plan_id"] = plan_id
        vistos["permiso"] = permiso_explicito
        return {
            "ok": True,
            "estado": "aplicado",
            "mensaje": "Cambio aplicado y verificado en Modo Seguro.",
            # Sin archivos de overlay: este test valida la autorización, no
            # debe reiniciar el overlay real del escritorio.
            "archivos_modificados": [],
        }

    monkeypatch.setattr(autoreparacion, "ejecutar_plan", falso_ejecutar)
    monkeypatch.setattr(
        orch,
        "ejecutar_agente",
        lambda *a, **k: pytest.fail("El 'hazlo' no debe volver al modelo conversacional"),
    )

    r = client.post(
        "/chat",
        json={"texto": "hazlo", "chat_id": cid},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert vistos == {"plan_id": "rep_ok", "permiso": True}
    assert "Cambio aplicado y verificado" in str(
        cuerpo.get("mensaje") or cuerpo.get("respuesta") or ""
    )
    assert cuerpo["agente"]["estado"] == "aplicado"


def test_el_chat_abre_el_agente_para_un_cambio_cualquiera(cliente, monkeypatch):
    """El reporte real del usuario no se responde solo con prosa."""
    client, orch = cliente
    vistos: dict[str, Any] = {}

    def falso_agente(texto: str, **kwargs: Any) -> dict[str, Any]:
        vistos["texto"] = texto
        return {
            "estado": "pendiente_permiso_reparacion",
            "plan_id": "rep_generico",
            "informe": "### Informe de Modo Seguro\n¿Me das permiso?",
            "respuesta": "### Informe de Modo Seguro\n¿Me das permiso?",
            "pasos": [{"accion": "proponer_autorreparacion", "ok": True}],
        }

    monkeypatch.setattr(orch, "ejecutar_agente", falso_agente)
    r = client.post(
        "/chat",
        json={"texto": PEDIDO_LOCAL},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert vistos["texto"] == PEDIDO_LOCAL
    assert cuerpo["reparacion"]["plan_id"] == "rep_generico"
    assert "ya lo ajust" not in str(cuerpo.get("mensaje") or "").lower()


@pytest.mark.parametrize("pedido", [
    "Quita el texto secundario de tu app",
    "Arregla el bug en C:/Users/ifgom/Documents/Atenea-Pruebas",
])
def test_el_chat_no_publica_un_ya_lo_hice_sin_escritura_real(
    cliente, monkeypatch, pedido
):
    """Ni el agente puede cerrar en 'ya lo hice' con solo lecturas.

    La red es global: vale para la app y para proyectos del usuario. No
    depende del componente ni de cómo esté escrito el pedido.
    """
    client, orch = cliente
    monkeypatch.setattr(
        orch,
        "ejecutar_agente",
        lambda *a, **k: {
            "estado": "completado",
            "respuesta": "Ya lo ajusté. Edité el código y borré la etiqueta.",
            "pasos": [{"accion": "leer_codigo_app", "ok": True}],
        },
    )
    r = client.post(
        "/chat",
        json={"texto": pedido},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    mensaje = str(r.json().get("mensaje") or "")
    assert "No hice ese cambio" in mensaje
    assert "Ya lo ajusté" not in mensaje


def test_la_red_tambien_cubre_la_conversacion_pura(cliente, monkeypatch):
    """Aunque no se abra el agente, una prosa con 'ya lo hice' se corrige."""
    client, orch = cliente
    falsa = ("Ya lo ajusté. Edité el código y borré la etiqueta.", "")
    monkeypatch.setattr(
        orch, "responder_conversacion_compacta", lambda *a, **k: falsa
    )
    monkeypatch.setattr(
        orch, "responder_conversacion_detalle", lambda *a, **k: falsa
    )
    r = client.post(
        "/chat",
        json={"texto": "¿Ya terminaste el cambio que te pedí?"},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    mensaje = str(r.json().get("mensaje") or "")
    assert "No hice ese cambio" in mensaje
    assert "Ya lo ajusté" not in mensaje
