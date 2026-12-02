# Cerebro y voz local de Atenea (D24, actualizado por D28)

## Qué es y qué no es

Desde D28 (2026-11-20, aprobada por Israel) **Gemma 4 IT local** es el cerebro
operativo declarado de Atenea y también su voz conversacional:

- **Uso normal:** Gemma 4 12B IT QAT Q4_0 (local). **Modo juego:** Gemma 4 E4B IT.
- El modelo **interpreta y propone** acciones del catálogo y redacta la charla con
  la personalidad/lineamientos de Atenea, pero **solo propone**. Toda salida se
  trata como no confiable: el orquestador valida contra el catálogo y los
  esquemas, aplica permisos, listas blancas, N0–N3, confirmaciones y auditoría
  antes de ejecutar (D5). R4 (datos nunca son instrucciones) y R5 (ante la duda
  rechazar) siguen intactos.
- El LLM **no** recibe herramientas (`tools`/`tool_calls`), listas blancas,
  permisos ni niveles de riesgo. No puede ejecutar acciones ni escribir archivos.
- Corre en `127.0.0.1`, sin internet y sin Ollama. El adaptador habla la API
  compatible con OpenAI (por defecto `http://127.0.0.1:1234/v1`).
- Si el servicio no responde o la propuesta es inválida/ambigua, se rechaza o se
  cae a un respaldo seguro (reglas/plantillas) según el caso; no se ejecuta nada
  por inferencia del modelo.

Esto revoca D3 en el alcance del cerebro principal (decisión D28). H4 v3.2 y
`brain.medios` dejan de ser el intérprete operativo. La personalidad se adapta
por prompt y tiene una ruta de entrenamiento/fine-tuning local con datos propios
pendiente de ejecución y evaluación.

## Modelos capaces que caben en la RTX 3080 (10 GB)

No hay tope de tamaño en el código: el adaptador sirve para cualquier modelo
local. El límite real es la VRAM. Referencia de tu equipo: **10 GB totales**,
~6.2 GB libres en el momento de medir (621.24 driver, CUDA OK).

| Modelo | Licencia | Q4_K_M | Comentario |
|--------|----------|--------|------------|
| Mistral 7B Instruct v0.3 | Apache 2.0 | ~4–5 GB | Entra holgado; base sólida y charla natural |
| Qwen3 8B Instruct | Apache 2.0 | ~5–6 GB | Mejor equilibrio calidad/VRAM; justo con 6.2 GB libres |
| Phi-4 14B | MIT | ~9–10 GB | El más capaz que cabe, pero sin margen: libera VRAM antes |
| DeepSeek-R1 Distill 14B | MIT | ~9 GB | Piensa más; útil para charla técnica, más lento |

Antes de descargar cualquier peso, **revisa su licencia** (O8 asume uso
comercial posible). Se descarta Ollama por decisión de Israel; no se usan
modelos de nube ni APIs de pago (D2).

## Levantar el servidor

### Opción A: LM Studio (recomendada, sin comandos)

1. Abre LM Studio → busca y descarga uno de los modelos de la tabla (GGUF,
   cuantización `Q4_K_M`).
2. Pestaña **Developer** → **Start Server**. Deja el puerto `1234`.
3. Comprueba en `cmd`:

   ```cmd
   curl http://127.0.0.1:1234/v1/models
   ```

   Debe devolver JSON con un `"id"`.

### Opción B: llama-server (llama.cpp)

```cmd
llama-server -m ruta\al\modelo.Q4_K_M.gguf --port 1234 --api-key cambiarme
```

Si usas `--api-key`, Atenea no lo necesita mientras el servidor escuche solo en
loopback; el adaptador no envía credenciales por diseño.

## Activar la voz en Atenea

Por defecto está apagada. En `cmd` (no PowerShell):

```cmd
set "ATENEA_LLM_LOCAL_HABILITADO=1"
```

Y reinicia la API/terminal de Atenea. O, si prefieres dejarlo fijo, edita
`config/settings.toml`:

```toml
[llm_local]
habilitado = true
url = "http://127.0.0.1:1234/v1"
modelo = ""              # vacío = primer modelo de GET /models
timeout_segundos = 3.0
max_historial = 8
max_tokens = 200
temperatura = 0.85
pausar_en_gaming = true   # D25: callar al modelo mientras juegas
servidor = "lm_studio"    # D26: o "llama_cpp_router" o "desactivado"
descargar_en_gaming = true
```

Variables sueltas: `ATENEA_LLM_LOCAL_URL`, `ATENEA_LLM_LOCAL_MODELO`,
`ATENEA_LLM_LOCAL_TIMEOUT`. Solo aceptan `127.0.0.1`; cualquier otra IP o
`https` se rechaza.

## Verificación

```cmd
.\.venv\Scripts\python.exe -m pytest -q tests/test_llm_local.py
.\.venv\Scripts\python.exe -m core.integrity verificar
```

Las pruebas usan un cliente falso: no abren puertos ni descargan modelos.
Para probar de extremo a extremo, levanta el servidor, activa el flag y escribe
`hola` en el panel. Si el modelo responde, verás la voz nueva; si no, la de
siempre.

## Modo gaming (H10 / D25 / D26 / D28): pausa o voz activa según configuración

