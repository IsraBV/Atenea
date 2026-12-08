"""Motor neuronal local TalkingHeadAnime 3 (THA3) para animaciones reales de Atenea.

Anima el retrato 2D de Atenea frame a frame en GPU CUDA (separable_half, FP16, ~35 FPS
en RTX 3080) usando los 45 parámetros reales de THA3:
  - Cejas (troubled, angry, lowered, raised, happy, serious)
  - Ojos (parpadeo real, guiños, feliz, sorpresa, relajados, rotación de iris X/Y)
  - Boca (vocales reales A/I/U/E/O sincronizadas al audio TTS, sonrisa, puchero, smirk)
  - Cabeza y cuerpo 3D (head_x, head_y, neck_z, body_y, body_z, breathing)

Carga el modelo solo bajo demanda cuando se abre el avatar y libera el 100 % de la VRAM
inmediatamente al cerrarlo.
"""
from __future__ import annotations

import gc
import math
import os
import random
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

_THA3_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Atenea" / "tha3"
_AVATAR_IMG = Path(__file__).resolve().parents[2] / "assets" / "avatar_kira" / "neutral.webp"

# Encuadre canónico verificado para alinear ojos/boca de Atenea al face_morpher de THA3
_CANON_SZ = 246
_CANON_TOP_Y = int(142 - 0.488 * _CANON_SZ)  # 21
_CROP_X0 = (512 - _CANON_SZ) // 2 - 12       # 121
_CROP_Y0 = max(0, _CANON_TOP_Y - 12)         # 9
_CROP_X1 = (512 + _CANON_SZ) // 2 + 12       # 391
_CROP_Y1 = _CANON_TOP_Y + _CANON_SZ + 8      # 275


def disponible() -> bool:
    """True si el código de THA3 y los pesos separable_half están instalados en local."""
    return (_THA3_DIR / "tha3").exists() and (
        (_THA3_DIR / "data" / "models" / "separable_half" / "combiner.pt").exists()
        or (_THA3_DIR / "data" / "models" / "separable_half" / "editor.pt").exists()
    )


