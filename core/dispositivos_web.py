"""Interfaz web responsiva Atenea DeskLink (estilo TwinDesk Web).

Se sirve localmente en la LAN (puerto 8766) sin cuentas ni nube, compatible con
iPhone, iPad, Android, macOS, Linux y Windows desde cualquier navegador.
"""
from __future__ import annotations

HTML_COMPANION = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Atenea DeskLink</title>
<style>
:root {
  --bg: #0a0a0f; --card: #13131d; --card2: #1b1b29; --bd: rgba(255,255,255,0.09);
  --txt: #f4f4f8; --mut: #9ca3af; --acc: #7c5cff; --cyn: #22d3ee; --ok: #35d07f; --err: #ef4444;
}
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif; background:var(--bg); color:var(--txt); min-height:100vh; }
header { display:flex; align-items:center; justify-content:space-between; padding:14px 16px; border-bottom:1px solid var(--bd); background:rgba(19,19,29,0.92); position:sticky; top:0; z-index:10; backdrop-filter:blur(12px); }
.brand { display:flex; align-items:center; gap:10px; font-weight:700; font-size:15px; }
.dot { width:10px; height:10px; border-radius:50%; background:var(--err); box-shadow:0 0 8px var(--err); }
.dot.on { background:var(--ok); box-shadow:0 0 8px var(--ok); }
.wrap { max-width:680px; margin:0 auto; padding:14px; }
.card { background:var(--card); border:1px solid var(--bd); border-radius:16px; padding:14px; margin-bottom:12px; }
.tabs { display:grid; grid-template-columns:repeat(4,1fr); gap:6px; margin-bottom:12px; }
.tab { background:var(--card); border:1px solid var(--bd); color:var(--mut); border-radius:12px; padding:10px 4px; font-size:12px; font-weight:600; cursor:pointer; text-align:center; }
.tab.active { background:var(--acc); color:#fff; border-color:var(--acc); }
.pane { display:none; }
.pane.active { display:block; }
input, textarea { width:100%; background:var(--card2); border:1px solid var(--bd); color:var(--txt); border-radius:12px; padding:10px 12px; font-size:14px; outline:none; }
input:focus, textarea:focus { border-color:var(--cyn); }
.btn { background:var(--acc); color:#fff; border:none; border-radius:12px; padding:10px 14px; font-size:13px; font-weight:600; cursor:pointer; display:inline-flex; align-items:center; justify-content:center; gap:6px; }
.btn.sec { background:var(--card2); border:1px solid var(--bd); color:var(--txt); }
.btn.ok { background:#059669; }
.btn.err { background:#dc2626; }
.row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.drop { border:2px dashed rgba(124,92,255,0.45); border-radius:14px; padding:24px 12px; text-align:center; cursor:pointer; background:rgba(124,92,255,0.06); }
.list { display:flex; flex-direction:column; gap:8px; margin-top:10px; }
.item { display:flex; justify-content:space-between; align-items:center; gap:8px; padding:10px 12px; background:var(--card2); border:1px solid var(--bd); border-radius:12px; font-size:13px; }
.item a { color:var(--cyn); text-decoration:none; font-weight:600; }
.pad { width:100%; height:220px; border-radius:16px; background:radial-gradient(circle at 50% 40%, rgba(124,92,255,0.18), var(--card2)); border:1px solid var(--bd); touch-action:none; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:13px; user-select:none; }
#screenImg { width:100%; border-radius:12px; border:1px solid var(--bd); display:none; cursor:crosshair; margin-top:10px; }
.msg { font-size:12px; color:var(--cyn); margin-top:6px; min-height:16px; }
.hidden { display:none !important; }
</style>
</head>
<body>
<header>
  <div class="brand"><span id="dot" class="dot"></span>Atenea DeskLink</div>
  <div id="hostInfo" style="font-size:12px;color:var(--mut)">Desconectado</div>
</header>

<div class="wrap">
  <div id="authCard" class="card">
    <h3 style="margin:0 0 8px">Conectar a tu PC con Atenea</h3>
    <p style="margin:0 0 12px;font-size:13px;color:var(--mut)">Ingresa el PIN de 6 dígitos que aparece en la vista <b>Dispositivos</b> de Atenea (o escanea el QR).</p>
    <div class="row" style="margin-bottom:8px">
      <input id="devName" placeholder="Nombre de este dispositivo (ej. Mi iPhone / Tablet)" value="">
    </div>
    <div class="row">
      <input id="pinInput" inputmode="numeric" maxlength="6" placeholder="PIN de 6 dígitos" style="flex:1;letter-spacing:3px;font-weight:700;text-align:center">
      <button class="btn" onclick="conectar()">Conectar</button>
    </div>
    <div id="authMsg" class="msg"></div>
  </div>

  <div id="appArea" class="hidden">
    <div class="tabs">
      <button class="tab active" onclick="verTab('archivos', this)">Archivos</button>
      <button class="tab" onclick="verTab('clip', this)">Portapapeles</button>
      <button class="tab" onclick="verTab('control', this)">Control PC</button>
      <button class="tab" onclick="verTab('llamadas', this)">Llamadas</button>
      <button class="tab" id="tabBtnOjos" onclick="verTab('ojos', this)">Ojos</button>
    </div>

    <div id="tab-archivos" class="pane active">
      <div class="card">
        <div class="drop" onclick="document.getElementById('fileIn').click()">
          <div style="font-weight:600;margin-bottom:4px">Enviar archivos a tu PC</div>
          <div style="font-size:12px;color:var(--mut)">Toca aquí para elegir fotos, videos o documentos</div>
          <input id="fileIn" type="file" multiple class="hidden" onchange="subirArchivos(this.files)">
        </div>
        <div id="upMsg" class="msg"></div>
      </div>
      <div class="card">
        <div class="row" style="justify-content:space-between">
          <b>Compartidos desde la PC</b>
          <button class="btn sec" style="padding:6px 10px;font-size:12px" onclick="cargarArchivos()">Refrescar</button>
        </div>
        <div id="listaArchivos" class="list"></div>
      </div>
    </div>

    <div id="tab-clip" class="pane">
      <div class="card">
        <b>Portapapeles compartido (PC ↔ Dispositivo)</b>
        <textarea id="clipTxt" rows="4" placeholder="Escribe o pega aquí para enviarlo al portapapeles de tu PC..." style="margin:8px 0"></textarea>
        <div class="row">
          <button class="btn" onclick="enviarClip()">Enviar a PC</button>
          <button class="btn sec" onclick="traerClip()">Leer de PC</button>
          <button class="btn sec" onclick="copiarLocal()">Copiar aquí</button>
        </div>
        <div id="clipMsg" class="msg"></div>
      </div>
    </div>

    <div id="tab-control" class="pane">
      <div class="card">
        <div class="row" style="justify-content:space-between;margin-bottom:8px">
          <b>Trackpad remoto</b>
          <button id="btnScr" class="btn sec" style="padding:6px 10px;font-size:12px" onclick="togglePantalla()">Ver pantalla PC</button>
        </div>
        <div id="pad" class="pad">Desliza para mover · Toca para clic</div>
        <div class="row" style="margin-top:10px">
          <button class="btn sec" style="flex:1" onclick="enviarAccion({tipo:'click',boton:'left'})">Clic Izq</button>
          <button class="btn sec" style="flex:1" onclick="enviarAccion({tipo:'click',boton:'right'})">Clic Der</button>
          <button class="btn sec" onclick="enviarAccion({tipo:'scroll',dy:3})">▲</button>
          <button class="btn sec" onclick="enviarAccion({tipo:'scroll',dy:-3})">▼</button>
        </div>
        <div class="row" style="margin-top:10px">
          <input id="kbdIn" placeholder="Escribir texto en la PC..." style="flex:1">
          <button class="btn" onclick="enviarTextoPC()">Enviar</button>
          <button class="btn sec" onclick="enviarAccion({tipo:'tecla',tecla:'enter'})">↵</button>
        </div>
        <div class="row" style="margin-top:10px">
          <button class="btn sec" style="flex:1" onclick="enviarAccion({tipo:'media',accion:'vol_down'})">Vol −</button>
          <button class="btn sec" style="flex:1" onclick="enviarAccion({tipo:'media',accion:'play_pause'})">⏯</button>
          <button class="btn sec" style="flex:1" onclick="enviarAccion({tipo:'media',accion:'vol_up'})">Vol +</button>
        </div>
        <img id="screenImg" alt="Pantalla PC">
        <div id="ctrlMsg" class="msg"></div>
      </div>
    </div>

    <div id="tab-llamadas" class="pane">
      <div class="card">
        <b>Llamadas y Notificaciones</b>
        <p style="font-size:12px;color:var(--mut);margin:6px 0 10px">Envía una alerta de llamada o enlace (ReZume) directo a tu PC con Atenea.</p>
        <div class="row" style="margin-bottom:8px">
          <input id="callFrom" placeholder="Contacto o enlace (ej. Mamá / https://...)" style="flex:1">
        </div>
        <div class="row">
          <button class="btn ok" onclick="enviarLlamada('entrante')">Avisar llamada</button>
          <button class="btn sec" onclick="enviarEnlace()">Abrir link en PC</button>
        </div>
        <div id="callMsg" class="msg"></div>
      </div>
    </div>

    <div id="tab-ojos" class="pane">
      <div class="card">
        <div class="row" style="justify-content:space-between;margin-bottom:6px">
          <b>Ojos de Atenea</b>
          <button id="btnOjos" class="btn" onclick="toggleOjos()">Activar ojos</button>
        </div>
        <p style="font-size:12px;color:var(--mut);margin:0 0 10px">
          La cámara trasera se transmite solo a tu PC y solo mientras esta pantalla esté abierta.
          Nada se guarda en el teléfono ni se sube a internet.
        </p>
        <p id="ojosAviso" style="font-size:11.5px;color:var(--cyn);margin:0 0 10px">
          Para que la cámara funcione, abre esta página como <b>http://localhost:8766</b>
          (Atenea lo prepara por USB con «Preparar mi Huawei»). Si abres la IP de la PC,
          usa el botón «Tomar foto» como respaldo.
        </p>
        <video id="videoOjos" playsinline muted autoplay style="width:100%;border-radius:12px;border:1px solid var(--bd);display:none;background:#000;max-height:46vh;object-fit:cover"></video>
        <input id="fotoOjos" type="file" accept="image/*" capture="environment" class="hidden" onchange="enviarFotoOjos(this.files)">
        <div class="row" style="margin-top:10px">
          <button class="btn sec" style="flex:1" onclick="document.getElementById('fotoOjos').click()">Tomar foto y enviarla</button>
        </div>
        <div id="ojosMsg" class="msg"></div>
      </div>
    </div>
  </div>
</div>

<script>
let TOKEN = "";
let WS = null;
let screenTimer = null;
let ojosStream = null, ojosTimer = null, ojosCanvas = null, ojosWakeLock = null;
const OJOS_INTERVALO_MS = 450;

async function pedirWakeLockOjos() {
  try {
    if ("wakeLock" in navigator && !ojosWakeLock) {
      ojosWakeLock = await navigator.wakeLock.request("screen");
      ojosWakeLock.addEventListener("release", () => { ojosWakeLock = null; });
    }
  } catch (_) { ojosWakeLock = null; }
}
async function soltarWakeLockOjos() {
  try { if (ojosWakeLock) { await ojosWakeLock.release(); } } catch (_) {}
  ojosWakeLock = null;
}

function detectarNombre() {
  const ua = navigator.userAgent || "";
  if (/iPhone/i.test(ua)) return "iPhone";
  if (/iPad/i.test(ua)) return "iPad";
  if (/Android/i.test(ua)) return "Android";
  if (/Mac/i.test(ua)) return "Mac";
  if (/Windows/i.test(ua)) return "PC Windows";
  return "Navegador Web";
}
document.getElementById("devName").value = detectarNombre();

const params = new URLSearchParams(location.search);
if (params.get("pin")) {
  document.getElementById("pinInput").value = params.get("pin");
  setTimeout(conectar, 150);
}

async function conectar() {
  const pin = document.getElementById("pinInput").value.trim();
  const nombre = document.getElementById("devName").value.trim() || detectarNombre();
  const msg = document.getElementById("authMsg");
  msg.textContent = "Conectando...";
  try {
    const r = await fetch("/api/emparejar", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({pin, nombre, plataforma: detectarNombre()})
    });
    const d = await r.json();
    if (!r.ok || !d.ok) { msg.textContent = d.detail || d.mensaje || "PIN incorrecto"; return; }
    TOKEN = d.token;
    document.getElementById("authCard").classList.add("hidden");
    document.getElementById("appArea").classList.remove("hidden");
    document.getElementById("hostInfo").textContent = d.host || "PC Atenea";
    abrirWS();
    cargarArchivos();
    traerClip();
    if (params.get("ojos")) {
      try { document.getElementById("tabBtnOjos").click(); } catch (_) {}
      setTimeout(() => { if (!ojosStream) iniciarOjos(); }, 700);
    }
  } catch (e) { msg.textContent = "Error de red: " + e; }
}

function abrirWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  WS = new WebSocket(`${proto}//${location.host}/ws?token=${encodeURIComponent(TOKEN)}`);
  WS.onopen = () => document.getElementById("dot").classList.add("on");
  WS.onclose = () => { document.getElementById("dot").classList.remove("on"); setTimeout(abrirWS, 2500); };
  WS.onmessage = (ev) => {
    try {
      const d = JSON.parse(ev.data);
      if (d.tipo === "portapapeles" && d.texto) {
        document.getElementById("clipTxt").value = d.texto;
        document.getElementById("clipMsg").textContent = "Actualizado desde la PC";
      } else if (d.tipo === "archivo_nuevo") {
        cargarArchivos();
      } else if (d.tipo === "ojos_activar") {
        if (!ojosStream) iniciarOjos();
      } else if (d.tipo === "ojos_detener") {
        detenerOjos(false);
      }
    } catch (_) {}
  };
}

function verTab(id, btn) {
  document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
  document.querySelectorAll(".pane").forEach(p => p.classList.remove("active"));
  btn.classList.add("active");
  document.getElementById("tab-" + id).classList.add("active");
}

async function subirArchivos(files) {
  if (!files || !files.length) return;
  const msg = document.getElementById("upMsg");
  for (const f of files) {
    msg.textContent = "Enviando " + f.name + "...";
    const fd = new FormData();
    fd.append("archivo", f);
    const r = await fetch("/api/subir", { method: "POST", headers: {"X-Desk-Token": TOKEN}, body: fd });
    const d = await r.json();
    msg.textContent = d.ok ? ("Recibido en PC: " + d.nombre) : ("Error: " + (d.detail || "fallo"));
  }
  document.getElementById("fileIn").value = "";
}

async function cargarArchivos() {
  const r = await fetch("/api/archivos", { headers: {"X-Desk-Token": TOKEN} });
  const d = await r.json();
  const box = document.getElementById("listaArchivos");
  box.innerHTML = "";
  (d.compartidos || []).forEach(a => {
    const el = document.createElement("div");
    el.className = "item";
    el.innerHTML = `<span>${a.nombre} <small style="color:var(--mut)">(${a.tamano_kb} KB)</small></span>` +
      `<a href="/api/descargar/${encodeURIComponent(a.id)}?token=${encodeURIComponent(TOKEN)}" download>Descargar</a>`;
    box.appendChild(el);
  });
  if (!box.children.length) box.innerHTML = `<div style="font-size:12px;color:var(--mut)">Arrastra archivos en Atenea (vista Dispositivos) para descargarlos aquí.</div>`;
}

async function enviarClip() {
  const texto = document.getElementById("clipTxt").value;
  const r = await fetch("/api/portapapeles", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({texto})
  });
  const d = await r.json();
  document.getElementById("clipMsg").textContent = d.ok ? "Copiado al portapapeles de tu PC" : "Error al enviar";
}

async function traerClip() {
  const r = await fetch("/api/portapapeles", { headers: {"X-Desk-Token": TOKEN} });
  const d = await r.json();
  if (d.texto !== undefined) document.getElementById("clipTxt").value = d.texto;
}

async function copiarLocal() {
  try { await navigator.clipboard.writeText(document.getElementById("clipTxt").value); document.getElementById("clipMsg").textContent = "Copiado en este dispositivo"; }
  catch (_) { document.getElementById("clipMsg").textContent = "Selecciona y copia el texto manualmente"; }
}

function enviarAccion(payload) {
  if (WS && WS.readyState === 1) { WS.send(JSON.stringify(payload)); return; }
  fetch("/api/control", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify(payload)
  });
}

