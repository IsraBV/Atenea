# Handoff — Perfiles automáticos de Qwen (trabajo / juego)

Fecha: 2026-11-25
Directorio: `C:\Users\ifgom\Desktop\Atenea\Atenea`
Rama: `main` (5 commits locales desde el handoff original; árbol limpio, sin push)

## 1. Objetivo y decisiones ya aprobadas

Mantener Atenea 100 % local con Qwen 3.6 35B-A3B como cerebro/voz, con el
orquestador validando todo, y añadir dos perfiles automáticos sin romper visión,
personalidad ni el techo de VRAM acordado.

- **Perfil trabajo:** caché MoE `2048 MiB`, batch `1024/512`.
  Medido: ~37.4 t/s, prefill ~466 t/s, ~5.4 GB VRAM.
- **Perfil juego:** caché MoE `0`, batch `512/128`.
  Medido: ~30.2 t/s, prefill ~168 t/s, ~3.1–3.3 GB VRAM (techo de 4 GB).
- Mismo GGUF en ambos:
  `models\Qwen\Qwen3.6-35B-A3B-Q4_K_M-oficial.gguf`.
- `mmproj` intacto:
  `models\Qwen\mmproj-Qwen_Qwen3.6-35B-A3B-bf16.gguf`.
- Muestreo sin cambios: temp 0.7, top-p 0.8, top-k 20, min-p 0,
  presence 1.5, repeat 1.0, reasoning off/0.
- Decenas de pruebas de personalidad/identidad y visión ya pasaron con este
  GGUF; las diferencias de hash por caché/batch son numéricas, no de estilo.
- Descartados: caché 768 MiB (baja a ~26 t/s) y 4096 MiB (~7 GB VRAM).

Registrado también en `docs/decisiones.md` como **D29**.

## 2. Qué quedó implementado

### Configuración
- `config\settings.toml`
  - `ruta_modelo` apunta al GGUF oficial.
  - Valores base del perfil trabajo: `moe_cache_mib = 2048`,
    `batch_size = 1024`, `ubatch_size = 512`.
  - Comentario actualizado: en juego se aplican 0/512/128 en memoria.
- `core\config_panel.py`
  - Nueva clave `ruta_modelo` en los defaults de `[llm_local]`.
  - Normalización estricta: solo ruta absoluta `.gguf` (≤256 caracteres);
    si no, vuelve al default.
- `api\local_server.py`
  - `_CLAVES_SERVIDOR_LLAMA` incluye `ruta_modelo`.
  - `/estado/modelo` devuelve además `perfil` y `modo_juego`.
  - `/voz/overlay` devuelve además `perfil` para que el overlay (otro proceso)
    pinte la insignia correcta sin consultar otro endpoint.
  - `GET /perfil-qwen/estado` (token) devuelve perfil, banderas y debounce.
  - `POST /perfil-qwen/cambiar` (token) exige `confirmar: true` y un perfil
    de la lista cerrada `trabajo`/`juego`; todo queda auditado.
  - Arranque lanza el gestor de perfiles en hilo daemon; apagado lo detiene.

### Motor y conmutación
- `core\perfiles_qwen.py` (nuevo)
  - `TRABAJO`/`JUEGO` con los tres overrides medidos.
  - `aplicar()` reinicia `llama-server` con overrides **en memoria**, sin
    escribir la configuración del usuario; si falla, conserva el perfil
    anterior y audita el rechazo.
  - `notar_muestra()` exige 3 muestras consecutivas y ≥45 s entre cambios.
  - `_ciclo()` muestrea `ResourceGuard` cada 3 s; si falla la telemetría,
    entra en juego (R5) y no tumba la conversación.
  - `iniciar()` es idempotente y no cambia nada bajo pytest.
- `app\desktop_app.py`
  - `asegurar_llama_server()` acepta `overrides` y usa `ruta_modelo`
    configurada si existe; si no, fallback al GGUF oficial.
  - `reiniciar_llama_server()` propaga `overrides`.
  - `detener_llama_server()` mata el `llama-server` del puerto 1234 **y
    cualquier duplicado de Atenea**; `matar_llama_servers_duplicados()` retira
    los que usen el GGUF/`mmproj` propio en otros puertos, sin tocar llama.cpp
    de otras aplicaciones.
  - El `mmproj` sigue fijo; no se tocó ningún peso ni el encoder visual.
- `scripts\iniciar_llama_server.ps1`
  - Fallback usa el GGUF oficial y lee `ruta_modelo` desde `config_panel`.
  - Banderas por defecto alineadas con trabajo: 2048 / 1024 / 512.
- `app\voz\vision_local.py`
  - La visión reutiliza el único servidor del puerto 1234; ya no lanza el
    reserva de 8081 con el mismo GGUF/`mmproj`.
  - No se activó captura de pantalla: `config\monitores_vision.json` sigue
    en `[]`. Las imágenes adjuntas siguen siendo consentimiento explícito.
- `app\voz\overlay_local.py`
  - El dock muestra una insignia `⚙️ Trabajo` o `🎮 Juego` junto a la marca.
  - El overlay corre en otro proceso, así que recibe el perfil desde
    `GET /voz/overlay` (campo `perfil`) en el sondeo que ya hacía cada 0,8 s.
  - El hilo de UI solo lee el valor recibido cada segundo y actualiza la
    etiqueta; si la API no responde, conserva la última etiqueta.

### Pruebas
- `tests\test_perfiles_qwen.py` (nuevo, 11 pruebas)
  - Overrides correctos y sin claves de personalidad/muestreo/mmproj.
  - Sin iniciar no hay overrides (las pruebas no cambian de perfil).
  - Reinicio recibe los overrides; fallo de reinicio conserva el perfil.
  - Perfil desconocido se rechaza.
  - Debounce de 3 muestras y reset con muestra estable.
  - `ruta_modelo` solo acepta `.gguf` absoluto y el default es el GGUF oficial.
  - `detener_llama_server()` retira también el duplicado heredado del puerto
    8081.
  - La etiqueta del overlay refleja `trabajo` y `juego` e ignora valores
    desconocidos que pueda devolver la API.

### Integridad
- `config\integridad.json` regenerado con `core.integrity generar`.
- `python -m core.integrity verificar` → **Integridad del nucleo: OK.**

## 3. Donde me quedé

Código terminado y verificado con pruebas automatizadas. Estado actual:

- `pytest -ra`: **445 passed**, 1 fallo preexistente, 2 skips.
  - Fallo preexistente de latencia en `tests\test_obs_vision_chat.py`
    (`assert 160 <= 90`).
  - Skips: PDF maestro ausente (`test_h11_documentos.py`).
- Los 11 tests de perfiles, 28 de intención por voz (3 de ellos de integración
  con `/chat`) y 9 del motor de iniciativa pasan solos y en la suite completa.
- Ruff y mypy sobre los módulos nuevos (`core/perfiles_qwen.py`,
  `core/intencion_perfil.py`, `core/iniciativa.py` y sus tests): **limpios**.
  Globales: ruff 764 hallazgos y mypy 42 errores en 9 archivos,
  todos preexistentes (ninguno en las líneas nuevas). Bandit ya corre con
  `PYTHONIOENCODING=utf-8`: 328 hallazgos (323 LOW / 5 MEDIUM), 0 errores de
  ejecución; las líneas best-effort nuevas llevan `# nosec B110` y bajaron el
  total de 330 a 328. `pip_audit` reporta 60 vulnerabilidades en 4 dependencias
  ya instaladas (`diffusers`, `filelock`, `setuptools`, `transformers`;
  `torch +cu126` no es auditable). Ninguna deuda nueva fue introducida.
- Panel revalidado con Edge/Playwright tras todos los cambios: `/panel` HTTP
  200, `pageerrors=[]`, modelo `qwen3.6-35b-a3b` y chat visibles.

### Cancelación aparente y retraso de voz (reporte de Israel, 2026-11-25)
- El log de la API muestra **dos** interrupciones reales, ninguna espontánea:
  1. `POST /chats/…/retroceder` precedido de `/voz/detener` y
     `/progreso/cancelar`: fue el botón «Editar y retroceder» de un mensaje.
  2. `POST /voz/detener` + `/progreso/cancelar` desde la pestaña del panel:
     fue el botón Detener (o un `Enter` con ese botón todavía enfocado).
- `api\panel\index.html` ahora hace `blur()` del botón Detener al pulsarlo y al
  ocultarlo, y devuelve el foco a la entrada; el botón «Editar y retroceder»
  también pierde el foco. Así un `Enter` posterior no vuelve a interrumpir.
- Retraso medido: la **primera** transcripción tardó **7.7 s** por cargar
  Whisper large-v3-turbo y verificar CUDA; las siguientes, **266 ms**. El TTS
  tardó 1.8 s la primera vez y ~0.65 s después.
- `app\voz\stt_local.py` expone `precargar_modelo()` y
  `api\local_server.py` lo llama en el preload de arranque, junto a XTTS.
  Tras reiniciar, la primera transcripción por `/voz/transcribir` bajó a
  **650 ms**. Sigue siendo 100 % local y en el mismo `large-v3-turbo`.

### Regla nueva de voz (decisión de Israel del 2026-11-25)
- La voz **ejecuta directo**: no pasa por N0–N3 ni pide confirmación cuando hay
  intención real de cambio de perfil. Ya no se usa el Documento Maestro ni el
  contrato viejo del orquestador como fuente de verdad para este caso.
- No hay frase rígida. `core\intencion_perfil.py` acepta peticiones naturales
  ("me voy a jugar un rato", "voy a jugar valorant", "necesito más VRAM",
  "ya terminé de jugar") y rechaza menciones sueltas ("¿qué juego estás viendo?",
  "hablamos del juego"). Normaliza tildes y puntuación para tolerar el STT.
- El prompt de `brain\qwen.py` le hace saber a Atenea que **puede** cambiar de
  perfil cuando lo sienta natural. Si decide hacerlo, escribe
  `[[PERFIL:juego]]` o `[[PERFIL:trabajo]]` al final de su respuesta. La marca
  se elimina siempre antes de mostrarla o leérsela a Israel y **nunca autoriza
  por sí sola**: debe coincidir con la compuerta local del texto de voz.
- `api\local_server.py` aplica el cambio en segundo plano después de generar la
  respuesta (para no cortar la generación) y audita `_perfil_qwen_voz`. El
  overlay actualiza la insignia porque ya lee `perfil` de `/voz/overlay`.
- Sigue siendo 100 % local, con el mismo GGUF oficial y el mismo `mmproj`.

### Atenea Curiosity Engine
- `core\iniciativa.py`: `MotorIniciativa` decide con silencio real (12 min),
  cooldown de 30 min, confianza ≥ 0.75, control de repetición y sin
  interrupciones en modo juego. Tipos: curiosidad, seguimiento y ayuda.
- `app\voz\overlay_local.py` usa el motor en su bucle; la frase la genera Qwen
  local desde un evento contextual (`crear_cerebro_qwen()`) con una sola frase,
  sin saludo genérico. Si el modelo no responde, mantiene las frases de respaldo.
- Defaults nuevos en `[voz]`: `iniciativa_confianza_minima`,
  `iniciativa_cooldown_minutos` e `iniciativa_no_interrumpir_juego`;
  `intervalo_curiosidad_minutos` subió de 6 a 12.

- **Arranque reparado:** el panel web moría con `SyntaxError: Unexpected token
  ')'` porque al eliminar el bloque de permisos de micrófono se borró también el
  `}` que cerraba `cargarDispositivosAudio()` en `api\panel\index.html`. Se
  restañó ese cierre. Verificado con Edge/Playwright: `/panel` carga sin
  excepciones y, con el token inyectado, muestra la interfaz completa.
- **`git status`:** 14 archivos modificados + 7 nuevos, sin commit ni push.

## 4. Lo que falta

1. **Validación real en vivo (completada salvo visión/personalidad):**
   - ✅ Arrancar la API y comprobar `/app/estado_carga` al 100%,
     `/estado/modelo` y `/perfil-qwen/estado` con token.
   - ✅ Confirmar que al iniciar se aplica el perfil trabajo con caché 2048 y
     que `/voz/overlay` devuelve `perfil=trabajo`.
   - ✅ Probar el cambio por voz con frases naturales y comprobar que una
     mención suelta no cambia nada:
     - `¿qué juego estás viendo?` → `perfil_qwen=""`, estado `trabajo`.
     - `me voy a jugar un rato` → `perfil_qwen="juego"`, sin confirmación,
       overrides `0 / 512 / 128`, `/health` ok en el puerto **1234**.
     - `ya terminé de jugar, volvemos al trabajo` → `perfil_qwen="trabajo"`,
       overrides `2048 / 1024 / 512`, `/health` ok.
     - En los tres casos la respuesta mostrada no contiene `[[PERFIL:…]]`.
   - ✅ VRAM: con el perfil juego, Atenea añade **≈2.6 GB** (total del equipo
     4.65 GB; los otros ≈2.0 GB son de apps ya abiertas: Edge, Steam, WhatsApp,
     etc., que no se cerraron). Al volver a trabajo el total sube a 6.74 GB.
     Medición: total sin llama-server 2.06 GB → con juego 4.65 GB → con trabajo
     6.74 GB. El techo de 4 GB se cumple para el consumo propio de Atenea.
   - ✅ No aparecieron procesos `llama-server` duplicados; se reutilizó el mismo
     GGUF oficial y el mismo `mmproj` (`--no-mmproj-offload`) en el puerto 1234.
     El servidor de visión de 8081 se eliminó: cargaba el mismo modelo.
   - ⬜ Repetir una prueba de visión con imagen adjunta y una de personalidad
     en ambos perfiles.
2. Opcional: añadir el perfil activo también en `api\panel\index.html`
   (el overlay y la API ya lo muestran; el panel web todavía no).
3. En esta reparación no se tocó `brain\conversacion\llm_local.py` (las
   modificaciones previas del otro agente siguen presentes), pesos GGUF,
   `mmproj`, N0–N3, permisos ni confirmaciones.
4. No se hizo commit, push, merge ni tag: requiere aprobación explícita.

## 5. Comandos útiles

```powershell
cd C:\Users\ifgom\Desktop\Atenea\Atenea
.\.venv\Scripts\python.exe -m pytest -ra
.\.venv\Scripts\python.exe -m pytest -ra tests/test_perfiles_qwen.py
.\.venv\Scripts\python.exe -m ruff check core/perfiles_qwen.py tests/test_perfiles_qwen.py
.\.venv\Scripts\python.exe -m core.integrity verificar
git status --short
```

## 6. Salvedad documental

El archivo `docs\Proyecto_Atenea_V5_Documento_Maestro.pdf` y el texto extraído
`%TEMP%\opencode\atenea_full.txt` no existen en este entorno. Se cumplieron los
pasos de continuidad leyendo completos `docs\HANDOFF.md` y
`docs\decisiones.md`, más `AGENTS.md`. Este archivo sustituye al documento
ausente para la continuación de este hito.

## 7. Auditoría completa de capacidades y límites (2026-11-25)

Solicitada por Israel («Revisa todo bien»). Siete auditorías de solo lectura en
paralelo + verificación directa de los hallazgos críticos. **No se cambió código;
este handoff es el único documento nuevo.** No hay PDF maestro ni texto extraído
en este entorno.

### 7.1 Qué es Atenea en realidad

Un modelo local que **propone texto**, un orquestador que **decide y ejecuta** y
un conjunto de skills confinadas. No es un agente autónomo de código:

- Cerebro operativo: **Qwen 3.6 35B-A3B** (D29, `docs\decisiones.md:62`), GGUF
  oficial en `C:\Users\ifgom\Atenea\models\Qwen\...oficial.gguf`, mismo `mmproj`,
  `llama-server` en `127.0.0.1:1234`, API en `8765`.
- La fuente de verdad del cerebro es `config\settings.toml` + el código (D29).
- `brain\qwen.py:1-10` y `brain\conversacion\llm_local.py:15-24`: sin
  `tools`/`tool_calls`/`functions`, solo `127.0.0.1:<puerto>/v1`.
- `core\orchestrator.py:437-769` es el único punto que llama a una skill
  (`self.ejecutor(...)` en `:723-733`). Antes: esquema Pydantic, niveles,
  permisos, confirmaciones, cuota y parada de emergencia; después: auditoría.

### 7.2 Codificación: qué hay detrás de las «skills de programación»

- `brain\programacion\{frontend_wizard,gsap_skills,gamedev_skills}.py` son
  **constantes de texto** inyectadas al prompt por
  `obtener_contexto_programacion()` (`brain\programacion\__init__.py:31-69`),
  solo en la ruta conversacional (`brain\qwen.py:763-769`). No ejecutan nada.
- `reality_checker.auditar_codigo()` (`reality_checker.py:27-44`) son dos regex
  (TODO / función vacía) y **no está conectado al flujo**; solo se usa en tests.
- El prompt de programación pide código limpio y explicaciones concisas
  (`brain\qwen.py:116-118`, `:763-769`).
- Atenea **puede** analizar código pegado o adjunto: el panel lee texto plano
  localmente (<10 MiB) y trunca a 120.000 caracteres para el prompt
  (`api\panel\index.html:4686-4713, 5409-5418`); admite hasta 100 imágenes de
  6.000.000 caracteres (`api\local_server.py:71, 87-97`); contexto 8192 y
  `max_tokens=3500` en trabajo (`config\settings.toml:132, 105`).
- Atenea **puede materializar** código como texto en
  `C:/Users/ifgom/Documents/Atenea-Pruebas` (`config\allowed_folders.toml:3-4`):
  `crear_documento` y `editar_archivo` son N2; `editar_archivo` **solo agrega al
  final** (`skills\files.py:213-223`), con snapshot previo y rollback.
- Atenea **no puede** ejecutar ese código: no hay `ejecutar_terminal` en el
  catálogo (`core\schemas.py:23-63`, `tests\test_schemas.py:21-22`);
  `cmd.exe`/`powershell.exe` están en lista negra; no hay commit, push, pip ni
  escritura en su propio repo (`skills\files.py:28-42`, AT-09). Sobrescribir y
  borrar están deshabilitados por flag (N3, doble `si`).
- La única compilación externa es `pdflatex` para documentos, con
  `shell=False` y timeout 30 s (`skills\files.py:164-210`); no compila código
  del usuario.

### 7.3 Tareas pesadas y concurrencia

- Un solo `llama-server` en 1234 con `parallel=1`: chat, visión, iniciativa y
  cambio de perfil compiten por el mismo motor. `timeout=120 s` por petición
  (`config\settings.toml:104`). No hay servidor de reserva en 8081: cargaba el
  mismo GGUF/`mmproj` y duplicaba VRAM/RAM.
