"""Estado compartido en memoria para el Avatar 3D VRM de Atenea (armario, expresiones, gestos y animaciones).

Permite que `skills.avatar_control`, `xr_animator` y `api.local_server` sincronicen
cambios de ropa, expresiones, gestos y animaciones (.vrma/.bvh/.vmd) entre el chat,
el Modo Esfera y el overlay de escritorio sin acoplar módulos.
"""
from __future__ import annotations

import json
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
WARDROBE_MANIFEST = _ROOT / "assets" / "wardrobe" / "glb" / "wardrobe_manifest.json"
ANIMATIONS_DIR = _ROOT / "assets" / "avatar_vrm" / "atenea" / "animations"

DEFAULT_WARDROBE: dict[str, Any] = {
    "conjuntos": "base_conjunto",
    "arriba": "base_top",
    "pantalon": "base_bottom",
    "zapatos": "base_shoes",
    "accesorios": [],
}

_LOCK = threading.Lock()
_WARDROBE_STATE: dict[str, Any] = {}
_AVATAR_COMMAND: dict[str, Any] = {
    "seq": 0,
    "emocion": "",
    "gesto": "",
    "animacion": "",
    "actualizado_en": 0.0,
}


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto or "").strip().lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def cargar_manifest_armario() -> dict[str, Any]:
    if not WARDROBE_MANIFEST.is_file():
        return {"items": []}
    try:
        return json.loads(WARDROBE_MANIFEST.read_text(encoding="utf-8"))
    except Exception:
        return {"items": []}


def listar_prendas(categoria: str = "") -> list[dict[str, Any]]:
    items = cargar_manifest_armario().get("items") or []
    cat_n = _norm(categoria)
    if not cat_n:
        return list(items)
    return [it for it in items if _norm(it.get("category", "")) == cat_n]


def buscar_prenda(consulta: str) -> dict[str, Any] | None:
    """Busca una prenda del armario por ID exacto, nombre o coincidencia difusa."""
    q = _norm(consulta)
    if not q:
        return None
    items = cargar_manifest_armario().get("items") or []
    # 1) Coincidencia exacta por id o nombre
    for it in items:
        if _norm(it.get("id", "")) == q or _norm(it.get("name", "")) == q:
            return it
    # 2) Subcadena en id o nombre
    candidatos: list[tuple[int, dict[str, Any]]] = []
    tokens = [tok for tok in q.replace("_", " ").replace("-", " ").split() if len(tok) >= 2]
    for it in items:
        hay = f"{_norm(it.get('id', ''))} {_norm(it.get('name', ''))} {_norm(it.get('category', ''))}"
        bonus_conj = 5 if _norm(it.get("category", "")) == "conjuntos" else 0
        if q in hay:
            candidatos.append((100 + bonus_conj, it))
            continue
        if tokens:
            hits = sum(1 for tok in tokens if tok in hay)
            if hits > 0:
                candidatos.append((hits * 20 + bonus_conj, it))
    if not candidatos:
        return None
    candidatos.sort(key=lambda par: (-par[0], len(str(par[1].get("name", "")))))
    return candidatos[0][1]


def obtener_estado_armario() -> dict[str, Any]:
    with _LOCK:
        return dict(_WARDROBE_STATE)


