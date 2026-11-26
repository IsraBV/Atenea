r"""Memory Grounding Layer: hechos confirmados, correcciones y caducidad.

Este modulo NO sustituye a la memoria explicita (``memory.sqlite_store``), ni
convierte el historial de chats en memoria permanente. Guarda unicamente resumenes
factuales con el formato::

    {fact, date, source, confidence, last_verified, caducidad, categoria}

Las correcciones del usuario se guardan aparte con ``priority="high"`` y ganan
siempre sobre cualquier recuerdo anterior. Todo queda fuera del repositorio, en
``%LOCALAPPDATA%\Atenea\grounding.db``, con WAL para no bloquear lecturas.
"""
from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Self

from memory.sqlite_store import _comprobar_sensible

RUTA_POR_DEFECTO = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea" / "grounding.db"
)

CONFIANZA_CONFIRMADA = 0.8
CONFIANZA_INCIERTA = 0.5

CATEGORIAS = ("confirmado", "incierto", "inferencia")

_PALABRAS_VACIAS = frozenset(
    {
        "cuando", "donde", "cual", "cuales", "quien", "quienes", "desde", "hasta",
        "con", "sin", "para", "por", "una", "uno", "unos", "unas", "los", "las",
        "del", "la", "el", "que", "nos", "nosotros", "mi", "mis", "su", "sus",
        "era", "fue", "son", "han", "habia", "había", "tengo", "tiene", "sobre",
        "muy", "mas", "más", "esa", "ese", "esta", "este", "como", "pero",
    }
)

# Solo afirmaciones explicitas en primera persona; nunca frases del modelo ni
# conversacion completa. El valor se guarda como hecho fechado, no como transcripcion.
_PATRONES_HECHO: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bme llamo\s+(?P<v>[A-Za-zÁÉÍÓÚÑáéíóúñ][\wÁÉÍÓÚÑáéíóúñ]{1,30})", re.I), "Se llama {v}."),
    (re.compile(r"\bmi cumpleaños(?:\s+es)?\s+(?P<v>.{3,60})", re.I), "Cumpleaños: {v}."),
    (re.compile(r"\bnos conocimos\s+(?P<v>.{3,80})", re.I), "Atenea e Israel se conocieron {v}."),
    (re.compile(r"\bvivo en\s+(?P<v>.{3,60})", re.I), "Vive en {v}."),
    (re.compile(r"\btrabajo en\s+(?P<v>.{3,60})", re.I), "Trabaja en {v}."),
    (re.compile(r"\btengo\s+(?P<v>\d{1,3})\s+años", re.I), "Tiene {v} años."),
)


def _normalizar(texto: str) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def _raices(texto: str) -> set[str]:
    """Raices burdas para comparar un recuerdo con una afirmacion."""
    out: set[str] = set()
    for token in re.findall(r"[\wÀ-ÿ]+", _normalizar(texto)):
        if len(token) < 3 or token in _PALABRAS_VACIAS or token.isdigit() and len(token) < 4:
            continue
        raiz = token
        for sufijo in ("imientos", "imiento", "aciones", "ando", "iendo", "aron", "ieron", "amos", "imos", "ado", "ido", "as", "es", "os", "is", "s"):
            if len(raiz) > 4 and raiz.endswith(sufijo):
                raiz = raiz[: -len(sufijo)]
                break
        if len(raiz) >= 3:
            out.add(raiz)
    return out


def _categoria(confidence: float, categoria: str | None) -> str:
    if categoria:
        cat = str(categoria).strip().lower()
        if cat in CATEGORIAS:
            return cat
    if confidence >= CONFIANZA_CONFIRMADA:
        return "confirmado"
    if confidence >= CONFIANZA_INCIERTA:
        return "incierto"
    return "inferencia"


def _caducidad_para(valor: str | None) -> str:
    """Solo caduca si se indico expresamente; los hechos no vencen solos."""
    return str(valor)[:32] if valor else ""


def _vencida(caducidad: str, ahora: date) -> bool:
    if not caducidad:
        return False
    try:
        return date.fromisoformat(caducidad[:10]) < ahora
    except (TypeError, ValueError):
        return False


