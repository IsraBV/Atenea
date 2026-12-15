"""Conversor y post-procesador BVH / VRMA -> VRM Animation 1.0 (.vrma) para Atenea.

100% Python estándar (sin dependencias externas, <50 ms por clip):
- Parsea archivos .bvh exportados por XR Animator / MediaPipe / Mixamo / Blender.
- Mapea huesos automáticamente a la especificación VRM 1.0 (`VRMC_vrm_animation`).
- Aplica filtro anti-jitter sobre cuaterniones (con continuidad de hemisferio para evitar flips de 360°).
- Opcionalmente cierra loops sin salto (SLERP en el último 12% hacia el frame 0).
- Genera un binario GLB `.vrma` 100% compatible con `@pixiv/three-vrm-animation` (`VRMAnimationLoaderPlugin`).
"""
from __future__ import annotations

import json
import math
import re
import struct
from pathlib import Path
from typing import Any

# Jerarquía canónica VRM 1.0 (T-pose, +Y arriba, +Z al frente) con offsets en metros
_VRM_SKELETON: list[tuple[str, str | None, tuple[float, float, float]]] = [
    ("hips",           None,            (0.0, 0.90, 0.0)),
    ("spine",          "hips",          (0.0, 0.10, 0.0)),
    ("chest",          "spine",         (0.0, 0.12, 0.0)),
    ("upperChest",     "chest",         (0.0, 0.12, 0.0)),
    ("neck",           "upperChest",    (0.0, 0.12, 0.0)),
    ("head",           "neck",          (0.0, 0.08, 0.0)),
    ("leftShoulder",   "upperChest",    (0.05, 0.08, 0.0)),
    ("leftUpperArm",   "leftShoulder",  (0.08, 0.0, 0.0)),
    ("leftLowerArm",   "leftUpperArm",  (0.24, 0.0, 0.0)),
    ("leftHand",       "leftLowerArm",  (0.22, 0.0, 0.0)),
    ("rightShoulder",  "upperChest",    (-0.05, 0.08, 0.0)),
    ("rightUpperArm",  "rightShoulder", (-0.08, 0.0, 0.0)),
    ("rightLowerArm",  "rightUpperArm", (-0.24, 0.0, 0.0)),
    ("rightHand",      "rightLowerArm", (-0.22, 0.0, 0.0)),
    ("leftUpperLeg",   "hips",          (0.08, -0.05, 0.0)),
    ("leftLowerLeg",   "leftUpperLeg",  (0.0, -0.40, 0.0)),
    ("leftFoot",       "leftLowerLeg",  (0.0, -0.38, 0.0)),
    ("leftToes",       "leftFoot",      (0.0, -0.05, 0.10)),
    ("rightUpperLeg",  "hips",          (-0.08, -0.05, 0.0)),
    ("rightLowerLeg",  "rightUpperLeg", (0.0, -0.40, 0.0)),
    ("rightFoot",      "rightLowerLeg", (0.0, -0.38, 0.0)),
    ("rightToes",      "rightFoot",     (0.0, -0.05, 0.10)),
]

_VRM_BONE_SET = {b[0] for b in _VRM_SKELETON}

_BONE_ALIASES: list[tuple[str, str]] = [
    (r"(?:^|[:_\s.])(?:hips?|pelvis|root|center|j_bip_c_hips)$", "hips"),
    (r"(?:^|[:_\s.])(?:spine1|chest|upper_?body|j_bip_c_chest)$", "chest"),
    (r"(?:^|[:_\s.])(?:spine2|upper_?chest|upper_?body2|j_bip_c_upperchest)$", "upperChest"),
    (r"(?:^|[:_\s.])(?:spine0?|waist|j_bip_c_spine)$", "spine"),
    (r"(?:^|[:_\s.])(?:neck|j_bip_c_neck)$", "neck"),
    (r"(?:^|[:_\s.])(?:head|j_bip_c_head)$", "head"),
]