function enviarTextoPC() {
  const el = document.getElementById("kbdIn");
  if (!el.value) return;
  enviarAccion({tipo: "escribir", texto: el.value});
  el.value = "";
}

// Trackpad táctil + mouse
const pad = document.getElementById("pad");
let lastX = null, lastY = null, moved = false;
pad.addEventListener("pointerdown", e => { lastX = e.clientX; lastY = e.clientY; moved = false; pad.setPointerCapture(e.pointerId); });
pad.addEventListener("pointermove", e => {
  if (lastX === null) return;
  const dx = Math.round((e.clientX - lastX) * 1.8);
  const dy = Math.round((e.clientY - lastY) * 1.8);
  if (Math.abs(dx) > 1 || Math.abs(dy) > 1) {
    moved = true; lastX = e.clientX; lastY = e.clientY;
    enviarAccion({tipo: "mover", dx, dy});
  }
});
pad.addEventListener("pointerup", () => {
  if (!moved && lastX !== null) enviarAccion({tipo: "click", boton: "left"});
  lastX = null; lastY = null;
});

function togglePantalla() {
  const img = document.getElementById("screenImg");
  const btn = document.getElementById("btnScr");
  if (screenTimer) {
    clearInterval(screenTimer); screenTimer = null;
    img.style.display = "none"; btn.textContent = "Ver pantalla PC";
    return;
  }
  img.style.display = "block"; btn.textContent = "Ocultar pantalla";
  const tick = () => { img.src = `/api/pantalla.jpg?token=${encodeURIComponent(TOKEN)}&t=${Date.now()}`; };
  tick();
  screenTimer = setInterval(tick, 450);
}

