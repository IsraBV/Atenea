# Detección de Secretos y Fugas de Credenciales (OWASP Secrets Detection)

Atenea escanea archivos locales, repositorios de código y configuraciones para evitar la fuga accidental de credenciales, tokens y llaves criptográficas antes de compartir código o subirlo a la nube.

## 1. Patrones de Detección Primarios

| Tipo de Secreto | Patrón Heurístico / Regex | Riesgo |
|---|---|---|
| **OpenAI API Key** | `sk-[a-zA-Z0-9]{20,}` / `sk-proj-[a-zA-Z0-9-_]{40,}` | Crítico |
| **AWS Access Key ID** | `AKIA[0-9A-Z]{16}` | Crítico |
| **AWS Secret Key** | `(?i)aws_secret_access_key.*['"][0-9a-zA-Z/+]{40}['"]` | Crítico |
| **GitHub Personal Token** | `ghp_[a-zA-Z0-9]{36}` / `github_pat_[a-zA-Z0-9]{22}_[a-zA-Z0-9]{59}` | Crítico |
| **Slack Token** | `xox[baprs]-[0-9a-zA-Z]{10,48}` | Alto |
| **Private SSH/RSA Key** | `-----BEGIN (RSA|EC|OPENSSH|DSA)? PRIVATE KEY-----` | Crítico |
| **JWT Token** | `eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}` | Alto |
| **Database Connection String** | `(?:postgres|mysql|mongodb|redis):\/\/[^:]+:[^@]+@` | Crítico |

## 2. Detección por Entropía de Shannon

Cadenas con alta aleatoriedad en asignaciones de variables (`API_KEY = "..."`, `SECRET = "..."`) son marcadas para revisión heurística cuando:
- Longitud > 24 caracteres.
- Entropía calculada $H \ge 3.8$ bits/símbolo.
- Nombre de variable contiene `secret`, `token`, `password`, `key`, `auth`, `credential`.

## 3. Protocolo de Remediación

1. **Notificación Inmediata**: Atenea alerta al usuario especificando archivo y línea (sin mostrar el secreto completo en el log).
2. **Revocación**: Recomendar revocación inmediata del secreto en la plataforma proveedora (AWS IAM, GitHub Tokens, OpenAI API Console).
3. **Migración a Entorno Seguro**:
   - Mover el valor a un archivo `.env` fuera del control de versiones.
   - Verificar que `.gitignore` contenga `.env`, `*.pem`, `*.key`.
4. **Limpieza del Historial Git** (si ya se hizo commit):
   - Utilizar `git-filter-repo` o `BFG Repo-Cleaner` para purgar el secreto del historial.
