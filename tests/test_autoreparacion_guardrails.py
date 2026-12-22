"""Pruebas unitarias de Fase 3: integracion de code_guardrails en core.autoreparacion."""
from __future__ import annotations

from pathlib import Path

import pytest

from core import autoreparacion
from core.guardrail_promotion import promover_regla_manual


def test_simular_cambio_exige_bloque_unico_y_conserva_crlf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    app_dir = tmp_path / "AteneaApp"
    app_dir.mkdir()
    archivo = app_dir / "mod.py"
    archivo.write_bytes(b"A = 1\r\nREP = 0\r\nREP = 0\r\nFIN = 9\r\n")

    # Bloque ambiguo (aparece 2 veces) -> rechazado antes de proponer
    with pytest.raises(autoreparacion.ErrorAutorreparacion, match="ambiguo"):
        autoreparacion.proponer_plan(
            titulo="Ambiguo",
            que_fallo="test",
            que_hara="test",
            cambios=[
                {
                    "ruta_relativa": "mod.py",
                    "operacion": "editar",
                    "descripcion": "editar ambiguo",
                    "buscar": "REP = 0",
                    "reemplazo": "REP = 1",
                }
            ],
            raiz=app_dir,
        )

    # Parche unico con contexto -> conserva CRLF intacto tras ejecutar
    plan = autoreparacion.proponer_plan(
        titulo="Unico CRLF",
        que_fallo="test",
        que_hara="actualizar primera coincidencia",
        cambios=[
            {
                "ruta_relativa": "mod.py",
                "operacion": "editar",
                "descripcion": "editar unico",
                "buscar": "A = 1\nREP = 0",
                "reemplazo": "A = 1\nREP = 2",
            }
        ],
        raiz=app_dir,
    )
    res = autoreparacion.ejecutar_plan(
        plan.plan_id,
        permiso_explicito=True,
        raiz=app_dir,
        ejecutar_pytest=False,
        actualizar_integridad=False,
    )
    assert res["ok"] is True
    assert archivo.read_bytes() == b"A = 1\r\nREP = 2\r\nREP = 0\r\nFIN = 9\r\n"


def test_autoreparacion_bloquea_reescritura_grande_firmas_y_reglas_promovidas(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    dir_prom = tmp_path / "localdata" / "Atenea" / "guardrail_rules"
    promover_regla_manual(
        regla_id="no_invented_helper",
        patron=r"\binvented_helper\s*\(",
        mensaje="PROHIBIDO `invented_helper()` (regla promovida).",
        stacks=["python"],
        dir_base=dir_prom,
    )

    app_dir = tmp_path / "AteneaApp"
    app_dir.mkdir()
    grande = app_dir / "grande.py"
    grande.write_text(
        "def firma_clave() -> int:\n    return 1\n"
        + "\n".join(f"V{i} = {i}" for i in range(25))
        + "\n",
        encoding="utf-8",
    )

    # 1) Bloqueo de reemplazo completo en archivo >= 20 lineas sin permiso explicito
    with pytest.raises(autoreparacion.ErrorAutorreparacion, match="reescritura completa"):
        autoreparacion.proponer_plan(
            titulo="Reescribir todo",
            que_fallo="test",
            que_hara="test",
            cambios=[
                {
                    "ruta_relativa": "grande.py",
                    "operacion": "reemplazar",
                    "descripcion": "reescritura no permitida",
                    "contenido_nuevo": "X = 1\n",
                }
            ],
            raiz=app_dir,
        )

    # 2) Bloqueo de firma protegida rota
    with pytest.raises(autoreparacion.ErrorAutorreparacion, match="firma_protegida_rota"):
        autoreparacion.proponer_plan(
            titulo="Romper firma",
            que_fallo="test",
            que_hara="test",
            cambios=[
                {
                    "ruta_relativa": "grande.py",
                    "operacion": "editar",
                    "descripcion": "cambiar firma",
                    "buscar": "def firma_clave() -> int:",
                    "reemplazo": "def otra_firma() -> int:",
                    "firmas_protegidas": ["def firma_clave() -> int:"],
                }
            ],
            raiz=app_dir,
        )

    # 3) Bloqueo de simbolo promovido (Fase 5) en linea nueva
    with pytest.raises(autoreparacion.ErrorAutorreparacion, match="no_invented_helper"):
        autoreparacion.proponer_plan(
            titulo="Usar helper prohibido",
            que_fallo="test",
            que_hara="test",
            cambios=[
                {
                    "ruta_relativa": "grande.py",
                    "operacion": "editar",
                    "descripcion": "llamar helper alucinado",
                    "buscar": "V0 = 0",
                    "reemplazo": "V0 = invented_helper()",
                }
            ],
            raiz=app_dir,
        )


def test_validar_post_cambios_atrapa_nombre_indefinido_con_ruff_y_revierte(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    app_dir = tmp_path / "AteneaApp"
    app_dir.mkdir()
    archivo = app_dir / "logica.py"
    orig = "def calcular(x: int) -> int:\n    return x + 1\n"
    archivo.write_text(orig, encoding="utf-8")

    plan = autoreparacion.proponer_plan(
        titulo="Nombre indefinido",
        que_fallo="test ruff E9/F",
        que_hara="introducir nombre indefinido que compila AST pero falla ruff F821",
        cambios=[
            {
                "ruta_relativa": "logica.py",
                "operacion": "editar",
                "descripcion": "usar variable inexistente",
                "buscar": "    return x + 1",
                "reemplazo": "    return variable_inexistente + 1",
            }
        ],
        raiz=app_dir,
    )
    res = autoreparacion.ejecutar_plan(
        plan.plan_id,
        permiso_explicito=True,
        raiz=app_dir,
        ejecutar_pytest=False,
        actualizar_integridad=False,
    )
    assert res["ok"] is False
    assert res["estado"] == "revertido"
    assert "F821" in res.get("error_compacto", "") or "variable_inexistente" in res.get(
        "error_compacto", ""
    )
    assert archivo.read_text(encoding="utf-8") == orig


def test_wip_extensiones_permitidas_se_conserva_intacto() -> None:
    for ext in (".qss", ".ini", ".cfg", ".ps1", ".bat", ".cmd", ".ts", ".tsx", ".jsx", ".glsl", ".svg"):
        assert ext in autoreparacion._EXTENSIONES_PERMITIDAS
