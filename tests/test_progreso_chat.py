"""Progreso por etapas del chat, acuse previo y fuentes bajo demanda."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import modo_confirmacion, progreso
from core.ack import acuse_para
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TOKEN = "token-de-prueba"
CAB = {"X-Atenea-Token": TOKEN}


class Cerebro:
    def __init__(self, p: Propuesta) -> None:
        self.p = p

    def interpretar(self, texto: str) -> Propuesta:
        return self.p


def _cliente(tmp_path, propuesta):
    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(propuesta),
        ejecutor=lambda accion, parametros, permisos: "Los Eagles ganaron 19-16.",
        origen="api",
    )
    return TestClient(crear_app(orquestador=orq, token=TOKEN, dir_config=tmp_path))


def test_chat_publica_acuse_y_etapas(tmp_path):
    modo_confirmacion.activar("desarrollador", 1)
    try:
        c = _cliente(tmp_path, Propuesta(accion="buscar_internet", parametros={"consulta": "steelers"}))
        r = c.post("/chat", json={"texto": "investiga steelers", "progreso_id": "p-test-1"}, headers=CAB)
    finally:
        modo_confirmacion.restablecer()
    assert r.status_code == 200 and "19-16" in r.json()["mensaje"]
    ev = c.get("/chat/progreso/p-test-1", headers=CAB).json()
    assert ev["fin"] is True
    tipos = [e["tipo"] for e in ev["eventos"]]
    assert "ack" in tipos
    etapas = [e["texto"] for e in ev["eventos"] if e["tipo"] == "etapa"]
    assert any("Entendiendo" in et or "Analyzed prompt" in et for et in etapas)
    assert any("Investigando" in et or "Searching web" in et for et in etapas)
    estados = [e["estado"] for e in ev["eventos"] if ("Investigando" in e["texto"] or "Searching web" in e["texto"])]
    assert estados == ["en_curso", "listo"]


def test_conversacion_sin_acuse(tmp_path):
    c = _cliente(tmp_path, Propuesta(accion="conversacion", parametros={"texto": "hola"}))
    c.post("/chat", json={"texto": "hola", "progreso_id": "p-test-2"}, headers=CAB)
    ev = c.get("/chat/progreso/p-test-2", headers=CAB).json()
    assert all(e["tipo"] != "ack" for e in ev["eventos"])
    assert any("Pensando" in e["texto"] or "Thinking" in e["texto"] for e in ev["eventos"])


def test_acuses():
    assert acuse_para("buscar_internet", {"consulta": "x"})
    assert acuse_para("buscar_internet", {"consulta": "__fuentes__"}) == ""
    assert "Spotify" in acuse_para("abrir_aplicacion", {"app": "spotify"})
    assert acuse_para("conversacion", {}) == ""


def test_progreso_leer_canal_inexistente():
    assert progreso.leer("no-existe")["fin"] is True


def test_actividad_verificable_se_conserva_en_pasos():
    pid = progreso.iniciar("p-actividad")
    try:
        progreso.registrar_actividad(
            "archivo_leido",
            "Leyó archivo",
            recurso="src/main.py",
            detalle="solo ruta, sin contenido",
        )

        paso = progreso.obtener_pasos(pid)[0]

        assert paso == {
            "tipo": "actividad",
            "categoria": "archivo_leido",
            "texto": "Leyó archivo",
            "estado": "listo",
            "detalle": "solo ruta, sin contenido",
            "recurso": "src/main.py",
            "ms": paso["ms"],
        }
    finally:
        progreso.finalizar(pid)


def test_fuentes_solo_si_se_piden(monkeypatch):
    from skills import web_research as w

    monkeypatch.setattr(w, "_noticias", lambda q: [
        {"titulo": "Eagles ganan 19-16 a Steelers", "fuente": "ESPN", "fecha": "22/11 15:00"}
    ])
    monkeypatch.setattr(w, "_cliente_rapido", lambda n: SimpleNamespace(
        responder=lambda m: "Los Eagles ganaron 19-16."
    ))
    w.establecer_historial([])
    sin = w.buscar_internet(SimpleNamespace(consulta="resultado steelers"))
    assert "ESPN" not in sin
    con = w.buscar_internet(SimpleNamespace(consulta="resultado steelers y dime las fuentes"))
    assert "ESPN" in con
    assert "ESPN" in w.buscar_internet(SimpleNamespace(consulta="__fuentes__"))


def test_regla_fuentes():
    from brain.rules import interpretar_apertura_app

    p = interpretar_apertura_app("de donde sacaste eso")
    assert p and p.accion == "buscar_internet" and p.parametros["consulta"] == "__fuentes__"


def test_obtener_pasos_y_chat_retorna_pasos(tmp_path):
    modo_confirmacion.activar("desarrollador", 1)
    try:
        c = _cliente(tmp_path, Propuesta(accion="buscar_internet", parametros={"consulta": "steelers"}))
        r = c.post("/chat", json={"texto": "investiga steelers", "progreso_id": "p-test-pasos"}, headers=CAB)
    finally:
        modo_confirmacion.restablecer()
    assert r.status_code == 200
    data = r.json()
    assert "pasos" in data
    pasos = data["pasos"]
    assert isinstance(pasos, list)
    nombres = [p["texto"] for p in pasos]
    assert any("Entendiendo" in n or "Analyzed prompt" in n for n in nombres)
    assert any("Investigando" in n or "Searching web" in n for n in nombres)
    # Todos deben haber finalizado como listo
    for p in pasos:
        assert p["estado"] == "listo"


def test_agente_publica_inicio_y_fin_del_analisis(tmp_path):
    class CerebroAgente:
        def decidir_paso_agente(self, _texto, **_kwargs):
            return {"tipo": "respuesta", "respuesta": "Terminé el análisis."}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "agente.jsonl"),
        cerebro=CerebroAgente(),
        ejecutor=lambda *_args: "simulado",
        origen="api",
    )
    pid = progreso.iniciar("p-agente-progreso")
    try:
        orq.ejecutar_agente(
            "Hola",
            max_pasos=1,
            en_progreso=lambda etapa, estado, detalle: progreso.registrar_paso(
                pid, etapa, estado, detalle
            ),
        )

        etapas = [
            evento
            for evento in progreso.leer(pid)["eventos"]
            if evento.get("texto") == "Analizando paso 1…"
        ]
        assert [evento["estado"] for evento in etapas] == [
            "en_curso",
            "listo",
        ]
    finally:
        progreso.finalizar(pid)


def test_escritura_de_archivo_publica_actividad_en_curso(tmp_path):
    from core.permissions import Config, Permisos
    from skills.files import escribir_texto

    destino = tmp_path / "nuevo.txt"
    pid = progreso.iniciar("p-escritura-progreso")
    try:
        escribir_texto(
            destino,
            "contenido",
            Permisos(Config(modo_estricto=False, carpetas=[tmp_path])),
        )

        eventos = progreso.leer(pid)["eventos"]
        etapas = [
            evento
            for evento in eventos
            if evento.get("texto") == "Creando archivo"
        ]
        assert [evento["estado"] for evento in etapas] == ["en_curso", "listo"]
        actividad = [
            evento
            for evento in eventos
            if evento.get("tipo") == "actividad"
            and evento.get("categoria") == "archivo_creado"
        ]
        assert actividad[-1]["recurso"] == str(destino)
    finally:
        progreso.finalizar(pid)


def test_acuses_frases_amables():
    ack_inv = acuse_para("buscar_internet", {"consulta": "algo"})
    assert any(palabra in ack_inv.lower() for palabra in ("vale", "va", "investigo", "investigarlo"))
    ack_app = acuse_para("abrir_aplicacion", {"app": "spotify"})
    assert "spotify" in ack_app.lower()
    ack_spot = acuse_para("spotify_reproducir", {})
    assert "spotify" in ack_spot.lower()
    ack_leer = acuse_para("leer_archivo", {"ruta": "doc.txt"})
    assert any(palabra in ack_leer.lower() for palabra in ("reviso", "checar", "vale", "va"))


def test_web_research_latencia_rapida(monkeypatch):
    from skills import web_research as w

    reformulado = [False]
    def _fake_reformular(cliente, consulta):
        reformulado[0] = True
        return consulta

    monkeypatch.setattr(w, "_reformular", _fake_reformular)
    monkeypatch.setattr(w, "_noticias", lambda q: [
        {"titulo": "Steelers pierden 19-16 con Eagles", "fuente": "Claro", "fecha": "22/11 18:00"}
    ])
    monkeypatch.setattr(w, "_cliente_rapido", lambda n: SimpleNamespace(
        responder=lambda m: "Los Steelers perdieron 19-16 con los Eagles."
    ))

    w.establecer_historial([])
    # Con entidad concreta ("steelers"), no debe llamar a reformular lento
    res = w.buscar_internet(SimpleNamespace(consulta="como van los steelers hoy"))
    assert "19-16" in res
    assert reformulado[0] is False
