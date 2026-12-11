# Atenea – cuerpo, voz y gestos para tu IA

Avatar VRM que mueve la boca con el audio de tu TTS, parpadea, respira, mira, cambia de emoción y hace **24 gestos** que
puede elegir tu LLM (Qwen) con etiquetas en el texto o que se eligen solos por palabras clave.

## Cómo correrlo
Los módulos ES y el .vrm necesitan un servidor local (no abrir `index.html` con doble clic):

    cd atenea
    python3 -m http.server 8000

Abre http://localhost:8000 (necesita internet para cargar three.js y three-vrm desde jsDelivr). Tecla **H** oculta el panel.
En el panel puedes probar cada gesto y emoción, **ensayar un texto con etiquetas sin audio**, subir un audio para el lip sync y afinar todo (cada slider tiene su ↺).

## Conectar Qwen + tu TTS (solo audio)
1. Usa `PROMPT_QWEN.md` como mensaje `system` (o `atenea.prompt()` desde la consola).
2. El LLM responde algo como `[emocion:alegre:0.6] [gesto:saludo] ¡Hola! Qué gusto verte.`
3. Tú pasas **cada frase cruda** a Atenea y le das una función que convierta el texto limpio en audio:

```js
const tts = async (limpio) => (await fetch('http://localhost:5002/tts', { method: 'POST', body: limpio })).arrayBuffer(); // ← tu TTS

// Streaming (recomendado): corta por frases, pide el audio de la siguiente mientras suena la actual
async function* tokens(mensajes) {          // ejemplo con Ollama (ajústalo a tu servidor)
  const r = await fetch('http://localhost:11434/api/chat', { method: 'POST', body: JSON.stringify({
    model: 'qwen3:4b', messages: mensajes, stream: true, think: false, options: atenea.params }) });
  const rd = r.body.getReader(), dec = new TextDecoder(); let buf = '';
  for (;;) { const { done, value } = await rd.read(); if (done) break; buf += dec.decode(value, { stream: true });
    let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (l) { const j = JSON.parse(l); if (j.message?.content) yield j.message.content; } } }
}
const mensajes = [{ role: 'system', content: atenea.prompt() }, { role: 'user', content: 'Hola' }];
atenea.think();                                   // mientras Qwen piensa
await atenea.stream(tokens(mensajes), tts);       // habla frase a frase, con gestos y emociones sincronizados
```
Sin streaming: `atenea.say('[gesto:saludo] ¡Hola!', tts)` por cada frase, o `await atenea.speak(audioListo, textoCrudo)` si ya tienes el audio.
Mientras escucha al usuario: `atenea.listen()`. Para cortarla: `atenea.stop()`.

**Lo que se hace por ti:** quitar etiquetas, `<think>…</think>`, emojis y markdown antes del TTS; entender variantes mal escritas
(`[Gesto: Saludar]`, `(gesto: saludo)`, `*sonríe*`, 😊, errores de tipeo); programar cada acción en el punto de la frase donde aparece
(proporcional a la duración del audio); y **mantener la emoción entre frases** (vuelve a neutral 1.2 s después de la última).

## Gestos automáticos
Si el modelo no pone gestos, Atenea elige uno por palabras clave (hola → saludo, "no sé" → encoger hombros, "jajaja" → reír…) con
probabilidad (*Gestos automáticos: probabilidad*, por defecto 0.8) y una pausa mínima (3.5 s) entre gestos; un mismo gesto no se repite en 10 s.
Ponla en 0 para que solo gesticule cuando el modelo lo pide.

## Gestos (24)
Todos se pueden usar del lado izquierdo con el sufijo `_izq` (`[gesto:saludo:izq]`, `atenea.gesture('saludo_izq')`). Si dos gestos usan el mismo brazo, el anterior cede con un fundido de 0.25 s.

