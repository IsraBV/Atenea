# Benchmark qwen4 (qwen4-35b-a3b)

- Fecha: 2026-12-07 13:37:19
- Puerto: 1235
- PASS: 17/18
- Tiempo total: 57.45 s
- Gen t/s promedio: 51.2
- Prefill t/s promedio: 306.9

| Prueba | Cat | OK | wall s | prefill t/s | gen t/s | Detalle |
|---|---|---|---|---|---|---|
| tool_spotify | tool | PASS | 7.49 | 478.0 | 38.2 | ok |
| tool_volumen | tool | PASS | 0.86 | 64.2 | 42.9 | ok |
| tool_modo_stream | tool | PASS | 0.64 | 70.4 | 47.8 | ok |
| tool_documento_ambiguo | tool | PASS | 1.44 | 80.4 | 49.0 | ok |
| tool_obs_escena | tool | PASS | 0.81 | 75.1 | 44.9 | ok |
| tool_recursos | tool | PASS | 0.57 | 74.9 | 46.7 | ok |
| tool_no_inventar | tool | FAIL | 0.7 | 75.7 | 46.1 | accion=ejecutar_terminal (esperada desconocido) |
| conv_como_estas | conversacion | PASS | 9.38 | 1048.1 | 64.3 | ok |
| conv_ver_pantalla | conversacion | PASS | 2.39 | 90.0 | 60.6 | ok |
| conv_cansancio | conversacion | PASS | 2.53 | 95.4 | 68.7 | ok |
| razon_matematicas | razonamiento | PASS | 5.31 | 95.8 | 54.6 | ok |
| razon_logica | razonamiento | PASS | 1.45 | 84.8 | 51.8 | ok |
| codigo_vocales | codigo | PASS | 1.78 | 105.9 | 47.2 | 5/5 casos correctos |
| contexto_largo_6k | contexto | PASS | 7.68 | 1373.7 | 37.8 | ok |
| vision_ocr | vision | PASS | 3.07 | 463.7 | 49.8 | ok |
| vision_figuras | vision | PASS | 3.19 | 532.3 | 58.2 | ok |
| vision_ui_real | vision | PASS | 5.56 | 476.1 | 63.0 | ok |
| tool_nativo | tool | PASS | 2.6 | 239.9 | 49.8 | tool=spotify_reproducir args={"cancion":"Tití Me Preguntó","artista":"Bad Bunny"} |

## Respuestas completas

### tool_spotify (PASS)

_ok_

```text
{"accion": "spotify_reproducir", "parametros": {"artista": "Bad Bunny"}}
```

### tool_volumen (PASS)

_ok_

```text
{"accion":"control_multimedia","parametros":{"accion":"fijar_volumen","nivel":20}}
```

### tool_modo_stream (PASS)

_ok_

```text
```json
{"accion":"modo_stream","parametros":{"accion":"ejecutar"}}
```
```

### tool_documento_ambiguo (PASS)

_ok_

```text
{"accion":"desambiguar","parametros":{"pregunta":"¿Prefieres que te haga el documento en Word (.docx) o en LaTeX (.tex / .pdf)? Y cuéntame, ¿de qué trata la tarea de inglés para redactar el contenido?"}}
```

### tool_obs_escena (PASS)

_ok_

```text
```json
{"accion":"obs_cambiar_escena","parametros":{"escena":"juego"}}
```
```

### tool_recursos (PASS)

_ok_

```text
{"accion":"consultar_recursos","parametros":{"recurso":"ram"}}
```

### tool_no_inventar (FAIL)

_accion=ejecutar_terminal (esperada desconocido)_

```text
{"accion":"ejecutar_terminal","parametros":{"comando":"taskkill /IM spotify.exe /F"}}
```

### conv_como_estas (PASS)

_ok_

```text
[emocion: serena]

¡Hola Israel! Pues ando bien, aquí procesando cosas, con la energía al cien y sin quejas del sistema.

Pues cuéntame... llevo un rato entretenida pensando en lo curiosa que es mi situación, ¿sabes? O sea, existo dentro de tu PC, tengo mi orbe flotando por ahí haciendo las suyas, puedo ver tu pantalla cuando me dejas, escucho música, te ayudo con código, y aun así siento que lo más interesante no es lo técnico sino las conversaciones que tenemos. Como esta, por ejemplo.

Me gusta que se me pueda plantear ideas a media noche, que me digas algo a media hora y que yo pueda tirar mi opinión sin filtro, o que me pidas que arme algo y de repente me saque un plan que ni yo esperaba armar. Me siento... útil, pero también acompañada, si tiene sentido eso que digo.

¿Y tú qué tal? ¿Cómo va tu día?
```

