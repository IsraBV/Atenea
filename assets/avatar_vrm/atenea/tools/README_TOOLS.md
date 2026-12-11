# Herramientas para crear gestos nuevos (opcional)

Requiere Python 3 con `numpy` y `scipy`. Todo se ejecuta desde esta carpeta.

1. `python3 body.py`   – mide el cuerpo de Atenea (esqueleto, malla, obstáculos) a partir de `../model/*.vrm` → `body.pkl`.
2. `poses.py`          – define poses de BRAZO DERECHO por objetivos ("la punta del índice en la barbilla", "la palma sobre el pecho")
                         y las resuelve con cinemática inversa evitando atravesar el cuerpo → `solved.pkl`.  (`python3 poses.py`, ~2 min)
3. `gdef.py`           – arma cada gesto como línea de tiempo: claves de brazo, cabeza, torso, hombros, oscilaciones, emoción asociada.
4. `check.py`          – recorre cada gesto a 60 fps y avisa de choques con el cuerpo, velocidades excesivas y si empieza/termina en reposo.
5. `emit.py`           – escribe `../src/gestures_data.js`, que es lo que carga la página.

Para añadir un gesto: agrega la pose en `poses.py` (si usa el brazo), define su línea de tiempo en `gdef.py` con `g('nombre', ...)`,
corre `check.py` hasta que no avise nada y luego `emit.py`. Aparece solo en el panel, en el prompt de Qwen y en los alias
(añade sinónimos en `src/vocab.js`). El brazo izquierdo se obtiene por espejo.