- Perfiles en memoria, mismo GGUF: trabajo `2048 MiB / 1024 / 512` (~37,4 t/s,
  ~4,7 GB propios) y juego `0 / 512 / 128` (~30,2 t/s, ~2,6 GB propios, techo
  4 GB). 3 muestras consecutivas, ≥45 s entre cambios, reinicio con espera de
  `/health` de 25 s, auditoría y conservación del perfil anterior si falla.
- `pausar_en_gaming=false` y `descargar_en_gaming=false`: en juego **no se calla
  la voz ni se expulsa el modelo**; solo se conmuta el perfil.
- STT: faster-whisper `large-v3-turbo` en CUDA `int8_float16` con fallback CPU
  (`app\voz\stt_local.py:101-128`); precargado en API y escritorio. TTS: XTTS-v2
  local en CUDA con aparcado a RAM (`tts_local.py:406-445, 618-670`). Matiz:
  en el arranque del 2026-11-25 el coqui TTS hub descargó 9 archivos del modelo a
  `%LOCALAPPDATA%\tts` (primer uso); la **inferencia** es local, pero la
  adquisición inicial del modelo sí usó red. Visión
  local por `PIL.ImageGrab` + mismo GGUF/`mmproj`; OCR `winocr`/`spa+eng` sin
  VRAM. `config\monitores_vision.json = []`: sin monitores compartidos, Atenea
  no describe la pantalla.
- Superficie: **70 rutas HTTP** (27 GET / 40 POST / 3 DELETE), token
  `X-Atenea-Token`, loopback forzado, docs desactivados. Sin token solo
  `/salud`, `/panel`, PWA, `/app/estado_carga` y el callback GET de Spotify.
- Cuota de 10 acciones N2/N3 por minuto; progreso con 40 canales y TTL 300 s;
  `/chats/{id}/retroceder` cancela generación y TTS y revierte snapshots/git
  solo si se pide (`revertir_archivos=false` por defecto).
- `POST /alto` congela el orquestador y borra confirmaciones, pero **no detiene
  TTS ni canales de progreso**: para eso existen `/voz/detener` y
  `/progreso/cancelar`.

### 7.4 Excepciones y riesgos verificados (no corregidos en esta auditoría)

| Prioridad | Hallazgo | Evidencia |
|---|---|---|
| Alta | El historial de chat recupera los **mensajes más antiguos**, no los recientes: `ORDER BY creado ASC LIMIT 12` y `/chat` pide exactamente 12. En chats largos Atenea pierde el hilo. | `memory\chat_store.py:164-169`; `api\local_server.py:1020-1028` |
| Alta | La relajación por voz alcanza **N1 y N2** (cualquier nivel < N3), aunque `settings.toml:16-17` y el docstring digan «solo N1». Por voz, `editar_archivo`, `crear_documento`, `spotify_reproducir`, `grabar_pantalla`, `buscar_internet` y `mcp_ejecutar_herramienta` **no piden confirmación** (sí permisos y cuota). | `core\permissions.py:575-599` |
| Alta (latente) | El puente MCP ignora `Permisos` (`_ = permisos`) y no aplica whitelist de herramientas. Hoy los 3 servidores están `enabled=false`; si se activan, el perímetro crece sin validación propia. | `skills\mcp_bridge.py:16,41-65`; `config\mcp_servers.json:11,20,28` |
| Media | `/chat` llama a `orch.permisos.nivel_accion(...)`, método que no existe; la rama con `p_cand` y sin contexto de proyecto puede levantar `AttributeError` (no es un bypass). | `api\local_server.py:1347-1351`; `core\permissions.py` |
| Media | Fallback de `/obs/escena` usa `subprocess.Popen` sin import; los únicos imports son locales al overlay. Nunca abre OBS y cae en 502. | `api\local_server.py:2082-2091` vs `:1917,1959,1972,1986` |
| Media | El fallback de `iniciar_llama_server.ps1:61-63` encendía `--reasoning on`/budget `-1` contra `thinking_habilitado=false` (ya corregido en la sección 8). | `config\settings.toml:120-122` |
| Media | Historial y retención de memoria son decorativos: `guardar_historial=false` y `retencion_dias=30` no se leen en código; el historial se persiste igual en `ChatStore`. | `config\settings.toml:146-147`; búsqueda global |
| Baja | Doble precarga de STT/XTTS (API + escritorio) y dos motores con el mismo GGUF si se activa el de visión; escribe en la misma GPU. | `api\local_server.py:1868-1879`; `app\desktop_app.py:801-815` |
| Baja | `editar_archivo` solo agrega; no hay sustitución de bloques sin N3 deshabilitado. No hay OCR en chat (`ocr_chat_habilitado=false`). | `skills\files.py:213-223`; `config\settings.toml:32` |

### 7.5 Calidad y cobertura

- 445 tests pasados, 1 fallo preexistente de latencia en
  `test_obs_vision_chat.py`, 2 skips; integridad del núcleo OK sobre 135
  archivos `.py` (no cubre `settings.toml`).
- 44 archivos de tests / 370 funciones; **0 tests directos** para `tools/*`,
  `scripts/*.ps1`, `construir_args_llama_server` ni el puente MCP activo.
- Deuda global sin cambios: ruff 764 hallazgos, mypy 42 errores en 9 archivos,
  bandit 328 hallazgos, pip_audit 60 vulnerabilidades.
- Bitácora de aprendizaje activa y redactada (644 entradas), sin entrenamiento
  automático; recuerdos explícitos: 2; chats: 2 / 17 mensajes.

### 7.6 Corrección a la respuesta anterior

Mi resumen anterior decía «no puede escribir archivos ni ejecutar nada por su
cuenta», lo cual era incompleto. El alcance cambió por decisión de Israel el
2026-11-25 y quedó descrito en la **sección 8**. Las «skills de programación»
siguen siendo prompts, no ejecutores.

Estado al cerrar la auditoría: integridad OK, sin commit, push, merge ni tag.
Durante la revisión el perfil era **trabajo** y la API respondía; al terminar ya
no escucha en `8765` (el cierre pudo hacerlo Israel) y solo queda `llama-server`
en `1234`. No se reinició nada sin pedirlo.

## 8. Ampliación de capacidades (decisión de Israel, 2026-11-25)

Respuesta a la auditoría de la sección 7. Tres decisiones explícitas:

1. Terminal con shell completo, instalación de paquetes y archivos editables
   fuera del repositorio de Atenea.
2. La potencia se usa en el perfil de trabajo, que queda siempre con la
   configuración alta; el juego sigue con techo de 4 GB. No se añadió un modo
   alternativo ni se toca la voz.
3. Acercarse a un asistente de desarrollo: el modelo **sigue sin herramientas**;
   la capacidad real está en skills nuevas detrás del orquestador.

### 8.1 Dos modos de confirmación, conmutables desde el chat

- `core\modo_confirmacion.py`: `por_comando` (defecto: N1/N2/N3 piden
  confirmación, N3 con `sí` literal y doble para borrar/sobrescribir) y
  `desarrollador` (sin confirmaciones durante 30 min por defecto, máx. 60;
  caduca sola; vive en RAM y se reinicia al arrancar).
- La acción N3 `configurar_confirmacion(modo, duracion_minutos?)` se propone
  desde el chat con frases como «modo desarrollador» o «modo por comando» y
  queda auditada. El mensaje de confirmación avisa de lo que se relaja.
- `Permisos.exige_confirmacion()` consulta el modo **antes** del nivel. El modo
  desarrollador **no** desactiva permisos, rutas protegidas, cuota ni parada de
  emergencia; todo sigue pasando por `Orquestador.ejecutar_propuesta()`.
- La excepción de voz para N1/N2 se conserva; se corrigió el comentario de
  `settings.toml` que decía «solo N1».

### 8.2 Terminal, paquetes y archivos

- `ejecutar_terminal(comando, cwd?, timeout?)`: N3, `shell=True` (cmd o
  PowerShell según el comando), salida recortada a 20 000 caracteres y timeout
  1..600 s. El `cwd` se valida y el comando se rechaza si apunta al código
  propio; se exceptúa el intérprete de `.venv` para poder instalar paquetes.
- **Visibilidad en el chat (petición de Israel):** antes de ejecutar se publica
  un paso `Terminal: <comando>` en el bus de progreso. Su detalle contiene el
  comando completo (`$ ...`), el `cwd` y, al terminar, el código de salida o el
  error. Así se ve en el bloque «Thought» **mientras corre** y queda guardado en
  los `pasos` del mensaje. Si el comando falla o expira, el paso se marca `error`
  pero el comando sigue visible. `/chat` también nombra la acción con el comando
  para terminal, el paquete/gestor para instalación y el modo elegido para
  confirmaciones.
- `instalar_paquete(paquete, gestor='pip'|'winget'|'npm', extra?)`: N3, construye
  el comando con `list2cmdline`, valida el nombre contra inyección de shell y
  usa el intérprete local de Atenea para `pip`. El comando construido se muestra
  en el mismo paso del «Thought».
- `Permisos.validar_ruta()` ahora permite leer y escribir en **cualquier ruta
  local**, menos el código de Atenea y `%LOCALAPPDATA%\Atenea`. UNC y `..`
  siguen prohibidos. Las rutas relativas se resuelven contra la carpeta base.
- `editar_archivo()` gana `modo='reemplazar'` (archivo completo) y
  `modo='buscar'` (bloque literal, `todo=False` para solo la primera aparición),
  ambos con snapshot previo. `agregar` sigue siendo el defecto.
- `eliminar_habilitado` y `sobrescribir_habilitado` pasan a `true`; siguen siendo
  N3 con doble confirmación y snapshot. La fuente de verdad es el código +
  `settings.toml`.

### 8.3 Trabajo pesado sin frenar la voz ni el juego

- Trabajo: `moe_cache_mib=2048`, batch `1024/512`; juego: `0`, batch `512/128`,
  mismo GGUF oficial y mismo `mmproj`, sin descargas ni cambio de pesos.
- `parallel=1`: una sola generación a la vez. El terminal corre en el pool de
  hilos de FastAPI y emite progreso, así que no bloquea el bucle de la API ni
  el overlay de voz.
- El puente MCP permanece apagado (`enabled=false` en los 3 servidores) y sin
  whitelist de herramientas: no se habilitó en esta ampliación.
- **Tok/s en la respuesta (petición de Israel):** el cliente SSE pide
  `stream_options.include_usage`; llama.cpp entrega `timings.predicted_per_second`
  en el último chunk. `_metricas_llm()` normaliza el valor y el orquestador lo
  expone por `ContextVar` (un chat no mezcla las métricas de otro). `/chat`
  devuelve `tokens_por_segundo`, lo guarda en `meta` del mensaje y el panel lo
  muestra como `NN.N tok/s` junto a la hora de la burbuja. Es solo visual:
  **no se lee en voz**.

### 8.4 Correcciones de auditoría aplicadas

- Historial: subconsulta `ORDER BY creado DESC LIMIT ?` y reordenamiento
  `ASC` al devolverlo; `/chat` ya recibe los 12 mensajes **recientes** en orden.
- `/chat`: `orch.permisos.nivel_accion(...)` (inexistente) sustituido por
  `core.schemas.nivel_de(...)`.
- `/obs/escena`: `import subprocess` movido al nivel del módulo (antes daba
  `NameError` y caía en 502).
- `scripts\iniciar_llama_server.ps1`: fallback con `--reasoning off` y budget
  `0`, coherente con `thinking_habilitado=false`.
- `scripts\iniciar_atenea.ps1`: la creación del token usa `python` (consola) en
  vez de `pythonw`; este último no devuelve `$LASTEXITCODE` y hacía que el
  lanzador abortara aunque el token ya existiera. API reiniciada con el código
  nuevo: `8765` arriba y `llama-server` intacto en `1234`.
- La doble precarga de STT/XTTS (API + escritorio) se dejó como está: ambas
  llamadas usan el mismo módulo en caché, no duplican memoria.

### 8.5 Verificación

- `compileall` sobre `core`, `skills`, `brain`, `api`, `memory` y `tests`: 0.
- ruff y mypy sobre los archivos tocados: **ningún hallazgo nuevo**. La deuda
  global preexistente no se tocó.
- Pruebas nuevas: 11 en `tests\test_terminal_y_confirmacion.py` (dos verifican
  que el comando aparece en el «Thought», también al fallar) y 4 en
  `tests\test_tokens_por_segundo.py`; se ajustaron `test_schemas.py`,
  `test_at_07_ruta_fuera_de_carpeta.py` y `test_h7_screen_capture.py` a la nueva
  política de rutas. 88 pruebas dirigidas pasan tras los cambios de tok/s.
- Última suite completa antes del ajuste de H7: **453 passed, 2 failed, 2
  skipped**. Un fallo es el preexistente de latencia; el otro era la prueba de
  ruta no autorizada, corregida después y verificada sola (31/31). La corrida
  final de confirmación la detuvo Israel al 63 % (solo el fallo preexistente).
- `config\integridad.json` regenerado; `core.integrity verificar` → **OK**.
- Todo el trabajo queda registrado en seis commits locales agrupados por tema;
  sin push, merge ni tag.

## 9. Cierre de sesión 2026-11-25 (estado vigente)

Las cifras de las secciones 3–8 son del momento en que se escribieron; esta
sección manda.

### 9.1 Commits locales nuevos (sin push, merge ni tag)
1. `64c167c` — copiar mensaje del panel espera al portapapeles y tiene fallback.
2. `59193b2` — normalizar fonemas alargados antes de sintetizar (8 pruebas).
3. `0f4215c` — `/chat/mensaje_asistente` usa el chat reciente sin `chat_activo()`.
4. `592f103` — investigar busca el tema, no la orden ni repositorios.
5. `de61f77` — evitar respuestas cortadas por límite de tokens/caracteres.

`git status --short` → limpio.

### 9.2 Investigación en internet vs. repositorios
- `brain\rules.py` añade `extraer_tema_investigacion()`: quita verbos y
  cortesías; «¿Podrías investigarme los partidos de hoy?» → `partidos de hoy`.
- La orden se marca `tipo="web"`; GitHub solo con mención explícita (`repo`,
  `repositorio`, `GitHub`, `branch`, `pull request`) o `tipo="github"`.
- `skills\research_and_open.py` aplica una red de seguridad para no abrir
  pestañas de ortografía/conjugación cuando llegue la orden literal.
- Regresiones en `tests\test_partidos_y_carga.py` (frase exacta, sin GitHub
  para `tipo="web"`, limpieza en la skill).

### 9.3 Respuestas que parecían cortadas
Causas corregidas, todas locales y sin tocar pesos ni `mmproj`:
- `max_tokens_voz`: **160 → 512** en `config\settings.toml`, defaults de
  `ConfigLLM`, `brain\qwen.py` y del panel (`max` 1024 → 2048, `value`/fallback
  160 → 512). La voz ya puede cerrar la idea.
- Chat escrito: el tope de **450 tokens** queda solo para saludos de una línea
  (`_es_saludo_breve`, ≤8 palabras y sin `?`). Cualquier pregunta real usa los
  3500 tokens configurados; antes «los partidos de hoy» caía en 450.
- TTS y streaming: topes de 1500/2000 caracteres subieron a 4000; la síntesis
  sigue dividiendo por oración en `api\local_server.py`.
- Auditoría de límites restante (por diseño): `MAX_CARACTERES_SALIDA=12000` en
  `brain\conversacion\llm_local.py`, `max_historial=12`, timeout 120 s.

### 9.4 Verificación final
- `.venv\Scripts\python.exe -m pytest -o addopts="" -q -p no:warnings` →
  **473 passed, 2 skipped**. Ya no queda el fallo de latencia (`160 <= 90`):
  la prueba ahora exige 320–2048 tokens de voz y 450 solo para saludos.
- `core.integrity generar` + `core.integrity verificar` → **OK**.
- API reiniciada con `.venv\Scripts\pythonw.exe -m app.desktop_app`:
  `/salud` 200, `/panel` 200, `/app/estado_carga` 100 %, `/estado/modelo`
  `qwen3.6-35b-a3b` en perfil `trabajo` (2048/1024/512), `/perfil-qwen/estado`
  iniciado, `/configuracion/cerebro` con `max_tokens=3500`,
  `max_tokens_voz=512`, `thinking=false`, y `llama-server /health` 200 en 1234.
- Sin push, merge ni tag.

### 9.5 Iniciativa proactiva (reporte de Israel, 2026-11-25)
- Síntoma: durante una conversación/trabajo con Atenea soltó «Aquí ando Israel,
  lista para lo que ocupes». La causa era que `_ultimo_evento_usuario` del
  overlay solo se actualizaba con acciones del propio dock (OBS), nunca con el
  chat o la API.
- `api\local_server.py`: middleware que registra toda petición POST/PUT/PATCH/
  DELETE como interacción real (excepto `/chat/mensaje_asistente`, que es la
  propia iniciativa). `/voz/overlay` devuelve `ultima_interaccion` y `ocupado`
  (progreso activo o TTS reproduciendo).
- `core\progreso.hay_activos()` (nuevo) expone si hay peticiones en curso.
- `app\voz\overlay_local.py`: `registrar_actividad_api()` sincroniza ese reloj;
  `_estado_para_iniciativa()` marca `user_is_busy` con voz, grabación, TTS,
  trabajo en API o generación en curso. Sin actividad concreta observable no se
  genera frase, y se descartan frases genéricas tipo «aquí ando / lista para lo
  que ocupes / en qué puedo ayudarte».
- Pruebas: 4 nuevas en `tests\test_iniciativa.py` y 2 en
  `tests\test_h15_fixes_interrupcion_volumen_progreso.py`.
- Verificación: **477 passed, 2 skipped**; API reiniciada y `/voz/overlay`
  devuelve `ocupado=false`, `perfil=trabajo`, `ultima_interaccion` actual; la
  iniciativa interna no la modifica y `/voz/actividad` sí.
- Commit: `fa79f8e` `fix(iniciativa): no hablar mientras el usuario conversa o
  trabaja` (sin push, merge ni tag).

### 9.6 Investigación del Razer Seiren V2 Pro (reporte de Israel, 2026-11-26)
- Israel preguntó por qué, al encender la PC y ponerse los audífonos, el Seiren
  V2 Pro se oía a sí mismo, y pidió revisar el chat porque «no lo hizo bien o lo
  hizo de una app antigua».
- `bitacora.jsonl` conserva las dos órdenes exactas (03:37:50 y 04:11:49 UTC),
  **ambas con `accion="conversacion"`, `nivel=0`**:
  - «Oye, Atenea, ¿podrías investigarme por qué el Razer Seiren V2 Pro cuando lo
    enciendo está como que un modo de que me escucho a mí mismo?»
  - «¿Podrías investigarme por qué el Razer Seiren V2 Pro está como que en modo
    que me escucho a mí mismo por los audífonos?»
  El archivo `chats.db` ya no guarda esa conversación (quedó limpio; solo tiene
  un chat de prueba), pero la bitácora sí conserva el texto y la decisión.
