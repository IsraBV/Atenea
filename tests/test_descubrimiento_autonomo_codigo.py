"""El agente descubre por dónde buscar en vez de recibir la ruta escrita.

Cubre dos mundos distintos:
- código propio de Atenea (autorreparación en Modo Seguro);
- proyectos de programación del usuario (solo lectura, carpetas autorizadas).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import skills
from core import autoreparacion, descubrimiento, intencion_agente, mapa_app, progreso, schemas
from core.audit_log import RegistroAuditoria
from core.permissions import Config, Permisos
from core.orchestrator import Orquestador

PEDIDO = "Quita el texto ATENEA del overlay y deja solo la esfera"


class CerebroSoloProsa:
    nombre = "solo_prosa"

    def interpretar(self, texto: str):
        from core.schemas import Propuesta

        return Propuesta(accion="conversacion", parametros={"texto": texto})

    def decidir_paso_agente(self, texto: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "tipo": "respuesta",
            "razonamiento": "El modelo local no emite herramientas.",
            "respuesta": "Ya casi está... listo.",
        }


def _ejecutor(accion: str, parametros: Any, permisos: Any) -> Any:
    return skills.ejecutar(accion, parametros, permisos)


def _crear_overlays(raiz: Path) -> None:
    dock = raiz / "app" / "ui" / "overlay_dock.py"
    dock.parent.mkdir(parents=True)
    dock.write_text(
        "class OverlayDock:\n"
        "    def build(self):\n"
        '        self.lbl_brand = QLabel("ATENEA")\n'
        "        self.lbl_brand.setStyleSheet(\"color: white\")\n"
        "        bp_lay.addWidget(self.lbl_brand)\n"
        "        self.orbe = AteneaOrbWidget(26)\n",
        encoding="utf-8",
    )
    tk = raiz / "app" / "voz" / "overlay_local.py"
    tk.parent.mkdir(parents=True)
    tk.write_text(
        "def construir_dock():\n"
        "    tk.Label(\n"
        '        text="ATENEA",\n'
        "    ).pack()\n"
        '    tk.Label(brand_frame, text="●")\n',
        encoding="utf-8",
    )


def test_la_busqueda_encuentra_el_archivo_sin_conocer_la_ruta(tmp_path, monkeypatch):
    raiz = tmp_path / "AteneaApp"
    _crear_overlays(raiz)
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", raiz)

    datos = autoreparacion.buscar_en_codigo_app("ATENEA")

    assert datos["rutas_sugeridas"]
    # El literal dentro de un widget gana al texto suelto de un comentario.
    assert "app/voz/overlay_local.py" in datos["rutas_sugeridas"]
    assert "app/ui/overlay_dock.py" in datos["rutas_sugeridas"]


def test_un_comentario_no_se_confunde_con_la_etiqueta_visible(tmp_path, monkeypatch):
    raiz = tmp_path / "AteneaApp"
    modulo = raiz / "app" / "ui" / "overlay_dock.py"
    modulo.parent.mkdir(parents=True)
    modulo.write_text('# Brand pill: nombre ATENEA + esfera\nx = 1\n', encoding="utf-8")
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", raiz)

    # El descubrimiento lo reporta (con baja puntuación) pero el plan no se
    # construye sobre un comentario.
    datos = descubrimiento.buscar("ATENEA", raiz=raiz, extensiones={".py"})
    encontrado = next(d for d in datos["archivos"] if d["ruta_relativa"].endswith("overlay_dock.py"))
    assert encontrado["coincidencias_codigo"] == 0
    pid = progreso.iniciar("p-read-app-code")
    try:
        leido = autoreparacion.leer_codigo_app(
            "app/ui/overlay_dock.py", buscar="ATENEA"
        )
        actividades = progreso.obtener_pasos(pid)
    finally:
        progreso.finalizar(pid)
    assert leido["coincidencias"]
    lectura = next(p for p in actividades if p.get("categoria") == "archivo_leido")
    assert lectura["recurso"] == "app/ui/overlay_dock.py"
    assert "ATENEA" not in lectura["detalle"]
    assert Orquestador._bloque_visible("app/ui/overlay_dock.py", ["ATENEA"]) is None


def test_un_plan_agrupa_ambas_implementaciones_del_overlay(tmp_path, monkeypatch):
    raiz = tmp_path / "AteneaApp"
    _crear_overlays(raiz)
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", raiz)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=_ejecutor,
        origen="api",
    )

    res = orch.ejecutar_agente(PEDIDO, max_pasos=3)

    assert res["estado"] == "pendiente_permiso_reparacion"
    plan = autoreparacion.cargar_plan(str(res["plan_id"]))
    rutas = {c.ruta_relativa for c in plan.cambios}
    assert rutas == {"app/ui/overlay_dock.py", "app/voz/overlay_local.py"}
    assert all('ATENEA' in c.buscar for c in plan.cambios)


def test_el_pedido_especifico_de_voz_no_arrastra_el_dock(tmp_path, monkeypatch):
    raiz = tmp_path / "AteneaApp"
    _crear_overlays(raiz)
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", raiz)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=_ejecutor,
        origen="api",
    )

    res = orch.ejecutar_agente(
        "Quita el texto ATENEA del overlay local de voz (Tkinter)", max_pasos=3
    )
    plan = autoreparacion.cargar_plan(str(res["plan_id"]))

    assert [c.ruta_relativa for c in plan.cambios] == ["app/voz/overlay_local.py"]


def test_el_proyecto_del_usuario_se_explora_sin_decirle_el_archivo(tmp_path, monkeypatch):
    proyecto = tmp_path / "mi_proyecto"
    fuente = proyecto / "src" / "ui" / "panel.py"
    fuente.parent.mkdir(parents=True)
    fuente.write_text(
        "class Panel:\n"
        '    titulo = "VALOR"\n'
        "    def mostrar(self):\n"
        "        return self.titulo\n",
        encoding="utf-8",
    )
    secreto = proyecto / "token.txt"
    secreto.write_text("VALOR = secreto\n", encoding="utf-8")
    antes = {p.relative_to(proyecto).as_posix() for p in proyecto.rglob("*")}
    permisos = Permisos(Config(modo_estricto=False, carpetas=[proyecto]))

    parametros = schemas.validar(
        "buscar_en_proyecto", {"consulta": "VALOR", "carpeta": str(proyecto)}
    )
    resultado = skills.ejecutar("buscar_en_proyecto", parametros, permisos)

    assert resultado["status"] == "ok"
    assert resultado["rutas_sugeridas"][0] == "src/ui/panel.py"
    assert "token.txt" not in resultado["rutas_sugeridas"]
    assert "panel" in resultado["mapa"].lower()
    despues = {p.relative_to(proyecto).as_posix() for p in proyecto.rglob("*")}
    assert antes == despues, "la exploración no puede escribir en el proyecto"


def test_la_exploracion_no_sale_de_las_carpetas_autorizadas(tmp_path):
    proyecto = tmp_path / "autorizado"
    proyecto.mkdir()
    (proyecto / "codigo.py").write_text("VALOR = 1\n", encoding="utf-8")
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "privado.py").write_text("VALOR = secreto\n", encoding="utf-8")
    permisos = Permisos(Config(modo_estricto=False, carpetas=[proyecto]))

    parametros = schemas.validar(
        "buscar_en_proyecto", {"consulta": "VALOR", "carpeta": str(fuera)}
    )
    resultado = skills.ejecutar("buscar_en_proyecto", parametros, permisos)

    assert resultado["status"] == "error"
    assert "autorizadas" in resultado["error"]
    assert "privado.py" not in str(resultado)


def test_un_archivo_concreto_se_resuelve_a_su_carpeta_autorizada(tmp_path):
    proyecto = tmp_path / "autorizado"
    fuente = proyecto / "src" / "panel.py"
    fuente.parent.mkdir(parents=True)
    fuente.write_text("VALOR = 1\n", encoding="utf-8")
    permisos = Permisos(Config(modo_estricto=False, carpetas=[proyecto]))

    parametros = schemas.validar(
        "buscar_en_proyecto", {"consulta": "VALOR", "carpeta": str(fuente)}
    )
    resultado = skills.ejecutar("buscar_en_proyecto", parametros, permisos)

    assert resultado["status"] == "ok"
    assert resultado["raiz"] == str(fuente.parent)
    assert resultado["rutas_sugeridas"] == ["panel.py"]


def test_clasificador_separa_proyecto_y_app():
    assert intencion_agente.es_tarea_proyecto(PEDIDO) is False
    assert intencion_agente.es_tarea_proyecto(
        "Arregla el bug en C:/Users/algo/mi_proyecto/src/main.py"
    ) is True
    assert intencion_agente.ruta_proyecto(
        "Revisa C:/Users/algo/mi_proyecto/src/main.py"
    ) == "C:/Users/algo/mi_proyecto/src/main.py"
    assert intencion_agente.es_consulta_programacion(
        "¿Cómo se usa useMemo en React?"
    )
    assert intencion_agente.requiere_agente(
        "¿Cómo se usa useMemo en React?"
    )


def test_pregunta_programacion_sin_aprendizaje_dispara_busqueda_web(tmp_path):
    acciones = []

    def ejecutar(accion, parametros, permisos):
        acciones.append(accion)
        if accion == "consultar_aprendizaje_programacion":
            return {"status": "ok", "aprendizajes": []}
        if accion == "investigar_programacion":
            return {
                "status": "ok",
                "fuentes": [
                    {"url": "https://react.dev/reference/react/useMemo"},
                    {"url": "https://developer.mozilla.org/"},
                ],
            }
        return skills.ejecutar(accion, parametros, permisos)

    orch = Orquestador(
        permisos=Permisos(
            Config(
                modo_estricto=False,
                internet_habilitado=True,
                carpetas=[tmp_path],
            )
        ),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=ejecutar,
        origen="api",
    )
    resultado = orch.ejecutar_agente(
        "¿Cómo se usa useMemo en React?", max_pasos=3
    )

    assert resultado["ok"] is True
    assert acciones[:2] == [
        "consultar_aprendizaje_programacion",
        "investigar_programacion",
    ]


def test_el_agente_explora_y_lee_el_proyecto_antes_de_responder(tmp_path, monkeypatch):
    proyecto = tmp_path / "mi_proyecto"
    fuente = proyecto / "src" / "ui" / "panel.py"
    fuente.parent.mkdir(parents=True)
    fuente.write_text('VALOR = "visible"\n', encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, carpetas=[proyecto])),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSoloProsa(),
        ejecutor=_ejecutor,
        origen="api",
    )

    res = orch.ejecutar_agente(
        f"Analiza el proyecto en {proyecto} y dime dónde está VALOR", max_pasos=4
    )

    acciones = [p["accion"] for p in res["pasos"]]
    assert "buscar_en_proyecto" in acciones
    assert "leer_archivo" in acciones
    assert "Ya casi está" not in str(res.get("respuesta") or "")


def test_el_mapa_se_deriva_del_ast_y_no_es_una_lista_fija(tmp_path):
    raiz = tmp_path / "proyecto_nuevo"
    modulo = raiz / "modulo_inventado.py"
    raiz.mkdir()
    modulo.write_text(
        "class RobotCocina:\n"
        "    def preparar(self):\n"
        "        return 'listo'\n",
        encoding="utf-8",
    )

    mapa = mapa_app.generar_mapa(raiz, raiz / "mapa.json", guardar=False)

    assert not (raiz / "mapa.json").exists()
    nombres = {c["ruta"] for c in mapa["componentes"]}
    assert "modulo_inventado.py" in nombres
    assert "robotcocina" in mapa["indice"]
    assert "modulo_inventado.py" in mapa["indice"]["robotcocina"]