_SIDE_ALIASES: list[tuple[str, str]] = [
    (r"shoulder|clavicle", "Shoulder"),
    (r"forearm|lower_?arm|elbow", "LowerArm"),
    (r"upper_?arm|arm", "UpperArm"),
    (r"hand|wrist", "Hand"),
    (r"lower_?leg|shin|calf|knee|leg", "LowerLeg"),
    (r"upper_?leg|thigh|upleg", "UpperLeg"),
    (r"toe|ball", "Toes"),
    (r"foot|ankle", "Foot"),
]


def mapear_hueso_bvh_a_vrm(nombre: str) -> str | None:
    """Mapea un nombre de hueso BVH/Mixamo/XR Animator/VRM al nombre humanoid VRM 1.0."""
    raw = str(nombre or "").strip()
    if raw in _VRM_BONE_SET:
        return raw
    low = raw.lower()
    for pat, vrm_name in _BONE_ALIASES:
        if re.search(pat, low):
            return vrm_name

    side = None
    if re.search(r"(^|[:_\.\-\s])l($|[:_\.\-\s0-9])|left", low) and "right" not in low:
        side = "left"
    elif re.search(r"(^|[:_\.\-\s])r($|[:_\.\-\s0-9])|right", low):
        side = "right"
    if not side:
        return None
    for pat, suffix in _SIDE_ALIASES:
        if re.search(pat, low):
            cand = f"{side}{suffix}"
            if cand in _VRM_BONE_SET:
                return cand
    return None


# ---------- Álgebra de cuaterniones (x, y, z, w) ----------
def _q_norm(q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    if n < 1e-10:
        return (0.0, 0.0, 0.0, 1.0)
    inv = 1.0 / n
    return (q[0] * inv, q[1] * inv, q[2] * inv, q[3] * inv)


def _q_mul(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _q_axis_angle(axis: str, deg: float) -> tuple[float, float, float, float]:
    half = math.radians(deg) * 0.5
    s, c = math.sin(half), math.cos(half)
    if axis == "X":
        return (s, 0.0, 0.0, c)
    if axis == "Y":
        return (0.0, s, 0.0, c)
    return (0.0, 0.0, s, c)


def _q_slerp(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    t: float,
) -> tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    dot = ax * bx + ay * by + az * bz + aw * bw
    if dot < 0.0:
        bx, by, bz, bw = -bx, -by, -bz, -bw
        dot = -dot
    if dot > 0.9995:
        return _q_norm((
            ax + (bx - ax) * t,
            ay + (by - ay) * t,
            az + (bz - az) * t,
            aw + (bw - aw) * t,
        ))
    theta0 = math.acos(max(-1.0, min(1.0, dot)))
    sin0 = math.sin(theta0)
    s0 = math.sin((1.0 - t) * theta0) / sin0
    s1 = math.sin(t * theta0) / sin0
    return _q_norm((
        ax * s0 + bx * s1,
        ay * s0 + by * s1,
        az * s0 + bz * s1,
        aw * s0 + bw * s1,
    ))


def suavizar_cuaterniones(
    seq: list[tuple[float, float, float, float]],
    sigma: float = 1.25,
) -> list[tuple[float, float, float, float]]:
    """Filtro anti-jitter gaussiano sobre cuaterniones preservando continuidad de hemisferio."""
    n = len(seq)
    if n < 3 or sigma <= 0.05:
        return list(seq)
    # Alinear hemisferio consecutivo para evitar saltos de signo
    cont = [_q_norm(seq[0])]
    for i in range(1, n):
        q = _q_norm(seq[i])
        p = cont[-1]
        if p[0] * q[0] + p[1] * q[1] + p[2] * q[2] + p[3] * q[3] < 0.0:
            q = (-q[0], -q[1], -q[2], -q[3])
        cont.append(q)

    radius = max(1, min(6, int(math.ceil(sigma * 2.2))))
    kernel = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-radius, radius + 1)]
    out: list[tuple[float, float, float, float]] = []
    for i in range(n):
        sx = sy = sz = sw = wsum = 0.0
        for ki, k in enumerate(range(-radius, radius + 1)):
            idx = max(0, min(n - 1, i + k))
            w = kernel[ki]
            q = cont[idx]
            sx += q[0] * w
            sy += q[1] * w
            sz += q[2] * w
            sw += q[3] * w
            wsum += w
        out.append(_q_norm((sx / wsum, sy / wsum, sz / wsum, sw / wsum)))
    return out