document.getElementById("screenImg").addEventListener("click", (e) => {
  const rect = e.target.getBoundingClientRect();
  const rx = (e.clientX - rect.left) / rect.width;
  const ry = (e.clientY - rect.top) / rect.height;
  enviarAccion({tipo: "click_rel", rx, ry});
});

// ---- Ojos de Atenea: cámara trasera del teléfono ----
function mostrarOjos(texto) {
  const el = document.getElementById("ojosMsg");
  if (el) el.textContent = texto;
}

function enviarSenalOjos(tipo) {
  const payload = {tipo};
  if (WS && WS.readyState === 1) {
    try { WS.send(JSON.stringify(payload)); return; } catch (_) {}
  }
  const ruta = tipo === "camara_inicio" ? "/api/camara/inicio" : "/api/camara/fin";
  fetch(ruta, {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: "{}"
  }).catch(() => {});
}

function toggleOjos() {
  if (ojosStream) { detenerOjos(true); return; }
  iniciarOjos();
}

async function iniciarOjos() {
  const video = document.getElementById("videoOjos");
  const btn = document.getElementById("btnOjos");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    mostrarOjos("Este navegador no permite la cámara aquí. Abre la página como http://localhost:8766.");
    return;
  }
  try {
    ojosStream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: {ideal: "environment"},
        width: {ideal: 1280},
        height: {ideal: 720}
      }
    });
    video.srcObject = ojosStream;
    video.style.display = "block";
    try { await video.play(); } catch (_) {}
    btn.textContent = "Detener ojos";
    btn.classList.add("err");
    await pedirWakeLockOjos();
    enviarSenalOjos("camara_inicio");
    mostrarOjos("Ojos activos. Atenea está viendo por la cámara trasera (pantalla mantenida encendida).");
    if (ojosTimer) clearInterval(ojosTimer);
    ojosTimer = setInterval(capturarFrameOjos, OJOS_INTERVALO_MS);
    setTimeout(capturarFrameOjos, 250);
  } catch (e) {
    const nombre = (e && e.name) || "";
    if (nombre === "NotAllowedError") {
      mostrarOjos("Permiso de cámara denegado. Habilítalo en el candado de la barra de direcciones y reintenta.");
    } else if (nombre === "NotReadableError") {
      mostrarOjos("La cámara está ocupada por otra app. Ciérrala e intenta de nuevo.");
    } else if (!window.isSecureContext) {
      mostrarOjos("La cámara requiere http://localhost:8766 (por USB) o HTTPS. Si abriste la IP de la PC, usa «Tomar foto».");
    } else {
      mostrarOjos("No pude abrir la cámara: " + ((e && e.message) || e));
    }
  }
}

