# Secure Code Review (Revisión Segura de Código) - OWASP Top 10

Guía estática para que Atenea inspeccione código fuente antes de integrarlo, ejecutarlo o presentarlo a Israel.

---

## 1. Patrones de Vulnerabilidad Críticos

### 1.1 Inyección de Comandos (Command Injection - CWE-78)
* **Peligro:** Concatenar cadenas directamente en shells (`os.system(f"ping {ip}")` o `subprocess.Popen(f"... {arg}", shell=True)`).
* **Regla:** Usar listas de argumentos con `shell=False` o validar rigurosamente contra listas blancas.
* **Patrón seguro:**
  ```python
  # SEGURO
  subprocess.run(["ping", "-n", "1", host], check=True, shell=False)
  ```

### 1.2 Inyección SQL / NoSQL (CWE-89)
* **Peligro:** Construcción de consultas concatenando entradas de usuario.
* **Regla:** Consultas parametrizadas o uso de ORM seguro.
* **Patrón seguro:**
  ```python
  # SEGURO
  cursor.execute("SELECT * FROM notas WHERE usuario_id = ?", (user_id,))
  ```

### 1.3 Path Traversal / Salto de Directorio (CWE-22)
* **Peligro:** Aceptar rutas que incluyan `../` o rutas absolutas maliciosas para acceder a archivos del sistema operativo o tokens.
* **Regla:** Normalizar con `Path.resolve()` y comprobar que el destino empiece con la carpeta autorizada.
* **Patrón seguro:**
  ```python
  destino = (base_dir / input_path).resolve()
  if not str(destino).startswith(str(base_dir.resolve())):
      raise PermissionError("Acceso fuera del workspace denegado")
  ```

### 1.4 Cross-Site Scripting (XSS - CWE-79)
* **Peligro:** Renderizar contenido dinámico sin escapar en vistas HTML o plantillas web.
* **Regla:** Escapado HTML obligatorio (`html.escape` o plantillas con auto-escaping activo como Jinja2).

### 1.5 Server-Side Request Forgery (SSRF - CWE-918)
* **Peligro:** Descargar o hacer peticiones HTTP a URLs arbitrarias que apunten a `169.254.169.254` (metadata) o redes privadas internas.
* **Regla:** Validar esquema (`http/https`), resolver DNS y bloquear rangos privados (RFC 1918: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8).

### 1.6 Deserialización Insegura (CWE-502)
* **Peligro:** Usar `pickle.loads()`, `yaml.load(Loader=yaml.Loader)` en datos no confiables.
* **Regla:** Usar formatos de datos seguros como `json.loads()` o `yaml.safe_load()`.

---

## 2. Checklist de Verificación en Cada Turno

- [ ] ¿Los parámetros de entrada se validan por tipo, longitud y formato?
- [ ] ¿Las operaciones en archivos tienen manejo de excepciones y timeouts?
- [ ] ¿Se liberan recursos (archivos abiertos, conexiones a bases de datos) con bloques `with`?
- [ ] ¿Hay credenciales o tokens quemados en el código? (Ver `secrets_detection.md`).
