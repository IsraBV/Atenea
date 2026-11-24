"""Ventana auxiliar visible para indicar que Atenea está grabando."""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path


def mostrar_indicador(archivo_listo: Path) -> None:
    carpeta_temporal = Path(tempfile.gettempdir()).resolve()
    archivo_listo = archivo_listo.resolve()
    if (
        archivo_listo.parent != carpeta_temporal
        or not archivo_listo.name.startswith("atenea-h7-indicador-")
        or archivo_listo.suffix != ".ready"
    ):
        raise ValueError("Ruta de señal del indicador inválida")

    ventana = tk.Tk()
    ventana.title("ATENEA ESTÁ GRABANDO")
    ventana.geometry("320x100")
    ventana.configure(bg="red")
    ventana.attributes("-topmost", True)
    ventana.protocol("WM_DELETE_WINDOW", lambda: None)

    etiqueta = tk.Label(
        ventana,
        text="ATENEA ESTÁ GRABANDO",
        fg="white",
        bg="red",
        font=("Arial", 12, "bold"),
    )
    etiqueta.pack(expand=True)
    ventana.update_idletasks()
    ventana.update()
    archivo_listo.touch(exist_ok=False)
    ventana.mainloop()


def main(argv: list[str] | None = None) -> int:
    argumentos = sys.argv[1:] if argv is None else argv
    if len(argumentos) != 1:
        return 2
    mostrar_indicador(Path(argumentos[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
