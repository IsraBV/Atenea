# Atenea – base (fases 1 a 3)

Idle, respiración, parpadeo, lip sync desde audio, emociones y mirada. Sin animaciones externas: todo es procedural.

## Cómo correrlo
Los módulos ES y la carga del .vrm necesitan un servidor local (no abrir index.html con doble clic).

    cd atenea
    python3 -m http.server 8000

Abre http://localhost:8000 (necesita internet para cargar three.js y three-vrm desde jsDelivr).
Tecla **H** oculta/muestra el panel de pruebas.

## Conectar tu TTS (solo audio)
Desde la consola o desde tu código:

    const buf = await (await fetch(urlDeTuTTS, {...})).arrayBuffer();
    await atenea.speak(buf, '[emocion:alegre:0.5] [mirada:camara] ¡Hola!');

- `speak` acepta ArrayBuffer, Blob o URL. Devuelve una promesa que se resuelve al terminar el audio.
- El navegador exige un clic previo en la página para reproducir audio.
- Mientras tu IA piensa: `atenea.think()`. Mientras escucha: `atenea.listen()`. Al terminar vuelve sola a `idle`.
- Importante: el texto que mandes al TTS debe estar SIN etiquetas. Usa `atenea.parseTags(texto).text`.

Etiquetas: `[emocion:alegre|triste|enojada|molesta|sorpresa|relajada|duda|pensando|risa|sonrisa|neutral:intensidad]` (en el panel también hay worried, focused y smirk),
`[estado:idle|escuchando|pensando|hablando]`, `[mirada:camara|lejos|divagar:segundos]`, `[gesto:...]` (fase 4).

## Afinar el lip sync
Sube un audio con "Audio" en el panel y mira la barra verde:
- La boca se mueve poco → sube **ganancia** o baja **umbral**.
- Se mueve incluso en silencios → sube **umbral**.
- Las vocales no se ven bien → mueve **sesgo (Hz)**.
Con solo audio es una aproximación (energía + espectro). Si algún día tu TTS da tiempos de fonema, se reemplaza solo `lipsync.js`.

## Afinar la postura
En Ajustes: **brazos abajo / adelante**, **codo** (más grande = brazo menos estirado), **gestos al hablar**
y **peso / contrapposto** (0 = piernas rectas y quietas). Si un brazo gira hacia adentro o los dedos
se abren en vez de cerrarse, hay que invertir un signo en `procedural.js`.

**Boca (ahora con mandíbula):**
- *Mandíbula: apertura* = cuánto baja el mentón (0.18 rad ≈ 10° al máximo). Es lo que más cambia la sensación de habla.
- *Boca: apertura máx.* = cuánto se deforman los visemas (a, e, i, o, u). Si abre doble (mandíbula + visema), baja este.
- *Consonantes (labios)* = redondeo de labios en o/u, sonrisa leve en e/i, labio inferior en f/s y labios presionados en m/b/p. En 0 se apagan.
Todo se deduce del audio (sin fonemas), así que es aproximado.

## Archivos
- `model/Atenea_v2_3.vrm` modelo con hueso `jaw`, twist de antebrazos (constraint corregida), 40 expresiones extra y mirada corregida
- `src/avatar.js` carga, bucle principal y API `window.atenea`
- `src/procedural.js` postura, respiración, micro-movimiento, mirada
- `src/face.js` emociones (recetas), parpadeo, mezcla con la boca
- `src/lipsync.js` audio → visemas
- `src/states.js` idle / listening / thinking / speaking
- `src/director.js` etiquetas del LLM → acciones
- `src/debug.js` panel de pruebas

Orden por frame: lipsync → procedural → face → vrm.update. Las versiones de three y three-vrm están fijas en index.html.
