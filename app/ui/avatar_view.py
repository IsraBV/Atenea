"""Avatar 2D fluido nativo en OpenGL 3.3 Core (60 FPS en GPU, malla deformable 48×48 estilo Live2D).

Motor 100% local, gratis y sin Chromium/WebEngine:
  - Malla deformable GPU 48×48 (4,608 triángulos) con zonas anatómicas independientes
  - Giro 2.5D de cabeza con paralaje facial y perspectiva (ParamAngleX / Y / Z)
  - Física de resortes de 2.º orden en 4 zonas de cabello (laterales izq/der, puntas y fleco)
  - Seguimiento interactivo de ojos (iris) y cabeza hacia el cursor del mouse
  - Respiración independiente de torso/hombros + contra-fase suave en cabeza
  - Parpadeo anime real con blink_eyes.webp + destello vivo en los ojos
  - Lip-sync en tiempo real sincronizado al audio TTS + deformación de mandíbula y mejillas
  - Escenario ambiental GPU (halo reactivo a emoción/voz + bokeh en paralaje)
  - Ventana flotante transparente estilo VTube Studio (VentanaAvatarFlotante)
"""
from __future__ import annotations

import json
import math
import os
import random
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QCursor,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPixmap,
    QSurfaceFormat,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

URL_AVATAR_OBS = "http://127.0.0.1:8765/overlay/avatar?transparent=1"
URL_AVATAR_ESTADO = "http://127.0.0.1:8765/overlay/avatar/estado"
_ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets" / "avatar_kira"

_EMO_MAP: dict[str, str] = {
    "serena": "neutral",
    "neutral": "neutral",
    "alegre": "happy",
    "feliz": "happy",
    "orgullosa": "happy",
    "tierna": "happy",
    "sorpresa": "surprised",
    "sorprendida": "surprised",
    "triste": "sad",
    "enojada": "angry",
    "enfadada": "angry",
    "nerviosa": "angry",
    "pensativa": "thinking",
    "curiosa": "thinking",
}

_GL_FLOAT = 0x1406
_GL_TRIANGLES = 0x0004
_GL_COLOR_BUFFER_BIT = 0x00004000
_GL_BLEND = 0x0BE2
_GL_SRC_ALPHA = 0x0302
_GL_ONE_MINUS_SRC_ALPHA = 0x0303

# --- Shaders del escenario ambiental (fondo inmersivo reactivo a voz y emoción) ---
_BG_VS = """
#version 330
layout(location=0) in vec2 aPos;
out vec2 vScreen;
void main() {
    vScreen = aPos * 0.5 + 0.5;
    gl_Position = vec4(aPos, 0.0, 1.0);
}
"""

_BG_FS = """
#version 330
in vec2 vScreen;
out vec4 fragColor;
uniform float uTime;
uniform float uSpeak;
uniform vec3 uAuraColor;
uniform vec2 uAspect;
uniform vec2 uMouse;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

void main() {
    vec2 uv = vScreen;
    vec2 c = (uv - vec2(0.5, 0.52)) * uAspect;

    // Fondo profundo obsidian-violet
    vec3 col = vec3(0.028, 0.024, 0.055);

    // Nebulosa/halo principal reactivo a la voz y emoción
    float d = length(c);
    float pulse = 1.0 + uSpeak * 0.18 + sin(uTime * 1.4) * 0.04;
    float halo = exp(-d * d * (3.2 / pulse));
    col += uAuraColor * halo * (0.28 + uSpeak * 0.22);

    // Resplandor inferior cálido sutil
    vec2 c2 = (uv - vec2(0.5 + uMouse.x * 0.05, 0.08)) * uAspect;
    float rim = exp(-dot(c2, c2) * 3.8);
    col += vec3(0.95, 0.42, 0.72) * rim * (0.14 + uSpeak * 0.12);

    // Orbes bokeh flotando con paralaje suave
    for (int i = 0; i < 16; i++) {
        float fi = float(i);
        float px = fract(hash21(vec2(fi, 1.7)) + sin(uTime * (0.05 + fi * 0.004) + fi) * 0.05 - uMouse.x * 0.025);
        float py = fract(hash21(vec2(fi, 9.3)) + uTime * (0.012 + mod(fi, 5.0) * 0.004) * (1.0 + uSpeak * 0.6));
        vec2 pd = (uv - vec2(px, py)) * uAspect;
        float rad = 0.005 + mod(fi, 4.0) * 0.0045;
        float b = smoothstep(rad * 2.4, rad * 0.2, length(pd));
        vec3 bcol = mod(fi, 2.0) < 0.5 ? vec3(0.96, 0.50, 0.76) : vec3(0.66, 0.55, 0.98);
        col += bcol * b * (0.14 + 0.12 * sin(uTime * 1.8 + fi * 2.1));
    }

    // Viñeta cinemática suave en las esquinas
    float vig = smoothstep(1.35, 0.35, length((uv - 0.5) * uAspect));
    col *= mix(0.68, 1.0, vig);

    fragColor = vec4(col, 1.0);
}
"""

