# Threat Modeling (Modelado de Amenazas) - Metodología STRIDE / PASTA

Guía operativa para que Atenea analice la arquitectura de sistemas, servicios locales y agentes antes de su implementación o despliegue.

---

## 1. El Marco STRIDE para Entornos Locales y Agentes

| Categoría | Amenaza | Pregunta Clave | Contramedida Estándar |
| :--- | :--- | :--- | :--- |
| **S**poofing (Suplantación) | Un atacante se hace pasar por Israel o por un componente confiable. | ¿Cómo se valida la identidad del origen de los comandos o peticiones HTTP? | Tokens locales (`X-Atenea-Token`), validación de sesión y verificación de bindings a `127.0.0.1`. |
| **T**ampering (Manipulación) | Modificación no autorizada de código, configuración o datos de memoria. | ¿Pueden alterarse archivos de configuración o código en ejecución? | Snapshots previos con rollback automático, listas de rutas de código protegidas e integridad de hash. |
| **R**epudiation (Repudio) | Falta de evidencia de quién ejecutó una acción crítica en el sistema. | ¿Se registra con timestamp, acción, parámetros y resultado cada comando? | Auditoría obligatoria inmutable en SQLite/JSONL de todas las acciones N1/N2/N3. |
| **I**nformation Disclosure (Fuga de información) | Exposición de credenciales, tokens, chats privados o telemetría. | ¿Se exponen secretos en logs, errores de servidor o chat de seguidores? | Sanitización estricta de salida, filtrado regex de API keys y restricción del chat de Twitch. |
| **D**enial of Service (Denegación de servicio) | Agotamiento de CPU, VRAM, RAM o saturación de hilos por peticiones masivas. | ¿Qué pasa si un proceso entra en bucle infinito o se satura el contexto LLM? | Resource Guard, límites de cuota por minuto (máx N2/N3), timeouts estrictos y colas no bloqueantes. |
| **E**levation of Privilege (Elevación de privilegios) | Una entrada no privilegiada ejecuta acciones N3 como administrador. | ¿Puede un seguidor o script ajeno ejecutar comandos en terminal? | Clasificación en 4 niveles de permisos (N0-N3), confirmación requerida y bloqueo estricto en seguidores. |

---

## 2. Flujo de Modelado de Amenazas

1. **Descomposición del Sistema:**
   * Identificar activos (tokens, archivos de usuario, monitores, micrófono).
   * Identificar puntos de entrada (voz/STT, panel web HTTP, API REST, chat Twitch, Discord).
   * Identificar límites de confianza (interfaz de seguidores vs control exclusivo de Israel).
2. **Identificación de Amenazas:**
   * Mapear cada punto de entrada contra las 6 categorías de STRIDE.
3. **Puntuación del Riesgo (DREAD):**
   * Damage (Daño potencial).
   * Reproducibility (Facilidad de reproducir).
   * Exploitability (Facilidad de explotar).
   * Affected users (Alcance del impacto).
   * Discoverability (Facilidad de descubrir).
4. **Diseño de Controles y Mitigación:**
   * Todo control debe ser verificable mediante pruebas unitarias.
