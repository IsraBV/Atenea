# Guía de Auto-Integración y Adaptación de Skills para Atenea

Esta guía define el protocolo estándar que sigue Atenea de manera autónoma cuando instala, analiza y adapta una nueva skill desde cualquier repositorio externo (GitHub, GitLab o local), garantizando que sepa exactamente qué archivos editar y cómo dejarla 100% operativa.

---

## 1. Ciclo de Auto-Integración de Skills

Cuando Israel le pide a Atenea instalar una nueva habilidad (o le entrega la URL de un repositorio), Atenea ejecuta los siguientes pasos de adaptación:

```
Repositorio Externo (GitHub/GitLab/Local)
       │
       ▼
1. Clonación / Inspección en directorio temporal
       │
       ▼
2. Análisis de Contenido (SKILL.md, README.md, scripts .py)
       │
       ▼
3. Resolución de Dependencias (.venv con pip)
       │
       ▼
4. Generación del Adaptador Operativo (adapter.py)
       │
       ▼
5. Registro de Triggers y Metadatos (manifest.json)
       │
       ▼
6. Enrutamiento Cognitivo (core/skill_router.py)
       │
       ▼
7. Ejecución Segura en Segundo Plano (skills/dynamic_runner.py)
```

---

## 2. Los 4 Puntos de Edición del Sistema

Atenea conoce y edita con precisión quirúrgica los siguientes cuatro puntos:

### A. Dependencias de Python (`requirements.txt` $\rightarrow$ `.venv`)
- **Archivo editado / afectado:** Entorno virtual `.venv` de Atenea.
- **Acción:** Inspecciona si el repositorio contiene `requirements.txt`, `setup.py` o `pyproject.toml`.
- **Ejecución:** Comprueba qué módulos faltan y los instala usando `sys.executable -m pip install <paquetes>`.

### B. Adaptador de Ejecución Estandarizado (`adapter.py`)
- **Archivo generado:** `skills/instaladas/<nombre>/adapter.py`.
- **Propósito:** El repositorio original puede tener cualquier estructura (CLI con flags, funciones sueltas, scripts principales `run.py` o `main.py`). `adapter.py` normaliza la llamada para que el orquestador de Atenea siempre pueda invocarla con la firma única:
  ```python
  def ejecutar(entrada: str = "", parametros: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
      """Punto de entrada estándar invocado por Atenea."""
      ...
  ```
- **Salida Comprobable:** Valida que las salidas físicas se guarden en `C:\Users\ifgom\Downloads` o retornen un diccionario estructurado `{status, skill, salida, mensaje}`.

### C. Manifiesto Dinámico y Triggers Cognitivos (`manifest.json`)
- **Archivo editado:** `skills/instaladas/manifest.json`.
- **Estructura registrada:**
  ```json
  {
    "nombre": "nombre_skill",
    "descripcion": "Descripción de capacidades extraída del repositorio",
    "tipo_entrada": "imagen | audio | archivo | texto",
    "triggers": ["skill nombre", "usar nombre", "prueba nombre", "palabras clave de acción"],
    "adaptador": "skills/instaladas/nombre_skill/adapter.py",
    "dependencias": { ... }
  }
  ```

### D. Enrutador Cognitivo de Intenciones (`core/skill_router.py`)
- **Propósito:** Atenea no requiere comandos rígidos ni prefijos como `!skill` o `/run`.
- **Funcionamiento:** `skill_router` lee dinámicamente `manifest.json`. Cuando Israel habla de forma natural (*«pon a prueba esa skill con esta foto»*, *«aplica la skill recién agregada»*, *«convierte esto»*), el router:
  1. Identifica qué tipo de archivo o imagen adjunta se necesita.
  2. Mapea la intención hacia la skill adecuada.
  3. Despacha la orden hacia `skills.dynamic_runner.ejecutar_skill`.

---

## 3. Protocolo Anti-Alucinaciones

1. **Verificación en Disco:** Atenea nunca afirma que un archivo fue creado en Descargas si el adaptador o script no lo escribió físicamente.
2. **Consciencia Dinámica:** Toda skill en `manifest.json` se inyecta automáticamente en el prompt del sistema (`obtener_resumen_skills_para_prompt()`), por lo que Atenea sabe de inmediato para qué sirve y jamás responderá que «no está en su lista autorizada».
