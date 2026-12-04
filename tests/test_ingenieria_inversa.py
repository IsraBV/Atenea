"""Pruebas de la skill de ingeniería inversa defensiva.

Todo se construye en ``tmp_path``: nunca se toca el EXE/torrent reales ni se
ejecuta ningún artefacto. Se valida el contrato del orquestador, la auditoría
de proyectos fuente, el parser bencode, el inventario ZIP, los IOCs y la
allowlist de REA.
"""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from brain.rules import CerebroReglas
from core.schemas import ParamAnalizarIngenieriaInversa, validar
from core.tool_registry import listar_herramientas_disponibles
from skills.ingenieria_inversa import (
    _bdecode,
    analizar_binario,
    analizar_ingenieria_inversa,
    analizar_pe,
    auditar_proyecto_portabilidad,
    desensamblar_pe,
    detectar_formato,
    ejecutar_rea,
    extraer_indicadores,
    inventariar_torrent,
    inventariar_zip,
)


# --------------------------------------------------------------------------- #
# Utilidades de construcción
# --------------------------------------------------------------------------- #
def _bstr(valor: str) -> bytes:
    crudo = valor.encode("utf-8")
    return str(len(crudo)).encode() + b":" + crudo


def _bencode(valor: object) -> bytes:
    if isinstance(valor, int):
        return b"i" + str(valor).encode() + b"e"
    if isinstance(valor, bytes):
        return str(len(valor)).encode() + b":" + valor
    if isinstance(valor, str):
        return _bstr(valor)
    if isinstance(valor, list):
        return b"l" + b"".join(_bencode(v) for v in valor) + b"e"
    if isinstance(valor, dict):
        cuerpo = b""
        for clave in sorted(valor):
            cuerpo += _bstr(clave) + _bencode(valor[clave])
        return b"d" + cuerpo + b"e"
    raise TypeError(type(valor))


def _pe_minimo() -> bytes:
    """PE32+ x64 con una sola sección .text ejecutable de solo lectura."""
    datos = bytearray(0x400)
    datos[0:2] = b"MZ"
    struct.pack_into("<I", datos, 0x3C, 0x40)

    datos[0x40:0x44] = b"PE\x00\x00"
    # COFF: machine, secciones, timestamp, ptr simbolos, num simbolos,
    # tamano optional header, caracteristicas.
    struct.pack_into("<HHIIIHH", datos, 0x44, 0x8664, 1, 0, 0, 0, 0xF0, 0x22)

    opt = 0x58
    struct.pack_into("<H", datos, opt, 0x20B)          # PE32+
    struct.pack_into("<I", datos, opt + 16, 0x1000)    # entry point
    struct.pack_into("<Q", datos, opt + 24, 0x140000000)  # image base
    struct.pack_into("<I", datos, opt + 32, 0x1000)    # section alignment
    struct.pack_into("<I", datos, opt + 36, 0x200)     # file alignment
    struct.pack_into("<I", datos, opt + 56, 0x2000)    # size of image
    struct.pack_into("<I", datos, opt + 60, 0x200)     # size of headers
    struct.pack_into("<H", datos, opt + 68, 2)         # GUI
    struct.pack_into("<H", datos, opt + 70, 0x0140)    # ASLR + DEP
    struct.pack_into("<I", datos, opt + 108, 16)       # numero de directorios

    seccion = opt + 0xF0
    datos[seccion:seccion + 8] = b".text\x00\x00\x00"
    struct.pack_into("<IIII", datos, seccion + 8, 0x1000, 0x1000, 0x200, 0x200)
    struct.pack_into("<I", datos, seccion + 36, 0x60000020)  # R-X
    return bytes(datos)


def _torrent(archivos: list[tuple[str, int]]) -> bytes:
    info = {
        "name": "GTA6.Xbox.v1.0.2.1-CYBERLEEK",
        "piece length": 16384,
        "pieces": b"A" * 20,
        "files": [{"path": ruta.split("/"), "length": tamano} for ruta, tamano in archivos],
    }
    meta = {
        "announce": "http://tracker.invalid/announce",
        "announce-list": [["http://tracker.invalid/announce", "udp://tracker2.invalid:80"]],
        "creation date": 1795118042,
        "created by": "prueba",
        "info": info,
    }
    return _bencode(meta)