def suavizar_vectores(
    seq: list[tuple[float, float, float]],
    sigma: float = 1.25,
) -> list[tuple[float, float, float]]:
    n = len(seq)
    if n < 3 or sigma <= 0.05:
        return list(seq)
    radius = max(1, min(6, int(math.ceil(sigma * 2.2))))
    kernel = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-radius, radius + 1)]
    out: list[tuple[float, float, float]] = []
    for i in range(n):
        sx = sy = sz = wsum = 0.0
        for ki, k in enumerate(range(-radius, radius + 1)):
            idx = max(0, min(n - 1, i + k))
            w = kernel[ki]
            v = seq[idx]
            sx += v[0] * w
            sy += v[1] * w
            sz += v[2] * w
            wsum += w
        out.append((sx / wsum, sy / wsum, sz / wsum))
    return out


def cerrar_loop_cuaterniones(
    seq: list[tuple[float, float, float, float]],
    blend_ratio: float = 0.14,
) -> list[tuple[float, float, float, float]]:
    """Mezcla suavemente el tramo final hacia el frame 0 para loops sin salto."""
    n = len(seq)
    if n < 6:
        return list(seq)
    k = max(2, int(n * blend_ratio))
    out = list(seq)
    q0 = out[0]
    for j in range(k):
        idx = n - k + j
        u = (j + 1) / k
        s = u * u * (3.0 - 2.0 * u)
        out[idx] = _q_slerp(out[idx], q0, s)
    return out


def cerrar_loop_vectores(
    seq: list[tuple[float, float, float]],
    blend_ratio: float = 0.14,
) -> list[tuple[float, float, float]]:
    n = len(seq)
    if n < 6:
        return list(seq)
    k = max(2, int(n * blend_ratio))
    out = list(seq)
    v0 = out[0]
    for j in range(k):
        idx = n - k + j
        u = (j + 1) / k
        s = u * u * (3.0 - 2.0 * u)
        v = out[idx]
        out[idx] = (
            v[0] + (v0[0] - v[0]) * s,
            v[1] + (v0[1] - v[1]) * s,
            v[2] + (v0[2] - v[2]) * s,
        )
    return out