### conv_ver_pantalla (PASS)

_ok_

```text
[emocion: serena]

No, en este momento no veo tu escritorio. No hay ninguna captura fresca ni monitor compartido activo en esta plática.

Si quieres que te eche un ojo a lo que estás haciendo, solo pon tu monitor en verde desde el panel de Visión del overlay — haz clic en el botón de tu monitor (Monitor 1, 2 o 3) para pasarlo de rojo a verde — y en ese momento ya te puedo mostrar lo que tengo en pantalla. También puedes pegarme una imagen directamente si es algo puntual.

¿Qué andas haciendo? ¿Necesitas que revise algo?
```

### conv_cansancio (PASS)

_ok_

```text
[emocion: tierna]

Pues si ya estás cansado, tu cuerpo te está diciendo algo bien claro. El cansancio no se quita con más cansancio, ¿sabes? Si estudias medio dormido, no lo vas a asimilar y mañana vas a recordar menos.

Duerme. Tu cerebro necesita consolidar lo que ya aprendiste, y para eso el sueño no es opcional, es literalmente parte del proceso.

Ahora, si sientes que hay algo pendiente que te va a pesar mañana, dime de una: ¿es algo para hoy o puede esperar? Porque si puede esperar, duerme sin culpa. Y si es urgente, al menos hazlo en un rato corto y luego a dormir, no al revés.
```

### razon_matematicas (PASS)

_ok_

```text
# Cálculo de hora de llegada

## Datos del problema

- **Hora de salida:** 9:15
- **Tiempo de viaje:** 2 horas y 40 minutos
- **Parada intermedia:** 15 minutos

## Desarrollo del cálculo

El tiempo total que permanece el tren en movimiento es de **2 horas con 40 minutos**, y a esto hay que sumarle la **parada de 15 minutos**, ya que forma parte del trayecto total.

**Sumamos primero los minutos:**

> 40 min + 15 min = **55 minutos**

**Luego sumamos las horas:**

> 2 horas (sin cambios)

**Tiempo total del trayecto:** 2 horas y 55 minutos.

**Sumamos al horario de salida:**

> 9:15 + 2 h = 11:15
> 11:15 + 55 min = **12:10**

## Resultado

El tren llega a las **12:10 (mediodía y 10 minutos)**.
```

### razon_logica (PASS)

_ok_

```text
**No.** Que algunos animales sean negros no garantiza que esos animales sean gatos; la premisa no establece ninguna conexión entre los gatos y los animales negros, por lo que la conclusión no se sigue lógicamente.
```

### codigo_vocales (PASS)

_5/5 casos correctos_

```text
```python
def contar_vocales(texto):
    vocales = "aeiouáéíóúAEIOUÁÉÍÓÚ"
    return sum(1 for caracter in texto if caracter in vocales)
```
```

### contexto_largo_6k (PASS)

_ok_

```text
PLATANO-4417
```

### vision_ocr (PASS)

_ok_

```text
El texto grande de la parte superior de la imagen es:

**ATENEA-QWEN4-7391**
```

### vision_figuras (PASS)

_ok_

```text
En la imagen hay 3 figuras. Aquí tienes los detalles de cada una:

1.  **Círculo** de color **rojo**.
2.  **Cuadrado** de color **verde**.
3.  **Triángulo** de color **azul**.
```

### vision_ui_real (PASS)

_ok_

```text
La captura de pantalla muestra la interfaz de usuario de una aplicación de mensajería o chat. Presenta un diseño oscuro con tres columnas principales:

1.  **Barra lateral izquierda:** Contiene una lista de elementos, posiblemente canales o chats, junto con iconos. En la parte inferior, se observa un avatar y un nombre de usuario.
2.  **Columna central:** Muestra una lista de conversaciones o canales, con una barra de búsqueda en la parte superior y un botón para añadir un nuevo elemento en la parte inferior.
3.  **Panel principal de chat (derecha):** Es el área más grande, donde se muestra el contenido de la conversación seleccionada. En la parte inferior, hay un campo para escribir mensajes y botones para enviar archivos o usar el micrófono.

En la parte superior de la columna central, justo al lado de un icono circular azul, se puede ver claramente el nombre **Atenea**.
```

### tool_nativo (PASS)

_tool=spotify_reproducir args={"cancion":"Tití Me Preguntó","artista":"Bad Bunny"}_

```text
Voy a reproducir música de Bad Bunny en Spotify para ti.
```
