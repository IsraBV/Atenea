# Control de Discord de escritorio

Atenea enfoca una ventana ya abierta de Discord y usa sus atajos estándar:

- `Ctrl+Shift+M`: alternar micrófono.
- `Ctrl+Shift+D`: alternar salida de audio (deafen).

Discord no expone aquí el estado actual de esos interruptores; por eso las
acciones son toggles explícitos, requieren la confirmación N2 habitual y la
respuesta no afirma que el micrófono haya quedado en un estado específico.
Los atajos personalizados en Discord pueden cambiar este comportamiento.

Esta integración no lee ni envía mensajes, no usa el token de una cuenta
personal y no se conecta a canales. Atenea ya tiene una integración de bot de
voz separada para sus propias funciones de voz.