- Causa real: **no se usó ninguna app, vieja ni nueva**. `es_claramente_conversacion()`
  en `brain\qwen.py` marcaba como charla cualquier mensaje de ≥15 palabras que
  no empezara con un imperativo, y `_PATRONES_CONVERSACION_NARRATIVA` incluye
  «por qué». Como la frase empieza con «oye / ¿podrías...?» y tiene 27–29
  palabras, se cortaba antes de consultar reglas o a Qwen y nadie abría fuentes.
  Además, el motor de reglas solo cubría partidos y «investiga <tema>» directo;
  «¿podrías investigarme por qué...?» caía en el fallback `conversacion`.
  `atenea-debug.log` confirma que a esas horas solo hubo STT/TTS: sin búsquedas
  DDGS ni pestañas nuevas. Después, «abro la app y te enseño mi monitor» también
  quedó como conversación, sin ejecución.
- Corrección (commit `2920e7c`, sin push, merge ni tag):
  - `brain\rules.py`: `es_pedido_investigacion()` comparte el patrón de pedidos
    explícitos (oye/atenea, cortesía, «puedes/podrías...», verbo investigar/
    averiguar/consultar/buscar con sus enclíticos). Ese pedido se clasifica como
    `investigar_y_abrir` con `tipo="web"`, `open_results=true`.
  - `extraer_tema_investigacion()` quita el conector «por qué» antes de los
    artículos: la consulta queda `razer seiren v2 pro ... audifonos`, sin «por
    que», «podrías» ni «investigame». GitHub sigue exigiendo mención explícita.
  - `brain\qwen.py`: el atajo conversacional ya no devuelve `True` para pedidos
    de investigación, y el system prompt lo refuerza (frase larga + «por qué»
    sigue siendo `investigar_y_abrir`).
  - Regresión nueva en `tests\test_partidos_y_carga.py` con las tres frases del
    Seiren: reglas, atajo de Qwen y `CerebroQwen.interpretar()` devuelven
    `investigar_y_abrir`; una duda directa sin verbo («¿Por qué me escucho...?»)
    sigue siendo conversación.
- Verificación: suite completa **479 passed, 2 skipped**; `core.integrity
  verificar` → **OK**; clase en vivo con `CerebroQwen` sin cliente →
  `investigar_y_abrir` y `query='razer seiren v2 pro ...'`. API reiniciada con
  el código nuevo en `8765`, `llama-server` intacto en `1234`.

### 9.7 Control de volumen del overlay no se aplicaba (reporte de Israel)
- Israel reportó que el `-`/`+` del dock cambiaba el número pero la voz sonaba
  igual. Causa: hay **dos rutas de reproducción**.
  - Acciones por voz: `/chat` usa `_respuesta_en_segundo_plano(..., reproducir_local=True)`;
    la API sintetiza y `tts_local._reproducir_un_buffer()` sí escala las muestras
    con `tts_volumen`. Esa ruta funcionaba.
  - Respuestas conversacionales: `/chat` (línea ~1301) sintetiza con
    `reproducir_local=False` y devuelve `audio_b64`. Quien lo toca es el
    **overlay** con `sd.play(data, sr, device=dev_idx)` sin ningún escalado,
    así que el control del dock no tenía efecto sobre la voz.
- Corrección (commit `2d76425`, sin push, merge ni tag):
  - `app\voz\overlay_local.py`: nuevo `_factor_volumen_voz()` (0.0–1.0, tolera
    valores raros y topes) y `_reproducir_audio_respuesta()`, que escala las
    muestras antes de `sd.play`, omite la llamada si el volumen es 0 y aplica
    `pygame.mixer.music.set_volume(factor)` en el respaldo. El bloque en línea
    del hilo de voz se sustituyó por la llamada al método; la duración y el orbe
    se conservan.
  - El guardado `-`/`+` ya escribía `settings.toml` vía `/voz/volumen` y el
    endpoint `/voz/overlay` devuelve el valor al dock; faltaba solo aplicarlo
    al audio que reproduce el propio overlay.
  - Regresión en `tests\test_h15_fixes_interrupcion_volumen_progreso.py`:
    factor 30 % → 0.3, 0 % → sin reproducción, 150 % → 1.0, valor inválido →
    1.0, y `sd.play` recibe las muestras escaladas (0.5 → 0.15).
- Verificación: suite completa **480 passed, 2 skipped**; `core.integrity
  verificar` → **OK**; API y overlay reiniciados con el código nuevo, `/salud`,
  `/app/estado_carga` (100 %, TTS listo), `/voz/volumen` y llama-server `1234`
  responden. `tts_volumen` sigue en 100 % (valor previo, sin cambios del fix).

### 9.8 Auto-ocultado del overlay al ver pantalla (reporte de Israel)
- Israel pidió que, al activar que Atenea vea su pantalla, el dock no se quede
  arriba: debe apartarse por completo (ni la «barrita») y reaparecer solo si
  pone el puntero ahí.
- Causa: `_animar_hacia(False)` dejaba `alpha=0.82` y la geometría a `(-h + 6)`
  (arriba) o `(sh - 6)` (abajo): quedaban 6 px visibles de la franja notch.
  Además `tick()` fuerza `_mostrar_dock()` mientras `hablando_o_respondiendo`
  (voz, grabación o procesamiento), y `_toggle_vision()` refrescaba
  `_ultimo_tiempo_dentro`, con gracia de 2.5 s: al pedir ver la pantalla el dock
  se quedaba presente durante toda la respuesta.
- Corrección (commit `4523afc`, sin push, merge ni tag):
  - `app\voz\overlay_local.py`: `_y_oculto()` nueva; ocultar deja el dock a
    `-(h+4)` / `sh+4` con `alpha=0.0` en `_posicionar_dock()` y `_animar_hacia()`.
    Ya no hay franja residual en ninguna de las cuatro posiciones.
  - `_vision_lectura_oculta` + `_activar_lectura_pantalla()`: al pedir pantalla
    por voz, al comentar partidas o al activar modo en vivo, el dock se oculta
    de inmediato (`_ultimo_tiempo_dentro=0`). `tick()` no fuerza mostrarlo mientras
    Atenea habla en ese modo, reduce la zona de interacción a 24/16 px y la
    gracia a 0.25 s. Solo `near_edge` (borde superior/inferior) o el cursor sobre
    el dock lo devuelven.
  - El modo lectura se cancela cuando el usuario toca el botón 👁️
    (`_toggle_vision()` sin `auto`) o empieza a grabar voz (`_iniciar_grabacion_voz()`),
    recuperando el comportamiento normal.
  - Pruebas nuevas en `tests\test_overlay_ocultado.py`: Y fuera de pantalla,
    geometría sin franja, ocultado inmediato y diferencia auto vs. usuario.
- Verificación: suite completa **484 passed, 2 skipped**; `core.integrity
  verificar` → **OK**; sin cambios en GGUF, `mmproj`, permisos ni confirmaciones.

### 9.9 Frase «aquí ando…» a media interacción (reporte de Israel)
- Israel reportó que volvió a soltar «aquí ando para lo que necesites» en medio
  de una interacción. No venía del motor de curiosidad: ese ya filtraba la frase.
  Venía de los **fallbacks cableados en `brain\qwen.py`**:
  - Si el modelo no devolvía texto visible: `"Aquí estoy, Israel. ¿En qué te
    puedo apoyar?"`.
  - Si `_texto_respuesta_detalle()` lanzaba excepción (llama-server ocupado,
    timeout a media charla): `"Aquí ando, Israel, lista para lo que ocupes."`.
  Esas frases están prohibidas en el propio system prompt, pero se filtraban por
  la ruta de excepción justo cuando el modelo fallaba.
- Corrección (commit `fa34569`, sin push, merge ni tag):
  - `brain\qwen.py`: sin texto visible → `texto=""` (el orquestador decide el
    silencio o su mensaje honesto); con excepción → `None`. Ya no existe ninguna
    frase de disponibilidad escrita a mano en el cerebro.
  - `app\voz\overlay_local.py`: `_disparar_iniciativa()` captura el instante de
    la decisión y, justo antes de mostrar/decir la frase, vuelve a comprobar
    `_ultimo_evento_usuario`, voz, grabación y ocupación de API. Si el usuario
    interactuó mientras Qwen generaba, se descarta. Se amplió el filtro de
    clichés (`aquí estoy`, `para lo que necesites`, `en qué te puedo apoyar`) y
    se reescribió la única opción de respaldo que aún decía «aquí ando».
  - Regresiones en `tests\test_iniciativa.py`: fallo del modelo → `None`, y
    iniciativa cancelada si el usuario habla durante la generación.
- Verificación: suite completa **499 passed, 2 skipped**; `core.integrity
  verificar` → **OK**.

### 9.10 «Pausa» pausaba el video en vez de la música (reporte de Israel)
- Israel pidió que, con más de una cosa reproduciendo, se distinga lo que dice:
  «pausame la música», «pausa Spotify», «pausa el video». Antes cualquier
  «pausa» terminaba en `control_multimedia(accion='pausar')` y la skill enviaba
  `VK_MEDIA_PLAY_PAUSE` global: Windows se lo daba al reproductor equivocado.
- Corrección (commit `38cac2c`, sin push, merge ni tag):
  - `core\schemas.py`: `ParamControlMultimedia.app` con `Literal['', 'spotify',
    'video']` y validador que normaliza acentos y alias (música/canción/playlist
    → spotify; YouTube/Netflix/navegador → video; cualquier otro → vacío).
  - `brain\rules.py`: `_app_objetivo_medios()` y `_params_medios()` añaden el
    objetivo a pausa/reanudar/siguiente/anterior. Se aceptó también `pausame`.
  - `brain\qwen.py`: catálogo y prompt indican el parámetro `app` y prohiben
    pausar un video cuando pidieron pausar la música; el parseo normaliza alias.
  - `skills\multimedia.py`: las cuatro teclas de transporte se envían ahora como
    `WM_APPCOMMAND` dirigido a la ventana concreta (`_ventanas_media()` +
    `_elegir_ventana()`). Con objetivo explícito se elige esa app; sin objetivo,
    manda la ventana en primer plano. Si hay Spotify y video y ninguno tiene el
    foco, **pregunta y no pausa nada**. Si Spotify está en bandeja y sonando,
    también cuenta como reproductor activo. La tecla global queda solo como
    respaldo cuando el objetivo ya tiene el foco o no hay reproductores
    identificables. El volumen/silenciar siguen siendo globales.
  - `skills\spotify.py`: `esta_reproduciendo()` y `control_reproduccion()` para
    pausar/reanudar/cambiar pista solo en Spotify cuando no hay ventana visible.
  - `api\local_server.py`: la auditoría registra también el objetivo (`-> spotify`
    o `-> video`).
  - Regresiones en `tests\test_multimedia.py`: extracción del objetivo, envío
    dirigido (Spotify ≠ video), uso del primer plano, ambigüedad sin acción y
    Spotify en bandeja.
- Verificación: suite completa **499 passed, 2 skipped**; `core.integrity
  verificar` → **OK**; comprobación en vivo de reglas: `pausa` sin objetivo,
  `pausa spotify`/`pausame la musica` → `app='spotify'`,
  `pausa el video` → `app='video'`. Sin cambios en GGUF, `mmproj`, permisos ni
  confirmaciones.

### 9.11 Control total del color del Orbe (reporte de Israel)
- Israel pidió que Atenea maneje ella el color de su esfera, que antes solo se
  veían `pensativa` y `serena`, y que **cuando cambie el color diga cuánto
  dura**. Se eligió la opción conservadora: **paleta emocional ampliada**, no
  colores arbitrarios en hexadecimal/RGB.
- Causa raíz de que solo se vieran dos colores: en `api\panel\index.html`,
  `mostrar()` aplicaba la emoción de la respuesta, pero en cuanto arrancaba el
  audio `_siguienteAudio()` llamaba a `actualizarBotonParada(true)`, que volvía
  a pintar `pensativa`; a los 4 s volvía a `serena`. Además,
  `setOrbeEmocion()` retornaba solo a los 8500 ms. Segunda causa: en
  `api\local_server.py` se sanitizaba el texto (quitando `[emocion: …]`) antes
  de clasificarlo, así que el detector siempre veía `serena`.
- Cambios (commits por tema, sin push, merge ni tag):
  - `core\estado_orbe.py` (nuevo): única fuente de verdad de la paleta de 10
    estados (`serena`, `pensativa`, `alegre`, `triste`, `enojada`, `sorpresa`,
    `curiosa`, `orgullosa`, `tierna`, `nerviosa`), alias en español (incluye
    compuestos como `cian eléctrico` → `sorpresa`, `azul marino` → `triste`),
    extracción de duración (`45 segundos`, `2 minutos`, tope 600 s) y estado
    compartido con expiración. Nada de esto lanza procesos ni toca la GPU.
  - `core\schemas.py`: acción `control_orbe` en `ACCIONES`/`MODELOS`, nivel N0
    (solo visual), `ParamControlOrbe(emocion, duracion)` con validación de alias
    y duración.
  - `brain\rules.py`: `interpretar_orbe()` captura «pon tu esfera en rojo 45
    segundos», «deja tu orbe en automático», etc. No captura preguntas ni
    plática («¿por qué tu orbe está rojo?» sigue siendo conversación).
  - `brain\qwen.py`: catálogo, regla de conversión de colores y Instruction de
    que, si Israel manda cambiar el color, se diga cuántos segundos durará
    (única excepción a la regla de no narrar el estado emocional).
  - `skills\orbe.py` (nuevo) + `skills\__init__.py`: skill registrada que fija
    el color y responde «…durante N segundos», o devuelve el orbe al modo
    automático.
  - `api\local_server.py`: `emocion_y_duracion_respuesta()` captura la etiqueta
    `[emocion: …]` **antes** de sanitizar; respuestas y comandos llevan
    `emocion` y `duracion_emocion`; auditoría registra `orb_color`. Solo el
    color fijado por orden lleva duración: la emoción automática devuelve 0
    para no bloquear los estados «Escuchando»/«Transcribiendo» del panel.
  - `app\voz\tts_local.py`: perfiles acústicos para los 5 estados nuevos y
    corrección de `obtener_perfil_emocional()` (antes `curiosa` se modelaba
    como `pensativa`; ahora cada tag usa su propio perfil).
  - `api\panel\index.html`: CSS y badge de los 5 colores nuevos, contador
    `⏱ Ns`, `setOrbeEmocion(emocion, motivo, mantenerFijo, duracion,
    respetarFijado)`, y `actualizarBotonParada(true, false)` en_audio para que
    el audio ya no repinte de pensativa ni borre un color fijado.
  - Regresiones en `tests\test_orbe_control.py`: paleta, alias compuestos,
    duraciones/tope, reglas (incluye no capturar preguntas), esquema, skill y
    expiración, prioridad del color fijado, detección backend, perfiles de voz
    y presencia de CSS/contador en el panel.
- Verificación: suite completa **519 passed, 2 skipped** (un fallo aislado por
  orden de timestamps en `test_chat_store…` pasó al repetirse; no relacionado),
  `core.integrity generar` + `verificar` → **OK**. Sin cambios en GGUF,
  `mmproj`, N0–N3, permisos ni confirmaciones.

### 9.12 Atenea elige su color sola y el overlay mueve la esfera del panel
- Israel probó «que lo intente cambiar ella misma, sin decirle color ni
  duración». El backend ya respondía, pero el panel no se enteraba: cuando se
  habla por el overlay, es el overlay quien llama a `/chat`, no el panel. Por
  eso el color fijado por Atenea no llegaba a la esfera del panel.
- Mecanismo nuevo (sin color arbitrario ni hex/RGB):
  - `brain\qwen.py` autoriza a Atenea a decidir por iniciativa propia de dos
    formas: decirlo en texto natural («me puse azul marino por 30 segundos») o
    escribir la marca invisible `[orbe: <emocion>, <segundos>]`
    (ej. `[orbe: curiosa, 30]`, `[orbe: tierna, 20]`). En la prueba en vivo ella
    eligió la forma natural, por eso se añadió el detector. Si usa la marca no
    la menciona: el sistema la borra antes de mostrarla o leérsela. Si no dice
    la duración en el texto visible, el backend la añade («Me quedo N segundos
    así»).
  - `core\estado_orbe.py`: `aplicar_marca_orbe()` y `aplicar_declaracion_orbe()`
    fijan el color (duración por defecto 12 s, 10 s si es pensativa, tope
    600 s). El detector exige un verbo en primera persona referido a su orbe y
    un color de la paleta en la misma frase: «me gustó el color rojo de tu
    esfera» o «¿por qué tu orbe está rojo?» NO cambian nada.
    `registrar_reaccion()` y `estado_para_panel()` publican también las emociones
    automáticas con un número de versión monotónico.
  - `api\local_server.py`: `aplicar_marca_orbe_respuesta()` y
    `asegurar_duracion_dicha()` capturan la marca **antes** de sanitizar, en las
    3 rutas de respuesta; `emocion_y_duracion_respuesta()` también aplica la marca
    para que ninguna ruta se la salte. Endpoint nuevo `GET /orbe/estado`
    (con token) expone el color al panel.
  - `skills\apps.py` y `app\voz\tts_local.py`: quitan `[orbe: …]` junto con
    `[emocion: …]`; el chat nunca muestra la marca y la voz nunca la lee.
  - `api\panel\index.html`: sondeo de `/orbe/estado` cada 700 ms; solo repinta
    cuando cambia la versión. Un color fijado se aplica aunque esté sonando el
    audio; una reacción automática respeta «Escuchando», «Transcribiendo» y el
    color fijado vigente.
- Procedimiento para probarlo: decir por chat o voz «cambia el color por ti
  misma», «a ver si de verdad lo controlas» o simplemente dejar que reaccione;
  Atenea elige un estado de la paleta, dice cuánto durará y la esfera cambia.
  Para forzar un color: «pon tu esfera en rojo 45 segundos». Para volver al modo
  reactivo: «deja tu orbe en automático».
- Regresiones nuevas en `tests\test_orbe_control.py`: marca invisible (con y sin
  duración), rechazo de colores inexistentes, limpieza en chat/TTS, duración
  dicha automáticamente, reacciones publicadas, endpoint con token y sondeo del
  panel, y declaración en texto natural sin confundir plática. Suite completa
  **534 passed, 2 skipped**.