# --------------------------------------------------------------------------- #
# Contrato del orquestador
# --------------------------------------------------------------------------- #
def test_schema_analizar_ingenieria_inversa_valido():
    param = validar(
        "analizar_ingenieria_inversa",
        {"accion": "analizar_binario", "objetivo": "C:\\test\\sospechoso.exe"},
    )
    assert isinstance(param, ParamAnalizarIngenieriaInversa)
    assert param.accion == "analizar_binario"
    assert param.escanear_defender is True


def test_catalogo_expone_acciones_validas_de_ingenieria_inversa():
    herramienta = next(
        h
        for h in listar_herramientas_disponibles(incluir_skills_dinamicas=False)
        if h["nombre"] == "analizar_ingenieria_inversa"
    )

    assert "'analizar_binario'" in herramienta["parametros"]
    assert "'desensamblar_binario'" in herramienta["parametros"]
    assert "accion='analizar_binario'" in herramienta["descripcion"]


def test_schema_estado_motor_sin_objetivo():
    param = validar("analizar_ingenieria_inversa", {"accion": "estado_motor"})
    assert param.objetivo == ""


def test_schema_auditoria_portabilidad_requiere_autorizacion_explicita(tmp_path: Path):
    param = validar(
        "analizar_ingenieria_inversa",
        {
            "accion": "auditar_proyecto_portabilidad",
            "objetivo": str(tmp_path),
        },
    )
    assert isinstance(param, ParamAnalizarIngenieriaInversa)
    assert param.autorizacion_confirmada is False


def test_schema_rechaza_objetivo_vacio_cuando_hace_falta():
    with pytest.raises(ValidationError):
        validar("analizar_ingenieria_inversa", {"accion": "analizar_binario"})


def test_schema_rechaza_campos_extra():
    with pytest.raises(ValidationError):
        validar(
            "analizar_ingenieria_inversa",
            {"accion": "analizar_binario", "objetivo": "x", "campo_fantasma": 1},
        )


def test_schema_rechaza_accion_desconocida():
    with pytest.raises(ValidationError):
        validar("analizar_ingenieria_inversa", {"accion": "ejecutar_el_exe", "objetivo": "x"})


def test_schema_desensamblado_limita_cantidad_de_instrucciones():
    with pytest.raises(ValidationError):
        validar(
            "analizar_ingenieria_inversa",
            {
                "accion": "desensamblar_binario",
                "objetivo": "muestra.exe",
                "max_instrucciones": 501,
            },
        )


@pytest.mark.parametrize(
    "texto",
    [
        "desensambla C:\\test\\muestra.exe",
        "analiza y desensambla C:\\test\\muestra.exe",
    ],
)
def test_router_reconoce_solicitud_de_desensamblado(texto: str):
    propuesta = CerebroReglas().interpretar(texto)

    assert propuesta is not None
    assert propuesta.accion == "analizar_ingenieria_inversa"
    assert propuesta.parametros["accion"] == "desensamblar_binario"
    assert propuesta.parametros["objetivo"] == "C:\\test\\muestra.exe"


# --------------------------------------------------------------------------- #
# Formato y PE
# --------------------------------------------------------------------------- #
def test_detectar_formato_pe(tmp_path: Path):
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(_pe_minimo())
    assert detectar_formato(ruta)["formato"].startswith("PE")


def test_analizar_pe_minimo(tmp_path: Path):
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(_pe_minimo())
    pe = analizar_pe(ruta)
    assert pe["es_pe"] is True
    assert pe["arquitectura"] == "x64 (AMD64)"
    assert pe["formato"] == "PE32+"
    assert pe["secciones"][0]["nombre"] == ".text"
    assert pe["secciones"][0]["permisos"] == "R-X"
    assert pe["secciones_wx"] == []
    assert pe["firmado"] is False
    assert pe["apto_windows"] is True


def test_informe_adjunto_analiza_pe_sin_ejecutarlo():
    from core.adjuntos_chat import generar_informe_estatico

    datos = bytearray(_pe_minimo())
    datos[0x200:0x202] = b"\x90\xc3"

    informe = generar_informe_estatico("muestra.exe", bytes(datos))

    assert "Archivo: muestra.exe" in informe
    assert "Detalles PE acotados" in informe
    assert "no se ejecutó ni se cargó como código" in informe.lower()
    assert "MZ\x00" not in informe


