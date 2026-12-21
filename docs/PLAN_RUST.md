# PLAN_RUST — Plan de migración a Rust (PROVISIONAL)

> **Estado: implementación completada en modo híbrido con ganancia neta (aún PROVISIONAL; `docs/decisiones.md` sin modificar).**
> Regla acordada: no se toma ninguna decisión definitiva en `decisiones.md` hasta cerrar el proyecto y agotar todas las pruebas.
>
> Fecha: 2026-12-20 · Fuentes: chat de trabajo + implementación verificada en repo.
> Relacionado: `docs/decisiones.md` (C1, D13, D28, D30) · `docs/INDICE_MODULOS.md`.

---

## 1. Objetivo

Migrar Atenea **de forma segura**: mover a Rust **solo donde aporte ganancia real**,
sin perder funciones y sin tocar el modelo de seguridad.

---

## 2. Alcance implementado y enrutado híbrido (por ganancia real)

| Componente | ¿En `atenea_rules` (Rust)? | Modo por defecto | Nota |
|---|---|---|---|
| `core/permissions.py` (permisos/rutas/confirmación) | **SÍ** | **Rust activo** (fallback automático a Python) | 1.13x–7.94x de mejora real en rutas, terminal, WOL y confirmación con acentos. |
| `core/schemas.py` — validadores pesados (`control_orbe`) | **SÍ** | **Rust activo** (fallback automático a Python) | **1.40x–1.42x** más rápido que Python/Pydantic. |
| `core/schemas.py` — schemas simples + `Propuesta` | **SÍ** (compilado y probado en equivalencia) | **Pydantic v2 (`pydantic-core`, ya es Rust)** | Evita doble cruce de frontera PyO3; activable para todos con `ATENEA_RUST_SCHEMAS=all`. |
| Orquestador (`core/orchestrator.py`) | **NO** | Python | C1/D13: única autoridad de ejecución. Intacto. |
| `skill_router`, `skills/`, `brain/` (`qwen.py`, `llm_local.py`) | **NO** | Python | `responder()` sigue sin aceptar `tool_calls` (D30). |
| `core/tool_registry.py` | **NO** | Python | Sigue leyendo `core/schemas.py` como fuente única (D30). |

**Controles por entorno:**
- `ATENEA_DISABLE_RUST=1` — fuerza fallback completo a Python puro (también automático si falta el `.pyd`).
- `ATENEA_RUST_SCHEMAS=hibrido|all|off` — por defecto `hibrido` (solo schemas con ganancia neta en `atenea_rules`; `all` activa el registro Rust para los 98 schemas en pruebas de equivalencia).

---

## 3. Estado actual: qué se completó

- [x] **Phase 0 (higiene de repo):** `.gitignore` incluye `rust/*/target/` y respeta configs locales.
- [x] **Scaffolding:** crate PyO3/maturin en `rust/atenea_rules/` (`gn_scaffolding_atenea_rules`).
- [x] **Portar validación de schemas:** `rust/atenea_rules/src/schemas.rs` alimentado dinámicamente desde `core/schemas.py` como fuente única (D30) (`gn_portar_schemas_rust`).
- [x] **Portar permisos:** `rust/atenea_rules/src/permissions.rs` (rutas, `autoedicion_codigo`, secretos, terminal, paquetes, lista negra, ejecutables, OBS/ESP32/WOL, permisos por chat, `comprobar`, `exige_confirmacion`, doble confirmación destructiva, `confirmar`) (`gn_portar_permisos_rust`).
- [x] **Integración segura con fallback:** `core/rust_rules.py` + integración transparente en `core/schemas.py` y `core/permissions.py` (`gn_integrar_rust_con_fallback`).
- [x] **Harness de equivalencia Python vs Rust:** `tests/test_rust_equivalence.py` (inspirado en `rust-anything`, sin vendorizar) (`gn_harness_equivalencia_rust`).
- [x] **Optimización + modo híbrido + benchmark real:** hot paths optimizados (`gn_optimizar_hotpath_rust`) y enrutado híbrido por ganancia neta (`gn_modo_hibrido_y_docs_rust`).

---

## 4. Benchmark real (20,000 iteraciones, perfil `release`)

| Operación | Rust (`atenea_rules`) | Python / Pydantic v2 | Factor | Decisión híbrida |
|---|---:|---:|---:|---|
| `permissions.validar_comando_terminal` | 31.62 ms | 250.95 ms | **7.94x** | Rust activo |
| `permissions.validar_ruta` (escritura) | 4517.33 ms | 13449.14 ms | **2.98x** | Rust activo |
| `schemas.validar` (`control_orbe`) | 370.40 ms | 526.33 ms | **1.42x** | Rust activo |
| `permissions.validar_mac_wol` | 23.38 ms | 31.37 ms | **1.34x** | Rust activo |
| `permissions.confirmar` (N3 acentos) | 28.16 ms | 31.91 ms | **1.13x** | Rust activo |
| `permissions.exige_confirmacion` | 41.70 ms | 29.85 ms | 0.72x | Rust activo (política unificada) |
| `schemas.validar` (simples) + `Propuesta` | 102–162 ms | 36–80 ms | 0.28–0.50x | Pydantic v2 (`pydantic-core` ya es Rust) |

**Verificación ejecutada:**
- `cargo test --lib` (`rust/atenea_rules`): **6 / 6** aprobados.
- `pytest` (equivalencia diferencial + 11 suites existentes de schemas/permisos/confirmación): **206 / 206** aprobados (tanto en modo híbrido/Rust como en fallback `ATENEA_DISABLE_RUST=1`).

---

## 5. Overlay 3D nativo: `atenea-overlay` (Tauri 2)

Integrado como **único overlay visual de escritorio** (`C:\Users\ifgom\Desktop\Atenea\atenea-overlay\target\release\atenea-overlay.exe`):
- **Rust (`atenea-overlay`):** física de `spring_bones.rs` completada, bucle de 30 Hz + obstáculos cada 2 s + atajo `Ctrl+Shift+A` cableados en `main.rs`, corrección de estado `Arc<OverlayState>` y protocolo JSON/WS unificado en `ipc.rs`/`overlay.rs`, listener `overlay-event` en `overlay/main.js`. (`cargo test`: **3 / 3** aprobados; `cargo build --release` OK.)
- **Integración y retiro de overlays anteriores (`Atenea`):** `api/local_server.py` lanza/controla `atenea-overlay.exe` + `app/voz/overlay_local.py` en modo headless (solo micrófono/PTT/voz sin ventana visual), mantiene las APIs de datos (`/overlay/avatar/estado`, `/overlay/vrm/modelo`, `/overlay/ws`, etc.) y retira las rutas HTML (`/overlay/avatar`, `/overlay/vrm` → HTTP 410). Eliminados `app/ui/avatar_view.py`, `app/voz/avatar_tha3.py`, `app/voz/overlay_desktop.py` y `app/ui/overlay_dock.py`.

---

## 6. Guardarraíles verificados

- **C1/D13:** `core/orchestrator.py` no fue modificado; sigue siendo la única autoridad.
- **D30:** `core/schemas.py` es la fuente única para `core/tool_registry.py` y para `SchemaRegistry`; `llm_local.*.responder()` verificado sin `tool_calls` ni `tools`.
- **rust-anything:** solo referencia de metodología, **no vendorizado**.
- **Higiene:** `rust/*/target/` ignorado en `.gitignore`; sin archivos temporales de pruebas; `docs/decisiones.md` intacto (provisional).