### 9.13 Falso «no pude responder con el modelo local» al arrancar
- Israel recibió ese mensaje justo después de reiniciar Atenea. Causa: al iniciar
  (o al cambiar de perfil Qwen) `llama-server` abre el puerto 1234 antes de
  terminar de cargar el GGUF de 35 B; durante ese tiempo `/health` devuelve 503
  y `/v1/chat/completions` también. El cliente lanzaba `ErrorLLM`, todas las
  rutas de conversación devolvían vacío y `core\orchestrator.py` respondía el
  texto genérico de fallback. El overlay además se abría con solo comprobar el
  puerto TCP, no el `/health`.
- Corrección (sin tocar GGUF, `mmproj`, `reasoning`, permisos ni perfiles):
  - `brain\conversacion\llm_local.py`: nueva `esperar_modelo_listo()` sondea
    `http://127.0.0.1:1234/health` hasta 60 s. `ClienteLLMLocal._peticion()` y
    `_peticion_stream()` reintentan **una sola vez** cuando el fallo es 503 o
    conexión rechazada y el puerto está abierto (modelo cargando). Si el puerto
    está cerrado, avisan de inmediato: no cuelgan la conversación. El streaming
    solo reintenta si no se emitió ningún token, para no duplicar texto en el
    chat.
  - `app\desktop_app.py`: nueva `llama_salud_ok()` y el hilo que abre el overlay
    espera al `/health` real (hasta 90 s) en vez de conformarse con el puerto.
  - `tests\test_llm_local.py`: regresiones del sondeo de health y del reintento
    tras HTTP 503, sin servidor real.
- Nota operativa: la primera carga del modelo tras un reinicio tarda alrededor de
  un minuto; durante esa ventana Atenea espera en silencio en vez de inventar
  una respuesta. Si el proceso está caído del todo, el mensaje de fallback
  sigue siendo honesto.

### 9.14 Causa real del fallback: el gestor de perfiles mataba el modelo en bucle
- La auditoría mostró cambios `_perfil_qwen` `juego → trabajo → juego` cada 15 s
  (motivo `gaming`), cada uno con `reiniciar_llama_server()`: matar el proceso,
  esperar 25 s y volver a cargar el GGUF de 35 B (~65 s). Atenea casi nunca
  alcanzaba a responder y el orquestador devolvía el texto genérico. El proceso
  actual de `llama-server` tenía dos minutos menos que el API, prueba del
  reinicio en caliente.
- Dos defectos:
  1. `core\perfiles_qwen.py`: `aplicar()` asignaba `_ultimo_cambio` sin
     declararlo `global`, así que la variable del módulo seguía en 0 y el
     enfriamiento de 45 s nunca se aplicaba. Ahora se declaran `global
     _perfil, _iniciado, _muestras, _ultimo_cambio` y el enfriamiento sí se
     respeta.
  2. El umbral `gaming` de GPU/VRAM contaba la propia inferencia de Atenea:
     durante una respuesta subía la GPU → perfil juego → matar modelo → bajaba
     la GPU → perfil trabajo → recargar. Ahora `_evaluar_telemetria()` exige que
     el umbral se sostenga 10 muestras (~30 s) para contar; un proceso de juego
     o stream de la lista conocida sigue actuando de inmediato y un override
     manual se respeta.
- Además:
  - `aplicar()` consulta `llm_local.hay_peticiones_activas()` y **difiere** el
    reinicio mientras haya una petición de chat en curso; no corta respuestas.
  - `brain\conversacion\llm_local.py`: contador de peticiones en vuelo con
    decorador `_contar_peticion` en `_peticion()` y `_peticion_stream()`.
  - `app\desktop_app.py` y `api\local_server.py`: la espera del reinicio pasa de
    25 s a 120 s para que el perfil aplicado corresponda al motor realmente
    cargado.
  - `tests\test_perfiles_qwen.py`: regresiones del enfriamiento, del diferimiento
    durante una respuesta y del umbral sostenido; `tests\test_llm_local.py`
    comprueba que el contador se enciende y se apaga.
- Resultado: el modelo se carga una sola vez al arrancar y se queda; no hay
  reinicios por telemetría propia. Suite completa **534 passed, 2 skipped**.

### 9.15 Título del chat solo en la columna lateral
- Israel pidió quitar el título del chat de la barra superior y dejar solo el
  que ya existe en la lista lateral. No se añadió ningún bloque nuevo.
- `api\panel\index.html`: `.stage-topbar.ocultar-titulo-chat #stage-main-title`
  y `#contexto-chat` se ocultan con `display: none !important`; la barra arranca
  con esa clase y `mostrarVista()` / `cambiarSeccionAtenea()` la alternan. En
  Configuración el título superior vuelve a verse; en Chat permanece oculto y
  `lista-chats-atenea` sigue igual.
- Verificado en el panel en vivo (Chat oculto / Configuración visible) y con
  regresión en `tests\test_panel_web.py`. Commit `df7e247`.

### 9.16 Memory Grounding Layer + Temporal Consistency Checker
- Problema: sin memoria fechada, Qwen podía afirmar "cuando nos conocimos",
  "la última vez" o "hace un año" aunque no hubiera respaldo. Se priorizó esto
  antes de ampliar emociones, curiosidad o repos.
- `memory\grounding.py` (nuevo): SQLite fuera del repo en
  `%LOCALAPPDATA%\Atenea\grounding.db`. Esquema de hecho
  `{fact, date, source, confidence, last_verified, caducidad, categoria}`;
  `categoria` sale de la confianza (≥0.8 confirmado, ≥0.5 incierto, resto
  inferencia). La caducidad solo existe si se declara explícitamente (la edad
  se re-verifica al año). `corregir()` guarda siempre `priority="high"` y gana
  sobre cualquier recuerdo previo. `resumir_turno()` extrae SOLO afirmaciones
  explícitas en primera persona; nunca guarda el historial completo.
- `core\validacion_temporal.py` (nuevo): `validar_respuesta()` detecta fechas
  y frases sensibles ("cuando nos conocimos", "la última vez", "me dijiste",
  "ya hicimos", "llevamos X tiempo"). Sin respaldo en memoria confirmada ni en
  la conversación actual: fecha → **"No tengo registrada esa fecha."**,
  relación ambigua → **"¿Te refieres a...?"**, recuerdo directo →
  **"Creo que..."**. Respeta texto ya hedgeado y no toca la duración del orbe.
- Prompt: `brain\qwen.py` añade `_GROUNDING_REGLAS` a `_SISTEMA_CONVERSA` y
  inyecta el bloque dinámico con cuatro secciones separadas:
  `[CONTEXTO_CONFIRMADO]`, `[RECUERDOS INCIERTOS]`, `[INFERENCIAS]` y
  `[CONVERSACIÓN ACTUAL]`, además de `[CORRECCIONES PRIORITARIAS]`. La fecha
  del sistema sigue viniendo de `obtener_contexto_temporal()`. La voz
  (`brain\conversacion\llm_local.py`) lleva las mismas reglas en compacto.
- Cableado: `core\orchestrator.py` y `api\local_server.py` pasan el turno actual
  al prompt y ejecutan `_validar_temporal()` en las tres rutas que terminan en
  TTS (conversación, confirmación ejecutada y acción ejecutada), antes de
  guardar el mensaje y antes de sintetizar. Los cambios se exponen como
  `grounding_cambios` para auditoría. `app\voz\overlay_local.py` valida también
  la frase de iniciativa antes de hablarla.
- Iniciativa sin contexto inventado: `core\iniciativa.py` ya no elige un tipo
  por relleno. Solo habla si hay pregunta pendiente, tema real del chat o
  actividad observada en pantalla; `construir_evento()` no afirma "llevas rato
  con...". Sin señal real, calla.
- Regresiones: `tests\test_grounding_temporal.py` (13 pruebas),
  `tests\test_iniciativa.py` y `tests\test_panel_web.py`. Suite completa:
  **550 passed, 2 skipped** (552 recopiladas).

### 9.17 Un solo llama-server: se elimina el duplicado de visión
- Israel pidió que no se dupliquen procesos de la misma app. Causa real: había
  **dos caminos** que cargaban el mismo GGUF y el mismo `mmproj`:
  `app\desktop_app.asegurar_llama_server()` (1234) y
  `app\voz\vision_local.asegurar_vision_server()` (8081). Si la visión se
  pedía durante un reinicio del motor principal, 8081 arrancaba y luego 1234
  volvía: dos modelos de 35 B residentes, GPU al 100 % y RAM al 85 %.
- `app\voz\vision_local.py`: `asegurar_vision_server()` ya no lanza 8081;
  delega en `asegurar_llama_server()` (1234), que también sirve imágenes.
  `analizar_pantalla_multimodal()` solo consulta el puerto 1234. Constante
  `PUERTO_MODELO_UNICO`.
- `app\desktop_app.py`: nuevas `matar_llama_servers_duplicados()`,
  `_puerto_de_args()` y `_es_llama_server_de_atenea()`. Al asegurar o detener el
  modelo se retira cualquier llama-server que use el GGUF/`mmproj` de Atenea en
  otro puerto; no se tocan llama.cpp de otras apps ni el puerto 1234.
- `tests\test_servidor_modelo_unico.py` (nuevo, 4 pruebas) y
  `tests\test_perfiles_qwen.py` (actualizada): la visión no lanza otro
  servidor, solo consulta 1234, se retiran los duplicados 8081/9000 y se
  conserva el canónico y el llama-server ajeno.
- Los pares `pythonw` del venv + `pythonw` base que se ven en el Administrador
  de tareas son el lanzador estándar de venv en Windows, no dos instancias de
  Atenea. La app real (GUI, API, overlay) sigue siendo una sola de cada.

### 9.18 Comprobar instancia antes de arrancar la app
- Israel pidió que, antes de levantar Atenea otra vez, se compruebe que no esté
  ya arrancada. `scripts\iniciar_atenea.ps1` añade `Test-AteneaYaArrancada()`:
  mira la API en 8765 y los procesos `app.desktop_app`, `api.local_server` y
  `overlay_local.py`. Si hay uno, **no inicia ni la API ni la GUI**: solo trae
  al frente la ventana existente y termina. La comprobación ocurre antes de
  cualquier `Start-Process`.
- `llama-server` solo no cuenta como instancia: si está sirviendo en 1234, se
  reutiliza al abrir la app; no impide abrir la interfaz.
- Para que ninguna entrada se salte la comprobación, el acceso directo
  (`scripts\configurar_atenea.ps1`) y `scripts\iniciar_atenea.vbs` ya no lanzan
  `pythonw -m app.desktop_app` directamente: ambos pasan por
  `iniciar_atenea.ps1`. El mutex de `desktop_app.py` sigue como segunda barrera.
- La comprobación exige que el proceso sea `python.exe`/`pythonw.exe`; así un
  PowerShell de diagnóstico que mencione `-m app.desktop_app` en su comando no
  se cuenta como instancia y no impide arrancar la app.
- Verificado en vivo: con Atenea corriendo, al ejecutar el lanzador no apareció
  ningún PID nuevo. Regresiones en `tests\test_panel_web.py`: orden de la
  comprobación antes del arranque, rama «ya arrancada» sin `Start-Process`, filtro
  de proceso Python y todos los accesos enrutados por el lanzador.

### 9.19 Mutex de arranque: la API y la GUI no pueden lanzar dos modelos
- Al relanzar la app aparecieron **dos** `llama-server` en el puerto 1234, con el
  mismo GGUF y `mmproj`, ambos escuchando (en Windows `SO_REUSEADDR` lo permite):
  el de la API (PID 12856) y el de la GUI (PID 2648). La API había matado al
  servidor previo para aplicar el perfil y la GUI, en paralelo, vio el puerto
  libre y lanzó otro. VRAM 9,6 GB y GPU al 41 % con dos modelos residentes.
- `app\desktop_app.py` añade `_LockModeloUnico()`: mutex con nombre
  `Local\AteneaModeloUnicoLock` (flock en no Windows). `asegurar_llama_server()`
  toma el mutex y delega en `_asegurar_llama_server_sin_lock()`, por lo que API,
  GUI y visión serializan el arranque/reinicio entre procesos.
- `hay_llama_server_en_puerto_unico()` detecta el proceso aunque el puerto aún
  no responda durante la carga; así el segundo en llegar reutiliza el modelo
  en vez de lanzar otro. `matar_llama_servers_duplicados()` conserva el más
  antiguo si hay dos en 1234 y retira los de otros puertos.
- Verificado en vivo: al pedir el modelo desde un segundo proceso no apareció
  ningún PID nuevo (sigue solo el 12148); el lanzador con la app arrancada no
  creó procesos; `/salud` 200 y un solo overlay (wrapper + proceso real).
- Regresiones nuevas en `tests\test_servidor_modelo_unico.py`: deduplicación de
  dos servidores en 1234, no lanzar otro mientras un proceso carga el GGUF y
  serialización del arranque entre hilos. Suite dirigida: 46 pruebas en verde.

### 9.20 La GUI deja de cargar una segunda copia de la voz
- Israel preguntó por qué se usaban GPU/RAM sin estar usando Atenea. Medición:
  `llama-server` 22,7 GB de RAM; API 3836 MB; GUI 3870 MB; overlay 97 MB.
- La GUI (`app\desktop_app.py`) importaba `stt_local` y `tts_local` **solo** para
  precargar Whisper `large-v3-turbo` y XTTS-v2 al arrancar y para llamar a
  `detener_audio()` al cerrar. Nunca transcribe ni sintetiza: el micrófono lo
  captura el panel y el trabajo real está en `api\local_server.py`
  (`/voz/transcribir` → `stt_local.transcribir_audio()`, `/voz/hablar` →
  `tts_local.hablar()`). La copia de la GUI no mejoraba calidad ni latencia y
  añadía presión de VRAM/RAM.
- Se eliminó el warm-up de voz de la GUI; ahora solo asegura `llama-server` en
  el hilo `atenea-modelo-warmup`. La API conserva `_precargar_recursos()` con
  `stt_local.precargar_modelo()` y `tts_local.precargar_xtts()`, que es la
  precarga útil. Las llamadas a `detener_audio()` al cerrar quedan como
  seguridad inofensiva.
- Regresión en `tests\test_servidor_modelo_unico.py`: la GUI no carga modelos de
  voz y la API sí mantiene la precarga.

### 9.21 Ventana principal nativa (sin Edge WebView2)
- Israel pidió una ventana nativa "super bien optimizada" y, después, recuperar
  **todas** las funciones del panel web. Se creó `app\native_ui.py` con Tkinter;
  en esa etapa el panel web se conservó como respaldo. El panel web fue retirado
  el 30/11/2026 por decisión del usuario; Atenea utiliza ahora solo la interfaz
  nativa y ya no arranca `msedgewebview2.exe`.
- `app\desktop_app.py` ya no importa pywebview: usa `VentanaAtenea(token, ...)`
  y mantiene bandeja, single-instance, mutex, overlay y apagado limpio. La X
  respeta `minimizar_al_cerrar`; el botón «Salir» sale de verdad.
- Cliente HTTP propio con la cabecera `X-Atenea-Token`. Toda E/S va en hilos
  daemon y vuelve por una cola (`_publicar`/`_drenar_cola`) para que Tkinter
  solo se manipule en su hilo.
- Regresiones en `tests\test_ventana_nativa.py`: sin WebView2, cabecera y ruta
  correctas, y texto del chat mostrado sin reescribir (El backend ya normaliza
  copias para TTS).

### 9.22 Inventario histórico de paridad del panel web → ventana nativa
El panel web fue retirado el 30/11/2026; este inventario conserva su estado histórico.
Fuente histórica: `api\panel\index.html` (7597 líneas) y `sw.js`. Leyenda: ✅ recuperada ·
🔄 en curso · ⬜ pendiente · ⚠️ visible en el panel pero sin cablear en el original.

**Arranque y acceso**
- ✅ Splash nativo con progreso, chips de hardware y timeout de 120 s
  (`/app/estado_carga`); nunca desbloquea por encima del 88 % si el modelo no
  está listo. Se cierra solo y deja la ventana visible.
- ⚠️ Login por clave: no aplica en nativo (llega el token del lanzador); ✅
  «olvidar clave» en Configuración → Inicio.
- ✅ Inyección de token (por constructor en vez de JS).

**Navegación y layout**
- ✅ Navegación con pestañas nativas (Chat, Overlays/OBS, Rutinas, Notas,
  Recordatorios, Integraciones) y botón de Configuración en la topbar; las vistas
  se construyen solo al abrirse. ✅ Subpanel Chats/Proyectos.
- 🔄 Subpanel con pestañas Chats/Proyectos y selección múltiple; ⬜ buscador ⚠️
  y CTA contextual.
- ✅ Topbar: orbe, badge de emoción, contador `⏱`, pills Modelo/Voz.
- ✅ Tarjeta de modelo `Listo/Offline` (`/estado/modelo`); tarjeta de usuario ⚠️.

**Chat**
- ✅ Listar/crear/abrir chats (`/chats`, `/chats/{id}`), enviar texto (`/chat`),
  ver mensajes con hora relativa, `tok/s` y número de pasos.
- ✅ Markdown en burbujas: bloques de código y listas resaltados con tags sin
  modificar el texto original; ✅ copiar mensaje/código por menú contextual y
  ✅ tiempo relativo/`tok/s`.
- ✅ Editar/retroceder (`POST /chats/{id}/retroceder`) y borrar mensaje
  (`DELETE /chats/{id}/mensajes/{mid}`), sin revertir archivos (igual que el panel).
- ✅ Pasos en streaming (`/chat/progreso/{pid}`) y Detener (`/progreso/cancelar`,
  `/voz/detener`); 🔄 cuerpo del razonamiento incremental.
- ✅ Confirmación N (`/confirmar`) con diálogo nativo.
- ✅ Adjuntos: imagen (diálogo y portapapeles), documento (`/chat/archivos/extraer`),
  🔄 drag & drop (solo si tkdnd está disponible).
- ✅ Micrófono local con `sounddevice` (`/voz/actividad`, `/voz/transcribir`),
  indicador y beep PTT; ✅ audio TTS desde `audio_b64` sin resintetizar.
- ✅ Orbe: etiqueta/color/⏱ sincronizados con `/orbe/estado`; ✅ Modo Esfera a
  pantalla completa con micrófono, envío y Escape.
- ✅ Proyectos (`/proyectos`, `/proyectos/elegir-carpeta`, `DELETE
  /proyectos/{id}`) y borrado múltiple (`DELETE /chats/{id}`).

**Configuración** (`app/native_config.py`, 7 pestañas nativas)
- ✅ Permisos N1 (`/configuracion/multimedia`) y lista negra (`/configuracion/apps`).
- ✅ Spotify (`/spotify/autorizar`, `/desvincular`; playlists ⚠️ ahora sí
  listadas desde `/spotify/playlists`). El endpoint ya abre el navegador, así
  que la nativa no lo abre dos veces.