def test_analizar_pe_basura_no_revienta(tmp_path: Path):
    ruta = tmp_path / "basura.exe"
    ruta.write_bytes(b"MZ" + b"\x00" * 10)
    pe = analizar_pe(ruta)
    assert pe["es_pe"] is False


def test_desensamblar_pe_x64_desde_entrypoint(tmp_path: Path):
    pytest.importorskip("capstone")
    datos = bytearray(_pe_minimo())
    datos[0x200:0x20B] = b"\x55\x48\x89\xe5\xe8\x05\x00\x00\x00\x5d\xc3"
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(datos)

    res = desensamblar_pe(ruta, max_instrucciones=10)

    assert res["exito"] is True
    assert res["arquitectura"] == "x86-64"
    assert res["rva_inicio"] == 0x1000
    assert [ins["mnemonico"] for ins in res["instrucciones"][:5]] == [
        "push",
        "mov",
        "call",
        "pop",
        "ret",
    ]


def test_desensamblar_pe_x86(tmp_path: Path):
    pytest.importorskip("capstone")
    datos = bytearray(_pe_minimo())
    struct.pack_into("<H", datos, 0x44, 0x14C)
    struct.pack_into("<H", datos, 0x58, 0x10B)
    struct.pack_into("<I", datos, 0x58 + 28, 0x400000)
    datos[0x200:0x204] = b"\x55\x89\xe5\xc3"
    ruta = tmp_path / "muestra32.exe"
    ruta.write_bytes(datos)

    res = desensamblar_pe(ruta, max_instrucciones=10)

    assert res["exito"] is True
    assert res["arquitectura"] == "x86"
    assert res["direccion_virtual"] == "0x401000"
    assert [ins["mnemonico"] for ins in res["instrucciones"][:3]] == [
        "push",
        "mov",
        "ret",
    ]


def test_skill_devuelve_listado_desensamblado(tmp_path: Path):
    pytest.importorskip("capstone")
    datos = bytearray(_pe_minimo())
    datos[0x200:0x20B] = b"\x55\x48\x89\xe5\xe8\x05\x00\x00\x00\x5d\xc3"
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(datos)
    param = validar(
        "analizar_ingenieria_inversa",
        {
            "accion": "desensamblar_binario",
            "objetivo": str(ruta),
            "max_instrucciones": 10,
        },
    )

    salida = analizar_ingenieria_inversa(param, permisos=None)

    assert "Desensamblado estático x86-64" in salida
    assert "push rbp" in salida
    assert "no ejecuta ni modifica" in salida


def test_desensamblar_pe_rechaza_rva_fuera_de_codigo(tmp_path: Path):
    pytest.importorskip("capstone")
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(_pe_minimo())

    res = desensamblar_pe(ruta, rva_inicio=0x3000)

    assert res["exito"] is False
    assert "sección ejecutable" in res["error"]


def test_desensamblar_pe_aplica_tope_incluso_a_llamadas_directas(tmp_path: Path):
    pytest.importorskip("capstone")
    datos = bytearray(_pe_minimo())
    datos[0x200:0x400] = b"\x90" * 0x200
    ruta = tmp_path / "muestra.exe"
    ruta.write_bytes(datos)

    res = desensamblar_pe(ruta, max_instrucciones=10_000)

    assert res["exito"] is True
    assert res["cantidad_instrucciones"] == 500
    assert res["truncado"] is True


# --------------------------------------------------------------------------- #
# IOC y scripts
# --------------------------------------------------------------------------- #
def test_extraer_indicadores(tmp_path: Path):
    ruta = tmp_path / "muestra.bin"
    ruta.write_bytes(
        b"http://malo.invalid/payload\x00"
        b"203.0.113.9\x00"
        b"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\x00"
        b"C:\\Users\\victima\\AppData\\Roaming\\dropper.exe\x00"
        b"powershell -encodedcommand AAAA"
    )
    iocs = extraer_indicadores(ruta)
    assert any("malo.invalid" in u for u in iocs["urls"])
    assert "203.0.113.9" in iocs["ips_publicas"]
    assert any("Run" in c for c in iocs["claves_registro"])
    assert "powershell con base64" in iocs["tokens_tecnicas_sospechosas"]