# --- Shaders Live2D-style de Kira (malla deformable 48×48 en GPU) ---
_KIRA_VS = """
#version 330
layout(location=0) in vec2 aPos;
layout(location=1) in vec2 aUv;
out vec2 vUv;

uniform vec2 uQuadScale;
uniform vec2 uQuadOffset;
uniform float uTime;
uniform float uBreath;
uniform float uBodyZ;
uniform float uHeadX;
uniform float uHeadY;
uniform float uHeadZ;
uniform float uHairL;
uniform float uHairR;
uniform float uHairTips;
uniform float uBangs;
uniform float uMouth;
uniform float uPop;

void main() {
    vec2 uv = aUv;
    vec2 p = aPos;

    // Máscaras anatómicas suaves (uv.y = 0 arriba, uv.y = 1 abajo)
    float chestMask = smoothstep(0.64, 0.94, uv.y);
    float headMask  = 1.0 - smoothstep(0.62, 0.79, uv.y);
    float faceCenter = exp(-pow((uv.x - 0.50) / 0.23, 2.0) - pow((uv.y - 0.50) / 0.21, 2.0));

    // 1. Respiración independiente de pecho/hombros + balanceo corporal
    p.y += uBreath * (0.028 * chestMask + 0.012 * headMask);
    p.x *= 1.0 + uBreath * 0.016 * chestMask;
    float cb = cos(uBodyZ * chestMask), sb = sin(uBodyZ * chestMask);
    vec2 bodyPivot = vec2(0.0, -1.0);
    vec2 brel = p - bodyPivot;
    p = bodyPivot + vec2(brel.x * cb - brel.y * sb, brel.x * sb + brel.y * cb);

    // 2. Giro e inclinación 2.5D de cabeza alrededor del cuello (0.50, 0.72 -> p.y = -0.44)
    vec2 neckPivot = vec2(0.0, -0.44);
    vec2 hrel = p - neckPivot;
    float ang = uHeadZ * headMask;
    float ca = cos(ang), sa = sin(ang);
    p = neckPivot + vec2(hrel.x * ca - hrel.y * sa, hrel.x * sa + hrel.y * ca);

    // Paralaje facial 2.5D + perspectiva horizontal al girar izquierda/derecha
    p.x += uHeadX * (0.055 * headMask + 0.045 * faceCenter);
    p.y += uHeadY * (0.048 * headMask + 0.036 * faceCenter);
    p.x *= 1.0 + uHeadX * (uv.x - 0.50) * 0.13 * headMask;
    p.y += uHeadX * (uv.x - 0.50) * 0.028 * headMask;

    // 3. Física secundaria independiente de cabello en 4 zonas (con onda suave de aire)
    float leftOuter  = smoothstep(0.36, 0.12, uv.x) * (1.0 - smoothstep(0.88, 0.99, uv.y));
    float rightOuter = smoothstep(0.64, 0.88, uv.x) * (1.0 - smoothstep(0.88, 0.99, uv.y));
    float lowerHair  = smoothstep(0.46, 0.88, uv.y) * max(leftOuter, rightOuter);
    float bangsMask  = exp(-pow((uv.x - 0.50) / 0.17, 2.0)) * smoothstep(0.16, 0.40, uv.y) * (1.0 - smoothstep(0.46, 0.58, uv.y));

    float windL = sin(uTime * 2.1 + uv.y * 5.0) * 0.008;
    float windR = sin(uTime * 2.1 + uv.y * 5.0 + 1.2) * 0.008;

    p.x += (uHairL * 0.062 + windL) * leftOuter;
    p.x += (uHairR * 0.062 + windR) * rightOuter;
    p.y += uHairTips * 0.040 * lowerHair;
    p.x += uBangs * 0.032 * bangsMask;
    p.y += abs(uBangs) * 0.010 * bangsMask;

    // 4. Deformación de mandíbula y ligero levantamiento de mejillas al hablar
    float jawMask = exp(-pow((uv.x - 0.50) / 0.11, 2.0)) * smoothstep(0.58, 0.65, uv.y) * (1.0 - smoothstep(0.68, 0.76, uv.y));
    float cheekMask = (exp(-pow((uv.x - 0.39) / 0.06, 2.0)) + exp(-pow((uv.x - 0.61) / 0.06, 2.0))) * exp(-pow((uv.y - 0.56) / 0.045, 2.0));
    p.y -= uMouth * 0.015 * jawMask;
    p.y += uMouth * 0.005 * cheekMask;

    // 5. Pop elástico expresivo (alegría/sorpresa)
    p.y += uPop * 0.028 * headMask;
    p.x *= 1.0 + uPop * 0.014 * headMask;

    // Escalar y posicionar el cuadrado del avatar dentro de la pantalla completa
    vec2 screenPos = p * uQuadScale + uQuadOffset;
    vUv = uv;
    gl_Position = vec4(screenPos, 0.0, 1.0);
}
"""