function detenerOjos(avisar) {
  if (ojosTimer) { clearInterval(ojosTimer); ojosTimer = null; }
  if (ojosStream) {
    try { ojosStream.getTracks().forEach(t => t.stop()); } catch (_) {}
    ojosStream = null;
  }
  soltarWakeLockOjos();
  const video = document.getElementById("videoOjos");
  if (video) { video.srcObject = null; video.style.display = "none"; }
  const btn = document.getElementById("btnOjos");
  if (btn) { btn.textContent = "Activar ojos"; btn.classList.remove("err"); }
  enviarSenalOjos("camara_fin");
  if (avisar) mostrarOjos("Ojos apagados.");
}

function capturarFrameOjos() {
  const video = document.getElementById("videoOjos");
  if (!ojosStream || !video || !video.videoWidth) return;
  const maxW = 960;
  const escala = Math.min(1, maxW / video.videoWidth);
  const w = Math.max(1, Math.round(video.videoWidth * escala));
  const h = Math.max(1, Math.round(video.videoHeight * escala));
  if (!ojosCanvas) ojosCanvas = document.createElement("canvas");
  ojosCanvas.width = w;
  ojosCanvas.height = h;
  const ctx = ojosCanvas.getContext("2d");
  ctx.drawImage(video, 0, 0, w, h);
  const jpeg = ojosCanvas.toDataURL("image/jpeg", 0.68);
  enviarFrameOjos(jpeg, w, h);
}

