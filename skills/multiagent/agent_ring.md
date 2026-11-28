# Coordinación Multi-Agente: AgentRing
Basado en: `https://github.com/mutonby/agentring`

Patrón arquitectónico de anillo de agentes (Peer Ring Handover) para distribuir tareas complejas entre agentes especializados sin depender de un coordinador monolítico centralizado.

## 1. Topología del Anillo de Agentes

```text
[Orquestador / Atenea Core]
       │
       ▼
 [Agente Planificador] ────> [Agente Investigador / Web]
       ▲                                  │
       │                                  ▼
 [Agente Auditor / QA] <──── [Agente Ejecutor / Código]
```

## 2. Token de Traspaso (Handover Token)
En lugar de llamadas anidadas indefinidas, el contexto se transfiere mediante un token estructurado:
```json
{
  "ring_session_id": "ring-2026-11-28-001",
  "token_holder": "agente_ejecutor",
  "etapa_actual": 2,
  "max_etapas": 6,
  "artefactos": {
    "plan": "crear endpoint seguro",
    "archivos_modificados": ["api/rutas.py"]
  },
  "estado": "en_progreso"
}
```

## 3. Reglas de Resiliencia y Circuit Breaking
1. **Límite de Saltos (Max Hops)**: Un token de anillo tiene un TTL máximo de 6 saltos para evitar bucles infinitos de delegación.
2. **Circuit Breaker**: Si un agente en el anillo falla dos veces consecutivas, el token regresa de inmediato al Orquestador de Atenea para que reporte o pida aclaración a Israel.
3. **Inmutabilidad de Contexto Previo**: Ningún agente secundario puede sobrescribir los hallazgos validados de agentes anteriores en el mismo ciclo.