- ✅ Voz/audio (`/configuracion/voz`, `/voz/voces`, `/audio/dispositivos`),
  prueba de voz/mic/audio y atajo configurable capturado con Tk (sin `keyboard`).
- ✅ Modo juego y asistente flotante (posición, sensibilidad, bloqueo).
- ✅ Cerebro: 37 parámetros, 3 perfiles y guardar (`/configuracion/cerebro`,
  `/estado/modelo`); `ruta_modelo` queda fija al GGUF oficial.
- ✅ Inicio con Windows y minimizar al cerrar (`/configuracion/sistema`),
  olvidar clave y cerrar definitivamente.

**Overlays/OBS y otras vistas** (`app/native_views.py`)
- ✅ OBS: directo, grabar, escenas dinámicas desde `/obs/estado` (5 por defecto),
  captura (`/ejecutar`) y Browser Source `http://127.0.0.1:8765/overlay`.
- ✅ Chat de stream: conectar canal, ver mensajes y enviar al búfer local
  (`/obs/chat/*`).
- ✅ Overlay de escritorio (`/voz/overlay`, `/abrir`, `/cerrar`); los ajustes
  viven en la pestaña Voz y Audio. Se respeta al proceso que ya lo gestiona.
- ✅ Rutinas (4 frases que se envían al chat), Notas ⚠️ ahora guardadas en
  `config/notas_locales.json`, Recordatorios (2) e Integraciones con acceso
  directo a la pestaña Spotify.

**Modales y atajos**
- ✅ Modales de confirmación/eliminación, toasts, tooltips y copiar código.
- ✅ Enter envía, Mayús+Enter salta línea, Escape cierra Esfera/selección/config,
  Ctrl+Space (o la tecla configurada en `/configuracion/voz`) alterna el micrófono.
- ✅ Ctrl+V imagen; 🔄 drag & drop solo si `tkdnd` está instalado.

**Rutas HTTP del panel: 40 distintas.** El cliente `ApiLocal` ya tiene las 40
cubiertas y están cableadas en la GUI; 🔄 queda el drag & drop condicionado a
`tkdnd`. El panel **no** llama a 1234 ni a `/memoria`, `/perfil-qwen` ni
`/config` (usa `/configuracion`).

**Verificación en vivo (26/11/2026, después de los commits `793e83c` y `827e188`)**
- Se comprobó primero que no hubiera instancia previa: solo `llama-server` en
  1234, sin 8765 y sin `msedgewebview2.exe` de Atenea. Se arrancó **una sola
  vez** con `scripts/iniciar_atenea.ps1` (salida 0).
- Procesos: **1** `llama-server` (PID 18520, puerto 1234), **1** API en 8765,
  **1** `app.desktop_app` y **1** `overlay_local.py`. Los cuatro procesos extra
  que aparecen con la ruta base `Python312\pythonw.exe` son los *shims* del
  entorno virtual (4,3 MB de working set cada uno, padres de los reales), no
  una segunda app: el lanzador y el mutex siguen viendo una sola instancia.
- `WebView2_Atenea=0`. Los `msedgewebview2.exe` visibles pertenecen a PC Manager,
  no a Atenea.
- `GET /salud` → `{"estado":"ok","servicio":"atenea"}`.
- `GET /app/estado_carga` → `listo:true`, `porcentaje:100`, motores
  `llama_server/tts/stt = listo`.
- `POST /chat` real con `{"texto":"Responde exactamente: OK"}` → `ok:true`,
  `decision:"aceptada"`, `mensaje:"OK"`, `nivel:0`, `emocion:"serena"`,
  `tokens_por_segundo:25.3`, `audio_b64` local. Un solo modelo residente.
- Consumo en reposo tras el arranque: `llama-server` ~20,0 GB WS, API ~6,0 GB
  WS (STT/TTS en el único proceso que los usa), GUI ~96 MB, overlay ~95 MB.

### 9.23 Fallo «No pude responder con el modelo local» con stream + juego (2026-11-26)

- Síntoma: al hablar después de encadenar «Modo stream» y «Atenea, Game Mode»,
  Atenea devolvió el texto genérico de `/chat` aunque la API seguía viva en 8765.
- Causa real: no era el modo stream ni el modo juego en sí. `modo_juego` mató el
  único `llama-server` para aplicar el perfil `juego` y el relanzamiento falló.
  `perfiles_qwen.aplicar()` marcaba el cambio como bueno aunque
  `reiniciar_llama_server()` devolviera `False`, porque la orden era explícita.
  Evidencia: `auditoria.jsonl` 04:08:55Z «juego aplicado» seguido de
  `/estado/modelo` con `servidor_ok:false`, `cargados:[]`, `perfil:"juego"` y
  `/configuracion` rechazando el perfil con `servidor_listo:false` a las 04:23Z.
  El puerto 1234 no escuchaba; 8765 sí. El error de arranque se perdía porque
  stdout/stderr del motor iban a `DEVNULL`.
- Corrección:
  - ✅ `core/perfiles_qwen.py`: el perfil pedido sigue quedando en el overlay
    (`en_juego=true`), pero `estado()` añade `servidor_listo` y la auditoría ya
    no miente: solo es aceptada si `/health` respondió `ok`. El reinicio
    diferido también registra su resultado real.
  - ✅ `skills/game_mode.py`: si el motor no arranca, el acuse avisa de que se
    está reiniciando en vez de prometer velocidad ya conseguida.
  - ✅ `api/local_server.py`: justo antes de la inferencia se llama a
    `asegurar_modelo_para_uso()`. Si el modelo está caído se reutiliza/lanza un
    **solo** `llama-server` con los overrides del perfil deseado y se espera a
    `/health`; si ya está cargando, solo se espera. Nunca se abre un segundo GGUF.
  - ✅ `app/desktop_app.py`: nueva función `asegurar_modelo_para_uso()` y log
    persistente en `%LOCALAPPDATA%\Atenea\llama_server.err.log` para que el
    próximo fallo de CUDA/argumentos no desaparezca.
- Regresiones: `tests/test_perfiles_qwen.py` (orden explícita fallida ya no se
  audita como éxito), `tests/test_modo_juego.py` (acuse honesto y sin lanzar el
  motor real durante pruebas) y `tests/test_servidor_modelo_unico.py`
  (recuperación sin duplicados). Suite completa en verde y manifiesto
  regenerado con `python -m core.integrity generar` / `verificar`.
- Nota operativa: el motor que reapareció en vivo durante la prueba lo levantó
  el camino de visión con perfil `trabajo` (batch 1024/512); el proceso API en
  memoria sigue creyendo que está en `juego`. Para que el nuevo código y el
  perfil queden alineados hay que salir desde la bandeja y usar el lanzador
  oficial; no se mató ningún proceso a mano.
- Verificación en vivo tras reiniciar desde bandeja → **Salir** y
  `scripts/iniciar_atenea.ps1` (con `ExecutionPolicy Bypass`): `/salud` → `ok`,
  `/estado/modelo` → `servidor_ok:true`, `perfil:"trabajo"`,
  `/app/estado_carga` → `listo:true`, y `/chat` real con
  `{"texto":"Responde exactamente: OK"}` → `ok:true`, `mensaje:"OK"`,
  `tokens_por_segundo:25.6`, sin el fallback del modelo caído. Un solo
  `llama-server` en 1234 y una sola API en 8765; los pares `pythonw` son los
  *shims* del venv, no instancias duplicadas. `python -m core.integrity
  verificar` → OK.
- Causa adicional al reproducir el escenario exacto: con `/health` ok el chat
  seguía devolviendo el fallback. `llama_server.err.log` mostraba
  `request (7434 tokens) exceeds the available context size (4096 tokens)`:
  `construir_args_llama_server` forzaba `-c 4096` cuando `moe_cache_mib == 0`.
  El system prompt, la memoria y el historial de Atenea superan ese límite
  (incluso podado: 5188 tokens). Commit `21d9557`: el perfil juego conserva
  `ctx_size = 8192` (mismo KV cache que trabajo) y mantiene el ahorro real con
  `moe_cache_mib = 0`, `-b 512` y `-ub 128`. Regresión añadida en
  `tests/test_servidor_modelo_unico.py`.
- Verificación final del escenario `stream + juego` ya con el fix: activar
  Modo Juego por `/chat` con voz → un solo `llama-server` con
  `-c 8192 -b 512 -ub 128 --moe-cache-mib 0`, `/estado/modelo` →
  `servidor_ok:true`, `perfil:"juego"`, `modo_juego:true`; `/chat` con
  `{"texto":"Responde exactamente: OK","origen_voz":true}` → `ok:true`,
  `mensaje:"OK"`, `23.2 tokens/s`, `perfil:"juego"`, sin fallback. El log del
  motor evalúa 5298 tokens sin errores de contexto. Suite completa en verde.

### 9.24 Compresión automática del chat al acercarse al límite de contexto

- Motivo: el system prompt de Atenea mide 17.743 caracteres (≈4.435 tokens con
  la heurística del repo). Con `ctx_size = 8192` y `max_tokens = 3500` apenas
  quedan ~250 tokens para el historial; con el antiguo `-c 4096` no cabía ni el
  system prompt. Si el historial crecía, `llama-server` devolvía 400 y el
  orquestador lo convertía en el falso «modelo local no activo».
- `brain/conversacion/compresion_chat.py` (nuevo): estima tokens sin
  dependencias (`len//4`), calcula el presupuesto restando `ctx_size`,
  `max_tokens` y un margen, y comprime el historial con un **resumen
  extractivo**: conserva las frases importantes (datos personales, decisiones,
  preferencias: «me llamo», «vivo en», «prefiero», «hemos decidido»…) y los
  últimos mensajes verbatim, metiendo el resto en un bloque
  `[RESUMEN DE LA CONVERSACIÓN ANTERIOR]`. No hace inferencia extra, es
  determinista y 100 % local. El chat que ve el usuario queda intacto.
- `api/local_server.py`: comprime justo antes de
  `orch.responder_conversacion_detalle()` usando el `ctx_size` y los
  `max_tokens` reales de `config/settings.toml` (voz usa `max_tokens_voz`). Si
  comprime, lo deja registrado en `servidor.err.log`. Si aun así aparece el
  fallback, reintenta una sola vez con el historial reducido al resumen
  (`agresivo=True`).
- Ajuste posterior: el rechazo 400 de `llama-server` lo provoca solo el prompt
  de entrada; la salida se trunca sola al agotar el contexto. Reservar los
  `max_tokens = 3500` completos hacía comprimir casi siempre, sin haber llegado
  al límite. Ahora se reserva como máximo 1024 tokens para la salida (512 en
  voz), de modo que el historial se conserva verbatim hasta que el prompt se
  acerca de verdad al `ctx_size`.
- `tests/test_compresion_chat.py`: 6 pruebas (historial corto intacto, resumen
  con datos importantes, respeto del presupuesto, modo agresivo, configuración
  de la API y orden de la compresión antes de inferir). Suite completa en verde.
- Verificación en vivo del primer chat largo tras el reinicio: 6470 tokens de
  prompt procesados, `truncated = 0`, sin error 400 y sin fallback; un solo
  `llama-server` en 1234 con `-c 8192`. Con el historial real de 12 mensajes del
  chat, `historial_dentro_del_contexto()` devuelve 2 (resumen + último verbatim)
  y `comprimido: True`; el segundo chat largo respondió sin fallback con 6486
  tokens de prompt y `truncated = 0`.
- Confirmación final ya con el log visible: `/chat` con `chat_id` del historial
  largo → `ok:true`, `mensaje:"OK"`, sin fallback; `servidor.err.log` registra
  `Historial comprimido por contexto: 12 -> 4 mensajes` y el motor evalúa solo
  300 tokens por reutilización de caché (`truncated = 0`). Un solo `llama-server`
  en 1234, sin duplicados.

### 9.25 Nombres de Spotify, capturas antiguas y control de «siguiente canción»

- Reporte 1: al dictar «Quiuboles Que de C-Kan y Dharius», el STT guardó
  `Pon la canción de Cubeless de CK Nidarius en Spotify.` y la búsqueda quedó
  `cubeless+ck+nidarius+en+spotify`. El texto del chat estaba bien escrito por
  Atenea; la deformación ocurrió **antes**, en faster-whisper, y `en Spotify` se
  coló en el parámetro `artista`.
- `app/voz/stt_local.py`: nuevo `aplicar_correcciones_musica()` con alias
  fonéticos locales (solo en frases de música/Spotify): `Cubeless/CK/Nidarius` →
  `Quiuboles Que de C-Kan y Dharius`. No reescribe conversación normal.
- `brain/rules.py`: `limpiar_termino_spotify()` quita `en Spotify` / `en la app
  de Spotify` antes de separar canción y artista. La regla determinista ahora
  devuelve `cancion="quiuboles que"`, `artista="c-kan y dharius"`.
- `skills/spotify.py`: limpia canción, artista y playlist antes de buscar y antes
  de abrir la URI `spotify:search:`. El fallback ya no mete `en Spotify` en la
  consulta y no genera signos `+` desde Atenea (los espacios se codifican como
  `%20`).
- Reporte 2: Atenea respondió «¿Qué es lo que?» repitiendo como si fuera en vivo
  una descripción de una captura de varios minutos antes («menú de Valorant con
  Doubles»). El turno no tenía imagen nueva (`imagenes: 0`). Además Israel
  aclaró que nunca abrió Valorant.
- `core/visual_grounding.py` (nuevo): detecta correcciones explícitas
  («nunca abrí Valorant», «no estaba jugando Rocket League»), registra la
  corrección con prioridad alta en `memory.grounding`, quita del historial que
  ve el modelo la afirmación corregida, detecta seguimientos cortos sin captura
  nueva y marca las descripciones visuales antiguas como
  `[CAPTURA ANTERIOR - NO ES ESTADO ACTUAL]`. Ninguna respuesta afirma ya el
  estado actual sin una captura de ese turno.
- `api/local_server.py`: si hay corrección visual o un seguimiento corto sin
  captura, responde de forma determinista y disculpándose **sin invocar al
  modelo**, sin tocar el `llama-server` y sin duplicar procesos. Para los demás
  turnos sin captura inyecta una instrucción estricta para no repetir apps o
  juegos de turnos anteriores como si estuvieran visibles.
- Reporte 3: después de «siguiente canción» respondió «No pude controlar Spotify
  sin afectar a otros reproductores». La Web API de Spotify no respondió y el
  `WM_APPCOMMAND` a la ventana de Spotify tampoco; el código caía al último
  mensaje de rechazo en vez de intentar el control dirigido.
- `skills/multimedia.py`: nuevo `_tecla_en_ventana()` último recurso: enfoca la
  ventana de Spotify con `AttachThreadInput` (Windows bloquea el foco desde un
  proceso en segundo plano), envía la tecla multimedia y restaura el foco
  anterior. La tecla nunca se lanza a ciegas sobre un video. El caso
  `spotify_sin_ventana` ahora dice «no respondió el control» sin decir «no pude
  pausarlo» para cualquier acción.
- Verificación en vivo: con Spotify en bandeja (API sin respuesta, sin foco),
  «siguiente canción» **seguía** devolviendo «No pude controlar Spotify sin
  afectar a otros reproductores». La causa era que, agotados APPCOMMAND/API/foco,
  el código se rendía aunque no hubiera ningún video abierto. Ahora, si no hay
  ventana de video, la tecla global es segura y se envía; si hay video, no se
  toca y se dice «Spotify no respondió... no toqué el video» sin el falso
  «no pude». Regresiones añadidas en `tests/test_multimedia.py` (2 casos).
- Regresiones: `tests/test_stt_nombres_spotify.py` (3),
  `tests/test_visual_grounding.py` (6), `tests/test_spotify.py` (URI sin `+` ni
  `en Spotify`) y `tests/test_multimedia.py` (siguiente canción con Spotify
  enfocado, sin rendirse si falla la API). Suite completa `pytest -q` en verde.
- Reinicio pendiente: estos cambios requieren salir desde la bandeja → **Salir**
  y volver a lanzar con `scripts/iniciar_atenea.ps1` (ExecutionPolicy Bypass).
  No se mataron procesos a mano; se comprobó primero `8765` y el único
  `pythonw -m app.desktop_app` / `llama-server` antes de cualquier reinicio.

### 9.26 Volumen de voz global (overlay, chat nativo y panel)

- Reporte: el `-`/`+` del dock «como que no baja» la voz. El POST `/voz/volumen`
  persistía correctamente (30 → API, `/voz/overlay` y `settings.toml`, estable
  tras 8 s), así que el fallo estaba en el **consumo**, no en el guardado.
- Causa: `tts_volumen` solo lo aplicaba el overlay sobre su propia copia. El
  chat nativo (`app/ui/chat_view.py`) y el panel (`api/panel/index.html`)
  reproducen su copia con `Audio.play()` / `pygame` sin factor, a volumen 100 %.
  Además, el polling del overlay (`_aplicar_config`, cada ~0.8 s) podía
  rebobinar el valor recién bajado con un snapshot tomado antes del POST.
- `app/voz/tts_local.py`: nuevos `factor_volumen_voz()`, `atenuar_wav()` y
  `aplicar_volumen_wav()`. La API atenúa **una sola vez** el WAV que entrega a
  las UIs, de modo que overlay, chat nativo y panel suenan igual sin que cada
  uno lea la configuración por su cuenta. `factor_vol` ahora se define antes
  del `try` (el respaldo pygame antes referenciaba una variable no definida),
  `winsound` atenúa el WAV y el fallback SAPI fija `$s.Volume`.
- `api/local_server.py`: `_audio_para_ui()` atenúa la copia emitida a progreso
  y la de `/chat`/`/voz/hablar`; la copia que reproduce la API sigue atenuándola
  `tts_local`, sin doble atenuación. Al 0 % el WAV entregado tiene muestras en
  cero (silencio real para los tres reproductores).
- `app/voz/overlay_local.py`: elimina su factor local (evita 50 % → 25 %) y
  `_aplicar_config()` conserva el volumen local durante 3 s tras un guardado
  para que el snapshot del polling no lo rebote.
- Regresiones: `tests/test_volumen_voz_global.py` (6) y ajuste de
  `tests/test_h15_fixes_interrupcion_volumen_progreso.py` al nuevo contrato.
  Suite completa `pytest -q` en verde.
- Sin tocar (decisión del usuario, quedan fuera de los commits):
  `app/ui/chat_view.py`, `app/ui/main_window.py`,
  `brain/conversacion/llm_local.py` y `brain/qwen.py`.