def test_ips_privadas_no_se_reportan(tmp_path: Path):
    ruta = tmp_path / "privadas.bin"
    ruta.write_bytes(b"192.168.1.10 10.0.0.5 127.0.0.1 203.0.113.9")
    iocs = extraer_indicadores(ruta)
    assert iocs["ips_publicas"] == ["203.0.113.9"]


def test_analizar_binario_texto(tmp_path: Path):
    ruta = tmp_path / "nota.txt"
    ruta.write_text("hola", encoding="utf-8")
    res = analizar_binario(str(ruta), escanear_defender=False)
    assert res["exito"] is True
    assert res["riesgo"]["apto_para_ejecutar_en_windows"] is False
    assert "resumen" in res


def test_analizar_binario_inexistente(tmp_path: Path):
    res = analizar_binario(str(tmp_path / "no-existe.exe"))
    assert res["exito"] is False
    assert "no existe" in res["error"]


# --------------------------------------------------------------------------- #
# Auditoría de portabilidad de proyectos fuente
# --------------------------------------------------------------------------- #
def test_auditoria_portabilidad_analiza_fuentes_y_omite_binarios(tmp_path: Path):
    proyecto = tmp_path / "juego"
    (proyecto / "Source").mkdir(parents=True)
    (proyecto / "Content").mkdir()
    (proyecto / "Binaries").mkdir()
    (proyecto / "Juego.uproject").write_text("{}", encoding="utf-8")
    (proyecto / "Source" / "main.cpp").write_text(
        "#include <Windows.h>\n#include <d3d12.h>\n", encoding="utf-8"
    )
    (proyecto / "Content" / "nivel.uasset").write_bytes(b"opaque resource")
    (proyecto / "Binaries" / "Juego.exe").write_bytes(b"opaque binary")

    res = auditar_proyecto_portabilidad(
        str(proyecto),
        autorizacion_confirmada=True,
    )

    assert res["exito"] is True
    assert res["motores_detectados"] == ["Unreal Engine"]
    assert res["archivos_fuente"] == 2
    assert res["archivos_fuente_leidos"] == 2
    assert res["referencias_plataforma"]["Windows/Win32"]["archivos"] == 1
    assert res["referencias_plataforma"]["DirectX/D3D"]["archivos"] == 1
    assert "opaque binary" not in str(res)
    assert "desensamblaron" in res["nota"]


def test_auditoria_portabilidad_rechaza_sin_autorizacion(tmp_path: Path):
    res = auditar_proyecto_portabilidad(
        str(tmp_path),
        autorizacion_confirmada=False,
    )
    assert res["exito"] is False
    assert "autorización" in res["error"]


def test_skill_expone_auditoria_portabilidad(tmp_path: Path):
    param = validar(
        "analizar_ingenieria_inversa",
        {
            "accion": "auditar_proyecto_portabilidad",
            "objetivo": str(tmp_path),
            "autorizacion_confirmada": True,
        },
    )

    resultado = analizar_ingenieria_inversa(param, permisos=None)

    assert "Auditoría de portabilidad" in resultado
    assert "no se desensamblaron" in resultado


def test_auditoria_portabilidad_informa_limite_de_archivos(tmp_path: Path):
    for nombre in ("a.cpp", "b.cpp", "c.cpp"):
        (tmp_path / nombre).write_text("int main() {}", encoding="utf-8")

    res = auditar_proyecto_portabilidad(
        str(tmp_path),
        autorizacion_confirmada=True,
        max_archivos=1,
    )

    assert res["archivos_inventariados"] == 1
    assert res["inventario_truncado"] is True


def test_auditoria_portabilidad_recorrida_sintetica_multidirectorio(tmp_path: Path):
    contenido = b"int funcion() { return 0; }\n"
    for indice in range(300):
        carpeta = tmp_path / f"modulo_{indice % 6}"
        carpeta.mkdir(exist_ok=True)
        (carpeta / f"archivo_{indice}.cpp").write_bytes(contenido)

    res = auditar_proyecto_portabilidad(
        str(tmp_path),
        autorizacion_confirmada=True,
    )

    assert res["archivos_inventariados"] == 300
    assert res["archivos_fuente_leidos"] == 300
    assert res["bytes_fuente_leidos"] == len(contenido) * 300
    assert res["inventario_truncado"] is False
    assert res["duracion_segundos"] >= 0