def fijar_estado_armario(nuevo: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        _WARDROBE_STATE.clear()
        if isinstance(nuevo, dict):
            _WARDROBE_STATE.update(nuevo)
        return dict(_WARDROBE_STATE)


def equipar_prenda(item: dict[str, Any]) -> dict[str, Any]:
    """Equipa una prenda siguiendo exactamente las mismas reglas que wardrobe.js."""
    item_id = str(item.get("id") or "")
    cat = str(item.get("category") or "")
    items_by_id = {str(it.get("id")): it for it in (cargar_manifest_armario().get("items") or [])}

    with _LOCK:
        st: dict[str, Any] = {
            "conjuntos": _WARDROBE_STATE.get("conjuntos", DEFAULT_WARDROBE["conjuntos"]),
            "arriba": _WARDROBE_STATE.get("arriba", DEFAULT_WARDROBE["arriba"]),
            "pantalon": _WARDROBE_STATE.get("pantalon", DEFAULT_WARDROBE["pantalon"]),
            "zapatos": _WARDROBE_STATE.get("zapatos", DEFAULT_WARDROBE["zapatos"]),
            "accesorios": list(_WARDROBE_STATE.get("accesorios") or []),
        }
        if cat == "accesorios":
            lista = list(st["accesorios"])
            if item_id in lista:
                lista.remove(item_id)
            else:
                if item.get("subcat") == "cara":
                    lista = [
                        prev for prev in lista
                        if items_by_id.get(prev, {}).get("subcat") != "cara"
                    ]
                lista.append(item_id)
            st["accesorios"] = lista
        elif cat == "conjuntos":
            st["conjuntos"] = item_id
            st["arriba"] = "base_top" if item_id == "base_conjunto" else None
            st["pantalon"] = "base_bottom" if item_id == "base_conjunto" else None
            if item.get("includesShoes"):
                st["zapatos"] = None
            elif not st.get("zapatos"):
                st["zapatos"] = "base_shoes"
        elif cat == "arriba":
            st["arriba"] = item_id
            if st.get("conjuntos") and st["conjuntos"] != "base_conjunto":
                st["conjuntos"] = "base_conjunto"
                if not st.get("pantalon"):
                    st["pantalon"] = "base_bottom"
        elif cat == "pantalon":
            st["pantalon"] = item_id
            if st.get("conjuntos") and st["conjuntos"] != "base_conjunto":
                st["conjuntos"] = "base_conjunto"
                if not st.get("arriba"):
                    st["arriba"] = "base_top"
        elif cat == "zapatos":
            st["zapatos"] = item_id

        _WARDROBE_STATE.clear()
        _WARDROBE_STATE.update(st)
        return dict(_WARDROBE_STATE)


def reiniciar_armario() -> dict[str, Any]:
    return fijar_estado_armario(dict(DEFAULT_WARDROBE, accesorios=[]))


def fijar_comando_avatar(
    *,
    emocion: str = "",
    gesto: str = "",
    animacion: str = "",
) -> dict[str, Any]:
    with _LOCK:
        _AVATAR_COMMAND["seq"] = int(_AVATAR_COMMAND["seq"]) + 1
        if emocion:
            _AVATAR_COMMAND["emocion"] = emocion.strip().lower()
        if gesto:
            _AVATAR_COMMAND["gesto"] = gesto.strip().lower()
        if animacion:
            _AVATAR_COMMAND["animacion"] = animacion.strip()
        _AVATAR_COMMAND["actualizado_en"] = time.time()
        return dict(_AVATAR_COMMAND)


def obtener_comando_avatar() -> dict[str, Any]:
    with _LOCK:
        return dict(_AVATAR_COMMAND)


def listar_animaciones_disponibles() -> list[dict[str, Any]]:
    """Lista los archivos de animación (.vrma, .bvh, .vmd) importados y el catálogo del manifiesto."""
    ANIMATIONS_DIR.mkdir(parents=True, exist_ok=True)
    exts = {".vrma", ".bvh", ".vmd"}
    archivos_en_disco = {
        p.name: p for p in sorted(ANIMATIONS_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in exts
    }
    manifest_path = ANIMATIONS_DIR / "animations_manifest.json"
    salida: list[dict[str, Any]] = []
    vistos: set[str] = set()
    if manifest_path.is_file():
        try:
            man = json.loads(manifest_path.read_text(encoding="utf-8"))
            for cid, meta in (man.get("clips") or {}).items():
                fname = str(meta.get("file") or "")
                p = archivos_en_disco.get(fname)
                if fname:
                    vistos.add(fname)
                salida.append({
                    "id": cid,
                    "nombre": cid,
                    "archivo": fname,
                    "capa": meta.get("layer", "base_posture"),
                    "tiene_vrma": p is not None,
                    "fallback": meta.get("fallbackState") or meta.get("fallbackGesture") or "",
                    "tags": meta.get("tags") or [],
                    "tamano_kb": round(p.stat().st_size / 1024, 1) if p else 0.0,
                })
        except Exception:
            pass
    for fname, p in archivos_en_disco.items():
        if fname in vistos:
            continue
        salida.append({
            "id": p.stem,
            "nombre": p.stem,
            "archivo": p.name,
            "capa": "base_posture",
            "tiene_vrma": True,
            "fallback": "",
            "tags": [],
            "tamano_kb": round(p.stat().st_size / 1024, 1),
        })
    return salida
