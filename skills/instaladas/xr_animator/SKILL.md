# Skill: XR Animator (`ButzYung/SystemAnimatorOnline`)

- **Categoría**: `control_esfera_avatar` (Control de esfera y avatar)
- **Repositorio oficial**: https://github.com/ButzYung/SystemAnimatorOnline
- **App web oficial**: https://butzyung.github.io/SystemAnimatorOnline/

## Cuándo usar esta skill
Usa `xr_animator` cuando Israel quiera:
- Capturar movimiento de cuerpo completo, manos o expresiones faciales (52 blendshapes ARKit / Perfect Sync) desde webcam o desde un video de referencia.
- Exportar poses o animaciones en formatos **`.vrma`**, **`.bvh`** o **`.vmd`** para el avatar 3D VRM de Atenea (`Atenea_def.vrm`).
- Importar un clip de animación exportado de XR Animator a la biblioteca local del avatar (`assets/avatar_vrm/atenea/animations/`).
- Abrir o clonar localmente XR Animator (`SystemAnimatorOnline`).

## Acciones del adaptador (`adapter.py`)
- `accion="estado"`: verifica si el repositorio `SystemAnimatorOnline` está clonado localmente y lista los clips `.vrma`/`.bvh`/`.vmd` ya importados.
- `accion="abrir"`: abre XR Animator (la versión local si está clonada o la versión web oficial en navegador) para capturar poses/animaciones desde video o webcam.
- `accion="clonar"`: clona `https://github.com/ButzYung/SystemAnimatorOnline.git` (shallow `--depth 1`) dentro de `skills/instaladas/xr_animator/repo`.
- `accion="importar_animacion"`: importa un archivo `.vrma`, `.bvh` o `.vmd` a `assets/avatar_vrm/atenea/animations/` y lo registra para `control_avatar`.
- `accion="listar_animaciones"`: lista todas las animaciones listas para Atenea.
- `accion="reproducir_animacion"`: solicita al avatar reproducir una animación ya importada.