# --------------------------------------------------------------------------- #
# Torrent
# --------------------------------------------------------------------------- #
def test_bdecode_ida_y_vuelta():
    crudo = _bencode({"a": [1, b"xy"], "b": "z"})
    valor, fin = _bdecode(crudo, 0)
    assert valor == {"a": [1, b"xy"], "b": b"z"}
    assert fin == len(crudo)


def test_inventariar_torrent_sin_descargar(tmp_path: Path):
    ruta = tmp_path / "paquete.torrent"
    ruta.write_bytes(
        _torrent(
            [
                ("levels.rpfe", 76_155_065_056),
                ("audio.rpfe", 28_500_000_000),
                ("Bink2Scarlett.dll", 1_000_000),
            ]
        )
    )
    res = inventariar_torrent(ruta)
    assert res["exito"] is True
    assert res["nombre"].startswith("GTA6.Xbox")
    assert res["total_archivos"] == 3
    assert res["tamano_total_gib"] > 90
    assert res["total_trackers"] == 2
    assert any(a["ruta"] == "Bink2Scarlett.dll" for a in res["archivos_ejecutables"])
    assert len(res["info_hash_sha1"]) == 40


def test_inventariar_torrent_invalido(tmp_path: Path):
    ruta = tmp_path / "malo.torrent"
    ruta.write_bytes(b"no soy bencode")
    res = inventariar_torrent(ruta)
    assert res["exito"] is False


# --------------------------------------------------------------------------- #
# ZIP
# --------------------------------------------------------------------------- #
def test_inventariar_zip_detecta_traversal_y_ejecutables(tmp_path: Path):
    ruta = tmp_path / "paquete.zip"
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("../../evil.exe", b"MZ" + b"\x00" * 100)
        z.writestr("datos/lectura.txt", b"hola")
    res = inventariar_zip(ruta)
    assert res["exito"] is True
    assert res["total_entradas"] == 2
    assert any("evil.exe" in p for p in res["rutas_peligrosas"])
    assert any(a["ruta"].endswith("evil.exe") for a in res["archivos_ejecutables"])


# --------------------------------------------------------------------------- #
# Allowlist de REA: nunca extracción ni ejecución
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "comando",
    ["extract-artifact", "setup", "uninstall", "ejecutar", "run", "rm -rf /"],
)
def test_rea_rechaza_comandos_fuera_de_allowlist(comando: str):
    res = ejecutar_rea(comando, "C:\\Windows\\System32\\calc.exe")
    assert res["exito"] is False
    assert "no permitido" in res["error"]


# --------------------------------------------------------------------------- #
# Inspectores nativos portados de REA (GGUF, Safetensors, SQLite, ASAR)
# --------------------------------------------------------------------------- #
def _gguf_str(texto: str) -> bytes:
    raw = texto.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def test_inspeccionar_modelo_gguf_v3(tmp_path: Path):
    from skills.ingenieria_inversa import detectar_formato, inspeccionar_modelo_ia

    ruta = tmp_path / "mini.gguf"
    # 4 metadatos: architecture (str), name (str), context_length (u32), chat_template (str)
    kv = bytearray()
    kv += _gguf_str("general.architecture") + struct.pack("<I", 8) + _gguf_str("qwen3")
    kv += _gguf_str("general.name") + struct.pack("<I", 8) + _gguf_str("Qwen3-Test")
    kv += _gguf_str("qwen3.context_length") + struct.pack("<I", 4) + struct.pack("<I", 32768)
    kv += _gguf_str("tokenizer.chat_template") + struct.pack("<I", 8) + _gguf_str("{{ messages }}")
    contenido = b"GGUF" + struct.pack("<IQQ", 3, 128, 4) + bytes(kv)
    ruta.write_bytes(contenido)

    fmt = detectar_formato(ruta)
    assert fmt["formato"] == "Modelo IA GGUF"

    res = inspeccionar_modelo_ia(ruta)
    assert res["exito"] is True
    assert res["formato"] == "GGUF v3"
    assert res["num_tensores"] == 128
    assert res["arquitectura"] == "qwen3"
    assert res["nombre_modelo"] == "Qwen3-Test"
    assert res["tiene_chat_template"] is True
    assert res["metadatos"]["qwen3.context_length"] == 32768


