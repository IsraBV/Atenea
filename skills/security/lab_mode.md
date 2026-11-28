# Modo Laboratorio de Ciberseguridad (Lab Mode)

Normas de contención y aislamiento estricto para prácticas con laboratorios deliberadamente vulnerables:
- **OWASP Juice Shop** (Aplicación web moderna vulnerable en Node.js/Angular).
- **OWASP WebGoat** (Lecciones de seguridad y exploits en Java/Spring).
- **DVWA** (Damn Vulnerable Web Application en PHP/MySQL).

## 1. Reglas Estrictas de Aislamiento

1. **Aislamiento en Loopback / Contenedor**:
   - Todo laboratorio debe ejecutarse exclusivamente en `127.0.0.1`, `localhost`, dentro de contenedores Docker con redes internas o en una Máquina Virtual aislada (Host-Only).
   - Ningún puerto de laboratorio debe exponerse en interfaces públicas (`0.0.0.0`) ni en la IP de red local del router.

2. **Prohibición de Objetivos Externos**:
   - Queda terminantemente prohibido dirigir herramientas de análisis dinámico, inyecciones SQL, escaneo de vulnerabilidades o payloads contra cualquier IP o dominio público en internet sin contrato formal de pentesting.

3. **Ciclo de Aprendizaje en Laboratorio**:
   ```text
   [Identificar Vulnerabilidad] ➔ [Explicar Vector de Ataque y Riesgo] ➔ [Demostrar Explotación Controlada en Local] ➔ [Implementar Parche Seguro] ➔ [Validar Corrección]
   ```

## 2. Verificación de Entorno Seguro antes de Pruebas

Antes de ejecutar cualquier prueba de laboratorio, Atenea verifica:
- La URL de destino debe comenzar estrictamente con `http://localhost:`, `http://127.0.0.1:` o una IP privada interna de Docker (`172.17.x.x`).
- Si la dirección apunta a una IP pública o dominio ajeno, la acción se bloquea inmediatamente.
