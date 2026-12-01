# Proyectos de código y aprendizaje técnico

## Trabajo sobre proyectos

Atenea puede indexar incrementalmente un proyecto autorizado. El índice y los
respaldos se guardan fuera del repositorio. El análisis informa archivos,
tamaño, lenguajes, runners detectados, reutilización del índice y duración del
indexado.

Los cambios de proyecto se presentan como diff antes de pedir aprobación. La
aprobación queda ligada al estado de los archivos mostrados; si un archivo
cambia mientras la confirmación está pendiente, Atenea rechaza el cambio en vez
de sobrescribirlo. Los cambios aplicados mantienen respaldos para una
reversión condicional.

La ejecución de pruebas se limita a runners reconocidos, requiere terminal
habilitado y confirmación explícita. El resultado informa runner, código de
salida, salida observada y duración. Una prueba fallida no dispara una
reparación ni una segunda ejecución sin autorización.

## Actividad verificable en el chat

El acordeón «Proceso» conserva las operaciones reportadas por las herramientas:
archivos leídos, creados, editados o revertidos; búsquedas e indexado de código;
y comandos de terminal o pruebas con su directorio y código de salida. Los
detalles no incluyen el contenido de los archivos y redactan credenciales
comunes. Solo se muestran acciones que llegaron a las herramientas integradas;
el chat no inspecciona actividad externa al proceso de Atenea.

Al confirmar una propuesta, el chat muestra el análisis y la acción mientras se
ejecutan, mantiene disponible «Detener» y guarda el resultado junto con esos
pasos en el historial. Una propuesta que espera permiso no aparece como una
acción ya ejecutada; las acciones N3 requieren una confirmación explícita.

## Aprendizaje técnico

La investigación puede guardar un borrador con al menos dos fuentes HTTPS. El
contenido no instala paquetes ni ejecuta código. Solo se vuelve reutilizable
después de asociarlo a una ejecución de pruebas exitosa en el proyecto
correspondiente; esta verificación no garantiza que la nota sea universal.

Las respuestas de modelos pueden incluir métricas disponibles del llamado,
como rendimiento de tokens. Estos datos y las métricas del índice o de pruebas
son observaciones de una ejecución, no una garantía de rendimiento futuro.

## Skills externas

La instalación comprueba el adaptador sintácticamente y registra dependencias
pendientes, pero no ejecuta automáticamente el código del repositorio ni
afirma que la skill funcione. Para probarla, el usuario debe solicitar su
ejecución y confirmar la acción; ese código corre con los permisos de Atenea,
por lo que debe tratarse como código no confiable. La inspección previa no
sustituye esa confirmación.