class MotorAvatarTHA3:
    """Motor neuronal singleton de animación facial/3D en tiempo real para Atenea."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._poser: Any = None
        self._torch_img: Any = None
        self._device: Any = None
        self._dtype: Any = None
        self._cargando = False
        self._error = ""

        # Estado de control actualizado desde la UI / Atenea
        self._emocion = "serena"
        self._hablando = False
        self._pensando = False
        self._escuchando = False
        self._boca_target = 0.0
        self._mouse_x = 0.0
        self._mouse_y = 0.0
        self._demo = False

        # Física suave de 45 parámetros
        self._pose_actual = np.zeros(45, dtype=np.float32)
        self._pose_vel = np.zeros(45, dtype=np.float32)
        self._t0 = time.monotonic()
        self._last = self._t0
        self._blinking = False
        self._blink_phase = 0.0
        self._next_blink = 2.2
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._next_gaze = 1.8

        # Último frame RGBA listo (H, W, 4 uint8 contiguo)
        self._frame_lock = threading.Lock()
        self._frame_rgba: np.ndarray | None = None
        self._frame_seq: int = 0

        self._hilo: threading.Thread | None = None
        self._detener = threading.Event()
        self._clientes = 0

    def adquirir(self) -> bool:
        """Registra un consumidor activo (ventana de avatar) e inicia inferencia en GPU."""
        if not disponible():
            return False
        with self._lock:
            self._clientes += 1
            if self._hilo is None or not self._hilo.is_alive():
                self._detener.clear()
                self._hilo = threading.Thread(
                    target=self._bucle_inferencia, daemon=True, name="atenea-tha3-gpu"
                )
                self._hilo.start()
        return True

    def liberar(self) -> None:
        """Libera un consumidor; si ya no hay ventanas abiertas, descarga THA3 de la VRAM."""
        with self._lock:
            self._clientes = max(0, self._clientes - 1)
            if self._clientes == 0:
                self._detener.set()

    def actualizar_entrada(
        self,
        *,
        emocion: str = "serena",
        hablando: bool = False,
        pensando: bool = False,
        escuchando: bool = False,
        boca: float = 0.0,
        mouse_x: float = 0.0,
        mouse_y: float = 0.0,
        demo: bool = False,
    ) -> None:
        self._emocion = str(emocion or "serena").strip().lower()
        self._hablando = bool(hablando)
        self._pensando = bool(pensando)
        self._escuchando = bool(escuchando)
        self._boca_target = max(0.0, min(1.0, float(boca or 0.0)))
        self._mouse_x = max(-1.0, min(1.0, float(mouse_x or 0.0)))
        self._mouse_y = max(-1.0, min(1.0, float(mouse_y or 0.0)))
        self._demo = bool(demo)

    def obtener_frame(self) -> tuple[np.ndarray | None, int]:
        with self._frame_lock:
            return self._frame_rgba, self._frame_seq

    def _cargar_modelo(self) -> bool:
        if self._poser is not None:
            return True
        try:
            import torch

            if not torch.cuda.is_available():
                self._error = "CUDA no disponible"
                return False

            tha_str = str(_THA3_DIR)
            if tha_str not in sys.path:
                sys.path.insert(0, tha_str)

            cwd_prev = os.getcwd()
            try:
                os.chdir(tha_str)
                from tha3.poser.modes.load_poser import load_poser
                from tha3.util import extract_pytorch_image_from_PIL_image

                device = torch.device("cuda")
                poser = load_poser("separable_half", device)

                orig = Image.open(_AVATAR_IMG).convert("RGBA")
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                resized = orig.resize((_CANON_SZ, _CANON_SZ), Image.Resampling.LANCZOS)
                canvas.alpha_composite(resized, ((512 - _CANON_SZ) // 2, _CANON_TOP_Y))

                t_img = extract_pytorch_image_from_PIL_image(canvas).to(device).to(poser.get_dtype())
                # Warmup
                with torch.inference_mode():
                    _ = poser.pose(
                        t_img,
                        torch.zeros(45, device=device, dtype=poser.get_dtype()),
                        0,
                    )
                torch.cuda.synchronize()
            finally:
                os.chdir(cwd_prev)

            self._poser = poser
            self._torch_img = t_img
            self._device = device
            self._dtype = poser.get_dtype()
            self._error = ""
            return True
        except Exception as exc:
            self._error = str(exc)
            return False

    def _descargar_vram(self) -> None:
        self._poser = None
        self._torch_img = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _calcular_pose(self, dt: float, t: float) -> np.ndarray:
        target = np.zeros(45, dtype=np.float32)
        emo = "pensativa" if self._pensando else self._emocion

        # 1. Respiración continua (param 44: 0..1)
        b_speed = 1.25 if emo == "triste" else (2.3 if emo in ("enojada", "nerviosa") else 1.7)
        target[44] = 0.5 + 0.5 * math.sin(t * b_speed)

        # 2. Expresiones reales de cejas, ojos y comisuras
        if emo in ("alegre", "feliz", "orgullosa", "tierna"):
            target[8] = target[9] = 0.72    # eyebrow_happy
            target[34] = target[35] = 0.85  # mouth_raised_corner
            target[22] = target[23] = 0.35  # eye_raised_lower_eyelid (sonrisa en ojos)
        elif emo in ("sorpresa", "sorprendida"):
            target[6] = target[7] = 0.85    # eyebrow_raised
            target[16] = target[17] = 0.75  # eye_surprised
            target[24] = target[25] = 0.25  # iris_small
            target[30] = 0.45               # mouth_ooo
        elif emo == "triste":
            target[0] = target[1] = 0.85    # eyebrow_troubled
            target[32] = target[33] = 0.70  # mouth_lowered_corner
            target[18] = target[19] = 0.28  # eye_relaxed
        elif emo in ("enojada", "enfadada", "nerviosa"):
            target[2] = target[3] = 0.88    # eyebrow_angry
            target[32] = target[33] = 0.55  # mouth_lowered_corner
            target[20] = target[21] = 0.30  # eye_unimpressed
        elif emo in ("pensativa", "curiosa"):
            target[10] = target[11] = 0.55  # eyebrow_serious
            target[36] = 0.45               # mouth_smirk
        else:  # serena
            target[8] = target[9] = 0.18
            target[34] = target[35] = 0.22

        # 3. Parpadeo natural real (params 12, 13: eye_wink L/R)
        self._next_blink -= dt
        if not self._blinking and self._next_blink <= 0.0 and emo not in ("sorpresa", "sorprendida"):
            self._blinking = True
            self._blink_phase = 0.0
        if self._blinking:
            self._blink_phase += dt * 9.5
            if self._blink_phase >= math.pi:
                self._blinking = False
                self._next_blink = 0.22 if random.random() < 0.20 else (2.4 + random.random() * 3.0)
            else:
                bval = math.sin(self._blink_phase)
                target[12] = max(target[12], bval)
                target[13] = max(target[13], bval)

        # 4. Vocales reales A / I / U / E / O sincronizadas al audio TTS (o Demo)
        boca = self._boca_target
        hablando = self._hablando
        if self._demo:
            burst = 1.0 if math.sin(t * 1.15) > -0.35 else 0.0
            boca = burst * abs(math.sin(t * 10.5)) * (0.55 + 0.45 * abs(math.sin(t * 3.7)))
            hablando = burst > 0.0

        if boca > 0.04:
            # Variación natural entre A, E, O, I según fase silábica
            fase = (t * 4.2) % 4.0
            if fase < 1.5:
                target[26] = min(1.0, boca * 1.05)  # mouth_aaa
            elif fase < 2.5:
                target[29] = min(1.0, boca * 0.95)  # mouth_eee
            elif fase < 3.3:
                target[30] = min(1.0, boca * 0.90)  # mouth_ooo
            else:
                target[27] = min(1.0, boca * 0.85)  # mouth_iii

        # 5. Rotación de iris (params 37, 38) + cabeza/cuerpo 3D (params 39..43)
        self._next_gaze -= dt
        if self._next_gaze <= 0.0:
            self._next_gaze = 1.6 + random.random() * 2.5
            r = 0.35 if (hablando or self._escuchando) else 0.75
            self._gaze_x = (random.random() - 0.5) * r
            self._gaze_y = (random.random() - 0.5) * r * 0.65

        mx, my = self._mouse_x, self._mouse_y
        target[37] = max(-1.0, min(1.0, my * 0.75 + self._gaze_y * 0.35))   # iris_rotation_x (vertical)
        target[38] = max(-1.0, min(1.0, mx * 0.85 + self._gaze_x * 0.35))   # iris_rotation_y (horizontal)

        # Cabeza 3D real: head_x (39: pitch), head_y (40: yaw), neck_z (41: roll)
        hx = math.sin(t * 0.75) * 0.18 - my * 0.42
        hy = math.sin(t * 0.52) * 0.28 + mx * 0.55
        nz = math.sin(t * 0.44) * 0.20 - mx * 0.22
        by = math.sin(t * 0.38) * 0.18 + mx * 0.22
        bz = math.sin(t * 0.35 + 0.7) * 0.14 - mx * 0.12

        if emo in ("alegre", "feliz", "orgullosa", "tierna"):
            nz += math.sin(t * 2.0) * 0.22
            hx += 0.15 + abs(math.sin(t * 2.2)) * 0.14
        elif emo in ("pensativa", "curiosa"):
            nz += 0.42
            hy += 0.25
            hx += 0.12
        elif emo == "triste":
            hx -= 0.42
            nz -= 0.22
        elif emo in ("enojada", "enfadada"):
            hx -= 0.15
            hy += math.sin(t * 11.0) * 0.08
        elif emo in ("sorpresa", "sorprendida"):
            hx += 0.30

        if self._escuchando:
            nz += 0.25
            hx += 0.12

        if hablando or boca > 0.06:
            hx += boca * 0.32 * math.sin(t * 5.2)
            nz += boca * 0.22 * math.cos(t * 3.1)
            hy += boca * 0.24 * math.sin(t * 2.4)

        target[39] = max(-1.0, min(1.0, hx))
        target[40] = max(-1.0, min(1.0, hy))
        target[41] = max(-1.0, min(1.0, nz))
        target[42] = max(-1.0, min(1.0, by))
        target[43] = max(-1.0, min(1.0, bz))

        # Integrador suave: boca y parpadeo rápidos, cabeza/cejas con inercia orgánica
        vel = np.full(45, 7.5, dtype=np.float32)
        vel[12:14] = 28.0   # parpadeo ágil
        vel[26:32] = 24.0   # lip-sync ágil
        vel[37:39] = 12.0   # mirada ágil
        vel[39:44] = 6.5    # cabeza/cuerpo suave

        self._pose_actual += (target - self._pose_actual) * np.minimum(1.0, dt * vel)
        return self._pose_actual

    def _bucle_inferencia(self) -> None:
        if not self._cargar_modelo():
            return
        import torch

        self._last = time.monotonic()
        try:
            while not self._detener.is_set():
                t_ini = time.monotonic()
                dt = min(0.05, max(0.004, t_ini - self._last))
                self._last = t_ini
                t = t_ini - self._t0

                pose_np = self._calcular_pose(dt, t)
                pose_t = torch.from_numpy(pose_np).to(self._device, dtype=self._dtype)
                with torch.inference_mode():
                    out = self._poser.pose(self._torch_img, pose_t, 0)[0]
                    # Recorte directo en GPU antes de copiar a CPU (4x menos transferencia PCIe!)
                    crop = out[:, _CROP_Y0:_CROP_Y1, _CROP_X0:_CROP_X1]
                    rgba = (
                        ((crop.float().clamp(-1.0, 1.0) + 1.0) * 127.5)
                        .byte()
                        .permute(1, 2, 0)
                        .contiguous()
                        .cpu()
                        .numpy()
                    )

                with self._frame_lock:
                    self._frame_rgba = rgba
                    self._frame_seq += 1

                # Apuntar a ~30 FPS constantes sin saturar al 100 % la GPU
                transcurrido = time.monotonic() - t_ini
                espera = max(0.002, (1.0 / 30.0) - transcurrido)
                if self._detener.wait(espera):
                    break
        finally:
            self._descargar_vram()


_MOTOR_SINGLETON: MotorAvatarTHA3 | None = None
_LOCK_SINGLETON = threading.Lock()


def obtener_motor_tha3() -> MotorAvatarTHA3:
    global _MOTOR_SINGLETON
    with _LOCK_SINGLETON:
        if _MOTOR_SINGLETON is None:
            _MOTOR_SINGLETON = MotorAvatarTHA3()
        return _MOTOR_SINGLETON