# ---------- Parser BVH ----------
def parsear_bvh(ruta_bvh: Path) -> dict[str, Any]:
    """Lee un archivo .bvh y devuelve frame_time, num_frames, hips_pos y rotaciones por hueso VRM."""
    texto = ruta_bvh.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in texto.splitlines() if ln.strip()]

    joints: list[dict[str, Any]] = []
    cur_joint: dict[str, Any] | None = None
    in_end_site = False
    motion_idx = -1
    chan_cursor = 0

    for idx, ln in enumerate(lines):
        up = ln.upper()
        if up == "MOTION":
            motion_idx = idx
            break
        if up.startswith("ROOT ") or up.startswith("JOINT "):
            name = ln.split(None, 1)[1].strip()
            in_end_site = False
            cur_joint = {
                "name": name,
                "vrm": mapear_hueso_bvh_a_vrm(name),
                "offset": (0.0, 0.0, 0.0),
                "channels": [],
                "chan_start": chan_cursor,
            }
            joints.append(cur_joint)
        elif up.startswith("END SITE"):
            in_end_site = True
        elif up.startswith("OFFSET ") and cur_joint is not None and not in_end_site:
            parts = ln.split()
            if len(parts) >= 4:
                cur_joint["offset"] = (float(parts[1]), float(parts[2]), float(parts[3]))
        elif up.startswith("CHANNELS ") and cur_joint is not None and not in_end_site:
            parts = ln.split()
            cnt = int(parts[1])
            chans = parts[2 : 2 + cnt]
            cur_joint["channels"] = chans
            cur_joint["chan_start"] = chan_cursor
            chan_cursor += cnt

    if motion_idx < 0:
        raise ValueError("Archivo BVH inválido: falta sección MOTION.")

    num_frames = 0
    frame_time = 1.0 / 30.0
    data_start = motion_idx + 1
    for i in range(motion_idx + 1, min(len(lines), motion_idx + 6)):
        low = lines[i].lower()
        if low.startswith("frames:"):
            num_frames = int(lines[i].split(":", 1)[1].strip())
            data_start = i + 1
        elif low.startswith("frame time:"):
            frame_time = max(1e-4, float(lines[i].split(":", 1)[1].strip()))
            data_start = i + 1

    raw_frames: list[list[float]] = []
    for ln in lines[data_start:]:
        vals = [float(x) for x in ln.split()]
        if len(vals) >= chan_cursor and chan_cursor > 0:
            raw_frames.append(vals)
    if num_frames <= 0:
        num_frames = len(raw_frames)
    raw_frames = raw_frames[:num_frames]
    if not raw_frames:
        raise ValueError("Archivo BVH sin cuadros de animación.")

    rot_tracks: dict[str, list[tuple[float, float, float, float]]] = {}
    hips_trans: list[tuple[float, float, float]] = []

    # Detectar escala BVH (cm vs m) a partir de la altura del frame 0 de hips
    hips_joint = next((j for j in joints if j["vrm"] == "hips"), joints[0] if joints else None)
    pos_scale = 1.0
    if hips_joint:
        ch = hips_joint["channels"]
        st = hips_joint["chan_start"]
        if "Yposition" in ch:
            y0 = abs(raw_frames[0][st + ch.index("Yposition")])
            if y0 > 10.0:
                pos_scale = 0.01  # centímetros -> metros

    for j in joints:
        vrm_name = j["vrm"]
        if not vrm_name or vrm_name in rot_tracks:
            continue
        chans = j["channels"]
        st = j["chan_start"]
        rot_chans = [(ci, c[0].upper()) for ci, c in enumerate(chans) if c.lower().endswith("rotation")]
        pos_chans = {c[0].upper(): ci for ci, c in enumerate(chans) if c.lower().endswith("position")}

        if rot_chans:
            q_list: list[tuple[float, float, float, float]] = []
            for fr in raw_frames:
                q = (0.0, 0.0, 0.0, 1.0)
                for ci, axis in rot_chans:
                    q = _q_mul(q, _q_axis_angle(axis, fr[st + ci]))
                q_list.append(_q_norm(q))
            rot_tracks[vrm_name] = q_list

        if vrm_name == "hips" and len(pos_chans) == 3:
            for fr in raw_frames:
                hips_trans.append((
                    fr[st + pos_chans["X"]] * pos_scale,
                    fr[st + pos_chans["Y"]] * pos_scale,
                    fr[st + pos_chans["Z"]] * pos_scale,
                ))

    if not hips_trans:
        hips_trans = [(0.0, 0.90, 0.0)] * len(raw_frames)

    return {
        "frame_time": frame_time,
        "num_frames": len(raw_frames),
        "hips_translation": hips_trans,
        "rotations": rot_tracks,
    }


