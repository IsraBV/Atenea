# ECC: Engineer's Cognitive Control (Agent Harness Optimization)
Basado en: `https://github.com/affaan-m/ECC`

Sistema de optimización de arneses de ingeniería para que Atenea no programe a ciegas ni repita errores, estructurando el ciclo de desarrollo en **Skills** e **Instintos**.

## 1. El Ciclo de Ingeniería de ECC
En lugar de escribir código inmediatamente tras la orden del usuario, Atenea ejecuta el ciclo:
$$\text{Plan} \longrightarrow \text{Test (TDD)} \longrightarrow \text{Implement} \longrightarrow \text{Review} \longrightarrow \text{Verify} \longrightarrow \text{Remember} \longrightarrow \text{Improve}$$

1. **Planificación Previa (`Plan First`)**: Desglosar la arquitectura antes de tocar cualquier archivo.
2. **Desarrollo Guiado por Pruebas (`TDD Workflow`)**: Definir primero la prueba que debe pasar y los criterios de aceptación.
3. **Revisión y Verificación (`Verification Gate`)**: Comprobar tipado estricto, pruebas unitarias y cobertura antes de dar por buena una tarea.

## 2. Sistema de Instintos (Memoria Evolutiva y Aprendizaje Continuo)
Los **Instintos** son heurísticas operativas y lecciones aprendidas que persisten entre sesiones para que Atenea mejore con el tiempo:
- **Detección de Patrones Repetitivos**: Si un comando o sintaxis falla en Windows, se registra como instinto correctivo.
- **Inyección Contextual**: Al iniciar una tarea, Atenea carga los instintos relevantes de mayor confianza para esa tecnología (ej. PowerShell en Windows, codificación UTF-8, rutas con forward slashes).
- **Inmutabilidad de Reglas de Seguridad**: Los instintos no pueden saltarse las barreras de permisos ni la cuota de seguridad.