def test_inspeccionar_modelo_safetensors(tmp_path: Path):
    import json
    from skills.ingenieria_inversa import detectar_formato, inspeccionar_modelo_ia

    ruta = tmp_path / "pesos.safetensors"
    hdr = json.dumps(
        {
            "__metadata__": {"format": "pt"},
            "w1": {"dtype": "BF16", "shape": [4, 4], "data_offsets": [0, 32]},
            "w2": {"dtype": "F32", "shape": [4], "data_offsets": [32, 48]},
        }
    ).encode("utf-8")
    ruta.write_bytes(struct.pack("<Q", len(hdr)) + hdr + b"\x00" * 48)

    fmt = detectar_formato(ruta)
    assert fmt["formato"] == "Modelo IA Safetensors"

    res = inspeccionar_modelo_ia(ruta)
    assert res["exito"] is True
    assert res["formato"] == "Safetensors"
    assert res["num_tensores"] == 2
    assert res["dtypes"] == {"BF16": 1, "F32": 1}
    assert res["bytes_tensores"] == 48
    assert res["metadatos"]["format"] == "pt"


def test_inspeccionar_sqlite_solo_lectura(tmp_path: Path):
    import sqlite3
    from skills.ingenieria_inversa import detectar_formato, inspeccionar_sqlite

    ruta = tmp_path / "app.sqlite"
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE usuarios (id INTEGER PRIMARY KEY, nombre TEXT)")
    con.execute("INSERT INTO usuarios (nombre) VALUES ('Israel'), ('Atenea')")
    con.execute("CREATE TRIGGER tr_audit AFTER INSERT ON usuarios BEGIN SELECT 1; END;")
    con.commit()
    con.close()

    fmt = detectar_formato(ruta)
    assert fmt["formato"] == "Base de datos SQLite 3"

    res = inspeccionar_sqlite(ruta)
    assert res["exito"] is True
    assert res["total_tablas"] == 1
    assert res["tablas"][0]["nombre"] == "usuarios"
    assert res["tablas"][0]["filas"] == 2
    assert len(res["triggers"]) == 1
    assert res["triggers"][0]["nombre"] == "tr_audit"


def test_inspeccionar_asar_electron_sin_extraer(tmp_path: Path):
    import json
    from skills.ingenieria_inversa import detectar_formato, inspeccionar_asar

    ruta = tmp_path / "app.asar"
    pkg_bytes = json.dumps(
        {"name": "demo-electron", "version": "1.2.3", "main": "main.js", "dependencies": {"ws": "^8"}}
    ).encode("utf-8")
    arbol = {
        "files": {
            "package.json": {"size": len(pkg_bytes), "offset": "0"},
            "main.js": {"size": 10, "offset": str(len(pkg_bytes))},
            "preload.js": {"size": 5, "offset": str(len(pkg_bytes) + 10)},
            "native": {
                "files": {
                    "addon.node": {"size": 100, "unpacked": True},
                }
            },
        }
    }
    json_bytes = json.dumps(arbol).encode("utf-8")
    pad = (4 - (len(json_bytes) % 4)) % 4
    payload_sz = 4 + len(json_bytes) + pad
    header_sz = payload_sz + 4
    cab = struct.pack("<IIII", 4, header_sz, payload_sz, len(json_bytes))
    ruta.write_bytes(cab + json_bytes + b"\x00" * pad + pkg_bytes + b"console.lo" + b"12345")

    fmt = detectar_formato(ruta)
    assert fmt["formato"] == "Paquete Electron ASAR"

    res = inspeccionar_asar(ruta)
    assert res["exito"] is True
    assert res["total_archivos"] == 4
    assert res["total_directorios"] == 1
    assert res["package_json"]["name"] == "demo-electron"
    assert res["package_json"]["version"] == "1.2.3"
    assert res["package_json"]["num_dependencies"] == 1
    assert "native/addon.node" in res["modulos_nativos"]
    assert "native/addon.node" in res["archivos_unpacked"]
    assert "preload.js" in res["scripts_clave"]


