from pathlib import Path
import tempfile
import pytest

from core.snapshots import (
    guardar_snapshot_archivo,
    fijar_mensaje_activo,
    revertir_mensaje,
    revertir_mensajes,
)


def test_snapshot_modificar_archivo():
    with tempfile.TemporaryDirectory() as tmpdir:
        f = Path(tmpdir) / "test.txt"
        f.write_text("contenido original", encoding="utf-8")

        fijar_mensaje_activo("msg_123")
        guardar_snapshot_archivo(f)

        # Simular edición
        f.write_text("contenido modificado por el bot", encoding="utf-8")
        assert f.read_text(encoding="utf-8") == "contenido modificado por el bot"

        # Revertir el turno
        revertidos = revertir_mensaje("msg_123")
        assert str(f.resolve()) in [str(Path(r).resolve()) for r in revertidos]
        assert f.read_text(encoding="utf-8") == "contenido original"


def test_snapshot_crear_archivo_nuevo():
    with tempfile.TemporaryDirectory() as tmpdir:
        f = Path(tmpdir) / "nuevo.txt"
        assert not f.exists()

        fijar_mensaje_activo("msg_456")
        guardar_snapshot_archivo(f)

        # Simular creación
        f.write_text("archivo creado por bot", encoding="utf-8")
        assert f.exists()

        # Revertir debe eliminar el archivo creado
        revertidos = revertir_mensaje("msg_456")
        assert str(f.resolve()) in [str(Path(r).resolve()) for r in revertidos]
        assert not f.exists()


def test_revertir_multiples_mensajes():
    with tempfile.TemporaryDirectory() as tmpdir:
        f1 = Path(tmpdir) / "f1.txt"
        f1.write_text("f1 original", encoding="utf-8")

        fijar_mensaje_activo("m1")
        guardar_snapshot_archivo(f1)
        f1.write_text("f1 v2", encoding="utf-8")

        fijar_mensaje_activo("m2")
        guardar_snapshot_archivo(f1)
        f1.write_text("f1 v3", encoding="utf-8")

        revertidos = revertir_mensajes(["m1", "m2"])
        assert f1.read_text(encoding="utf-8") == "f1 original"
