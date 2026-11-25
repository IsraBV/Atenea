"""Módulo Reality Checker: auditoría estricta de código, cero errores y código 100% completo.

Inspirado en Agency Agents (msitarzewski/agency-agents).
"""
from __future__ import annotations

import re

INSTRUCCIONES_REALITY_CHECKER = """
[HABILIDAD REALITY CHECKER - AUDITORÍA ESTRICTA Y CERO EQUIVOCACIONES]:
Antes de entregar cualquier bloque de código o solución técnica, debes cumplir obligatoriamente esta lista de verificación:
1. CERO PLACEHOLDERS NI CÓDIGO INCOMPLETO:
   - PROHIBIDO TERMINANTEMENTE escribir '// TODO', '/* implementar aquí */', '// ... resto del código ...' o funciones vacías 'pass'.
   - Todo componente, función, clase y método debe entregarse TOTAL Y COMPLETAMENTE codificado, listo para copiar, pegar y funcionar al primer intento.
2. IMPORTACIONES Y DEPENDENCIAS COMPLETAS:
   - Todas las bibliotecas, utilidades, tipos, íconos y dependencias deben estar explícitamente importadas en la parte superior del archivo.
   - No asumas variables globales mágicas que no existan en el entorno.
3. PREVENCIÓN DE ERRORES Y MANEJO DEFENSIVO:
   - Valida entradas nulas o indefinidas (optional chaining `?.`, nullish coalescing `??`, comprobaciones `if (data)`).
   - Manejo robusto de errores con bloques `try / catch` que brinden mensajes claros y amigables, no excepciones silenciosas ni pantallas blancas.
4. TIPADO Y SINTAXIS PRECISA:
   - En TypeScript o Python, usa anotaciones de tipos estrictas y descriptivas. Evita el uso indiscriminado de `any`.
   - Verifica el cierre exacto de llaves, paréntesis, comillas y etiquetas JSX/HTML.
"""


def auditar_codigo(codigo: str) -> list[str]:
    """Audita de forma estática si un bloque de código contiene malas prácticas o placeholders."""
    advertencias: list[str] = []
    if not codigo:
        return advertencias

    patron_placeholder = re.compile(
        r"(?i)(?://|/\*|#)\s*(?:todo|to-do|implementar\s+aqui|implementar\s+aquí|\.\.\.\s*resto\s+del\s+c[oó]digo|\.\.\.\s*dem[aá]s\s+c[oó]digo|insert\s+code\s+here)"
    )
    if patron_placeholder.search(codigo):
        advertencias.append("El código contiene comentarios de marcador de posición (TODO / resto del código) en lugar de implementación completa.")

    lineas = codigo.splitlines()
    for num_linea, linea in enumerate(lineas, 1):
        if re.search(r"\bfunction\s+\w+\s*\([^)]*\)\s*\{\s*\}", linea):
            advertencias.append(f"Línea {num_linea}: Función vacía sin implementación.")

    return advertencias