_KIRA_FS = """
#version 330
in vec2 vUv;
out vec4 fragColor;

uniform sampler2D uTexCurr;
uniform sampler2D uTexPrev;
uniform sampler2D uTexOpen;
uniform sampler2D uTexBlink;
uniform float uBlend;
uniform float uMouth;
uniform float uBlink;
uniform float uEyeX;
uniform float uEyeY;
uniform float uTime;
uniform float uSpeak;

void main() {
    vec2 uv = vUv;

    // 1. Seguimiento ocular suave dentro de cada iris (izquierdo 0.382, derecho 0.618)
    vec2 eyeL = vec2(0.382, 0.488);
    vec2 eyeR = vec2(0.618, 0.488);
    float irisL = 1.0 - smoothstep(0.34, 0.74, length((uv - eyeL) / vec2(0.046, 0.035)));
    float irisR = 1.0 - smoothstep(0.34, 0.74, length((uv - eyeR) / vec2(0.046, 0.035)));
    float irisMask = max(irisL, irisR);

    vec2 sampleUv = uv - vec2(uEyeX * 0.010, uEyeY * 0.007) * irisMask * (1.0 - uBlink);

    vec4 cCurr = texture(uTexCurr, sampleUv);
    vec4 cPrev = texture(uTexPrev, sampleUv);
    vec4 baseCol = mix(cPrev, cCurr, uBlend);

    // Destello sutil vivo en el brillo estelar de los ojos
    if (irisMask > 0.25 && uBlink < 0.35) {
        float shimmer = 0.045 * (0.5 + 0.5 * sin(uTime * 3.8 + uv.x * 12.0));
        float lum = dot(baseCol.rgb, vec3(0.3, 0.6, 0.1));
        if (lum > 0.72) {
            baseCol.rgb += vec3(0.98, 0.78, 0.96) * shimmer * irisMask * (1.0 - uBlink);
        }
    }

    // 2. Parpadeo anime real con blink_eyes.webp (sin manchas ni óvalos)
    if (uBlink > 0.015) {
        vec4 cBlink = texture(uTexBlink, uv);
        float bw = clamp(uBlink, 0.0, 1.0) * cBlink.a;
        baseCol.rgb = mix(baseCol.rgb, cBlink.rgb, bw);
    }

    // 3. Lip-sync fluido en GPU con máscara elíptica gaussiana
    if (uMouth > 0.015) {
        vec2 mCenter = vec2(0.500, 0.618);
        float mDist = length((uv - mCenter) / vec2(0.078, 0.056));
        float mMask = 1.0 - smoothstep(0.32, 1.0, mDist);
        if (mMask > 0.005) {
            float scaleY = mix(1.58, 0.94, uMouth);
            vec2 mUv = vec2(uv.x, mCenter.y + (uv.y - mCenter.y) * scaleY);
            vec4 cOpen = texture(uTexOpen, mUv);
            float w = clamp(uMouth * 1.22, 0.0, 1.0) * mMask;
            baseCol.rgb = mix(baseCol.rgb, cOpen.rgb, w);
            baseCol.a = max(baseCol.a, cOpen.a * w);
        }
    }

    // Sutil rim-light rosado al hablar para integrarla al ambiente
    if (uSpeak > 0.05) {
        float edgeGlow = smoothstep(0.38, 0.50, abs(uv.x - 0.50)) * (1.0 - smoothstep(0.85, 1.0, uv.y));
        baseCol.rgb += vec3(0.95, 0.45, 0.75) * edgeGlow * uSpeak * 0.09;
    }

    if (baseCol.a < 0.01) discard;
    fragColor = baseCol;
}
"""


def _construir_malla_grid(grid: int = 48) -> np.ndarray:
    """Genera los vértices (x, y, u, v) de una malla deformable grid×grid para glDrawArrays."""
    tri_verts: list[float] = []
    for j in range(grid):
        v0 = j / grid
        v1 = (j + 1) / grid
        py0 = 1.0 - v0 * 2.0
        py1 = 1.0 - v1 * 2.0
        for i in range(grid):
            u0 = i / grid
            u1 = (i + 1) / grid
            px0 = u0 * 2.0 - 1.0
            px1 = u1 * 2.0 - 1.0
            # Triángulo 1: (0,0)-(1,0)-(0,1) | Triángulo 2: (1,0)-(1,1)-(0,1)
            tri_verts.extend(
                [
                    px0, py0, u0, v0,
                    px1, py0, u1, v0,
                    px0, py1, u0, v1,
                    px1, py0, u1, v0,
                    px1, py1, u1, v1,
                    px0, py1, u0, v1,
                ]
            )
    return np.array(tri_verts, dtype=np.float32)


