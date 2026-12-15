"""Control nativo del Avatar 3D VRM de Atenea (ropa/armario, expresiones, gestos y animaciones).

Pertenece a la categoría intuitiva `control_esfera_avatar` junto a `control_orbe` y la skill
`xr_animator` (`ButzYung/SystemAnimatorOnline`).
"""
from __future__ import annotations

from typing import Any

from core import estado_avatar


def control_avatar(parametros: Any, _permisos: Any = None) -> dict[str, Any]:
    """Controla el armario, expresiones, gestos o animaciones del avatar VRM de Atenea."""
    if isinstance(parametros, dict):
        accion = str(parametros.get("accion") or "estado").strip().lower()
        prenda = str(parametros.get("prenda") or "").strip()
        emocion = str(parametros.get("emocion") or "").strip().lower()
        gesto = str(parametros.get("gesto") or "").strip().lower()
        animacion = str(parametros.get("animacion") or "").strip()
    else:
        accion = str(getattr(parametros, "accion", "estado") or "estado").strip().lower()
        prenda = str(getattr(parametros, "prenda", "") or "").strip()
        emocion = str(getattr(parametros, "emocion", "") or "").strip().lower()
        gesto = str(getattr(parametros, "gesto", "") or "").strip().lower()
        animacion = str(getattr(parametros, "animacion", "") or "").strip()

    if accion == "listar_ropa":
        prendas = estado_avatar.listar_prendas(prenda)
        resumen = [
            {"id": it.get("id"), "nombre": it.get("name"), "categoria": it.get("category")}
            for it in prendas
        ]
        return {
            "status": "ok",
            "total": len(resumen),
            "prendas": resumen,
            "estado_actual": estado_avatar.obtener_estado_armario() or estado_avatar.DEFAULT_WARDROBE,
        }

    if accion == "reset_ropa":
        st = estado_avatar.reiniciar_armario()
        return {
            "status": "ok",
            "mensaje": "Listo, volví a mi atuendo original.",
            "wardrobe": st,
        }

    if accion == "cambiar_ropa":
        if not prenda:
            return {
                "status": "error",
                "mensaje": "Indica qué prenda, conjunto o accesorio quieres que me ponga.",
            }
        if prenda.lower() in {"original", "base", "default", "normal"}:
            st = estado_avatar.reiniciar_armario()
            return {
                "status": "ok",
                "mensaje": "Listo, regresé a mi ropa original.",
                "wardrobe": st,
            }
        item = estado_avatar.buscar_prenda(prenda)
        if not item:
            return {
                "status": "error",
                "mensaje": f"No encontré '{prenda}' en mi armario. Usa accion='listar_ropa' para ver las prendas disponibles.",
            }
        st = estado_avatar.equipar_prenda(item)
        return {
            "status": "ok",
            "mensaje": f"Listo, ya me puse «{item.get('name', item.get('id'))}».",
            "prenda": {"id": item.get("id"), "nombre": item.get("name"), "categoria": item.get("category")},
            "wardrobe": st,
        }

    if accion in {"expresion", "gesto", "animacion"}:
        if accion == "expresion" and not emocion:
            return {"status": "error", "mensaje": "Indica la emoción/expresión deseada (ej. alegre, tierna, sorpresa, pensativa)."}
        if accion == "gesto" and not gesto:
            return {"status": "error", "mensaje": "Indica el gesto deseado (ej. saludar, asentir, pensar, celebrar)."}
        if accion == "animacion" and not animacion:
            clips = estado_avatar.listar_animaciones_disponibles()
            return {
                "status": "ok",
                "mensaje": (
                    f"Hay {len(clips)} animaciones importadas."
                    if clips
                    else "Aún no hay archivos .vrma/.bvh/.vmd importados. Usa la skill `xr_animator` para capturar o importar animaciones."
                ),
                "animaciones": clips,
            }
        cmd = estado_avatar.fijar_comando_avatar(
            emocion=emocion,
            gesto=gesto,
            animacion=animacion,
        )
        return {
            "status": "ok",
            "mensaje": f"Listo, actualicé el avatar ({accion}).",
            "comando": cmd,
        }

    return {
        "status": "ok",
        "wardrobe": estado_avatar.obtener_estado_armario() or estado_avatar.DEFAULT_WARDROBE,
        "comando": estado_avatar.obtener_comando_avatar(),
        "animaciones_disponibles": estado_avatar.listar_animaciones_disponibles(),
    }