| Gesto | Qué hace | Brazos | Dura | Cuándo usarlo |
|---|---|---|---|---|
| `saludo` | Saludo con la mano derecha | der. | 3.4 s | hola, buenas, hey, qué tal, bienvenido |
| `despedida` | Despedida con la mano, más lenta y con la cabeza ladeada | der. | 3.8 s | adiós, hasta luego, nos vemos, chao, cuídate |
| `asentir` | Asentir con la cabeza (dos veces) | — | 1.1 s | sí, claro, por supuesto, exacto, de acuerdo |
| `negar` | Negar con la cabeza | — | 1.3 s | no, nunca, para nada, de ninguna manera |
| `curiosa` | Cabeza ladeada, curiosidad | — | 2.2 s | ¿en serio?, ¿ah sí?, preguntas, curiosidad |
| `reverencia` | Reverencia (agradecer, disculparse, presentarse) | — | 2.6 s | gracias, perdón, disculpa, mucho gusto, encantada |
| `suspiro` | Suspiro (cansancio, tristeza, resignación) | — | 3.0 s | ay, uf, qué pena, lástima, cansada |
| `reir` | Reír de buena gana (sacude hombros y torso) | — | 2.6 s | jaja, jeje, qué risa, gracioso |
| `encoger` | Encogerse de hombros con las palmas hacia arriba | der.+izq. | 2.4 s | no sé, quizá, tal vez, ni idea, qué más da |
| `pensar` | Mano en la barbilla, mirando a un lado | der. | 4.2 s | hmm, déjame pensar, veamos, a ver |
| `senalar_tu` | Señalar al usuario con el índice | der. | 2.2 s | tú, usted, tú puedes, te lo digo a ti |
| `senalar_lado` | Señalar hacia un lado | der. | 2.6 s | allá, ahí, mira eso, por allá, a la derecha |
| `enfasis` | Golpe de mano para enfatizar una idea | der. | 1.6 s | importante, ojo, fíjate, muy importante, ¡atención! |
| `mano_pecho` | Mano en el pecho (sinceridad, gratitud, "yo") | der. | 3.4 s | de corazón, te lo agradezco, yo siento, sinceramente |
| `risita` | Risita tímida tapándose la boca | der. | 2.2 s | ji ji, qué vergüenza, me da pena, ay qué lindo |
| `animo` | Puño arriba para animar | der. | 2.3 s | tú puedes, ánimo, vamos, lo lograrás, ¡a por ello! |
| `facepalm` | Mano en la frente (vergüenza ajena, "ay no") | der. | 3.4 s | ay no, qué desastre, lo olvidé, qué tonto |
| `shh` | Dedo en los labios (secreto, silencio) | der. | 2.6 s | shh, es un secreto, silencio, entre nosotros |
| `asi_asi` | Mano que se balancea ("más o menos") | der. | 2.6 s | más o menos, así así, regular, depende |
| `explicar` | Explicar con ambas manos abiertas | der.+izq. | 3.6 s | porque, es decir, o sea, déjame explicarte, imagina |
| `aplaudir` | Aplaudir (4 palmadas) | der.+izq. | 2.7 s | felicidades, bravo, qué bien, genial, lo lograste |
| `cadera` | Manos en la cadera (seguridad, orgullo) | der.+izq. | 4.0 s | yo puedo, tranquila, déjamelo a mí, soy la mejor |
| `sorpresa` | Sorpresa: manos arriba y un paso atrás | der.+izq. | 2.6 s | ¡wow!, ¿en serio?, no puede ser, increíble |
| `bienvenida` | Brazos abiertos (bienvenida, "mira esto") | der.+izq. | 3.2 s | bienvenido, pasa, adelante, mira lo que tengo |

## Emociones (25)
`[emocion:NOMBRE]` o `[emocion:NOMBRE:0.6]` (intensidad). Algunas inclinan la cabeza o bajan la mirada solas; `guino` dura 0.8 s y vuelve a neutral.

| Etiqueta | Cuándo |
|---|---|
| `neutral` | normal |
| `sonrisa` | sonrisa amable suave |
| `alegre` | contenta, buenas noticias |
| `risa` | ríe a carcajadas |
| `emocionada` | mucha emoción |
| `orgullosa` | orgullo, seguridad |
| `timida` | vergüenza, timidez |
| `enamorada` | ternura, cariño |
| `relajada` | calma |
| `picara` | pícara, traviesa |
| `triste` | tristeza |
| `preocupada` | preocupación |
| `asustada` | miedo |
| `cansada` | cansancio |
| `aburrida` | aburrimiento |
| `enojada` | enojo |
| `molesta` | fastidio leve |
| `decidida` | determinación |
| `asco` | asco |
| `concentrada` | concentración seria |
| `sorpresa` | sorpresa |
| `duda` | duda, pregunta |
| `confundida` | confusión |
| `pensando` | pensando |
| `guino` | guiño |

## Cómo se hicieron los gestos
Cada pose de brazo se **resolvió con cinemática inversa contra la malla real de Atenea** (la mano llega a su sitio —barbilla, pecho, cadera, frente, labios—
sin atravesar la chaqueta), y cada animación se revisó cuadro por cuadro: ningún trayecto penetra el cuerpo más que un brazo colgando,
todas empiezan y terminan exactamente en reposo, y la interpolación es monotónica (sin rebotes). Los datos están en `src/gestures_data.js`;
las herramientas para crear más, en `tools/` (ver `tools/README_TOOLS.md`).

## Archivos
- `model/Atenea_v2_4.vrm` – hueso `jaw`, twist de antebrazos, 40 expresiones extra, cejas que no se hunden.
- `src/avatar.js` carga, bucle y API `window.atenea` · `src/director.js` línea de tiempo texto→acciones · `src/text.js` lector de etiquetas, emojis, `<think>`, gestos automáticos, cortador de frases
- `src/gestures.js` motor de gestos (capas, espejo, fundidos) · `src/gestures_data.js` poses y animaciones · `src/face.js` emociones, parpadeo · `src/lipsync.js` boca desde audio
- `src/procedural.js` postura, respiración, mirada, aplica los gestos · `src/qwen.js` prompt · `src/vocab.js` alias · `src/states.js` · `src/debug.js` panel

## Afinar y problemas comunes
- **Boca:** *Mandíbula: apertura* (cuánto baja el mentón), *Boca: apertura máx.* (visemas) y *Consonantes (labios)*. Si abre doble, baja alguno.
- **Un gesto se ve exagerado o corto:** dime cuál y desde qué ángulo; se ajusta su pose en `tools/poses.py`.
- **El modelo inventa gestos:** se ignoran sin leerlos en voz alta; mira la consola (`[gestures] gesto desconocido`).
- **No suena nada:** el navegador exige un clic en la página antes de reproducir audio.
