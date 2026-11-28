# Dependency Audit (Auditoría de Dependencias y Supply Chain)

Procedimientos para que Atenea detecte paquetes vulnerables, desactualizados o maliciosos en los proyectos de Israel.

---

## 1. Herramientas Integradas por Ecosistema

### Python (pip / poetry)
* **pip-audit:**
  ```powershell
  python -m pip_audit --desc
  ```
  Comprueba todas las dependencias instaladas o un archivo `requirements.txt` contra la base de datos de PyPA y OSV (Open Source Vulnerabilities).
* **Comprobación de paquetes huérfanos / typo-squatting:**
  Verificar que los nombres de librerías coincidan exactamente con repositorios oficiales reconocidos (ej. `requests` vs `requsts-py`).

### Node.js / JavaScript (npm / pnpm / yarn)
* **npm audit:**
  ```powershell
  npm audit --json
  ```
  Genera reporte de severidades (Low, Moderate, High, Critical) con los IDs de asesoría CVE/GHSA correspondientes.

---

## 2. Acciones Correctivas de Atenea

1. **Severidad Baja/Media:** Informar a Israel en su reporte y sugerir actualización en el siguiente sprint.
2. **Severidad Alta/Crítica:**
   * Identificar la versión mínima parcheada.
   * Proponer actualización puntual: `pip install --upgrade <paquete>==<version_segura>`.
   * Probar que el proyecto siga compilando y pasando pruebas tras el upgrade.
