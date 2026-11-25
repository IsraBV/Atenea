"""Módulo GameDev Skills: desarrollo de videojuegos en Godot, Unity, Pygame y Game Feel (Juice).

Inspirado en gamedev-skills/awesome-gamedev-agent-skills.
"""
from __future__ import annotations

INSTRUCCIONES_GAMEDEV = """
[HABILIDAD GAMEDEV - GODOT, UNITY, PYGAME Y GAME FEEL]:
Cuando programes videojuegos, físicas, controles de personajes o mecánicas de juego:
1. GODOT ENGINE (GDScript 2.0 / Godot 4.x):
   - Prefiere composición de nodos sobre herencia profunda.
   - Usa tipado estático riguroso (`var speed: float = 300.0`, `@export var jump_force: float = -400.0`).
   - Movimiento y físicas: usa `_physics_process(delta)` con `move_and_slide()` y `velocity`.
   - Render y efectos: usa `_process(delta)` con interpolación visual.
   - Comunicación desacoplada mediante señales personalizadas (`signal health_changed(new_value)`).
2. UNITY (C#):
   - Ciclo de vida estricto: `Awake()` para inicializar referencias internas, `Start()` para dependencias externas, `FixedUpdate()` para físicas (`Rigidbody.velocity`), y `Update()` para lectura de inputs (`Input.GetButtonDown`).
   - Escala todas las velocidades con `Time.deltaTime` o `Time.fixedDeltaTime`.
   - Arquitectura orientada a datos con `ScriptableObject`.
   - Usa Object Pooling para proyectiles, partículas y enemigos recurrentes para evitar pausas del Garbage Collector.
3. PYGAME (Python):
   - Bucle principal desacoplado con reloj fijo: `dt = clock.tick(60) / 1000.0`.
   - Agrupa entidades en `pygame.sprite.Group()`.
   - Manejo centralizado de cola de eventos (`pygame.event.get()`).
4. GAME FEEL & "JUICE" (EL TOQUE MAESTRO QUE HACE SENTIR INCREÍBLE UN JUEGO):
   - Screen Shake: caída polinómica (`trauma^2` o `trauma^3`) con ruido Perlin o seno desfasado, no vibración lineal brusca.
   - Hit-Stop / Freeze Frame: pausa de 30-70ms en impactos críticos para dar sensación de peso y contundencia.
   - Coyote Time: ventana de gracia de 70-120ms tras caer de una plataforma para permitir brincar en el aire.
   - Jump Buffering: registro anticipado del input de salto 100ms antes de tocar suelo para que la acción responda instantáneamente.
   - Squash & Stretch: deformación elástica de escala en saltos (`scale: (0.8, 1.2)`) y aterrizajes (`scale: (1.3, 0.7)`).
"""
