# OWASP ASVS (Application Security Verification Standard 5.0)

Resumen de verificación operativa para que Atenea evalúe aplicaciones web y APIs locales de Israel.

---

## 1. Verificaciones Clave por Dominio

### V1: Arquitectura y Modelado de Amenazas
* Todos los módulos del sistema deben tener límites claros de confianza y permisos definidos (N0-N3).
* Las APIs locales deben restringirse a `127.0.0.1` a menos que se configure proxy explícito con autenticación.

### V2: Autenticación
* Almacenamiento de contraseñas utilizando funciones hash lentas y saladas (Argon2id, bcrypt o PBKDF2).
* Bloqueo contra ataques de fuerza bruta mediante limitación de tasa (rate limiting).

### V3: Gestión de Sesiones
* Tokens generados criptográficamente con al menos 128 bits de entropía (ej. `secrets.token_urlsafe(32)`).
* Cookies marcadas con flags `HttpOnly`, `Secure` y `SameSite=Lax` o `SameSite=Strict`.
* Cierre de sesión y revocación inmediata de tokens en servidor.

### V4: Control de Acceso
* Principio de menor privilegio por defecto: toda ruta protegida debe negar acceso a menos que el rol lo permita.
* Prevenir IDOR (Insecure Direct Object References): comprobar siempre que el recurso solicitado pertenezca al usuario autenticado.

### V5: Validación de Entradas y Codificación
* Validación positiva (listas blancas) de caracteres y formatos.
* Sanitización previa a cualquier inserción en HTML, consultas SQL o comandos de sistema.

### V6: Criptografía
* Uso exclusivo de algoritmos modernos: AES-256-GCM / ChaCha20-Poly1305 para cifrado; SHA-256 / SHA-3 para integridad.
* Prohibición absoluta de MD5 y SHA-1 para firmas de seguridad o almacenamiento de contraseñas.

### V7: Manejo de Errores y Logs
* Los mensajes de error al usuario nunca deben contener stack traces, versiones internas, rutas absolutas del servidor o consultas SQL.
* Los logs deben registrar eventos de seguridad (fallos de autenticación, cambios de permisos) sin registrar contraseñas ni datos sensibles.
