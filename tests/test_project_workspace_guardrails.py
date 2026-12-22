"""Pruebas unitarias de integracion Fase 2: guardarrailes y runners en project_workspace."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core import project_workspace


def _usar_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_workspace, "RUTA_INDICE", tmp_path / "workspace.db")
    monkeypatch.setattr(project_workspace, "DIR_RESPALDOS", tmp_path / "backups")


def test_diagnosticar_herramientas_detecta_flutter_gradle_y_runners(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "mobile_demo"
    (root / "test").mkdir(parents=True)
    (root / "android").mkdir(parents=True)
    (root / "pubspec.yaml").write_text("name: atenea_desklink\n", encoding="utf-8")
    (root / "android" / "build.gradle.kts").write_text("plugins {}\n", encoding="utf-8")
    gradlew = root / "android" / ("gradlew.bat" if project_workspace.os.name == "nt" else "gradlew")
    gradlew.write_text("@echo off\n", encoding="utf-8")

    monkeypatch.setattr(
        project_workspace,
        "resolver_flutter",
        lambda: "C:/flutter/bin/flutter.bat",
    )

    diag = project_workspace.diagnosticar_herramientas(root)
    nombres = {h["nombre"]: h for h in diag["requeridas"]}
    assert "Flutter SDK" in nombres
    assert nombres["Flutter SDK"]["disponible"] is True
    assert nombres["Flutter SDK"]["ruta"] == "C:/flutter/bin/flutter.bat"
    assert "Gradle (Android)" in nombres
    assert nombres["Gradle (Android)"]["disponible"] is True
    assert nombres["Gradle (Android)"]["ruta"] == str(gradlew)
    assert diag["faltantes"] == []
    assert diag["runners_pruebas"] == [
        "flutter_analyze",
        "flutter_test",
        "flutter_build_apk",
        "gradle_compile_kotlin",
    ]


def test_diagnosticar_herramientas_detecta_ruff_solo_cuando_esta_configurado(
    tmp_path: Path,
) -> None:
    sin_ruff = tmp_path / "py_sin_ruff"
    sin_ruff.mkdir()
    (sin_ruff / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    diag_sin = project_workspace.diagnosticar_herramientas(sin_ruff)
    assert diag_sin["runners_pruebas"] == ["pytest"]
    assert all(h["nombre"] != "Ruff" for h in diag_sin["requeridas"])

    con_ruff = tmp_path / "py_con_ruff"
    con_ruff.mkdir()
    (con_ruff / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\n\n[tool.ruff]\nline-length = 100\n",
        encoding="utf-8",
    )
    diag_con = project_workspace.diagnosticar_herramientas(con_ruff)
    assert diag_con["runners_pruebas"] == ["pytest", "ruff"]
    assert any(h["nombre"] == "Ruff" for h in diag_con["requeridas"])


def test_project_workspace_bloquea_reescritura_y_guardarrailes_en_preview_y_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "atenea_desklink"
    (root / "lib").mkdir(parents=True)
    grande = root / "lib" / "desklink_api.dart"
    grande.write_text(
        "\n".join(
            ["class DeskLinkApi {"]
            + [f"  final int f{i} = {i};" for i in range(22)]
            + ["  String url(String id, String token) => '/api/descargar/$id?token=$token';", "}"]
        )
        + "\n",
        encoding="utf-8",
    )

    # 1) Bloqueo de contenido completo en archivo >= 20 lineas sin permiso explicito
    with pytest.raises(ValueError, match="reescritura completa bloqueada"):
        project_workspace.preparar_revision(
            root,
            [{"ruta_relativa": "lib/desklink_api.dart", "contenido": "class X {}\n"}],
        )

    # 2) Bloqueo de simbolo prohibido (sessionId en contrato desklink)
    with pytest.raises(ValueError, match="guardarrailes"):
        project_workspace.aplicar_cambios(
            root,
            [
                {
                    "ruta_relativa": "lib/desklink_api.dart",
                    "ediciones": [
                        {
                            "buscar": "  String url(String id, String token) => '/api/descargar/$id?token=$token';",
                            "reemplazar": "  String url(String id, String sessionId) => '/api/archivos/descargar/$id';",
                        }
                    ],
                }
            ],
        )

    # 3) Parche valido pasa guardarrailes y se aplica con transaccion
    res = project_workspace.aplicar_cambios(
        root,
        [
            {
                "ruta_relativa": "lib/desklink_api.dart",
                "firmas_protegidas": ["class DeskLinkApi {"],
                "ediciones": [
                    {
                        "buscar": "  final int f0 = 0;",
                        "reemplazar": "  final int f0 = 100;",
                    }
                ],
            }
        ],
    )
    assert res["status"] == "aplicado"
    assert "final int f0 = 100;" in grande.read_text(encoding="utf-8")


def test_ejecutar_pruebas_devuelve_error_compacto_y_resuelve_flutter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "mobile_app"
    root.mkdir()
    (root / "pubspec.yaml").write_text("name: demo\n", encoding="utf-8")
    monkeypatch.setattr(project_workspace, "resolver_flutter", lambda: "C:/flutter/bin/flutter.bat")

    llamadas: list[tuple[list[str], dict]] = []

    def fake_run(cmd, **kwargs):
        llamadas.append((cmd, kwargs))
        return SimpleNamespace(
            returncode=1,
            stdout="Analyzing mobile_app...\nerror • lib/main.dart:10:5 • Undefined name 'foo'.\n",
            stderr="",
        )

    monkeypatch.setattr(project_workspace.subprocess, "run", fake_run)
    res = project_workspace.ejecutar_pruebas(root, "flutter_analyze")
    assert res["status"] == "fallo"
    assert llamadas[0][0] == ["C:/flutter/bin/flutter.bat", "analyze"]
    assert llamadas[0][1]["shell"] is False
    assert "Undefined name 'foo'" in res["error_compacto"]
