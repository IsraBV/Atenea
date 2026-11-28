# PinchTab: Navegador Nativo Ultraligero para IA
Basado en: `https://github.com/pinchtab/pinchtab`

Bridge y orquestador de navegador para que Atenea navegue, interactúe con aplicaciones web y recopile datos de forma ultrarrápida, reduciendo el consumo de tokens en un 90%.

## 1. Innovación Clave: Árbol de Accesibilidad vs HTML Crudo
- **El problema tradicional**: Volcar el HTML completo de una página consume entre 15,000 y 40,000 tokens de contexto y confunde al modelo con scripts, estilos y ruido visual.
- **La solución PinchTab**: Extrae únicamente el **Árbol de Accesibilidad (Accessibility Tree)** semántico con referencias deterministas estables (ej. `e1`, `e2`, `e5`):
  - Botón: `[e12] "Iniciar Sesión"`
  - Input: `[e14] "Correo electrónico"`
  - Enlace: `[e18] "Ver resultados"`
- **Consumo**: Apenas **~800 tokens por página** (reducción del 95%).

## 2. Modos Avanzados
1. **Modo Sigilo (Stealth Mode)**:
   - Parchea `navigator.webdriver`.
   - Modifica fingerprints y User-Agents para evitar bloqueos por Cloudflare o protecciones anti-bot estándar.
2. **Sesiones Persistentes**:
   - Guarda perfiles locales, cookies y tokens de autenticación para que Atenea pueda realizar tareas dentro de sesiones ya iniciadas (Gmail, GitHub, plataformas de estudio).
3. **API REST Local**:
   - Expone un servidor HTTP ligero en loopback (`http://127.0.0.1:9867`) con comandos simples:
     - `POST /navigate`: `{ "url": "https://..." }`
     - `GET /snapshot`: Devuelve el árbol accesible resumido.
     - `POST /action`: `{ "element": "e12", "action": "click" }` o `{ "element": "e14", "action": "type", "text": "..." }`
