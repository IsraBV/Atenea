# Awesome GameDev Agent Skills
Basado en: `https://github.com/gamedev-skills/awesome-gamedev-agent-skills`

Habilidades y directrices de desarrollo de videojuegos para que Atenea asesore o genere código para Godot, Unity, Shaders y Matemáticas 2D/3D.

## 1. Motor Godot 4.x (GDScript & C#)
- **Árbol de Nodos y Ciclo de Vida**:
  - `_ready()`: Inicialización de nodos y enlaces tras estar en el SceneTree.
  - `_process(delta)`: Lógica dependiente de cuadros por segundo (FPS).
  - `_physics_process(delta)`: Lógica de física y movimiento a frecuencia fija (60 Hz por defecto).
- **Control de Movimiento Fluido con `CharacterBody2D / CharacterBody3D`**:
  ```gdscript
  extends CharacterBody2D

  const SPEED = 300.0
  const JUMP_VELOCITY = -400.0
  var gravity = ProjectSettings.get_setting("physics/2d/default_gravity")

  func _physics_process(delta):
      if not is_on_floor():
          velocity.y += gravity * delta
      var direction = Input.get_axis("ui_left", "ui_right")
      velocity.x = direction * SPEED if direction else move_toward(velocity.x, 0, SPEED)
      move_and_slide()
  ```

## 2. Programación de Shaders (GLSL / HLSL)
- **Efecto de Disolución (Dissolve Shader)** con textura de ruido y gradiente de borde luminoso.
- **Efecto de Pulso de Energía / Glow**:
  $$I = I_0 \cdot \left(0.5 + 0.5 \cdot \sin(\omega t)\right)$$
- **Optimización en shaders móviles**: Evitar bifurcaciones pesadas (`if/else`) en el fragment shader; usar `step()`, `clamp()`, `smoothstep()` y `mix()`.

## 3. Matemáticas para Videojuegos
- **Interpolación Esférica (Slerp) vs Lerp**:
  - Usar `lerp` para vectores de posición lineal.
  - Usar `slerp` con cuaterniones para rotaciones 3D suaves sin bloqueo de cardán (gimbal lock).
- **Detección de Colisiones**:
  - Separating Axis Theorem (SAT) para polígonos convexos.
  - Bounding Volume Hierarchy (BVH) para optimizar consultas espaciales en mundos masivos.