### 9.27 Fallback de «siguiente canción» en vivo

- Al verificar en vivo tras el reinicio, `siguiente canción` devolvía
  `Error al ejecutar control_multimedia: function 'GetCurrentThreadId' not found`.
  La regresión de `d069965` pasaba porque sustituía `_tecla_en_ventana`, así que
  nunca ejercitaba la función real.
- Causa: `GetCurrentThreadId` pertenece a `kernel32`, no a `user32`. El error
  ocurría antes del `try`, por lo que `_tecla_en_ventana` nunca podía devolver
  `False` para seguir con el fallback global/APPCOMMAND.
- `skills/multimedia.py`: se obtiene el hilo de `ctypes.windll.kernel32`.
  `tests/test_multimedia.py` añade una regresión que sustituye `windll` por un
  doble y comprueba el `AttachThreadInput` de ida y vuelta y la tecla enviada.
  Suite completa `pytest -q` en verde.

### 9.28 Volumen del dock: ramas que aún entregaban el WAV sin atenuar

- El usuario confirmó que bajaba con el `+`/`-` del dock y que seguía sonando
  igual en **todas** las respuestas. `/voz/volumen` y `/voz/hablar` ya escalaban
  bien (100 % → 0.4341, 50 % → 0.1979, 25 % → 0.1181 en vivo), pero dos rutas
  de `/chat` devolvían `audio_b64` crudo:
  - `api/local_server.py:2321` (chat nativo/panel, sin `progreso_id`: era la
    ruta que usaba el usuario).
  - `api/local_server.py:2084` (respuesta después de ejecutar una acción).
- Ambas pasan ahora por `tts_local.aplicar_volumen_wav(...)` / `_audio_para_ui()`,
  la misma copia escalada que ya usaban el overlay y el canal de progreso. No
  hay doble atenuación: `tts_local.hablar()` sigue atenuando solo la copia que
  reproduce la API.
- Regresión nueva en `tests/test_volumen_voz_global.py`: `/chat` sin
  `progreso_id`, con `tts_volumen = 25`, entrega amplitud `0.2` desde un WAV de
  `0.8`. Suite completa `pytest -q` en verde.
- Verificación en vivo: con `tts_volumen = 25`, `/chat` devolvió un WAV con
  amplitud `0.1552` (antes el mismo valor sonaba al 100 %). Se restauró 50 al
  terminar. Sin matar procesos a mano: se cerró con `/servidor/salir` (la misma
  acción que el «Salir» de la bandeja) y se levantó el único backend con el
  intérprete del lanzador oficial.

### 9.29 Latencia de «pensar»: prompt conversacional compacto

- Medición antes del cambio, en vivo y con el mismo GGUF/`mmproj`:
  `felicita a carlos porque es su cumpleaños` tardaba **76.62 s** por voz y
  **57.95 s** por texto; un `hola`, 21.40 s. Los logs de `llama-server`
  mostraban prompts de **5.400-6.000 tokens** (prompt eval de 16-24 s) para una
  frase de 41 caracteres.
- Causa: `brain/qwen.py` `_SISTEMA_CONVERSA` mide 17.743 caracteres (~4.436
  tokens) y se envía completo incluso para saludos y felicitaciones. Además,
  `es_claramente_conversacion()` no reconocía «felicita a…», así que se pagaba
  otra inferencia de clasificación antes de responder.
- `core/prompt_rapido.py` (nuevo): detecta charla social inequívoca y corta
  (saludos, felicitaciones, cumpleaños, gracias, cumplidos), excluyendo visión,
  código, tareas, multimedia y proyectos. Construye un system de ~1.300
  caracteres con identidad Atenea/Israel, tono femenino, brevedad por voz,
  grounding sin fechas inventadas, sin URLs y marcas invisibles de orbe/emoción.
  Conserva los últimos 3 mensajes del historial.
- `core/orchestrator.py`: `responder_charla_rapida()` usa el **mismo cliente
  local**, el mismo `reasoning off/0` y el mismo tokenizer/chat template; solo
  sustituye el system largo. Devuelve `None` si no hay cliente y el llamador
  cae a la ruta completa, así que no cambia el comportamiento de tareas,
  visión ni stream de seguidores.
- `api/local_server.py`: la charla rápida se usa solo cuando no hay imágenes,
  captura de pantalla, contexto de proyecto, corrección visual ni chat de
  seguidores. «Felicita a Carlos» ya no pasa por la clasificación con el LLM.
- Medición después del cambio (mismo equipo, `perfil: trabajo`): **10.15 s** por
  voz, **9.52 s** por texto y **4.18 s** para `hola`. `llama-server` ahora hace
  prompt eval de **304-374 tokens** en lugar de 5.400-6.000. El texto sigue
  yendo íntegro al chat; la voz recibe la copia normalizada y atenuada.
- Regresiones: `tests/test_respuesta_rapida.py` (5 casos: detección, prompt
  compacto, historial recortado, ruta del orquestador y cesión a la ruta
  completa). Suite completa `pytest -q` en verde e integridad OK tras regenerar
  `config/integridad.json`.
- Sin tocar/declarar en commits: `app/ui/chat_view.py`, `app/ui/main_window.py`,
  `brain/conversacion/llm_local.py` y `brain/qwen.py`.

### 9.30 Generalización: el prompt compacto aplica a TODA la conversación

- El usuario aclaró que el problema no era «felicitar a Carlos» sino la lentitud
  al preguntar, explicar o investigar **en general**, también en `juego`/stream.
  La ruta de 9.29 era demasiado estrecha: solo frases sociales.
- `core/prompt_rapido.py`: añade `sistema_conversacion_compacta()` y
  `mensajes_conversacion_compacta()` (system de ~1.500 caracteres) para cualquier
  conversación. Conserva identidad Atenea/Israel, tono, grounding sin fechas
  inventadas, regla de `[CAPTURA ANTERIOR]`, marcas de perfil/orbe, instrucciones
  de visión en vivo (que además llegan en el mensaje del usuario) y la prohibición
  de ejecutar órdenes de seguidores. Recorta los últimos 6 mensajes.
- `core/orchestrator.py`: `responder_conversacion_compacta()` es la ruta general;
  `responder_charla_rapida()` queda como caso social dentro de ella. Usa el mismo
  cliente local y el mismo `reasoning off/0`. Si no hay cliente, devuelve `None` y
  el llamador cae a la ruta completa.
- `api/local_server.py`: `usar_compacta = not correccion_visual and not
  seguimiento_visual`, es decir, preguntas, explicaciones, investigación, visión
  y chat de seguidores. Solo se omite clasificación LLM cuando
  `es_conversacion_segura()` no ve verbos de acción; «investiga…», «abre…»,
  «pausa…» siguen pasando por el clasificador para no esconder órdenes reales.
- Medición en vivo con el mismo GGUF: el primer token aparece a los **3,3-3,6 s**
  (antes el prompt eval de 5.400-6.000 tokens costaba 16-24 s solo). El prompt
  eval bajó a **493-978 tokens** en preguntas generales. El tiempo total de la
  respuesta HTTP sigue dependiendo de lo larga que sea la respuesta (9-49 s en
  las pruebas); la interfaz ya muestra el texto desde el primer token.
- Regresiones nuevas en `tests/test_respuesta_rapida.py`: generalidad de la
  detección, system con reglas pero corto, ruta del orquestador para preguntas,
  `/chat` con prompt compacto y **sin clasificación** para pregunta segura, y
  clasificación conservada para «investiga…». Sin tocar `brain/qwen.py`.

### 9.31 Voz real de Discord: Atenea entra al canal como bot

- El botón `Discord: OFF/ON` del dock antes solo abría el micro local
  (`CanalDiscordListener`): Atenea transcribía lo que decía el usuario, pero no
  aparecía en el canal y nadie la escuchaba. Ahora hay un bot de Discord real
  alojado **dentro del proceso de la API** (`app/voz/discord_voz.py`); el botón
  solo consulta el estado y la entrada exige voz o DM. No hay segundo servidor,
  segundo `llama-server` ni WebView2.
- Dependencia: `discord.py[voice]>=2.4,<3` (PyNaCl y Opus incluidos) con
  `davey>=0.1.0,<0.2.0` fijado: discord.py 2.7.1 no aplica las transiciones
  E2EE de davey 0.2.x. Es solo transporte: STT, TTS y LLM siguen 100 % locales,
  mismo GGUF/mmproj y `reasoning off/0`.
- Configuración del usuario (guía rápida):
  1. Discord Developer Portal → New Application → Bot → Reset Token → copiar.
  2. Invitar con scopes `bot` y permisos **Ver canal, Conectar, Hablar**.
  3. Guardar el token en `%LOCALAPPDATA%\Atenea\discord_token.txt` (una línea)
     o enviarlo a `POST /discord/token`. Nunca se escribe en el repo.
  4. Entrar a un canal de voz y decir **«metete al voice chat»**, o escribirle
     un mensaje privado al bot desde ese canal. El dock solo muestra el estado.
     Si `/discord/estado` muestra `4006`, cambia la **región del canal de voz**
     a Rotterdam o Japón (el endpoint Dallas `dfw07` falla de forma conocida).
- Hablar: el WAV del TTS se convierte a PCM 48 kHz estéreo y se reproduce como
  audio del bot (`vc.play`), con indicador de «hablando» en Discord. El hook está
  en `_sintetizar()`, en las ramas de conversación/confirmación de `/chat`, en
  `/voz/hablar` y en `/discord/decir`. Se aplica una sola vez `tts_volumen`
  antes de enviar.
- Escuchar: se registra `add_socket_listener` en la conexión de voz, se quita
  RTP/transporte (xsalsa/AEAD), se descifra DAVE (E2EE de Discord) probando los
  usuarios del grupo y se decodifica Opus a 16 kHz mono para faster-whisper.
  Responde a **todos** los que hablen, sin exigir mención. Hay un guardia de eco
  de 2 s para no autointerrumpirse mientras Atenea está hablando.
- El micro compartido antiguo se detiene cuando el bot entra, para no transcribir
  dos veces la misma frase. Si no hay token, el dock lo indica y no finge conexión.
- Endpoints nuevos: `GET /discord/estado`, `POST /discord/token`,
  `GET /discord/canales`, `POST /discord/conectar`, `POST /discord/desconectar` y
  `POST /discord/decir`.
- Regresiones en `tests/test_discord_voz.py`: conversión WAV↔PCM, descifrado de
  RTP y passthrough DAVE, endpoints con bot simulado, y comprobación de que el
  TTS se envía al canal y no solo al parlante local. Sin tocar `brain/qwen.py`.
- Corrección tras probar en vivo: `discord.Intents.none()` hacía que
  `client.guilds` saliera vacío aunque el bot estuviera invitado, así que
  `_unir()` decía «no ve ningún canal de voz». Ahora se usa
  `Intents(guilds=True, voice_states=True)` y `conectar()` espera a los
  `GUILD_CREATE` antes de elegir canal. El conteo de humanos usa los voice
  states del gremio, no hace falta el intent privilegiado `members`.
- Segunda corrección en vivo: la fuente de audio era una clase propia y
  `VoiceClient.play()` rechazaba el objeto (`source must be an AudioSource`).
  Ahora `crear_fuente_cola()` construye una subclase real de
  `discord.AudioSource`, así que el bot emite PCM y se ve hablando en el canal.
- Tercera corrección en vivo: `canal.connect()` puede terminar aunque Discord
  cerrara el handshake con `4006` (fallo conocido de discord.py según región;
  el endpoint de Dallas `dfw07` lo repite). Antes `/discord/conectar` devolvía
  `ok:true` con el bot desconectado. Ahora `_esperar_vc()` comprueba
  `vc.is_connected()` y convierte el fallo en error visible con pista: cambiar
  la región del canal a **Rotterdam o Japón**. Un handler sobre los loggers
  `discord.voice_state` / `discord.voice_client` traduce el 4006 al mismo
  mensaje en `/discord/estado`. El timeout de conexión subió a 60 s para los 5
  reintentos internos de discord.py.
- Cuarta corrección en vivo: con la región **US Central** (`c-ord15`) el
  handshake termina (`Voice connection complete`) y desaparece el 4006, pero
  Discord cerró la sesión con `4021` (rate limit de voz) porque `_al_listo()`
  auto-conectaba usando el `canal_id` guardado y además se conectaba desde el
  dock/endpoint. Ahora el arranque **no auto-conecta**: la conexión es siempre
  explícita, `conectar()` no repite handshake si ya está en el canal pedido y
  `on_voice_state_update` limpia el VoiceClient muerto. El 4021 se muestra en
  `/discord/estado` con la instrucción de esperar 5-10 minutos y un
  `reconectar_en` en segundos; mientras dure ese cooldown, `conectar()` no
  vuelve a intentarlo para no extender el castigo de Discord (el código 4021
  indica expresamente «should not reconnect»). El texto visible ya no sugiere
  pulsar el dock: invita a esperar y a volver a usar voz o DM.
- Quinta corrección en vivo: la rama de conversación de `/chat` sintetizaba con
  `tts_local.hablar()` directo, sin pasar por `_sintetizar()`, así que el WAV no
  llegaba a Discord y con `progreso_id` no aparecía el evento `audio`. Ahora esa
  rama (y la de confirmación) usan `_sintetizar()`: el audio se enruta al canal
  y también se publica en el bus de progreso para el overlay y el chat nativo.

### 9.32 Entrada al voice chat solo por voz o por DM

- El botón `Discord: OFF/ON` del dock **ya no conecta ni desconecta**: solo
  consulta `/discord/estado` y refleja el estado real (`canal`, `error`,
  `reconectar_en`). Las dos formas de entrar son:
  1. Decir por voz **«metete al voice chat»** (también «entra/únete al chat de
     voz»). El atajo va en `_chat_interno()` justo después de guardar el mensaje,
     exige `origen_voz=True` y **no llama al clasificador LLM**. Devuelve
     `accion="discord_conectar"` y habla por `_sintetizar()`.
  2. Escribirle por **mensaje privado** mientras el autor está en un canal de
     voz de un servidor compartido. `on_message()` deduce el canal de
     `guild._voice_states` / `member.voice.channel`, sin leer `message.content`.
     Por eso se activa `dm_messages=True` pero **no** `message_content`, que es
     un intent privilegiado. El handler llama a `await _unir(...)` dentro del
     loop del gateway: nunca a `conectar()`, que es sincrónico y causaría
     deadlock. Respeta el cooldown del 4021 y el «ya estoy en tu canal».
- Requisito del lado de Discord: el usuario debe permitir mensajes directos de
  miembros del servidor. No hace falta activar MESSAGE_CONTENT en el portal.
- El overlay apaga el listener de micro compartido en cuanto ve
  `conectado:true` en `/discord/estado`, también cuando la entrada vino por DM;
  así no hay doble transcripción. El indicador se sincroniza en el polling.

### 9.33 Investigación de actualidad: arreglo general, no por frase

- Regresión reportada: «¿hoy hay partido de los Steelers?» daba «no, hasta
  octubre» sin buscar. La auditoría mostró `accion="conversacion"` y nivel 0:
  la pregunta corta con `?` entraba por `prompt_rapido.es_conversacion_segura()`
  y nunca llegaba a `investigar_y_abrir`. El dato de octubre no estaba en
  memoria ni en config: lo inventó el modelo al no tener fecha real ni herramienta.
- Corrección general en `api/local_server.py`: `prompt_rapido.requiere_datos_actuales()`
  se evalúa **antes** de los dos atajos (`es_claramente_conversacion` y
  `es_conversacion_segura`). Actualidad + tema volátil (partido, resultado,
  marcador, calendario, horario, clima, precios, noticias, liga...) obliga a
  clasificar y, si corresponde, a investigar. No hay nombres de equipos ni
  frases hardcodeadas.
- `brain/rules.py` hace simétrica la regla de partidos: tanto «hoy ... partido»
  como «partido ... hoy», «cuándo juega ...» y «resultado de ayer ...» caen en
  `investigar_y_abrir` con `tipo="web"` y `extraer_tema_investigacion()`.
- Blindaje del prompt compacto: `sistema_conversacion_compacta()` recibe
  `pregunta_usuario` y, solo para actualidad, reutiliza
  `brain.qwen.obtener_contexto_temporal()` (sin editar `brain/qwen.py`) con la
  fecha/hora real del sistema y la regla de no dar fechas de recuerdo.
- `core/validacion_temporal.py` reconoce también fechas sin año («el 13 de
  octubre», «hasta octubre») y «próximo partido/juego/evento» como afirmaciones
  que necesitan respaldo; sin él se reescriben a «No tengo registrada esa fecha.».
- Regresiones: DM con/sin canal de voz, DM en cooldown, mensaje de servidor
  ignorado, intents sin MESSAGE_CONTENT, `/chat` por voz sin clasificación,
  dock que no conecta, preguntas `hoy/cuándo + equipo` hacia research, y fecha
  sin año sin respaldo.

### 9.34 4021 recurrente: incompatibilidad davey 0.2 con discord.py 2.7.1

- Verificación en vivo tras reiniciar: el atajo por voz funciona, entra a
  `Juegos` y el TTS se envía por el bot (`hablando=12` muestras, evento `audio`),
  pero a los ~5 s Discord cierra con `4021` una y otra vez, incluso esperando
  el cooldown completo. El log confirma un solo `Connecting to voice...` por
  intento: no hay auto-conexión ni doble handshake desde Atenea.
