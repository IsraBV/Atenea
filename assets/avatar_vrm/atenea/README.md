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

Etiquetas: `[emocion:alegre|triste|enojada|molesta|sorpresa|relajada|duda|pensando|risa|sonrisa|neutral:intensidad]`,
`[estado:idle|escuchando|pensando|hablando]`, `[mirada:camara|lejos|divagar:segundos]`, `[gesto:...]` (fase 4).

## Afinar el lip sync
Sube un audio con "Audio" en el panel y mira la barra verde:
- La boca se mueve poco → sube **ganancia** o baja **umbral**.
- Se mueve incluso en silencios → sube **umbral**.
- Las vocales no se ven bien → mueve **sesgo (Hz)**.
Con solo audio es una aproximación (energía + espectro). Si algún día tu TTS da tiempos de fonema, se reemplaza solo `lipsync.js`.

## Si algo se ve al revés
Los ángulos de brazos/codos/dedos están en el panel (Ajustes). Si un brazo gira hacia adentro o los dedos
se abren en vez de cerrarse, avísame y se invierte el signo en `procedural.js`.

## Archivos
- `model/Atenea_v2_1.vrm` modelo con 23 expresiones extra y mirada corregida (usa ESTE, no el v2 anterior)
- `src/avatar.js` carga, bucle principal y API `window.atenea`
- `src/procedural.js` postura, respiración, micro-movimiento, mirada
- `src/face.js` emociones (recetas), parpadeo, mezcla con la boca
- `src/lipsync.js` audio → visemas
- `src/states.js` idle / listening / thinking / speaking
- `src/director.js` etiquetas del LLM → acciones
- `src/debug.js` panel de pruebas

Orden por frame: lipsync → procedural → face → vrm.update. Las versiones de three y three-vrm están fijas en index.html.