def test_schema_rea_cli_sin_objetivo_para_doctor():
    from core.schemas import ParamAnalizarIngenieriaInversa

    p = ParamAnalizarIngenieriaInversa(accion="rea_cli", comando_rea="doctor", objetivo="")
    assert p.accion == "rea_cli"
    assert p.comando_rea == "doctor"


# --------------------------------------------------------------------------- #
# Utilidades inspiradas en Craft Anything (APK/JAR, Web Clean-Room, Masking)
# --------------------------------------------------------------------------- #
def test_enmascarar_secretos_y_rutas():
    from skills.ingenieria_inversa import enmascarar_secretos

    bruto = (
        "Token ghp_1234567890abcdefghijklmnop y Bearer abc.def.ghi "
        "en C:\\Users\\ifgom\\Desktop\\Atenea"
    )
    limpio = enmascarar_secretos(bruto)
    assert "ghp_1234567890" not in limpio
    assert "[REDACTADO_GITHUB_TOKEN]" in limpio
    assert "[REDACTADO_TOKEN]" in limpio
    assert "C:\\Users\\<USER>\\Desktop\\Atenea" in limpio


def test_inspeccionar_apk_y_jar(tmp_path: Path):
    from skills.ingenieria_inversa import inspeccionar_apk_jar

    apk = tmp_path / "demo.apk"
    with zipfile.ZipFile(apk, "w") as z:
        z.writestr(
            "AndroidManifest.xml",
            b"\x03\x00\x08\x00android.permission.INTERNET\x00android.permission.CAMERA",
        )
        z.writestr("classes.dex", b"dex\n035\x00")
        z.writestr("lib/arm64-v8a/libnative.so", b"\x7fELF")
        z.writestr("META-INF/CERT.RSA", b"firma")

    res_apk = inspeccionar_apk_jar(apk)
    assert res_apk["exito"] is True
    assert res_apk["tipo"] == "APK (Android)"
    assert res_apk["firmado_meta_inf"] is True
    assert "arm64-v8a" in res_apk["abis_nativas"]
    assert "android.permission.INTERNET" in res_apk["permisos_android"]
    assert "classes.dex" in res_apk["archivos_dex"]

    jar = tmp_path / "app.jar"
    with zipfile.ZipFile(jar, "w") as z:
        z.writestr(
            "META-INF/MANIFEST.MF",
            "Manifest-Version: 1.0\nMain-Class: com.demo.Main\nImplementation-Version: 2.1\n",
        )
        z.writestr("com/demo/Main.class", b"\xca\xfe\xba\xbe")

    res_jar = inspeccionar_apk_jar(jar)
    assert res_jar["exito"] is True
    assert res_jar["tipo"] == "JAR (Java)"
    assert res_jar["manifest_jar"]["Main-Class"] == "com.demo.Main"
    assert res_jar["total_clases_java"] == 1


def test_inspeccionar_web_cleanroom_y_proteccion_ssrf():
    from skills.ingenieria_inversa import inspeccionar_web_cleanroom

    html = """
    <html><head>
      <title>Demo App</title>
      <meta name="description" content="Ejemplo clean-room">
      <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">
      <style>:root { --bg: #0f172a; --accent: #38bdf8; } body { font-family: 'Inter', sans-serif; color: #38bdf8; }</style>
      <script src="/_next/static/app.js"></script>
    </head><body>
      <header><nav><a href="/">Inicio</a></nav></header>
      <main><h1>Hola Mundo</h1><button class="flex items-center bg-slate-900">Entrar</button></main>
    </body></html>
    """
    res = inspeccionar_web_cleanroom("https://ejemplo.com", html_directo=html)
    assert res["exito"] is True
    assert res["titulo"] == "Demo App"
    assert "Next.js" in res["stack_detectado"]
    assert "Tailwind CSS" in res["stack_detectado"]
    assert "#38bdf8" in res["design_tokens"]["colores_principales"]
    assert res["design_tokens"]["variables_css"]["--bg"] == "#0f172a"
    assert "Inter" in res["design_tokens"]["fuentes"]
    assert res["landmarks"]["main"] == 1

    # SSRF bloqueado en URLs locales/privadas
    bloqueo = inspeccionar_web_cleanroom("http://127.0.0.1:8765/estado")
    assert bloqueo["exito"] is False
    assert "bloque" in bloqueo["error"].lower()