- Causa encontrada: `discord.py 2.7.1` no es compatible con `davey 0.2.0`
  (issues #10557 / PR #10548 de discord.py). En 0.2.0 la derivación de claves
  E2EE se movió a `prepare_transition()`, que 2.7.1 nunca llama; el canal tiene
  un humano, así que hay transiciones DAVE y la sesión queda desincronizada.
- Corrección: fijar `davey>=0.1.0,<0.2.0` en `requirements.txt` (installed
  0.1.7) y reimportar al reiniciar. El proceso en vivo todavía tenía 0.2.0 en
  memoria, así que **no se volvió a intentar la conexión** después del cambio.
- Procedimiento: bandeja → Salir, lanzador oficial, esperar a que
  `/discord/estado` muestre `reconectar_en: 0` y entonces una sola prueba por
  voz o DM. Si vuelve el 4021, la causa ya no es davey y toca revisar el límite
  de la cuenta de Discord, sin seguir reintentando.
- Prueba final con davey 0.1.7 ya cargado: sin auto-conexión, `reconectar_en=0`
  y `error=""` al arrancar, pero el voice handshake devolvió **4006** cinco
  veces seguidas en el endpoint `c-ord14` (el mismo que había funcionado antes)
  y la llamada expiró en ~68 s. Ya no hubo 4021. Como el 4006 venía en el
  traceback y no en `getMessage()`, `/discord/estado` mostraba `error=""`; el
  capturador ahora también lee `record.exc_info` y lo deja visible con la pista
  de cambiar la región del canal.
- Como cada reintento siguiente volvía a caer en 4021 aunque se esperaran
  5-10 min, el cooldown ahora crece de forma exponencial: **5 → 10 → 20 → 40 →
  60 min** (tope) y se reinicia solo tras una conexión exitosa. Es para no
  extender indefinidamente el castigo de la cuenta de Discord.

### 9.35 Esfera flotante: movimiento libre tipo puntero y colores

- Israel pidió mover la esfera del overlay **cuanto quiera**, con colores y con
  movimiento comparable a un puntero, «no solo moverse a la derecha y ya».
- `core\estado_orbe.py`: nuevas `obtener_coords_actuales()` y
  `mover_esfera_delta(dx, dy)` (clamp 0.0–1.0) y
  `parsear_comando_movimiento_esfera()`. Este último entiende izquierda,
  derecha, arriba, abajo y diagonales; pasos «un poco», «más», «mucho» y
  porcentajes; posiciones fijas/esquinas; visibilidad y tamaño. Nunca mueve el
  puntero físico de Windows.
- `/chat` intercepta la orden de movimiento **antes** de clasificar con el LLM,
  la ejecuta y responde con TTS local. `brain\rules.py` traduce la misma orden a
  `control_orbe` con `dx`/`dy`; `core\schemas.py` acepta esos parámetros y
  `skills\orbe.py` aplica el desplazamiento. `core\prompt_rapido.py` deja claro
  al modelo que puede mover la esfera libremente en cualquier dirección.
- `app\voz\overlay_local.py` baja el sondeo de `/orbe/estado` de 450 ms a 180 ms
  para que el cambio se vea casi al instante. El arrastre Qt ya permitía
  cualquier dirección; se conserva el menú de 10 colores y el acoplado al dock.
- Regresiones: `tests\test_orbe_control.py` cubre los cuatro sentidos,
  diagonales, coordenadas absolutas y la intercepción de `/chat` sin
  clasificador; `tests\test_overlay_ocultado.py` comprueba el arrastre Qt hacia
  la izquierda y arriba. La modificación del prompt completo en `brain\qwen.py`
  se deja fuera de commits por instrucción explícita; el prompt compacto sí
  queda registrado.
- Para verlo en vivo hace falta reiniciar desde bandeja → Salir y lanzador
  oficial; el proceso anterior no tiene estos cambios cargados.

### 9.36 Discord: salir del canal de voz por voz

- `/chat` añade `_RE_SALIR_VOICE` y `_es_comando_salir_voice`: «salte del voice
  chat», «salte del chat», «sal del voice», «salte de la llamada» o
  «desconectate de discord» desconectan al bot sin pasar por el LLM. Por chat
  escrito hace falta mencionar voz/canal/llamada/Discord para evitar falsos
  positivos. La desconexión se difiere 2 s para que termine el TTS.
- `api\local_server.py`: `_al_transcribir` consulta `_ultimo_fin_habla` para no
  autointerrumpirse mientras Atenea habla o en los 2 s siguientes.
  `app\voz\discord_voz.py`: la cola de audio no reprograma un turno vacío,
  registra el fin de cada reproducción y el capturador STT baja el umbral de
  40 a 15 tramas, con lo que la voz se procesa antes.
- `tests\test_discord_voz.py` cubre las cinco variantes de salida, el caso de
  no estar conectado y la respuesta con evento `audio`. Sigue sin haber
  auto-conexión: la entrada al VC sigue siendo solo por voz o DM con humano.

### 9.37 Overlay nativo: micrófono libre y subtítulos en Qt

- `app\voz\overlay_local.py`: la transcripción local espera hasta 35 s (antes
  20 s) porque el STT puede tardar más en equipos lentos; al bloquear el
  micrófono libre se limpia `_procesando_voz`, se detiene el grabador y se
  apaga la escucha en vez de dejar un hilo colgado.
- La animación de subtítulos ya no se descarta cuando solo existe el dock Qt
  (`_status_label` es `None`): escribe en `self._qt_dock.set_status`. Así el
  texto progresivo sigue viéndose en la ventana nativa sin WebView2.
- Estos cambios acompañan al reinicio pendiente; el proceso actual los ignora.
- Commits por tema: `eadbc73` (esfera), `9888dd7` (salida de voz de Discord) y
  `de7fede` (overlay de voz). Este handoff y `config/integridad.json` se
  registran aparte; los cinco archivos excluidos siguen sin commitear.
- Queda pendiente únicamente el reinicio desde bandeja → Salir y lanzador
  oficial para cargarlos, y después la comprobación en vivo de `/salud`,
  `/discord/estado` y `llama_count=1` antes de cualquier prueba de voz.

### 9.38 Deriva libre autónoma: «cuando esté aburrida», sin puntos fijos

- Israel aclaró que ya podía moverla, pero quería que **ella la usara cuando
  estuviera aburrida o cuantas veces quiera**, con movimiento 100 % libre y sin
  ir a puntos fijos como el centro o la esquina inferior izquierda.
- `core\estado_orbe.py`: nueva deriva con velocidad suave (`vel_x`/`vel_y`),
  rebote antes de los bordes (`_DERIVA_MARGEN = 0.06`) y arranque automático
  tras 2,5 s sin que el usuario toque nada (antes 8 s, se sentía congelada).
  `registrar_interaccion_orbe()` pausa
  la deriva mientras Israel manda órdenes o arrastra la esfera, y se reanuda
  sola pasado ese tiempo.
- `activar_deriva_orbe()` convierte cualquier posición fija en coordenada libre
  (`posicion="libre"`) y respeta «para de moverte libremente» mediante
  `deriva_automatica=False`, para que no se reactive sin una orden nueva.
- `parsear_comando_movimiento_esfera()` ya no elige `aleatoria` cuando la orden
  no trae dirección: entra en deriva libre. Acepta «muévete libremente»,
  «como un puntero», «cuando te aburras», «cuando esté aburrida», «cuanto
  quiera», «sin parar» y «por todo el escritorio». Las esquinas y el centro
  siguen disponibles **solo si se piden explícitamente**.
- `GET /orbe/estado` llama a `avanzar_deriva_orbe()` en cada sondeo; el overlay
  baja a 90 ms el intervalo mientras hay deriva y aplica la posición sin
  reanimar 420 ms en cada paso, para que se vea como un puntero continuo.
  `POST /orbe/estado` acepta `deriva: true|false`.
- `core\schemas.py` añade `deriva` y `respuesta_directa` (este último ya lo
  emitía `brain\rules.py` y antes reventaba la validación real del orquestador).
  `core\prompt_rapido.py` refuerza que se mueva libre sin saltar al centro ni a
  esquinas. El prompt completo en `brain\qwen.py` sigue fuera de commits.
- Regresiones en `tests\test_orbe_control.py`: arranque por inactividad,
  pausa durante interacción, rebote, ausencia de puntos fijos, frases de
  activación/detención y publicación por endpoint. Suite completa en verde.
- Commit de código: `2d5bbf5`. El handoff y `config/integridad.json` se
  registran aparte; los cinco archivos excluidos siguen sin commitear.

### 9.39 Historial en vivo y estabilidad del overlay durante la deriva

- Israel reportó dos fallos al probar la deriva: el historial de la ventana
  nativa no aparecía hasta volver a pulsar la conversación (ni con chats
  creados por pruebas ni con voz del overlay), y la esfera/overlay se
  congelaron por completo.
- Historial (cambio **local**, en `app\ui\chat_view.py`, archivo excluido de
  commits): el diff local había borrado `sincronizar_chat_activo()` y su
  gancho desde `main_window.py`. Se restaura como `QTimer` propio de 1600 ms
  dentro de `VistaChat`, con un solo worker en vuelo: consulta `/chats` y
  `/chats/{id}` en hilo daemon y publica en Qt por `PuenteHilos`. Comprueba
  firma `(id, rol, texto)` antes de recrear burbujas, inserta solo mensajes
  nuevos al final y actualiza la lista de chats sin volver a abrir otro chat
  ni reconstruirla si no cambió. `main_window.py` queda como estaba.
- Overlay (commiteable): `app\voz\overlay_local.py` extrae
  `_sondear_orbe()`/`_aplicar_estado_orbe()`. Hay **un solo GET en vuelo**
  (antes se lanzaba un hilo cada 90 ms y podían acumularse ~55 con timeout de
  5 s), se baja a 160 ms en deriva y se evita repintar/reparsear estilos si
  emoción, color, etiqueta y duración no cambiaron. El POST ya no escribe
  `version_pos` desde otro hilo.
- `app\ui\overlay_dock.py`: `mover_a_posicion()` ya no detiene una animación
  de acople/desacople en curso (`Qt.stop()` no emite `finished()` y dejaba
  `_dockeando=True` para siempre). Se añade `_anim_kind`, `al_acoplar` publica
  `flotante=false` al empezar el acople y el cierre final no duplica el POST.
- `core\estado_orbe.py`: `RLock` con decorador `_sincronizado` en las funciones
  que tocan posición/deriva/versión; FastAPI atiende los GET en pool de hilos
  y panel, OBS, ventana y overlay podían perder incrementos de `version_pos`.
  La pausa por interacción baja de 8 s a 2,5 s.
- Regresiones nuevas: un solo sondeo en vuelo, sin repintado innecesario,
  deriva que no corta el acople y 8 incrementos concurrentes de `version_pos`.
  Suite completa en verde. Commit de código: `c362546`; el handoff y el
  manifiesto se registran aparte.

### 9.40 Imágenes pegadas en el chat nativo: adjunción, límite y miniaturas

- Israel reportó que al pegar una imagen en el chat «no la adjunta y Atenea no
  se da cuenta». El contrato HTTP ya era correcto (`"imagenes"` con data URL),
  pero el evento de pegado solo miraba `QClipboard.image()` y el arrastre solo
  aceptaba URLs; una imagen copiada como archivo/HTML se descartaba sin aviso.
- `app\ui\chat_view.py` (cambio **local**, archivo excluido de commits):
  `ComposerTextEdit` ahora usa `insertFromMimeData()` (cubre Ctrl+V, pegar del
  menú contextual y botón central) y unifica la extracción en `_mime_a_imagen()`
  (`hasImage()` e `imageData()`, más URLs de archivos de imagen). `VistaChat`
  instala un `eventFilter` sobre el composer para rescatar los drops de imagen
  que el widget hijo consumía, y acepta `hasImage()` en `dragEnterEvent()`.
- `_codificar_imagen()` reescala a 1800 px y baja la calidad JPEG hasta que la
  data URL cabe en el límite de 6.000.000 caracteres de `/chat`. Antes una
  captura grande se descartaba silenciosamente y el servidor devolvía 200 sin
  imagen. `_pegar_imagen_portapapeles()` acepta la data URL ya construida.
- La burbuja nativa ahora pinta miniaturas desde `meta["imagenes"]` (antes solo
  lo hacía el panel web) y no salta mensajes cuyo `texto` sea `[imagen]`.
- `api\local_server.py`: `PeticionTexto` valida **después** de filtrar, avisa con
  422 si se descartó alguna imagen y admite alias `image`/`imagen`. Se mantiene
  el mismo `llama-server` y el mismo `mmproj`; no hay cambio de modelo.
- Regresiones Qt y de payload en `tests\test_chat_imagen_pegar.py` y
  `tests\test_evidencia_visual_chat.py`: QImage pegada, data URL, deep drop y
  burbuja con miniatura. Suite completa en verde.

### 9.41 Visión solo con evidencia: nunca describir el escritorio sin captura

- Israel señaló que Atenea describió su escritorio sin acceso visual. El
  historial mostraba afirmaciones con `imagenes: 0`, todos los monitores en
  rojo (`config\monitores_vision.json = []`) y un prompt que decía que «siempre
  tiene ojos y visión». El marcador `[CAPTURA ANTERIOR - NO ES ESTADO ACTUAL]`
  solo añadía un prefijo cosmético y no bloqueaba nada.
- `core\evidencia_visual.py` (nuevo) es la **única autoridad**: distingue
  `adjunta` (imagen pegada: sirve para describir esa imagen, nunca el estado en
  vivo), `captura`/`stream` (requieren monitor en verde **y** TTL de 8 s) y
  `ninguna`. Expone `fresca_y_autorizada` y `estado_actual_autorizado`.
- `api\local_server.py`: una marca `[ESTADO VISUAL EN TIEMPO REAL]` en el texto
  ya no basta; hace falta imagen real. La rama de pantalla solo inyecta
  contexto multimodal si `desde_captura()` confirma monitor verde y captura
  fresca. Sin evidencia y con pregunta visual, la respuesta es determinista y
  honesta antes de invocar al modelo; hay además un post-guard que sustituye
  cualquier afirmación visual tardía.
- `core\visual_grounding.py`: instrucción de «sin captura en vivo» reforzada,
  con excepción explícita para imagen pegada; `respuesta_sin_captura()` y
  `es_afirmacion_visual()`. El historial se marca siempre (idempotente),
  incluso cuando este turno sí trae imagen, y también se marcan bloques
  visuales antiguos del usuario.
- `core\orchestrator.py`: la ruta que antes llamaba a
  `obtener_contexto_pantallas()` sin `b64` ahora exige la misma evidencia.
  `app\voz\vision_local.py`: un keyframe en caché se etiqueta como
  «NO ES ESTADO ACTUAL». `app\voz\overlay_local.py`: abrir el panel de visión
  ya no pone `_vision_activa`; solo un monitor en verde lo hace.
- Prompts: `core\prompt_rapido.py` usa regla condicional «visión solo con
  evidencia» en los dos system compactos. Los textos completos de
  `brain\qwen.py` y `brain\conversacion\llm_local.py` se ajustaron **en local**
  (archivos excluidos de commits) para que dejen de exigir «responde SIEMPRE
  que SÍ ves»; el test `test_obs_vision_chat.py` ahora exige la regla
  condicional en vez de la afirmación absoluta.
- Regresiones nuevas: imagen pegada autoriza la imagen pero no el escritorio,
  texto/keyframe/monitor rojo no crean evidencia, captura fresca con monitor
  verde sí, y «dime tres ideas para ordenar mi escritorio» sigue siendo una
  pregunta normal. Suite completa en verde; manifiesto regenerado y verificado.

### 9.42 Skill 3D sin congelamiento y detalles de la vista nativa

- Israel reportó que la app se congeló al pedirle usar la skill de modelado 3D.
  La ruta pasa por `/confirmar` → orquestador → `generar_modelo_3d`, y el
  congelamiento ocurría al abrir el visor: `abrir_visor_3d_local()` hacía un POST
  a `/visor-3d/mostrar` **sin la cabecera `X-Atenea-Token`**, el endpoint exigía
  token (401) y el código caía en un fallback que creaba `QWebEngineView` desde
  el worker de FastAPI. Qt desde un hilo no-GUI es el deadlock.
- `skills\modelo_3d.py`: el POST ahora envía el token local (o `ATENEA_TOKEN`) y
  **se eliminó el fallback que creaba widgets**. Si el aviso falla, solo se
  registra y se devuelve `False`.
- `app\ui\visor_3d.py`: nuevo `solicitar_mostrar_modelo()` usa `PuenteHilos`
  (`QueuedConnection`) y mueve el puente al hilo GUI antes de encolar, así que
  el visor se abre en el hilo correcto tanto desde la UI como desde el worker.
  `api\local_server.py` usa este helper en lugar de `QTimer.singleShot` dentro
  del worker (ese timer no tiene event loop en ese hilo y nunca disparaba).
- Regresiones: el POST lleva la cabecera correcta y no toca Qt; la solicitud
  desde otro hilo se programa en el hilo GUI. La malla sigue tardando ~1,2 s
  localmente; eso no es el congelamiento.
- Cambios **locales** en `app\ui\chat_view.py` (archivo excluido de commits):
  - Editar y enviar ya se refleja al instante. Se añadió `_gen_recarga`: cada
    `abrir_chat()` incrementa la generación y `_aplicar_mensajes_si_actual()`
    descarta recargas viejas (la del `retroceder` podía llegar después y
    sobrescribir el texto editado). La recarga ahora ocurre también en la rama
    `pendiente_confirmacion` y en `_respuesta_error()`.
  - Las burbujas van alineadas: «Tú» a la derecha, «Atenea» a la izquierda, con
    ancho máximo del 78 % para no encimarse.
  - Se quitó el título repetido arriba del chat (ya está en la lista lateral).
  - `Mayús+Enter` duplica la altura de la caja solo al pulsarlo; `Enter` al
    enviar la restaura. El placeholder es únicamente «Escribe a Atenea».
- Regresiones nuevas en `tests\test_chat_ui_detalles.py`, `test_modelo_3d.py`,
  `test_ventana_nativa.py` y `test_chat_imagen_pegar.py`. Suite completa en verde
  (incluye la estabilidad de cierre de Qt al destruir los widgets de prueba).

### 9.43 Relevo del visor 3D entre la API y la ventana nativa

- Israel volvió a pedir el modelado (20:23 UTC). La bitácora marca
  `generar_modelo_3d / pendiente_confirmacion` y `output.glb` se generó en
  Descargas (127 KB, 02:23:06 p. m.), pero `servidor.err.log` decía
  «Sin aplicacion Qt: no se puede abrir el visor 3D». La API corre en **otro
  proceso** (`pythonw -m api.local_server`) y no tiene `QApplication`, así que
  el helper encolado tampoco podía crear la ventana. El modelo se hizo; el visor
  no.
- `core\visor_solicitud.py` (nuevo): la API escribe `%LOCALAPPDATA%\Atenea\
  visor_solicitud.json` de forma atómica con `id`, `ruta` y `t`. La ventana lo
  lee y lo consume solo si sigue siendo el mismo `id`.
- `api\local_server.py`: `/visor-3d/mostrar` ahora deja la petición en disco y
  responde `{"ok": true, "ruta", "id"}`; ya no intenta crear widgets ni timers
  de Qt dentro del worker.
- `app\ui\visor_3d.py`: `solicitar_mostrar_modelo()` sin `QApplication`
  deja la petición en disco; con GUI la encola como antes. Nuevo
  `iniciar_sondeo_solicitudes()` (QTimer de 700 ms en el hilo GUI) abre el visor
  cuando aparece una petición nueva. **El enganche está en
  `app\ui\main_window.py`, que se deja como cambio local fuera de commits
  según la regla de archivos excluidos.** Si se commitea solo el núcleo, ese
  enganche debe aplicarse aparte para que el visor se abra.
- `skills\modelo_3d.py`: el mensaje ya no afirma «ha sido abierto» cuando el
  aviso falla; dice «se abrirá» si se encoló, o que el archivo quedó en
  Descargas si no.
- `memory\chat_store.py`: `creado` ahora es estrictamente creciente. El reloj
  de Windows repetía la misma marca en inserciones rápidas y `listar_mensajes`
  desempataba por `id` (UUID), dejando los últimos mensajes en orden aleatorio;
  era una falla intermitente de `test_chat_store_devuelve_los_ultimos_mensajes_en_orden`.
- Regresiones nuevas: `tests\test_visor_solicitud.py` y
  `test_mensaje_no_dice_visor_abierto_cuando_falla_el_aviso`. Suite completa en
  verde en ejecuciones repetidas; manifiesto regenerado y verificado.

### 9.44 Autoverificación y reparación local de cualquier acción

- Israel pidió que Atenea **compruebe por su cuenta** lo que dice haber hecho
  (no solo en la skill 3D): si afirma que dejó un archivo en Descargas, debe
  ver que exista; si no, decir que algo salió mal, investigar con evidencia
  local y arreglarlo. Alcance elegido: **reparación en ejecución**. Nada de editar
  código, reiniciar ni tocar Discord/voz.
- `core\autoverificacion.py` (nuevo) se engancha en el único punto de ejecución
  (`core\orchestrator.py`, justo tras `self.ejecutor(...)`):
  - extrae rutas de campos conocidos (`ruta_archivo`, `destino`, …) y de frases
    como «Guardado en: …» y comprueba que existan y no estén vacías;
  - valida flags (`status`, `ok`, `guardado`) y, si `visor_abierto` es cierto,
    exige constancia de la ventana nativa (hasta 2 s);
  - si algo falla, diagnostica con el error de la skill, últimas líneas de
    `servidor.err.log` y entradas de auditoría, y deduce una causa heurística
    (dependencia, permisos, ruta, Qt, servicio local, espacio);
  - repara solo acciones idempotentes/seguras (`REPARABLES`): normaliza rutas,
    revalida parámetros y repite la acción **una sola vez**; para el visor
    reenvía la petición por `core\visor_solicitud.py` sin regenerar la malla.
    Nunca reintenta N3, terminal, instalaciones, skills dinámicas ni voz.
- Si no puede reparar, el mensaje al usuario es «Algo salió mal: … + causa +
  No pude arreglarlo automáticamente». Si repara, lo dice. `Resultado` incluye
  `verificacion` con hallazgos, diagnóstico, reparación y reintentos.
- `core\visor_solicitud.py`: nueva constancia atómica
  (`visor_ultimo.json`, override `ATENEA_VISOR_APERTURA`) que escribe la GUI en
  `mostrar_modelo_en_visor()`. Es la prueba entre procesos de que el visor se
  abrió de verdad.
- `api\local_server.py`: `GET /autoverificacion/estado` expone los últimos
  informes (con token local) para inspección.
- `tests\test_autoverificacion.py`: 10 regresiones (artefacto presente, ausente,
  vacío, reintento exitoso vía orquestador, acciones no reparables, reparación
  del visor por relevo, mensaje honesto, sin artefactos, diagnóstico de
  dependencia e informes inspeccionables).
- `tests\conftest.py`: cierre de ventanas/timers de Qt al terminar la sesión;
  estabiliza el `EXIT=-1073740791` intermitente al apagar PySide6 en Windows.
- Suite completa en verde en ejecuciones repetidas; manifiesto regenerado.

### 9.45 Los saludos no promocionan skills (TripoSR «de la nada»)

- Israel reportó que al decir «hola» (el STT transcribió «Hola, Tania.») Atenea
  soltó sin que se lo pidiera una explicación de TripoSR: «está instalado y listo
  para usarse… puedo ayudarte a generar modelos al instante».
- Causa raíz: `core\prompt_rapido.py` inyectaba
  `obtener_resumen_skills_para_prompt()` en **toda** conversación y añadía la
  regla «explica para qué sirven… y destaca que están listas». Como «Hola,
  Tania.» no encajaba en el detector de charla breve, caía en el prompt general
  con ese resumen (donde TripoSR aparece descrito como *state-of-the-art
  fast feedforward 3D reconstruction*) y el modelo seguía la instrucción.
- Cambios:
  - `pregunta_por_capacidades()` (nuevo): el resumen de skills y la regla de
    «reconócelas como tuyas» solo se envían si el mensaje pide hablar de
    skills/habilidades/capacidades/herramientas. Si no, el prompt lleva
    «INICIATIVA CONSERVADORA: no menciones skills, modelos ni herramientas…».
    Cuando sí pregunta, se añade «Responde SOLAMENTE lo que preguntó, sin
    catálogos ni otras skills».
  - `es_saludo_corto()` (nuevo): detecta saludos con o sin nombre («hola», «Hola,
    Tania.», «buenas noches, Atenea»), sin verbos de acción. Se usa en
    `es_charla_rapida()` y `es_conversacion_segura()` para no clasificarlos con
    el LLM ni abrir la puerta a respuestas de catálogo.
  - En `mensajes_charla_rapida()` y `mensajes_conversacion_compacta()`, un
    saludo **no arrastra** historial ni `conversacion_actual`: antes las dos
    menciones previas de TripoSR volvían a entrar por la ventana. El saludo se
    responde con el system breve y el turno actual.
  - `sistema_charla_rapida()` lleva también la regla corta «No ofrezcas skills
    si no te las preguntan» (sin romper el límite de 2000 caracteres del test).
- `tests\test_respuesta_rapida.py`: 5 regresiones nuevas (saludos sin skills,
  pregunta explícita sí recibe resumen, prompt de la ruta rápida, aislamiento
  del historial y system prompt del orquestador sin TripoSR). Suite completa en
  verde en tres corridas seguidas; manifiesto regenerado.

### 9.46 El overlay ya no se congela con voz activa

- Israel reportó que el overlay se congelaba. Evidencia en vivo: PID del overlay
  con `Responding=False`, CPU plana y título `Atenea Desktop Overlay` (ruta
  Tkinter, no Qt); la API respondía `/salud` y había un solo `llama-server`.
- Causa: el hilo `_bucle_polling` consulta `/voz/overlay` cada 0,8 s y, cuando
  `voz_activa` era true, llamaba a `overlay.activar_voz(True, ...)` desde ese
  hilo. En la ruta Tkinter esa función hacía `_status_dot.config(...)` directo;
  Tkinter no es thread-safe y se bloqueaba. También podían llegar llamadas de
  los hilos de TTS, PTT y transcripción.
- Cambio en `app\voz\overlay_local.py`: `activar_voz()` detecta
  `threading.current_thread() is not self._ui_thread` y encola la llamada con
  `self._root.after(0, ...)`. En el hilo de la UI aplica el estado al widget Tk
  o, si es la ruta Qt, sincroniza dock y esfera en el mismo hilo.
- `tests\test_overlay_hilo_ui.py`: 3 regresiones (marshaling desde hilo de
  sondeo, inmediatez en el hilo de UI y hilo real sin excepciones). Suite
  completa en verde; manifiesto regenerado.
- Nota operativa: el proceso ya colgado no se recupera con el parche; hay que
  cerrar desde la bandeja → Salir y relanzar con `scripts\iniciar_atenea.ps1`.

### 9.47 La skill 3D prometida también se autorepara

- Israel puso a prueba «Usando la skill de modelado 3D quiero que transformes
  la imagen en un modelo» con imagen adjunta. Atenea describió la imagen y
  prometió ejecutar `run.py` con rutas de Linux inventadas, pero no despachó
  ninguna acción: en la bitácora quedó como `conversacion`, no apareció GLB
  nuevo y `/autoverificacion/estado` estaba vacío.
- La autoverificación anterior solo revisaba **acciones ejecutadas**; aquí no
  hubo acción que verificar, así que no podía reparar nada. El clasificador por
  reglas y `core\skill_router.py` no reconocían «transformes la imagen en un
  modelo» (sin `3D` pegado a `modelo`).
- `core\autoverificacion.py`: nueva `reparar_intencion_sin_accion()` para el
  caso «prometió pero no despachó». Solo actúa con imagen adjunta, intención
  3D/skill y verbo de acción; ignora preguntas sobre la skill y peticiones de
  explicación. Registra un informe `accion_no_despachada` visible en
  `/autoverificacion/estado` y devuelve `generar_modelo_3d` con la imagen.
- `api\local_server.py`: antes de contestar con charla, si no hubo orden, no es
  chat de seguidores y hay imagen, intenta esa reparación en ejecución. No
  edita código, no reinicia, no toca voz/Discord ni sale a internet.
- `brain\rules.py` y `core\skill_router.py`: expresiones regulares ampliadas
  para esa frase y variantes («usa tu skill de modelado…», «pon esta imagen en
  un modelado 3D»).
- `tests\test_autoverificacion.py` y `tests\test_modelo_3d.py`: 5 regresiones
  (reenrutamiento con informe, no reparar preguntas, no reparar sin imagen ni
  intención, frases del test en vivo detectadas por reglas y router). Suite
  completa en verde; manifiesto regenerado.

### 9.48 Lo que Atenea habla para pedir confirmación también se ve en el chat

- Israel reportó que Atenea hablaba pero el mensaje no aparecía en el chat. En
  la bitácora las peticiones de skill N1 (`19:56` y `20:23` UTC) quedaron como
  `pendiente_confirmacion`: Atenea decía «¿Confirmas…?» por TTS, pero el
  servidor devolvía ese texto solo en `mensaje` y nunca llamaba a
  `chats.agregar_mensaje`. La UI no tenía nada que sincronizar.
- `api\local_server.py`: la rama `pendiente_confirmacion` ahora guarda el
  mensaje como asistente con meta `accion`, `decision`, `nivel` y pasos, y
  devuelve `chat_id` y `mensaje_id`. La VistaChat ya recargaba el chat en esa
  decisión, así que la burbuja aparece sin tocar la UI ni la voz.
- `tests\test_panel_web.py`: regresión que comprueba que la confirmación
  hablada queda en `/chats/{id}` con el mismo texto devuelto al cliente.

### 9.49 Desbloqueo agéntico: `/chat` ya puede usar herramientas locales

- Israel preguntó qué limitaba a Qwen 3.6. Conclusión: **no son los pesos**.
  `/chat` (overlay y chat nativo) pasaba por `interpretar()` → conversación con
  un catálogo escrito a mano que no incluye `leer_codigo_app`,
  `proponer_autorreparacion` ni `ejecutar_skill`. Esas herramientas solo vivían
  en `core\tool_registry.py`, que únicamente consumía `/agente/ejecutar` — y
  ninguna UI llama ese endpoint. Por eso contestaba «pégame el código».
- `core\intencion_agente.py` (nuevo): detector determinista, sin LLM ni efectos
  secundarios, de pedidos de análisis de código / autorreparación / skills.
  Excluye saludos, multimedia, chat de seguidores, correcciones y consultas de
  pantalla. Aporta `ruta_sugerida()` como pista de lectura y `es_evasiva()`.
- `core\orchestrator.py`: en `ejecutar_agente()`, si el modelo contesta prosa en
  vez de JSON ante un pedido de diagnóstico, se fuerza **un** paso
  `leer_codigo_app` en vez de devolver la evasiva como respuesta final. Si tras
  leer código vuelve a evadir, se sustituye por un resumen de la evidencia leída.
  Nunca se ejecuta autorreparación sin el permiso explícito de siempre.
- `api\local_server.py`: antes de la rama conversacional, `/chat` desvía esas
  intenciones a `orch.ejecutar_agente()` con `max_pasos=4` y **sin confirmador**,
  de modo que una acción N3 queda en `pendiente_confirmacion` y no se ejecuta.
  La respuesta lleva meta `agente` con estado y pasos para la UI/bitácora.
- `tests\test_desbloqueo_agente_chat.py` (nuevo): 3 regresiones (detector vs.
  charla/multimedia, fuerza de lectura ante prosa, desvío real desde `/chat`
  con falso agente). Suite completa en verde; manifiesto regenerado.
- **Pendiente de Israel**: reiniciar desde bandeja (`Salir` +
  `scripts\iniciar_atenea.ps1`) para cargar este cambio. No se reinició ni se
  tocó voz/Discord. El fix de volumen en vivo y el de latencia XTTS siguen sin
  aplicar, a la espera de decisión.

### 9.50 Catálogo vivo condicional y coste de prefill por perfiles

- Israel preguntó si esto iba a alentar los perfiles juego/trabajo/máxima
  capacidad. Se midió antes de commitear: el catálogo dinámico completo son
  2.603 caracteres (~650 tokens); en el perfil juego (prefill ~168 t/s) habrían
  sido ~3,9 s por clasificación. **No se paga en el chat normal.**
- `brain\qwen.py`: se descubrió que `_CATALOGO` era código muerto — `_SISTEMA`
  no tenía el placeholder `{catalogo}` y `.format()` no lo insertaba. Nueva
  `catalogo_adicional(texto)`: genera el delta desde `core.tool_registry` solo
  si `core.intencion_agente.requiere_agente(texto)` es verdadero, y lo cachea
  60 s para no releer el manifest de skills en cada petición. `_pedir()` se lo
  añade al system ya formateado. Clasificación normal: 10.570 chars (sin
  cambios); diagnóstico: 13.714 chars, y ese caso ya no pasa por clasificación
  en `/chat`.
- `brain\conversacion\llm_local.py`: la REGLA DE ORO seguía acompañada de «No
  toques archivos internos…», contradicción directa. Se sustituye por la ruta
  real: inspección solo en lectura con `leer_codigo_app`, propuesta con
  `proponer_autorreparacion`, ejecución solo con permiso explícito; se conserva
  la prohibición de leer tokens/configuración sensible.
- `core\prompt_rapido.py`: el aviso de diagnóstico entra en el prompt compacto
  solo si el mensaje tiene intención de diagnóstico. Compacto normal: 2.168
  chars; con diagnóstico: 2.459 (límite del test: 3.000).
- `api\local_server.py`: cuando `usar_agente` es verdadero se omite
  `orch.preparar_texto()`; antes el diagnóstico pagaba una clasificación LLM y
  luego el bucle agéntico. Ahora hay una sola pasada con herramientas.
- `tests\test_catalogo_y_prompts_desbloqueo.py` (nuevo, 5 regresiones) y una
  regresión adicional en `tests\test_desbloqueo_agente_chat.py` que exige cero
  clasificaciones extra. Suite completa en verde; manifiesto regenerado.
- Sin reinicio, sin cambios en voz/Discord. `config\settings.toml` sigue fuera
  de los commits por ser cambio local de Israel.

### 9.51 El perfil elegido en Configuraciones se aplica y se ve en el overlay

- Israel pidió que un cambio de perfil desde configuraciones se aplique de verdad
  y que el overlay muestre solo el nombre, sin emojis. Causa raíz: los presets
  del panel (`RAM 64GB + Juegos`, `Ultra Mínima VRAM`, `Razonamiento Máximo`)
  solo rellenaban números; `core.perfiles_qwen` nunca se enteraba y la etiqueta
  seguía con el perfil anterior. Además los emojis se insertaban en dos capas.
- `core\perfiles_qwen.py`: registro canónico `PERFILES_VISIBLES` (nombre visible
  -> motor trabajo/juego), `nombre_visible()` y `sincronizar()`. Este último
  **no reinicia** el motor: los números ya los guardó el panel y él mismo
  reinició con `settings.toml`; llamar a `aplicar()` habría sobrescrito la
  elección del usuario con los overrides fijos. `iniciar()` respeta el perfil
  persistido en vez de forzar `TRABAJO`.
- `core\config_panel.py`: nueva clave `perfil` validada contra ese registro.
- `api\local_server.py`: `/configuracion/cerebro` persiste y sincroniza el
  nombre y lo devuelve en `perfil` / `perfil_nombre`; `/voz/overlay`,
  `/estado/modelo` y `/chat` exponen `perfil_nombre`. No hay reinicio doble:
  `perfil` no está en `_CLAVES_SERVIDOR_LLAMA`.
- Panel Qt y panel web: el nombre del preset viaja en el POST. Overlay y dock
  muestran únicamente el nombre (`RAM 64GB + Juegos`, etc.); se eliminaron los
  emojis de `overlay_local._texto_perfil()` y de `overlay_dock.set_perfil()`.
- Tests nuevos: `tests\test_perfil_configuracion_aplicado.py` (4). Actualizados
  `test_perfiles_qwen.py` y `test_modo_juego.py` a etiquetas sin adornos.

### 9.52 Registro de cierre e aviso de cierre inesperado al reiniciar

- Israel pidió que cada cierre deje registro de lo que falló y que al volver a
  iniciar Atenea diga que notó un cierre inesperado y puede proponer reparación.
  No existía ningún flag persistente: `salir_app()` termina con `os._exit(0)`
  (sin `atexit`) y la autoverificación solo vivía en memoria.
- `core\cierre_estado.py` (nuevo, 100 % local): `cierre_estado.json` guarda
  `running`/`clean` con PID y `cierre_aviso.json` guarda el mensaje pendiente.
  Dos archivos separados para que el arranque del API no borre un aviso antes de
  que la GUI termine de iniciar. Escrituras atómicas, fallos redactados con
  `memory.bitacora.redactar`, máximo 6 entradas y lectura de las últimas líneas
  con error de `atenea-debug.log` / `servidor.err.log`. Si el PID sigue vivo no
  hay aviso: cerrar con X minimiza a bandeja y no cuenta como cierre.
- `app\desktop_app.py`: `marcar_inicio()` justo tras tener API, y
  `marcar_limpio()` al entrar en `salir_app()` y al terminar el `mainloop`, antes
  de cualquier `os._exit(0)`.
- `api\local_server.py`: el `startup` convierte la marca `running` huérfana en
  aviso; `GET /cierre/estado` lo consulta sin consumir; el primer `/chat` lo
  publica **una sola vez** como mensaje assistant (`meta.cierre`) con el texto
  «Noté un cierre inesperado… ¿Quieres que lo revise?». Un «sí, revísalo»
  inmediato entra al agente, que propone un plan en Modo Seguro; **nunca** se
  ejecuta `ejecutar_autorreparacion` sin permiso explícito, no se edita código
  en caliente, no se reinicia nada y el aviso no se habla por TTS ni se envía a
  Discord.
- Tests nuevos: `tests\test_cierre_inesperado.py` (7): cierre limpio, PID vivo,
  fallos redactados, aviso consumido una vez, anuncio en chat, confirmación
  agéntica y endpoint tras consumir. Suite completa en verde.
- Sin reinicio en esta sesión, sin tocar voz/Discord en vivo y sin push/merge/tag.
  `config\settings.toml` continúa fuera de los commits.