function enviarFrameOjos(jpeg, ancho, alto) {
  const payload = {tipo: "camara_frame", jpeg, ancho, alto};
  if (WS && WS.readyState === 1) {
    try { WS.send(JSON.stringify(payload)); return; } catch (_) {}
  }
  fetch("/api/camara/frame", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({jpeg, ancho, alto})
  }).catch(() => {});
}

function cargarImagenArchivo(file) {
  return new Promise((resolver, rechazar) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => { URL.revokeObjectURL(url); resolver(img); };
    img.onerror = () => { URL.revokeObjectURL(url); rechazar(new Error("imagen inválida")); };
    img.src = url;
  });
}

async function enviarFotoOjos(files) {
  const file = files && files[0];
  if (!file) return;
  mostrarOjos("Enviando foto...");
  try {
    const img = await cargarImagenArchivo(file);
    const maxW = 960;
    const escala = Math.min(1, maxW / img.width);
    const w = Math.max(1, Math.round(img.width * escala));
    const h = Math.max(1, Math.round(img.height * escala));
    if (!ojosCanvas) ojosCanvas = document.createElement("canvas");
    ojosCanvas.width = w;
    ojosCanvas.height = h;
    ojosCanvas.getContext("2d").drawImage(img, 0, 0, w, h);
    enviarFrameOjos(ojosCanvas.toDataURL("image/jpeg", 0.7), w, h);
    mostrarOjos("Foto enviada a los ojos de Atenea.");
  } catch (e) {
    mostrarOjos("No pude procesar la foto: " + ((e && e.message) || e));
  }
  const entrada = document.getElementById("fotoOjos");
  if (entrada) entrada.value = "";
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    // Si solo cambiaste de pesta?a, re-adquiere el wake lock al volver.
    if (ojosStream) pedirWakeLockOjos();
  } else if (ojosStream) {
    pedirWakeLockOjos();
  }
});

