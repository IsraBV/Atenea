# Índice de módulos (Atenea)

> Mapa rápido para ubicar código. No cambia comportamiento; solo referencia.
> Raíz del proyecto: `Atenea/` (este directorio). Repo git: este mismo directorio.

## Núcleo (autoridad / seguridad)
- `core/orchestrator.py` — orquestador: única autoridad para ejecutar acciones (validar → permisos → confirmar → skill → auditoría). Kill switch, cuota, autoverificación, bucle ReAct.
- `core/schemas.py` — catálogo de acciones + Pydantic (fuente única de parámetros/niveles). Base para generar tools nativas (D30).
- `core/permissions.py` — allow/deny de apps/carpetas/dispositivos/capacidades; resolución segura de rutas.
- `core/skill_router.py` — descubrimiento/registro de skills (disco).
- `core/audit_log.py` — auditoría append-only.
- `core/autoreparacion.py` / `core/autoverificacion.py` — diagnóstico y verificación post-ejecución.
- `core/config_panel.py` — config; `config/*.local.*` = overrides locales (ignorados).

## Cerebro (propuesta, nunca ejecuta)
- `brain/conversacion/llm_local.py` — cliente LLM local (llama.cpp `/v1`, 127.0.0.1). Hoy parsea texto; destino D30 = tool_calls nativas.
- `brain/qwen.py` / perfiles y routing de modelo.

## API / App
- `api/local_server.py` — servidor local/API.
- `app/` — UI/voz/overlay/avatar.

## Skills (acciones concretas)
- Registro/entrada: `skills/__init__.py` + `core/skill_router.py`.
- Módulos (raíz `skills/`): apps, files, terminal, web_research, browser_control, youtube, spotify, gmail, obs, clipboard, notes, memory, scheduler_skill, screen_capture, vision/video_understanding, hardware/dispositivos, ui_windows, avatar_control/orbe, seguridad, installer, mcp_bridge, project_workbench/proyectos, dev_tools, configuracion, etc.
- Subcarpetas: `skills/browser/`, `skills/converter/`, `skills/engineering/`, `skills/gamedev/`, `skills/security/`, `skills/self_correction/`, `skills/meta_prompts/`, `skills/multiagent/`, `skills/design_system/`, `skills/instaladas/`.

## Memoria / datos
- `memory/` — bitácora/memoria; `data/` y `*.db` son locales (ignorados).
- `config/` — defaults trackeados; cambios locales protegidos con `skip-worktree` en esta máquina (ver nota en `.gitignore`).

## Tests
- `tests/` (raíz) y `Atenea/tests/` / tests por módulo.

## Notas de rendimiento (pendiente Fase 1, sin cambiar comportamiento)
- Ganancia real: `stream: true` hacia UI, caché del manifiesto de skills, lazy imports, y D30 (tool_calls nativas, elimina parseo de prosa).
- Reorganizar carpetas NO da velocidad y sí riesgo de imports; se evita salvo necesidad real y con tests.