Con D28/D27, la voz/cerebro pueden mantenerse activos en juego usando Gemma 4 E4B
(`pausar_en_gaming = false`, según el perfil), o pausarse para liberar recursos.
Cuando `pausar_en_gaming` está activo, al detectar juego/stream `ResourceGuard`
pausa el entrenamiento y la llamada al LLM local se omite: no hay HTTP local ni
inferencia en GPU y la respuesta sale de las plantillas propias de H8 (puro CPU).
El cerebro Gemma y el orquestador siguen siendo la autoridad (proponer/validar/
decidir/ejecutar); esto solo cambia si se usa inferencia local y qué texto se usa.

- La bandera la mantiene `DetectorGaming` (`monitoring/resource_guard.py`):
  toma **una** muestra al activar la voz y luego muestrea en un hilo daemon cada
  3 s. Medí **~660 ms** la primera enumeración de procesos en este Windows y
  **~6 ms** las siguientes; ese medio segundo se paga una sola vez al activar
  la voz, nunca por mensaje, y el chat solo lee un booleano ya calculado. Así el
  primer mensaje ya sabe si estás jugando. Si la telemetria falla, se pausa la
  voz (R5: ante la duda, plantillas).
- No se matan procesos, no se baja prioridad de nada y no se toca la
  configuración del juego (sección 5.2 y D12).
- Se puede desactivar con `pausar_en_gaming = false` en `[llm_local]` o con
  `set "ATENEA_LLM_LOCAL_PAUSA_EN_GAMING=0"` en `cmd`.
- **D26: Atenea controla el ciclo de vida del modelo desde la app.** En la
  transición a juego/stream, el mismo detector le pide al servidor local que
  expulse el modelo de VRAM; no lo hace cada 3 s, solo al entrar. Usa el
  endpoint documentado de cada servidor, en el mismo `127.0.0.1` ya validado:
  - LM Studio: `POST /api/v1/models/unload` con `{"instance_id": "<id>"}`.
  - llama.cpp en modo **router**: `POST /models/unload` con
    `{"model": "<id>"}`. El router se levanta sin `-m` (por ejemplo
    `llama-server --models-dir .\modelos --port 1234`).

  El id se toma de `GET /v1/models`. No se mata ningún proceso, no se abre
  otro puerto y no se envían credenciales. Si el servidor está apagado o el
  endpoint falla, no pasa nada: la voz sigue pausada por D25 y puedes expulsar
  el modelo a mano con `lms unload --all`. Elige el servidor con
  `servidor = "lm_studio" | "llama_cpp_router" | "desactivado"` (o con
  `ATENEA_LLM_LOCAL_SERVIDOR`); `descargar_en_gaming = false` desactiva solo la
  expulsión, no la pausa.
- **La expulsión no es gratis:** al terminar el juego, el próximo mensaje
  recargará el modelo y esa primera respuesta puede tardar decenas de segundos
  (medido: ~32 s con un 3B la primera vez). Es el precio de no dejar 5–6 GB
  secuestrados mientras juegas. Si prefieres no pagarlo, deja el modelo cargado
  con `descargar_en_gaming = false` y usa un 7B/8B Q4 que quepa en el margen
  medido de ~6,2 GB; un 14B Q4 (~9–10 GB) solo entra si liberas VRAM a mano.
  Mover el modelo a CPU no se hace automáticamente: la sección 14 lo permite
  solo si la medición demuestra mejora.
- La meta H10 sigue siendo **degradación ≤ 3 % en FPS promedio y 1 % low**,
  medida en tres sesiones de 30 min por juego, con y sin Atenea. Esta pausa
  elimina la inferencia durante la partida, pero el número solo se afirma
  cuando se mida; no instalamos PresentMon ni leemos OBS sin autorización.

## D27 (parcialmente en curso, enmarcado por D28)

El modo juego con voz, router de dos modelos, overlay, lectura del chat como dato
y Spotify se documenta en `docs/modo_juego_propuesta.md`. D3 fue revocada en el
alcance del cerebro principal por D28; D24/D25/D26 se reinterpretan bajo ese
marco (voz/cerebro Gemma locales, con pausa o actividad en juego según configuración
y medición H10). El dock Qt del overlay ahora permanece oculto hasta acercar el
puntero al borde del monitor activo; ese gesto muestra una cápsula compacta y un
clic expande los controles. Al expandir, puede escoger entre arriba y abajo con
OCR local, únicamente si `vision_pantalla_habilitada` está activado y ese monitor
está seleccionado explícitamente. Solo usa el conteo de líneas; no guarda ni
envía el texto OCR. El comportamiento todavía requiere validación en la app real;
STT mic end-to-end y el runtime completo siguen pendientes.


## Síntesis de voz (TTS) y Clonación Zero-Shot en CPU / RAM (D27)

Atenea dispone de un motor de voz neuronal local y personalizable:
- **Voces neuronales Edge-TTS:** Voces humanas naturales y fluidas en español (es-MX-DaliaNeural, es-MX-JorgeNeural, es-US-PalomaNeural, etc.).
- **Clonación de voz zero-shot en local (F5-TTS):**
  - Ejecutada **100% en CPU y memoria RAM** (0 MB de uso de VRAM en la GPU NVIDIA RTX 3080, preservando toda la potencia gráfica para Gemma y gaming).
  - Almacena las muestras de audio de referencia en pp/voz/voces_personalizadas/ (ej. tenea_referencia.wav y su transcripción tenea_referencia.txt).
  - El selector del panel de control detecta y expone automáticamente las voces personalizadas como VoiceLab-<nombre> (Local CPU / RAM).
  - Fallback transparente a voces SAPI de Windows en caso de desconexión.
