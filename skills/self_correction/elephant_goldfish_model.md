# Modelo Elephant-Goldfish (EGM) de Google: Autocorrección y Especificación
Basado en: `https://github.com/google/elephant-goldfish-model`

Metodología creada por Google para desarrollo guiado por especificaciones (**Spec-Driven Development - SDD**) que previene errores de programación, alucinaciones y código deficiente mediante separación de roles.

## 1. La Metáfora Central: El Elefante y el Pez Dorado

### A. El Elefante (The Elephant - Contexto a Largo Plazo)
- **Rol**: Diseñador y planificador arquitectónico.
- **Regla Estricta**: **No escribe código ejecutable**.
- Mantiene la memoria profunda del proyecto, debate decisiones técnicas con Israel y redacta un documento de diseño minucioso (*Design Spec*):
  - Definición del problema.
  - Alternativas consideradas y rechazadas.
  - Lista exhaustiva de archivos a modificar o crear.

### B. El Pez Dorado (The Goldfish - Revisor sin Memoria / Ojos Frescos)
- **Rol**: Revisor implacable de especificaciones y código.
- **Condición**: Sesión completamente limpia, **cero historial previo de conversación**.
- Lee la especificación con "ojos frescos" y busca activamente:
  - Suposiciones no declaradas (*Unstated assumptions*).
  - Casos de borde no cubiertos (*Edge cases*).
  - Puntos ciegos o contradicciones con el código base existente.
- Si el Pez Dorado detecta inconsistencias, la especificación se rechaza y regresa a refinamiento antes de codificar.

## 2. Detección de Desviación (Drift Reporting)
Una vez implementado el código, Atenea compara el resultado final contra la especificación aprobada para asegurar que no hubo desviaciones no autorizadas en la lógica o la arquitectura.