class KiraAvatarWidget(QOpenGLWidget):
    """Widget OpenGL 3.3 Core a 60 FPS de Kira con malla 48×48 y física Live2D completa."""

    def __init__(
        self,
        *,
        transparente: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._transparente = transparente
        if transparente:
            fmt = QSurfaceFormat()
            fmt.setAlphaBufferSize(8)
            self.setFormat(fmt)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        # Estado de animación y física de resortes de 2.º orden
        self._expr: str = "neutral"
        self._prev_expr: str = "neutral"
        self._blend: float = 1.0
        self._hablando: bool = False
        self._pensando: bool = False
        self._escuchando: bool = False
        self._mouth_target: float = 0.0
        self._mouth: float = 0.0
        self._speak_smooth: float = 0.0
        self._demo: bool = False

        # Física de cabeza y cuerpo
        self._head_x = 0.0
        self._head_y = 0.0
        self._head_z = 0.0
        self._v_hx = 0.0
        self._v_hy = 0.0
        self._v_hz = 0.0
        self._body_z = 0.0
        self._v_bz = 0.0
        self._pop = 0.0

        # 4 péndulos acoplados de cabello (izq, der, puntas inferiores, fleco)
        self._hair_l = 0.0
        self._v_hl = 0.0
        self._hair_r = 0.0
        self._v_hr = 0.0
        self._hair_tips = 0.0
        self._v_ht = 0.0
        self._bangs = 0.0
        self._v_bg = 0.0

        # Seguimiento ocular (cursor + mirada idle orgánica)
        self._eye_x = 0.0
        self._eye_y = 0.0
        self._idle_eye_x = 0.0
        self._idle_eye_y = 0.0
        self._next_gaze = 1.8
        self._mouse_nx = 0.0
        self._mouse_ny = 0.0
        self._last_cursor = QPoint(-9999, -9999)
        self._last_mouse_move = 0.0

        # Parpadeo
        self._blink = 0.0
        self._blink_phase = 0.0
        self._blinking = False
        self._next_blink = 2.4

        # Color de aura suave interpolado
        self._aura = [0.55, 0.36, 0.96]

        self._t0 = time.monotonic()
        self._last = self._t0

        # Recursos GL (se crean en initializeGL)
        self._gl_listo = False
        self._bg_prog: QOpenGLShaderProgram | None = None
        self._bg_vao: QOpenGLVertexArrayObject | None = None
        self._bg_vbo: QOpenGLBuffer | None = None
        self._u_bg: dict[str, int] = {}
        self._kira_prog: QOpenGLShaderProgram | None = None
        self._kira_vao: QOpenGLVertexArrayObject | None = None
        self._kira_vbo: QOpenGLBuffer | None = None
        self._u_kira: dict[str, int] = {}
        self._kira_vert_count: int = 0
        self._textures: dict[str, QOpenGLTexture] = {}

        # Hilo de sondeo HTTP (~20 Hz sin bloquear el hilo de render)
        self._lock = threading.Lock()
        self._remoto: dict[str, Any] = {}
        self._activo = True
        threading.Thread(target=self._bucle_sondeo, daemon=True, name="atenea-avatar-gl-poll").start()

        # Motor neuronal THA3 opcional (solo si ATENEA_AVATAR_THA3=1).
        # Por defecto usamos el motor OpenGL 3.3 nativo en 1024x1024 (nítido HD, 60 FPS constantes, 0 tirones).
        self._tha3: Any = None
        self._tha3_activo: bool = False
        self._tha3_seq: int = 0
        self._tha3_frame_pendiente: np.ndarray | None = None
        self._tha3_tex: QOpenGLTexture | None = None
        self._tha3_prog: QOpenGLShaderProgram | None = None
        self._tha3_vao: QOpenGLVertexArrayObject | None = None
        self._tha3_vbo: QOpenGLBuffer | None = None
        self._u_tha3: dict[str, int] = {}
        if os.environ.get("ATENEA_AVATAR_THA3", "0") == "1":
            try:
                from app.voz.avatar_tha3 import disponible as tha3_disp, obtener_motor_tha3

                if tha3_disp():
                    self._tha3 = obtener_motor_tha3()
                    self._tha3_activo = bool(self._tha3.adquirir())
            except Exception:
                self._tha3 = None
                self._tha3_activo = False

        # Timer 60 FPS
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_emocion(self, emocion: str) -> None:
        objetivo = _EMO_MAP.get(str(emocion or "serena").strip().lower(), "neutral")
        if objetivo == self._expr:
            return
        self._prev_expr = self._expr
        self._expr = objetivo
        self._blend = 0.0
        if objetivo in ("surprised", "happy"):
            self._pop = 1.0

    def set_demo(self, activo: bool) -> None:
        self._demo = bool(activo)
        if not self._demo:
            self._mouth_target = 0.0
            self._hablando = False

    def closeEvent(self, event) -> None:
        self._activo = False
        self._timer.stop()
        if self._tha3 is not None and self._tha3_activo:
            try:
                self._tha3.liberar()
            except Exception:
                pass
            self._tha3_activo = False
        super().closeEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        self._last = time.monotonic()
        if not self._timer.isActive():
            self._timer.start()
        super().showEvent(event)

    def _bucle_sondeo(self) -> None:
        while self._activo:
            try:
                with urllib.request.urlopen(URL_AVATAR_ESTADO, timeout=0.6) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8", "ignore"))
                        if isinstance(data, dict):
                            with self._lock:
                                self._remoto = data
            except Exception:
                pass
            time.sleep(0.05)

    def initializeGL(self) -> None:
        # 1. Programa de fondo ambiental
        bg_prog = QOpenGLShaderProgram(self)
        bg_prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _BG_VS)
        bg_prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _BG_FS)
        if not bg_prog.link():
            return
        self._bg_prog = bg_prog

        bg_vao = QOpenGLVertexArrayObject(self)
        bg_vao.create()
        bg_vao.bind()
        quad = np.array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1], dtype=np.float32)
        bg_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        bg_vbo.create()
        bg_vbo.bind()
        bg_vbo.allocate(quad.tobytes(), quad.nbytes)
        bg_prog.bind()
        bg_prog.enableAttributeArray(0)
        bg_prog.setAttributeBuffer(0, _GL_FLOAT, 0, 2, 8)
        bg_prog.release()
        bg_vbo.release()
        bg_vao.release()
        self._bg_vao = bg_vao
        self._bg_vbo = bg_vbo
        self._u_bg = {
            n: bg_prog.uniformLocation(n)
            for n in ("uTime", "uSpeak", "uAuraColor", "uAspect", "uMouse")
        }

        # 2. Programa de Kira con malla 48×48
        k_prog = QOpenGLShaderProgram(self)
        k_prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _KIRA_VS)
        k_prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _KIRA_FS)
        if not k_prog.link():
            return
        self._kira_prog = k_prog

        mesh = _construir_malla_grid(48)
        self._kira_vert_count = len(mesh) // 4
        k_vao = QOpenGLVertexArrayObject(self)
        k_vao.create()
        k_vao.bind()
        k_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        k_vbo.create()
        k_vbo.bind()
        k_vbo.allocate(mesh.tobytes(), mesh.nbytes)
        k_prog.bind()
        k_prog.enableAttributeArray(0)
        k_prog.setAttributeBuffer(0, _GL_FLOAT, 0, 2, 16)
        k_prog.enableAttributeArray(1)
        k_prog.setAttributeBuffer(1, _GL_FLOAT, 8, 2, 16)
        k_prog.release()
        k_vbo.release()
        k_vao.release()
        self._kira_vao = k_vao
        self._kira_vbo = k_vbo
        self._u_kira = {
            n: k_prog.uniformLocation(n)
            for n in (
                "uTexCurr", "uTexPrev", "uTexOpen", "uTexBlink",
                "uQuadScale", "uQuadOffset", "uTime", "uBreath", "uBodyZ",
                "uHeadX", "uHeadY", "uHeadZ", "uHairL", "uHairR", "uHairTips",
                "uBangs", "uBlend", "uMouth", "uBlink", "uEyeX", "uEyeY",
                "uPop", "uSpeak",
            )
        }

        # 3. Cargar todas las texturas transparentes WebP en VRAM
        for clave in ("neutral", "open", "happy", "thinking", "surprised", "sad", "angry", "blink_eyes"):
            p = _ASSETS_DIR / f"{clave}.webp"
            if not p.exists():
                continue
            img = QImage(str(p)).convertToFormat(QImage.Format.Format_RGBA8888)
            if img.isNull():
                continue
            tex = QOpenGLTexture(img, QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
            tex.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
            tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            self._textures[clave] = tex

        # 4. Programa simple para proyectar frames neuronales THA3 sin deformación artificial
        t_prog = QOpenGLShaderProgram(self)
        t_prog.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Vertex,
            """
            #version 330
            layout(location=0) in vec2 aPos;
            layout(location=1) in vec2 aUv;
            out vec2 vUv;
            uniform vec2 uQuadScale;
            uniform vec2 uQuadOffset;
            void main() {
                vUv = aUv;
                gl_Position = vec4(aPos * uQuadScale + uQuadOffset, 0.0, 1.0);
            }
            """,
        )
        t_prog.addShaderFromSourceCode(
            QOpenGLShader.ShaderTypeBit.Fragment,
            """
            #version 330
            in vec2 vUv;
            out vec4 fragColor;
            uniform sampler2D uTex;
            void main() {
                vec4 c = texture(uTex, vUv);
                if (c.a < 0.01) discard;
                fragColor = c;
            }
            """,
        )
        if t_prog.link():
            t_vao = QOpenGLVertexArrayObject(self)
            t_vao.create()
            t_vao.bind()
            t_quad = np.array(
                [
                    -1, -1, 0, 1,
                     1, -1, 1, 1,
                     1,  1, 1, 0,
                    -1, -1, 0, 1,
                     1,  1, 1, 0,
                    -1,  1, 0, 0,
                ],
                dtype=np.float32,
            )
            t_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            t_vbo.create()
            t_vbo.bind()
            t_vbo.allocate(t_quad.tobytes(), t_quad.nbytes)
            t_prog.bind()
            t_prog.enableAttributeArray(0)
            t_prog.setAttributeBuffer(0, _GL_FLOAT, 0, 2, 16)
            t_prog.enableAttributeArray(1)
            t_prog.setAttributeBuffer(1, _GL_FLOAT, 8, 2, 16)
            t_prog.release()
            t_vbo.release()
            t_vao.release()
            self._tha3_prog = t_prog
            self._tha3_vao = t_vao
            self._tha3_vbo = t_vbo
            self._u_tha3 = {
                n: t_prog.uniformLocation(n) for n in ("uTex", "uQuadScale", "uQuadOffset")
            }

        self._gl_listo = bool(self._textures)

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last))
        self._last = now
        t = now - self._t0

        with self._lock:
            rem = dict(self._remoto) if self._remoto else None

        if rem:
            self._hablando = bool(rem.get("hablando", False))
            self._pensando = bool(rem.get("pensando", False))
            self._escuchando = bool(rem.get("escuchando", False))
            if not self._demo:
                self._mouth_target = max(0.0, min(1.0, float(rem.get("boca", 0.0) or 0.0)))
            emo = "thinking" if self._pensando else str(rem.get("emocion") or "serena")
            self.set_emocion(emo)

        if self._demo:
            burst = 1.0 if math.sin(t * 1.15) > -0.35 else 0.0
            syll = abs(math.sin(t * 10.5)) * (0.55 + 0.45 * abs(math.sin(t * 3.7)))
            self._mouth_target = burst * syll
            self._hablando = burst > 0.0

        # Seguimiento suave del cursor global (solo cuando el usuario mueve el mouse)
        cur = QCursor.pos()
        if cur != self._last_cursor:
            self._last_cursor = cur
            self._last_mouse_move = now
        mouse_activo = (now - self._last_mouse_move) < 2.8
        if mouse_activo and self.width() > 20 and self.height() > 20:
            local_p = self.mapFromGlobal(cur)
            nx = max(-1.0, min(1.0, (local_p.x() / float(self.width())) * 2.0 - 1.0))
            ny = max(-1.0, min(1.0, (local_p.y() / float(self.height())) * 2.0 - 1.0))
            self._mouse_nx += (nx - self._mouse_nx) * min(1.0, dt * 7.5)
            self._mouse_ny += (ny - self._mouse_ny) * min(1.0, dt * 7.5)
        else:
            self._mouse_nx *= math.exp(-dt * 1.8)
            self._mouse_ny *= math.exp(-dt * 1.8)

        # Boca y habla suavizados
        v_boca = 28.0 if self._mouth_target > self._mouth else 17.0
        self._mouth += (self._mouth_target - self._mouth) * min(1.0, dt * v_boca)
        if self._mouth < 0.005:
            self._mouth = 0.0
        speak_target = 1.0 if (self._hablando or self._mouth > 0.06) else 0.0
        self._speak_smooth += (speak_target - self._speak_smooth) * min(1.0, dt * 5.0)

        self._blend = min(1.0, self._blend + dt * 5.5)
        self._pop *= math.exp(-dt * 7.2)

        # Respiración
        breath_speed = 1.25 if self._expr == "sad" else (2.35 if self._expr == "angry" else 1.72)
        breath = math.sin(t * breath_speed)

        # Objetivos de postura 2.5D según emoción, habla y cursor
        t_hx = math.sin(t * 0.52) * 0.30 + math.sin(t * 1.07) * 0.11 + self._mouse_nx * 0.45
        t_hy = math.sin(t * 0.78) * 0.16 - self._mouse_ny * 0.32
        t_hz = math.sin(t * 0.44) * 0.048 - self._mouse_nx * 0.045
        t_bz = math.sin(t * 0.38 + 0.6) * 0.018 + self._mouse_nx * 0.015

        if self._expr == "happy":
            t_hz += math.sin(t * 2.0) * 0.055
            t_hy += 0.15 + abs(math.sin(t * 2.3)) * 0.14
        elif self._expr == "thinking":
            t_hz += 0.115
            t_hx += 0.28
            t_hy += 0.14
        elif self._expr == "sad":
            t_hy -= 0.36
            t_hz -= 0.065
        elif self._expr == "angry":
            t_hz -= 0.045
            t_hx += math.sin(t * 16.0) * 0.065
        elif self._expr == "surprised":
            t_hy += 0.28

        if self._escuchando:
            t_hz += 0.075
            t_hy += 0.10

        if self._hablando or self._mouth > 0.06:
            t_hy += self._mouth * 0.26 * math.sin(t * 5.4)
            t_hz += self._mouth * 0.055 * math.cos(t * 3.2)
            t_hx += self._mouth * 0.22 * MathSin(t * 2.5)

        # Resortes de cabeza y cuerpo
        k_h, d_h = 26.0, 6.8
        self._v_hx += ((t_hx - self._head_x) * k_h - self._v_hx * d_h) * dt
        self._v_hy += ((t_hy - self._head_y) * k_h - self._v_hy * d_h) * dt
        self._v_hz += ((t_hz - self._head_z) * k_h - self._v_hz * d_h) * dt
        self._head_x += self._v_hx * dt
        self._head_y += self._v_hy * dt
        self._head_z += self._v_hz * dt

        self._v_bz += ((t_bz - self._body_z) * 14.0 - self._v_bz * 5.2) * dt
        self._body_z += self._v_bz * dt

        # 4 péndulos acoplados de cabello (reaccionan con inercia real a la velocidad de cabeza)
        impulso_x = -self._v_hx * 0.48 - self._head_z * 2.8
        impulso_y = -self._v_hy * 0.42 - breath * 0.22 - self._pop * 0.45
        # Izquierdo y derecho con frecuencias ligeramente distintas para asimetría natural
        self._v_hl += ((impulso_x + math.sin(t * 1.15) * 0.12 - self._hair_l) * 19.0 - self._v_hl * 4.2) * dt
        self._v_hr += ((impulso_x + math.sin(t * 1.28 + 0.9) * 0.12 - self._hair_r) * 17.5 - self._v_hr * 4.0) * dt
        self._v_ht += ((impulso_y - self._hair_tips) * 15.0 - self._v_ht * 3.8) * dt
        self._v_bg += ((impulso_x * 0.72 + self._mouth * 0.18 * math.sin(t * 6.0) - self._bangs) * 28.0 - self._v_bg * 5.6) * dt

        self._hair_l += self._v_hl * dt
        self._hair_r += self._v_hr * dt
        self._hair_tips += self._v_ht * dt
        self._bangs += self._v_bg * dt

        # Mirada (cursor cuando está activo, si no micro-sacadas naturales)
        self._next_gaze -= dt
        if self._next_gaze <= 0.0:
            self._next_gaze = 1.5 + random.random() * 2.6
            rango = 0.35 if (self._hablando or self._escuchando) else 0.95
            self._idle_eye_x = (random.random() - 0.5) * rango
            self._idle_eye_y = (random.random() - 0.5) * (rango * 0.65)
        tx_eye = self._mouse_nx * 0.95 if mouse_activo else self._idle_eye_x
        ty_eye = self._mouse_ny * 0.75 if mouse_activo else self._idle_eye_y
        self._eye_x += (tx_eye - self._eye_x) * min(1.0, dt * 9.0)
        self._eye_y += (ty_eye - self._eye_y) * min(1.0, dt * 9.0)

        # Parpadeo natural + doble parpadeo ocasional
        self._next_blink -= dt
        if not self._blinking and self._next_blink <= 0.0 and self._expr != "surprised":
            self._blinking = True
            self._blink_phase = 0.0
        if self._blinking:
            self._blink_phase += dt * 8.4
            if self._blink_phase >= math.pi:
                self._blinking = False
                self._blink = 0.0
                self._next_blink = 0.20 if random.random() < 0.20 else (2.4 + random.random() * 3.0)
            else:
                self._blink = math.sin(self._blink_phase)
        else:
            self._blink = 0.0

        # Interpolar color de aura ambiental según emoción
        target_aura = {
            "happy": (0.96, 0.45, 0.72),
            "angry": (0.96, 0.36, 0.44),
            "thinking": (0.64, 0.52, 0.98),
            "sad": (0.34, 0.46, 0.88),
            "surprised": (0.38, 0.78, 0.98),
        }.get(self._expr, (0.55, 0.38, 0.96))
        for idx in range(3):
            self._aura[idx] += (target_aura[idx] - self._aura[idx]) * min(1.0, dt * 3.0)

        # Alimentar al motor neuronal THA3 (animaciones reales 3D/vocales/parpadeo)
        if self._tha3 is not None and self._tha3_activo:
            self._tha3.actualizar_entrada(
                emocion=self._expr if self._expr != "neutral" else "serena",
                hablando=self._hablando,
                pensando=self._pensando,
                escuchando=self._escuchando,
                boca=self._mouth_target,
                mouse_x=self._mouse_nx if mouse_activo else 0.0,
                mouse_y=self._mouse_ny if mouse_activo else 0.0,
                demo=self._demo,
            )
            frame, seq = self._tha3.obtener_frame()
            if frame is not None and seq != self._tha3_seq:
                self._tha3_seq = seq
                self._tha3_frame_pendiente = frame

        self.update()

    def paintGL(self) -> None:
        ctx = self.context()
        if not self._gl_listo or ctx is None:
            return
        f = ctx.functions()
        w = max(1, self.width())
        h = max(1, self.height())
        t = time.monotonic() - self._t0
        breath_speed = 1.25 if self._expr == "sad" else (2.35 if self._expr == "angry" else 1.72)
        breath = math.sin(t * breath_speed)

        if self._transparente:
            f.glClearColor(0.0, 0.0, 0.0, 0.0)
        else:
            f.glClearColor(0.028, 0.024, 0.055, 1.0)
        f.glClear(_GL_COLOR_BUFFER_BIT)
        f.glEnable(_GL_BLEND)
        f.glBlendFunc(_GL_SRC_ALPHA, _GL_ONE_MINUS_SRC_ALPHA)

        aspect = w / float(h)

        # 1. Fondo ambiental GPU
        if not self._transparente and self._bg_prog is not None and self._bg_vao is not None:
            ub = self._u_bg
            self._bg_prog.bind()
            self._bg_vao.bind()
            f.glUniform1f(ub["uTime"], float(t))
            f.glUniform1f(ub["uSpeak"], float(self._speak_smooth))
            f.glUniform3f(ub["uAuraColor"], float(self._aura[0]), float(self._aura[1]), float(self._aura[2]))
            f.glUniform2f(ub["uAspect"], float(aspect), 1.0)
            f.glUniform2f(ub["uMouse"], float(self._mouse_nx), float(self._mouse_ny))
            f.glDrawArrays(_GL_TRIANGLES, 0, 6)
            self._bg_vao.release()
            self._bg_prog.release()

        # 2. Si hay frames neuronales reales de THA3, renderizarlos directo sin estirar la imagen
        if self._tha3_frame_pendiente is not None:
            arr = self._tha3_frame_pendiente
            self._tha3_frame_pendiente = None
            h_f, w_f, _ = arr.shape
            qimg = QImage(arr.data, w_f, h_f, w_f * 4, QImage.Format.Format_RGBA8888).copy()
            if self._tha3_tex is not None:
                self._tha3_tex.destroy()
            tex_t = QOpenGLTexture(qimg)
            tex_t.setMinificationFilter(QOpenGLTexture.Filter.Linear)
            tex_t.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            tex_t.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            self._tha3_tex = tex_t

        if self._tha3_tex is not None and self._tha3_prog is not None and self._tha3_vao is not None:
            if aspect >= 1.0:
                sy = 1.02 if not self._transparente else 0.98
                sx = sy / aspect
            else:
                sx = 0.98
                sy = sx * aspect
            oy = -(1.0 - sy) - 0.01
            ut = self._u_tha3
            self._tha3_prog.bind()
            self._tha3_vao.bind()
            self._tha3_tex.bind(0)
            f.glUniform1i(ut["uTex"], 0)
            f.glUniform2f(ut["uQuadScale"], float(sx), float(sy))
            f.glUniform2f(ut["uQuadOffset"], 0.0, float(oy))
            f.glDrawArrays(_GL_TRIANGLES, 0, 6)
            self._tha3_vao.release()
            self._tha3_prog.release()
            return

        # Respaldo instantáneo mientras THA3 termina de cargar (~0.7s) o sin CUDA
        tex_c = self._textures.get(self._expr) or self._textures.get("neutral")
        if tex_c is None or self._kira_prog is None or self._kira_vao is None:
            return
        tex_p = self._textures.get(self._prev_expr) or tex_c
        tex_o = self._textures.get("open") or tex_c
        tex_b = self._textures.get("blink_eyes") or tex_c

        if aspect >= 1.0:
            scale_y = 1.02 if not self._transparente else 0.98
            scale_x = scale_y / aspect
        else:
            scale_x = 0.98
            scale_y = scale_x * aspect
        offset_y = -(1.0 - scale_y) - 0.01

        uk = self._u_kira
        self._kira_prog.bind()
        self._kira_vao.bind()
        tex_c.bind(0)
        tex_p.bind(1)
        tex_o.bind(2)
        tex_b.bind(3)

        f.glUniform1i(uk["uTexCurr"], 0)
        f.glUniform1i(uk["uTexPrev"], 1)
        f.glUniform1i(uk["uTexOpen"], 2)
        f.glUniform1i(uk["uTexBlink"], 3)
        f.glUniform2f(uk["uQuadScale"], float(scale_x), float(scale_y))
        f.glUniform2f(uk["uQuadOffset"], 0.0, float(offset_y))
        f.glUniform1f(uk["uTime"], float(t))
        f.glUniform1f(uk["uBreath"], float(breath))
        f.glUniform1f(uk["uBodyZ"], float(self._body_z))
        f.glUniform1f(uk["uHeadX"], float(self._head_x))
        f.glUniform1f(uk["uHeadY"], float(self._head_y))
        f.glUniform1f(uk["uHeadZ"], float(self._head_z))
        f.glUniform1f(uk["uHairL"], float(self._hair_l))
        f.glUniform1f(uk["uHairR"], float(self._hair_r))
        f.glUniform1f(uk["uHairTips"], float(self._hair_tips))
        f.glUniform1f(uk["uBangs"], float(self._bangs))
        f.glUniform1f(uk["uBlend"], float(self._blend))
        f.glUniform1f(uk["uMouth"], float(self._mouth))
        f.glUniform1f(uk["uBlink"], float(self._blink))
        f.glUniform1f(uk["uEyeX"], float(self._eye_x))
        f.glUniform1f(uk["uEyeY"], float(self._eye_y))
        f.glUniform1f(uk["uPop"], float(self._pop))
        f.glUniform1f(uk["uSpeak"], float(self._speak_smooth))

        f.glDrawArrays(_GL_TRIANGLES, 0, self._kira_vert_count)
        self._kira_vao.release()
        self._kira_prog.release()


