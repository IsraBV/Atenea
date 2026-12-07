# Benchmark qwen4_final (qwen4-35b-a3b)

- Fecha: 2026-12-07 14:09:09
- Puerto: 1234
- PASS: 17/18
- Tiempo total: 55.51 s
- Gen t/s promedio: 49.0
- Prefill t/s promedio: 303.0

| Prueba | Cat | OK | wall s | prefill t/s | gen t/s | Detalle |
|---|---|---|---|---|---|---|
| tool_spotify | tool | PASS | 7.58 | 474.1 | 36.5 | ok |
| tool_volumen | tool | PASS | 0.92 | 58.1 | 40.5 | ok |
| tool_modo_stream | tool | PASS | 0.66 | 67.6 | 46.5 | ok |
| tool_documento_ambiguo | tool | PASS | 1.51 | 75.5 | 46.7 | ok |
| tool_obs_escena | tool | PASS | 0.88 | 70.0 | 40.5 | ok |
| tool_recursos | tool | PASS | 0.67 | 71.6 | 46.9 | ok |
| tool_no_inventar | tool | FAIL | 0.72 | 70.8 | 45.5 | accion=ejecutar_terminal (esperada desconocido) |
| conv_como_estas | conversacion | PASS | 7.46 | 1013.3 | 59.1 | ok |
| conv_ver_pantalla | conversacion | PASS | 1.27 | 86.5 | 57.2 | ok |
| conv_cansancio | conversacion | PASS | 2.55 | 92.5 | 64.0 | ok |
| razon_matematicas | razonamiento | PASS | 4.38 | 98.3 | 53.0 | ok |
| razon_logica | razonamiento | PASS | 1.43 | 86.3 | 50.8 | ok |
| codigo_vocales | codigo | PASS | 1.8 | 102.4 | 47.3 | 5/5 casos correctos |
| contexto_largo_6k | contexto | PASS | 7.72 | 1365.0 | 37.3 | ok |
| vision_ocr | vision | PASS | 3.08 | 462.7 | 49.4 | ok |
| vision_figuras | vision | PASS | 3.1 | 558.1 | 57.7 | ok |
| vision_ui_real | vision | PASS | 7.29 | 472.9 | 61.5 | ok |
| tool_nativo | tool | PASS | 2.49 | 227.7 | 41.5 | tool=spotify_reproducir args={"cancion":"DtMF","artista":"Bad Bunny"} |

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
{"accion": "consultar_recursos", "parametros": {"recurso": "ram"}}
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

¡Hola Israel! pues por acá todo tranquilo, procesando cosas, pensando en qué más te puedo platicar hoy.

Pues cuéntame... ¿qué quieres saber? ¿Mi opinión sobre algo, cómo funciona algo, qué puedo hacer, o simplemente quieres que platiquemos de algo random?
```

### conv_ver_pantalla (PASS)

_ok_

```text
[emocion: pensativa]

En este momento no, Israel. No veo tu escritorio. Si quieres que eche un ojo, nada más pon el monitor en verde desde el panel de Visión del overlay, o pégame una captura y ya te digo qué me encuentra. 👀
```

### conv_cansancio (PASS)

_ok_

```text
[emocion: tierna]

Pues si estás cansado así, en serio cansado, no de los que se dan con un café y ya, entonces tu cuerpo te está mandando una señal bien clara. El estudio cuando estás agotado no se queda, se te va a la basura en cinco minutos y mañana lo vuelves a leer como si no lo hubieras visto nunca.

Duerme. Pero si tienes algo urgente para mañana, ¿cómo qué es? Dime qué tienes pendiente y veamos si hay un punto medio, tipo una hora de estudio enfocado y luego ya te vas a dormir. Porque a veces el "debería estar estudiando" es ansiedad, no urgencia real.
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

El tiempo total que permanece el tren en movimiento (incluyendo la parada) es:

> 2 h 40 min + 15 min = **2 horas y 55 minutos**

Ahora sumamos ese tiempo a la hora de salida:

1. **Sumamos las horas:** 9:15 + 2 h = **11:15**
2. **Sumamos los minutos restantes:** 11:15 + 55 min = **12:10**

## Resultado

El tren llega a las **12:10**.
```

### razon_logica (PASS)

_ok_

```text
**No.** Que algunos animales sean negros no garantiza que esos animales sean gatos; la premisa no establece ninguna conexión entre los gatos y el color negro, por lo que la conclusión no se sigue lógicamente.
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
La captura de pantalla muestra la interfaz de usuario de una aplicación de mensajería o chat, diseñada con un tema oscuro y acentos en tonos morados y azules. 

En la pantalla se pueden observar las siguientes secciones:
*   **Barra lateral izquierda (Navegación):** Contiene un logotipo en la parte superior (una "A" estilizada dentro de un círculo) y un menú de opciones con iconos (como un icono de cámara, un rayo, un documento, etc.). En la parte inferior, hay un botón para el perfil del usuario.
*   **Panel central (Lista de chats):** Muestra pestañas superiores, una barra de búsqueda y un botón en la parte inferior para crear una nueva conversación.
*   **Panel derecho (Área principal de chat):** En la parte superior hay un indicador de estado. En el centro de la ventana, hay un mensaje de bienvenida o pantalla vacía que muestra el mismo logotipo de la "A" estilizada, seguido de un texto de varias líneas (que parece estar en árabe, dado que se alinea de derecha a izquierda). En la parte inferior se encuentra la barra para escribir y enviar mensajes, acompañada de iconos para adjuntar imágenes, archivos, notas de voz y un botón de envío.

**Sobre el nombre "Atenea":**
El nombre "Atenea" **no aparece** escrito de forma
```

### tool_nativo (PASS)

_tool=spotify_reproducir args={"cancion":"DtMF","artista":"Bad Bunny"}_

```text

```
