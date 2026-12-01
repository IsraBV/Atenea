# Control de Edge y Brave

La integración de PinchTab descrita anteriormente fue una propuesta de diseño,
no una dependencia ejecutada por Atenea. El control actual usa Playwright con
los binarios instalados de Microsoft Edge o Brave.

## Perfiles y privacidad

Atenea crea perfiles persistentes propios, separados de los perfiles normales
del usuario:

- Windows: `%LOCALAPPDATA%\Atenea\browser_profiles\edge`
- Windows: `%LOCALAPPDATA%\Atenea\browser_profiles\brave`
- Otros sistemas: `$XDG_DATA_HOME/Atenea/browser_profiles/` (o
  `~/.local/share/Atenea/browser_profiles/`)

Las cookies y sesiones iniciadas desde esos perfiles persisten entre ejecuciones
de Atenea. La primera vez, el usuario debe iniciar sesión por separado. Atenea
no lee ni modifica los perfiles personales del navegador. Cerrar Atenea cierra
las ventanas controladas, pero conserva los perfiles propios.

## Acciones disponibles

- Navegar a una URL HTTP(S).
- Leer el título, la URL y hasta 4.000 caracteres del texto visible.
- Hacer clic en un botón o enlace por su nombre accesible.
- Rellenar un campo de texto o búsqueda por su nombre accesible.

La navegación y lectura son N1. Hacer clic y escribir son N2 y pasan por la
confirmación habitual del orquestador. No se admiten URLs con otros esquemas
ni credenciales embebidas.

Ejemplos:

- «Navega en Edge a `https://example.com`».
- «Lee la página actual en Brave».
- «Haz clic en el botón `Sign in` en Edge».
- «Escribe `Atenea` en el campo `Buscar` en Brave».

La interacción depende de que la página exponga roles y nombres accesibles
identificables. No se instala DOMShell, no se usa un servidor REST externo y no
se aplican técnicas para evadir controles anti-bot.

## YouTube

La skill específica de YouTube puede mostrar los primeros resultados o abrir y
reproducir el primero para una consulta explícita. Las consultas se envían a
YouTube desde el perfil aislado del navegador. Pausa, reanudación y volumen
siguen usando los controles multimedia de Windows.