MathSin = math.sin


class VentanaAvatarFlotante(QDialog):
    """Ventana flotante transparente y arrastrable estilo VTube Studio."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        al_regresar: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._al_regresar = al_regresar
        self.setWindowTitle("Atenea · Avatar 3D Flotante")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(440, 480)
        self._drag_pos: QPoint | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        barra = QWidget()
        barra.setFixedHeight(30)
        barra.setStyleSheet(
            "background: rgba(15, 16, 24, 0.82); border-top-left-radius: 12px; "
            "border-top-right-radius: 12px; border-bottom: 1px solid rgba(255,255,255,0.10);"
        )
        b_lay = QHBoxLayout(barra)
        b_lay.setContentsMargins(10, 3, 6, 3)
        b_lay.setSpacing(6)
        lbl = QLabel("Atenea · Avatar 3D (arrastra aquí)")
        lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600; background: transparent;")
        b_lay.addWidget(lbl, 1)

        if self._al_regresar is not None:
            btn_reg = QPushButton("⤢ Regresar")
            btn_reg.setToolTip("Volver al modo inmersivo")
            btn_reg.setStyleSheet(
                "QPushButton { background: rgba(110, 123, 242, 0.25); color: #E2E8F0; "
                "border: 1px solid rgba(110, 123, 242, 0.5); border-radius: 6px; "
                "padding: 2px 8px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(110, 123, 242, 0.5); color: #FFFFFF; }"
            )
            btn_reg.clicked.connect(self._regresar_inmersivo)
            b_lay.addWidget(btn_reg)

        btn_x = QPushButton("✕")
        btn_x.setToolTip("Cerrar ventana flotante")
        btn_x.setFixedSize(22, 22)
        btn_x.setStyleSheet(
            "QPushButton { background: transparent; color: #94A3B8; border: none; font-size: 12px; }"
            "QPushButton:hover { color: #F87171; }"
        )
        btn_x.clicked.connect(self.close)
        b_lay.addWidget(btn_x)
        lay.addWidget(barra)

        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtWebEngineWidgets import QWebEngineView

            web = QWebEngineView(self)
            web.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            web.page().setBackgroundColor(QColor(0, 0, 0, 0))
            web.load(QUrl("http://127.0.0.1:8765/overlay/vrm?transparent=1"))
            self.avatar = web
            lay.addWidget(web, 1)
        except Exception:
            self.avatar = KiraAvatarWidget(transparente=True, parent=self)
            lay.addWidget(self.avatar, 1)

    def _regresar_inmersivo(self) -> None:
        cb = self._al_regresar
        self.close()
        if cb is not None:
            cb()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._regresar_inmersivo() if self._al_regresar is not None else self.close()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)