class GroundingMemoria:
    """Hechos fechados + correcciones prioritarias, en SQLite local."""

    def __init__(self, ruta: str | Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta is not None else RUTA_POR_DEFECTO
        self._en_memoria = str(self.ruta) == ":memory:"
        if not self._en_memoria:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.ruta), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if not self._en_memoria:
            self._conn.execute("PRAGMA journal_mode=WAL")
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hechos (
                    id TEXT PRIMARY KEY,
                    fact TEXT NOT NULL,
                    date TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    confidence REAL NOT NULL DEFAULT 1.0,
                    last_verified TEXT NOT NULL DEFAULT '',
                    caducidad TEXT NOT NULL DEFAULT '',
                    categoria TEXT NOT NULL DEFAULT 'confirmado',
                    creado TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS correcciones (
                    id TEXT PRIMARY KEY,
                    incorrect_claim TEXT NOT NULL,
                    correction TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'high',
                    creado TEXT NOT NULL
                );
                """
            )
        if not self._en_memoria:
            try:
                self.ruta.chmod(0o600)
            except OSError:
                pass

    @staticmethod
    def _ahora() -> str:
        return datetime.now().date().isoformat()

    def registrar_hecho(
        self,
        fact: str,
        *,
        date: str = "",
        source: str = "usuario",
        confidence: float = 1.0,
        last_verified: str | None = None,
        caducidad: str | None = None,
        categoria: str | None = None,
    ) -> str:
        """Guarda un hecho confirmado o incierto con origen y fecha."""
        fact = str(fact or "").strip()
        if not fact:
            raise ValueError("el hecho no puede estar vacio")
        try:
            conf = float(confidence)
        except (TypeError, ValueError) as exc:
            raise ValueError("confidence debe ser un numero") from exc
        if not 0.0 <= conf <= 1.0:
            raise ValueError("confidence debe estar entre 0 y 1")
        _comprobar_sensible(source, fact)
        hoy = self._ahora()
        registro = {
            "id": uuid.uuid4().hex[:16],
            "fact": fact,
            "date": str(date or hoy)[:32],
            "source": str(source or "usuario")[:120],
            "confidence": conf,
            "last_verified": str(last_verified or hoy)[:32],
            "caducidad": _caducidad_para(caducidad),
            "categoria": _categoria(conf, categoria),
            "creado": datetime.now(UTC).isoformat(),
        }
        with self._conn:
            self._conn.execute(
                "INSERT INTO hechos(id,fact,date,source,confidence,last_verified,caducidad,categoria,creado) "
                "VALUES(:id,:fact,:date,:source,:confidence,:last_verified,:caducidad,:categoria,:creado)",
                registro,
            )
        return str(registro["id"])

    def corregir(self, incorrect_claim: str, correction: str, *, priority: str = "high") -> str:
        """Registra una correccion del usuario; por defecto `priority="high"`."""
        incorrect_claim = str(incorrect_claim or "").strip()
        correction = str(correction or "").strip()
        if not incorrect_claim or not correction:
            raise ValueError("la correccion necesita el reclamo y su correccion")
        _comprobar_sensible(incorrect_claim, correction)
        ident = uuid.uuid4().hex[:16]
        with self._conn:
            self._conn.execute(
                "INSERT INTO correcciones(id,incorrect_claim,correction,priority,creado) VALUES(?,?,?,?,?)",
                (ident, incorrect_claim, correction, str(priority or "high"), datetime.now(UTC).isoformat()),
            )
        return ident

    def listar(
        self, *, categoria: str | None = None, ahora: date | None = None
    ) -> list[dict[str, Any]]:
        hoy = ahora or datetime.now().date()
        filas = self._conn.execute(
            "SELECT id,fact,date,source,confidence,last_verified,caducidad,categoria,creado "
            "FROM hechos ORDER BY creado DESC"
        ).fetchall()
        salida: list[dict[str, Any]] = []
        for fila in filas:
            d = dict(fila)
            if _vencida(str(d.get("caducidad") or ""), hoy):
                continue
            if categoria and d.get("categoria") != categoria:
                continue
            salida.append(d)
        return salida

    def correcciones(self) -> list[dict[str, str]]:
        filas = self._conn.execute(
            "SELECT incorrect_claim,correction,priority FROM correcciones "
            "ORDER BY CASE WHEN priority='high' THEN 0 ELSE 1 END, creado DESC"
        ).fetchall()
        return [dict(f) for f in filas]

    def soportar(
        self, afirmacion: str, *, ahora: date | None = None, conversacion_actual: str = ""
    ) -> bool:
        """Indica si una afirmacion temporal esta en memoria confirmada o en el turno."""
        af = _normalizar(afirmacion)
        ctx = _normalizar(conversacion_actual)
        if af and af in ctx:
            return True
        raices = _raices(afirmacion)
        if not raices:
            return False
        if len(raices & _raices(conversacion_actual)) >= 2:
            return True
        for hecho in self.listar(categoria="confirmado", ahora=ahora):
            texto = f"{hecho['fact']} {hecho.get('date') or ''}"
            if raices & _raices(texto):
                return True
        return False

    def correccion_para(self, afirmacion: str) -> str | None:
        raices = _raices(afirmacion)
        for corr in self.correcciones():
            if str(corr.get("priority") or "").lower() != "high":
                continue
            if raices & _raices(str(corr.get("incorrect_claim") or "")):
                return str(corr.get("correction"))
        return None

    def resumir_turno(
        self, texto_usuario: str, *, fecha: str | None = None, source: str = "conversación actual"
    ) -> list[str]:
        """Extrae SOLO hechos explicitos del mensaje; nunca guarda la conversacion."""
        fecha = str(fecha or self._ahora())
        registrados: list[str] = []
        texto = str(texto_usuario or "")
        for patron, plantilla in _PATRONES_HECHO:
            for hallazgo in patron.finditer(texto):
                valor = re.sub(r"\s+", " ", str(hallazgo.group("v") or "")).strip(" .!?¿¡")
                # Un hecho es una frase corta, no la conversacion que viene despues.
                valor = re.split(r"[.!?;]", valor, maxsplit=1)[0].strip()
                valor = re.split(r"\s+(?:y|pero|porque)\s+", valor, maxsplit=1)[0].strip(" .!?¿¡")
                if not valor or len(valor) > 80:
                    continue
                if "años" in plantilla:
                    # La edad envejece: se re-verifica al cabo de un anio.
                    try:
                        caducidad = (
                            date.fromisoformat(fecha) + timedelta(days=365)
                        ).isoformat()
                    except (TypeError, ValueError):
                        caducidad = None
                else:
                    caducidad = None
                self.registrar_hecho(
                    plantilla.format(v=valor),
                    date=fecha,
                    source=source,
                    confidence=0.9,
                    caducidad=caducidad,
                )
                registrados.append(plantilla.format(v=valor))
        return registrados

    def contexto(
        self, *, pregunta: str = "", conversacion_actual: str = "", ahora: date | None = None
    ) -> str:
        """Bloques separados para el prompt: confirmado / incierto / inferencia / turno."""
        hoy = ahora or datetime.now().date()
        confirmados = self.listar(categoria="confirmado", ahora=hoy)
        inciertos = self.listar(categoria="incierto", ahora=hoy)
        inferencias = self.listar(categoria="inferencia", ahora=hoy)
        lineas: list[str] = ["[CONTEXTO_CONFIRMADO] (unico origen valido para fechas, eventos y relaciones)"]

        def fila(h: dict[str, Any]) -> str:
            fecha = f" | fecha: {h['date']}" if h.get("date") else ""
            fuente = f" | fuente: {h['source']}" if h.get("source") else ""
            verif = f" | verificado: {h['last_verified']}" if h.get("last_verified") else ""
            return f"- {h['fact']}{fecha}{fuente}{verif}"

        lineas.extend(fila(h) for h in confirmados[:12] if h.get("confidence", 0) >= CONFIANZA_CONFIRMADA)
        if not confirmados:
            lineas.append("- (ningun hecho confirmado todavia)")
        lineas.append("[RECUERDOS INCIERTOS] (no afirmar como hecho; usar 'Creo que...')")
        lineas.extend(fila(h) for h in inciertos[:8])
        if not inciertos:
            lineas.append("- (ninguno)")
        lineas.append("[INFERENCIAS] (no convertir en hecho)")
        lineas.extend(fila(h) for h in inferencias[:8])
        if not inferencias:
            lineas.append("- (ninguna)")
        lineas.append("[CONVERSACIÓN ACTUAL] (solo este turno, no memoria permanente)")
        turno = str(conversacion_actual or pregunta or "").strip()
        lineas.append(f"- {turno[:600]}" if turno else "- (sin mensaje actual)")
        correcciones = self.correcciones()
        if correcciones:
            lineas.append("[CORRECCIONES PRIORITARIAS] (reemplazan cualquier recuerdo anterior)")
            for corr in correcciones[:8]:
                lineas.append(
                    f"- Antes se dijo «{corr['incorrect_claim']}»; la corrección es «{corr['correction']}» "
                    f"(priority={corr['priority']})."
                )
        return "\n".join(lineas)

    def cerrar(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_excepcion: object) -> None:
        self.cerrar()


_instancia: GroundingMemoria | None = None


def configurar_grounding(memoria: GroundingMemoria | None) -> None:
    """Inyecta una memoria temporal (o None para volver a la instancia real)."""
    global _instancia
    _instancia = memoria


def memoria_grounding() -> GroundingMemoria:
    global _instancia
    if _instancia is None:
        _instancia = GroundingMemoria()
    return _instancia


def registrar_hecho(fact: str, **kwargs: Any) -> str:
    return memoria_grounding().registrar_hecho(fact, **kwargs)


def corregir(incorrect_claim: str, correction: str, **kwargs: Any) -> str:
    return memoria_grounding().corregir(incorrect_claim, correction, **kwargs)


def resumir_turno(texto_usuario: str, **kwargs: Any) -> list[str]:
    return memoria_grounding().resumir_turno(texto_usuario, **kwargs)


def contexto_para_prompt(
    *, contexto_confirmado: str | None = None, conversacion_actual: str = "", pregunta: str = ""
) -> str:
    """Bloque listo para el system prompt; permite inyectar contexto en pruebas."""
    if contexto_confirmado:
        return str(contexto_confirmado)
    try:
        return memoria_grounding().contexto(
            pregunta=pregunta, conversacion_actual=conversacion_actual
        )
    except Exception:  # nosec B110 - el grounding nunca tumba una respuesta
        return ""


__all__ = [
    "CONFIANZA_CONFIRMADA",
    "GroundingMemoria",
    "configurar_grounding",
    "contexto_para_prompt",
    "corregir",
    "memoria_grounding",
    "registrar_hecho",
    "resumir_turno",
]