async function enviarLlamada(estado) {
  const origen = document.getElementById("callFrom").value.trim() || "Llamada entrante";
  const r = await fetch("/api/notificacion", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({tipo: "llamada", titulo: origen, cuerpo: "Llamada desde dispositivo conectado"})
  });
  const d = await r.json();
  document.getElementById("callMsg").textContent = d.ok ? "Alerta enviada a Atenea en tu PC" : "Error";
}

async function enviarEnlace() {
  const url = document.getElementById("callFrom").value.trim();
  if (!url) return;
  const r = await fetch("/api/notificacion", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({tipo: "rezume", titulo: "Abrir enlace", cuerpo: url})
  });
  const d = await r.json();
  document.getElementById("callMsg").textContent = d.ok ? "Enlace enviado a tu PC" : "Error";
}
</script>
</body>
</html>
"""document.addEventListener("visibilitychange", () => {
  if (!document.hidden && ojosStream) pedirWakeLockOjos();
});

async function enviarLlamada(estado) {
  const origen = document.getElementById("callFrom").value.trim() || "Llamada entrante";
  const r = await fetch("/api/notificacion", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({tipo: "llamada", titulo: origen, cuerpo: "Llamada desde dispositivo conectado"})
  });
  const d = await r.json();
  document.getElementById("callMsg").textContent = d.ok ? "Alerta enviada a Atenea en tu PC" : "Error";
}

async function enviarEnlace() {
  const url = document.getElementById("callFrom").value.trim();
  if (!url) return;
  const r = await fetch("/api/notificacion", {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Desk-Token": TOKEN},
    body: JSON.stringify({tipo: "rezume", titulo: "Abrir enlace", cuerpo: url})
  });
  const d = await r.json();
  document.getElementById("callMsg").textContent = d.ok ? "Enlace enviado a tu PC" : "Error";
}
</script>
</body>
</html>
"""