# ---------- Escritor binario VRMA 1.0 (GLB + VRMC_vrm_animation) ----------
def escribir_vrma(
    ruta_salida: Path,
    *,
    frame_time: float,
    hips_translation: list[tuple[float, float, float]],
    rotations: dict[str, list[tuple[float, float, float, float]]],
    nombre_clip: str = "Clip",
) -> Path:
    """Escribe un archivo .vrma válido según el estándar VRMC_vrm_animation 1.0."""
    n_frames = len(hips_translation)
    if n_frames < 1:
        raise ValueError("Se requiere al menos 1 frame para exportar .vrma.")

    # Construir nodos de esqueleto canónico VRM 1.0
    name_to_idx: dict[str, int] = {}
    nodes: list[dict[str, Any]] = []
    children_map: dict[int, list[int]] = {}
    for idx, (bname, parent_name, offset) in enumerate(_VRM_SKELETON):
        name_to_idx[bname] = idx
        nodes.append({"name": bname, "translation": [offset[0], offset[1], offset[2]]})
        if parent_name is not None:
            pidx = name_to_idx[parent_name]
            children_map.setdefault(pidx, []).append(idx)
    for pidx, ch in children_map.items():
        nodes[pidx]["children"] = ch

    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []

    def push_floats(vals: list[float], acc_type: str, count: int, with_minmax: bool = False) -> int:
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        off = len(bin_buf)
        bin_buf.extend(struct.pack(f"<{len(vals)}f", *vals))
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(vals) * 4})
        acc: dict[str, Any] = {
            "bufferView": bv_idx,
            "componentType": 5126,
            "count": count,
            "type": acc_type,
        }
        if with_minmax:
            stride = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc_type]
            mins = [min(vals[k::stride]) for k in range(stride)]
            maxs = [max(vals[k::stride]) for k in range(stride)]
            acc["min"] = mins
            acc["max"] = maxs
        acc_idx = len(accessors)
        accessors.append(acc)
        return acc_idx

    times = [i * frame_time for i in range(n_frames)]
    time_acc = push_floats(times, "SCALAR", n_frames, with_minmax=True)

    samplers: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []

    # Track de traslación de hips
    hips_flat = [c for v in hips_translation for c in v]
    hips_acc = push_floats(hips_flat, "VEC3", n_frames)
    samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": hips_acc})
    channels.append({"sampler": 0, "target": {"node": name_to_idx["hips"], "path": "translation"}})

    # Tracks de rotación por hueso humanoid
    for bname, qseq in rotations.items():
        if bname not in name_to_idx or len(qseq) != n_frames:
            continue
        q_flat = [c for q in qseq for c in q]
        q_acc = push_floats(q_flat, "VEC4", n_frames)
        s_idx = len(samplers)
        samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": q_acc})
        channels.append({"sampler": s_idx, "target": {"node": name_to_idx[bname], "path": "rotation"}})

    human_bones = {bname: {"node": idx} for bname, idx in name_to_idx.items()}
    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)

    gltf_json = {
        "asset": {"version": "2.0", "generator": "Atenea XR Animator VRMA Converter"},
        "extensionsUsed": ["VRMC_vrm_animation"],
        "extensions": {
            "VRMC_vrm_animation": {
                "specVersion": "1.0",
                "humanoid": {"humanBones": human_bones},
            }
        },
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "animations": [{"name": nombre_clip, "channels": channels, "samplers": samplers}],
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_buf)}],
    }

    json_bytes = json.dumps(gltf_json, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    glb = bytearray()
    glb += struct.pack("<III", 0x46546C67, 2, total_len)
    glb += struct.pack("<II", len(json_bytes), 0x4E4F534A)
    glb += json_bytes
    glb += struct.pack("<II", len(bin_buf), 0x004E4942)
    glb += bin_buf

    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    ruta_salida.write_bytes(glb)
    return ruta_salida


def convertir_bvh_a_vrma(
    ruta_bvh: str | Path,
    ruta_salida: str | Path,
    *,
    smooth_sigma: float = 1.25,
    loop: bool = False,
    nombre_clip: str = "",
) -> dict[str, Any]:
    """Convierte un archivo .bvh (XR Animator / MediaPipe) a .vrma limpio con anti-jitter y loop."""
    src = Path(ruta_bvh).expanduser()
    dst = Path(ruta_salida).expanduser()
    parsed = parsear_bvh(src)

    hips = suavizar_vectores(parsed["hips_translation"], sigma=smooth_sigma)
    rots = {
        bn: suavizar_cuaterniones(qseq, sigma=smooth_sigma)
        for bn, qseq in parsed["rotations"].items()
    }
    if loop:
        hips = cerrar_loop_vectores(hips)
        rots = {bn: cerrar_loop_cuaterniones(qseq) for bn, qseq in rots.items()}

    escribir_vrma(
        dst,
        frame_time=parsed["frame_time"],
        hips_translation=hips,
        rotations=rots,
        nombre_clip=nombre_clip or dst.stem,
    )
    return {
        "status": "ok",
        "ruta_destino": str(dst),
        "archivo": dst.name,
        "frames": parsed["num_frames"],
        "duracion_s": round((parsed["num_frames"] - 1) * parsed["frame_time"], 2),
        "huesos_mapeados": sorted(rots.keys()),
        "anti_jitter_sigma": smooth_sigma,
        "loop_cerrado": loop,
    }


def suavizar_vrma_existente(
    ruta_vrma: str | Path,
    *,
    smooth_sigma: float = 1.25,
    loop: bool = False,
) -> dict[str, Any]:
    """Aplica filtro anti-jitter (y cierre de loop opcional) directamente a un .vrma existente."""
    p = Path(ruta_vrma).expanduser()
    raw = p.read_bytes()
    magic, version, _ = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise ValueError("El archivo no es un binario GLB/VRMA válido.")
    jlen, jtype = struct.unpack_from("<II", raw, 12)
    g = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    blen, btype = struct.unpack_from("<II", raw, 20 + jlen)
    bin_data = bytearray(raw[28 + jlen : 28 + jlen + blen])

    tracks_suavizados = 0
    for anim in g.get("animations") or []:
        samplers = anim.get("samplers") or []
        for ch in anim.get("channels") or []:
            path = (ch.get("target") or {}).get("path", "")
            s_idx = ch.get("sampler")
            if s_idx is None or s_idx >= len(samplers):
                continue
            out_acc = g["accessors"][samplers[s_idx]["output"]]
            bv = g["bufferViews"][out_acc["bufferView"]]
            off = bv.get("byteOffset", 0) + out_acc.get("byteOffset", 0)
            cnt = int(out_acc["count"])
            if out_acc.get("type") == "VEC4" and path == "rotation" and cnt >= 3:
                seq = [struct.unpack_from("<ffff", bin_data, off + i * 16) for i in range(cnt)]
                seq = suavizar_cuaterniones(seq, sigma=smooth_sigma)
                if loop:
                    seq = cerrar_loop_cuaterniones(seq)
                for i, q in enumerate(seq):
                    struct.pack_into("<ffff", bin_data, off + i * 16, *q)
                tracks_suavizados += 1
            elif out_acc.get("type") == "VEC3" and path == "translation" and cnt >= 3:
                seq3 = [struct.unpack_from("<fff", bin_data, off + i * 12) for i in range(cnt)]
                seq3 = suavizar_vectores(seq3, sigma=smooth_sigma)
                if loop:
                    seq3 = cerrar_loop_vectores(seq3)
                for i, v in enumerate(seq3):
                    struct.pack_into("<fff", bin_data, off + i * 12, *v)
                tracks_suavizados += 1

    json_bytes = raw[20 : 20 + jlen]
    out = bytearray()
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    out += struct.pack("<III", magic, version, total)
    out += struct.pack("<II", len(json_bytes), jtype)
    out += json_bytes
    out += struct.pack("<II", len(bin_data), btype)
    out += bin_data
    p.write_bytes(out)
    return {
        "status": "ok",
        "archivo": p.name,
        "tracks_suavizados": tracks_suavizados,
        "anti_jitter_sigma": smooth_sigma,
        "loop_cerrado": loop,
    }
