use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple};
use regex::Regex;
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;
use unicode_normalization::UnicodeNormalization;
use url::Url;

pyo3::create_exception!(atenea_rules, SchemaValidationError, pyo3::exceptions::PyValueError);

#[derive(Debug, Clone)]
pub struct ValidationIssue {
    pub loc: Vec<String>,
    pub msg: String,
    pub kind: &'static str,
}

impl ValidationIssue {
    fn new(loc: Vec<String>, msg: impl Into<String>, kind: &'static str) -> Self {
        Self {
            loc,
            msg: msg.into(),
            kind,
        }
    }
}

fn raise_validation_error(py: Python<'_>, title: &str, issues: Vec<ValidationIssue>) -> PyErr {
    let items: Vec<(Vec<String>, String, String)> = issues
        .into_iter()
        .map(|i| (i.loc, i.msg, i.kind.to_string()))
        .collect();
    match (title, items).into_pyobject(py) {
        Ok(payload) => PyErr::new::<SchemaValidationError, _>(payload.unbind()),
        Err(e) => e,
    }
}

#[derive(Debug, Deserialize)]
struct SpecDocument {
    acciones: HashMap<String, i32>,
    modelos: HashMap<String, ModelSpecRaw>,
    accion_modelo: HashMap<String, String>,
}

#[derive(Debug, Deserialize)]
struct ModelSpecRaw {
    extra: String,
    #[serde(default)]
    custom: String,
    fields: HashMap<String, FieldSpecRaw>,
}

#[derive(Debug, Deserialize)]
struct FieldSpecRaw {
    kind: String,
    required: bool,
    #[serde(default)]
    default: Option<serde_json::Value>,
    #[serde(default)]
    default_factory: Option<String>,
    #[serde(default)]
    min_length: Option<usize>,
    #[serde(default)]
    max_length: Option<usize>,
    #[serde(default)]
    ge: Option<f64>,
    #[serde(default)]
    le: Option<f64>,
    #[serde(default)]
    pattern: Option<String>,
    #[serde(default)]
    literals: Option<Vec<String>>,
    #[serde(default)]
    item_model: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum FieldKind {
    Str,
    OptStr,
    Int,
    OptInt,
    Float,
    OptFloat,
    Bool,
    OptBool,
    IntOrStr,
    StrOrListStr,
    ListStr,
    DictAny,
    ListDictAny,
    OptListDictAny,
    Literal,
    ListModel,
    OptListModel,
}

#[derive(Debug, Clone)]
struct FieldSpec {
    kind: FieldKind,
    required: bool,
    default: Option<serde_json::Value>,
    default_factory: Option<String>,
    min_length: Option<usize>,
    max_length: Option<usize>,
    ge: Option<f64>,
    le: Option<f64>,
    pattern: Option<Regex>,
    literals: Vec<String>,
    item_model: Option<String>,
}

#[derive(Debug, Clone)]
struct ModelSpec {
    name: String,
    forbid_extra: bool,
    custom: String,
    fields: HashMap<String, FieldSpec>,
}

#[pyclass]
pub struct SchemaRegistry {
    acciones: HashMap<String, i32>,
    modelos: HashMap<String, ModelSpec>,
    accion_modelo: HashMap<String, String>,
}

fn parse_kind(s: &str) -> Result<FieldKind, String> {
    match s {
        "str" => Ok(FieldKind::Str),
        "opt_str" => Ok(FieldKind::OptStr),
        "int" => Ok(FieldKind::Int),
        "opt_int" => Ok(FieldKind::OptInt),
        "float" => Ok(FieldKind::Float),
        "opt_float" => Ok(FieldKind::OptFloat),
        "bool" => Ok(FieldKind::Bool),
        "opt_bool" => Ok(FieldKind::OptBool),
        "int_or_str" => Ok(FieldKind::IntOrStr),
        "str_or_list_str" => Ok(FieldKind::StrOrListStr),
        "list_str" => Ok(FieldKind::ListStr),
        "dict_any" => Ok(FieldKind::DictAny),
        "list_dict_any" => Ok(FieldKind::ListDictAny),
        "opt_list_dict_any" => Ok(FieldKind::OptListDictAny),
        "literal" => Ok(FieldKind::Literal),
        "list_model" => Ok(FieldKind::ListModel),
        "opt_list_model" => Ok(FieldKind::OptListModel),
        other => Err(format!("tipo de campo no soportado: {other}")),
    }
}

// ---------------------------------------------------------------------------
// Utilidades de normalizacion y validadores especificos (1:1 con Python)
// ---------------------------------------------------------------------------

fn sin_acentos_nfkd(texto: &str) -> String {
    texto
        .trim()
        .to_lowercase()
        .nfkd()
        .filter(|c| !is_combining_mark(*c))
        .collect()
}

pub(crate) fn is_combining_mark(c: char) -> bool {
    matches!(
        c as u32,
        0x0300..=0x036F
            | 0x1AB0..=0x1AFF
            | 0x1DC0..=0x1DFF
            | 0x20D0..=0x20FF
            | 0xFE20..=0xFE2F
    )
}

fn py_to_str_or_empty(obj: &Bound<'_, PyAny>) -> PyResult<String> {
    if obj.is_none() {
        return Ok(String::new());
    }
    if let Ok(s) = obj.extract::<String>() {
        return Ok(s);
    }
    Ok(obj.str()?.to_string_lossy().into_owned())
}

fn regex_multimedia_spotify() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"spotify|musica|cancion|playlist|audio").unwrap())
}

fn regex_multimedia_video() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"video|youtube|netflix|twitch|pelicula|serie|navegador|chrome|edge").unwrap()
    })
}

fn regex_gmail_email() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$",
        )
        .unwrap()
    })
}

fn regex_windows_drive() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Za-z]:").unwrap())
}

// --- Port exacto de funciones puras de core/estado_orbe.py para ParamControlOrbe ---

const PALETA_ORBE: &[(&str, &str, &str)] = &[
    ("serena", "#00e5ff", "serena"),
    ("pensativa", "#ec4899", "pensativa"),
    ("alegre", "#fbbf24", "entusiasta"),
    ("triste", "#60a5fa", "melancólica"),
    ("enojada", "#ff1744", "firme"),
    ("sorpresa", "#22d3ee", "sorprendida"),
    ("curiosa", "#34d399", "curiosa"),
    ("orgullosa", "#a78bfa", "orgullosa"),
    ("tierna", "#fb7185", "tierna"),
    ("nerviosa", "#fb923c", "nerviosa"),
];

fn orbe_alias_regexes() -> &'static Vec<(Regex, &'static str)> {
    static ALIASES: OnceLock<Vec<(Regex, &'static str)>> = OnceLock::new();
    ALIASES.get_or_init(|| {
        let mut raw: Vec<(&str, &str)> = vec![
            ("rojo", "enojada"),
            ("roja", "enojada"),
            ("carmesi", "enojada"),
            ("rubi", "enojada"),
            ("escarlata", "enojada"),
            ("firme", "enojada"),
            ("enojada", "enojada"),
            ("alerta", "enojada"),
            ("azul", "triste"),
            ("azul marino", "triste"),
            ("melancolica", "triste"),
            ("melancólica", "triste"),
            ("triste", "triste"),
            ("luto", "triste"),
            ("oro", "alegre"),
            ("dorado", "alegre"),
            ("amarillo", "alegre"),
            ("ambar", "alegre"),
            ("alegre", "alegre"),
            ("entusiasta", "alegre"),
            ("feliz", "alegre"),
            ("magenta", "pensativa"),
            ("fucsia", "pensativa"),
            ("morado", "pensativa"),
            ("pensativa", "pensativa"),
            ("duda", "pensativa"),
            ("cian", "serena"),
            ("turquesa", "serena"),
            ("serena", "serena"),
            ("neutro", "serena"),
            ("electrico", "sorpresa"),
            ("sorpresa", "sorpresa"),
            ("asombro", "sorpresa"),
            ("verde", "curiosa"),
            ("esmeralda", "curiosa"),
            ("curiosa", "curiosa"),
            ("violeta", "orgullosa"),
            ("lila", "orgullosa"),
            ("orgullosa", "orgullosa"),
            ("rosa", "tierna"),
            ("tierna", "tierna"),
            ("cariñosa", "tierna"),
            ("naranja", "nerviosa"),
            ("nerviosa", "nerviosa"),
            ("ansiosa", "nerviosa"),
        ];
        // Mismo orden que Python: sorted(..., key=len, reverse=True)
        raw.sort_by(|a, b| b.0.chars().count().cmp(&a.0.chars().count()));
        raw.into_iter()
            .map(|(alias, clave)| {
                let norm = sin_acentos_nfkd(alias);
                let pat = format!(r"\b{}\b", regex::escape(&norm));
                (Regex::new(&pat).unwrap(), clave)
            })
            .collect()
    })
}

fn orbe_resolver_emocion(valor: &str) -> String {
    let t = sin_acentos_nfkd(valor);
    if t.is_empty() {
        return String::new();
    }
    if t.starts_with("automatico") || t.starts_with("auto") {
        return "automatico".to_string();
    }
    for (clave, color, etiqueta) in PALETA_ORBE {
        if t == *clave || t == *color || t == *etiqueta {
            return (*clave).to_string();
        }
    }
    for (re, clave) in orbe_alias_regexes() {
        if re.is_match(&t) {
            return (*clave).to_string();
        }
    }
    String::new()
}

fn orbe_duracion_en_texto(texto: &str) -> i64 {
    static RE: OnceLock<Regex> = OnceLock::new();
    let re = RE.get_or_init(|| {
        Regex::new(
            r"\b(?:durante|por|dura|deja(?:r)?|fija(?:r)?)?\s*(\d{1,6})\s*(min|minuto|minutos|s|seg|segs|segundo|segundos)\b",
        )
        .unwrap()
    });
    let t = sin_acentos_nfkd(texto);
    if let Some(caps) = re.captures(&t) {
        if let Ok(cantidad) = caps[1].parse::<i64>() {
            let unit = &caps[2];
            let secs = if unit.starts_with("min") {
                cantidad.saturating_mul(60)
            } else {
                cantidad
            };
            return secs.clamp(1, 600);
        }
    }
    0
}

fn orbe_resolver_posicion(valor: &str) -> String {
    static POS_ALEATORIA: OnceLock<HashSet<&'static str>> = OnceLock::new();
    let aleatorias = POS_ALEATORIA.get_or_init(|| {
        [
            "aleatoria",
            "aleatorio",
            "random",
            "azar",
            "al_azar",
            "donde_quieras",
            "donde_tu_quieras",
            "cualquiera",
            "otro_lado",
            "otro_lugar",
            "por_ahi",
        ]
        .into_iter()
        .collect()
    });
    static POSICIONES: OnceLock<HashSet<&'static str>> = OnceLock::new();
    let posiciones = POSICIONES.get_or_init(|| {
        [
            "arriba_izquierda",
            "arriba_centro",
            "arriba_derecha",
            "centro_izquierda",
            "centro",
            "centro_derecha",
            "abajo_izquierda",
            "abajo_centro",
            "abajo_derecha",
        ]
        .into_iter()
        .collect()
    });
    static RE_ARRIBA: OnceLock<Regex> = OnceLock::new();
    static RE_ABAJO: OnceLock<Regex> = OnceLock::new();
    static RE_IZQ: OnceLock<Regex> = OnceLock::new();
    static RE_DER: OnceLock<Regex> = OnceLock::new();
    static RE_CEN: OnceLock<Regex> = OnceLock::new();

    let t = sin_acentos_nfkd(valor).replace('-', "_").replace(' ', "_");
    if t.is_empty() {
        return String::new();
    }
    if aleatorias.contains(t.as_str()) {
        return "aleatoria".to_string();
    }
    if posiciones.contains(t.as_str()) {
        return t;
    }

    let spaced = t.replace('_', " ");
    let vert = if RE_ARRIBA
        .get_or_init(|| Regex::new(r"\b(arriba|superior|tope)\b").unwrap())
        .is_match(&spaced)
    {
        "arriba"
    } else if RE_ABAJO
        .get_or_init(|| Regex::new(r"\b(abajo|inferior|fondo)\b").unwrap())
        .is_match(&spaced)
    {
        "abajo"
    } else {
        ""
    };
    let horiz = if RE_IZQ
        .get_or_init(|| Regex::new(r"\b(izquierda|izq)\b").unwrap())
        .is_match(&spaced)
    {
        "izquierda"
    } else if RE_DER
        .get_or_init(|| Regex::new(r"\b(derecha|der)\b").unwrap())
        .is_match(&spaced)
    {
        "derecha"
    } else if RE_CEN
        .get_or_init(|| Regex::new(r"\b(centro|centrada|centrado|medio)\b").unwrap())
        .is_match(&spaced)
    {
        "centro"
    } else {
        ""
    };

    if !vert.is_empty() && !horiz.is_empty() {
        return format!("{vert}_{horiz}");
    }
    if !vert.is_empty() {
        return format!("{vert}_centro");
    }
    if horiz == "centro" {
        return "centro".to_string();
    }
    if horiz == "izquierda" || horiz == "derecha" {
        if spaced.contains("esquina") {
            return format!("abajo_{horiz}");
        }
        return format!("centro_{horiz}");
    }
    String::new()
}

fn orbe_tamano_en_texto(texto: &str) -> i64 {
    static RE_GIG: OnceLock<Regex> = OnceLock::new();
    static RE_GRA: OnceLock<Regex> = OnceLock::new();
    static RE_MED: OnceLock<Regex> = OnceLock::new();
    static RE_PEQ: OnceLock<Regex> = OnceLock::new();
    static RE_PX: OnceLock<Regex> = OnceLock::new();

    let t = sin_acentos_nfkd(texto);
    if t.is_empty() {
        return 0;
    }
    if RE_GIG
        .get_or_init(|| Regex::new(r"\b(gigante|enorme|maxima|maximo)\b").unwrap())
        .is_match(&t)
    {
        return 280;
    }
    if RE_GRA
        .get_or_init(|| Regex::new(r"\b(grande|agrandar|agranda)\b").unwrap())
        .is_match(&t)
    {
        return 210;
    }
    if RE_MED
        .get_or_init(|| Regex::new(r"\b(mediana|mediano|normal|medio)\b").unwrap())
        .is_match(&t)
    {
        return 144;
    }
    if RE_PEQ
        .get_or_init(|| {
            Regex::new(r"\b(pequena|pequeno|chica|chico|chiquita|mini|achica)\b").unwrap()
        })
        .is_match(&t)
    {
        return 92;
    }
    if let Some(caps) = RE_PX
        .get_or_init(|| Regex::new(r"\b(\d{2,3})\s*(?:px|pixeles|puntos)\b").unwrap())
        .captures(&t)
    {
        if let Ok(n) = caps[1].parse::<i64>() {
            return n.clamp(72, 320);
        }
    }
    0
}

fn orbe_resolver_tamano(v: &Bound<'_, PyAny>) -> PyResult<i64> {
    if !v.is_instance_of::<PyBool>() {
        if let Ok(i) = v.extract::<i64>() {
            return Ok(if i > 0 { i.clamp(72, 320) } else { 0 });
        }
        if let Ok(f) = v.extract::<f64>() {
            let n = f as i64;
            return Ok(if n > 0 { n.clamp(72, 320) } else { 0 });
        }
    }
    let s = py_to_str_or_empty(v)?;
    let t = sin_acentos_nfkd(&s);
    if t.is_empty() {
        return Ok(0);
    }
    if t.chars().all(|c| c.is_ascii_digit()) {
        if let Ok(n) = t.parse::<i64>() {
            return Ok(if n > 0 { n.clamp(72, 320) } else { 0 });
        }
    }
    Ok(orbe_tamano_en_texto(&t))
}

fn validar_url_http_interna(valor: &str, solo_https: bool) -> Result<String, &'static str> {
    let url_str = valor.trim();
    if url_str.contains('\r') || url_str.contains('\n') {
        return Err(if solo_https {
            "las fuentes deben ser URL HTTPS sin credenciales"
        } else {
            "La URL debe usar HTTP o HTTPS y no incluir credenciales."
        });
    }
    let parsed = Url::parse(url_str).map_err(|_| {
        if solo_https {
            "una fuente no contiene una URL válida"
        } else {
            "La URL no es válida."
        }
    })?;
    let scheme = parsed.scheme();
    let scheme_ok = if solo_https {
        scheme.eq_ignore_ascii_case("https")
    } else {
        scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https")
    };
    let has_creds = !parsed.username().is_empty()
        || parsed.password().is_some()
        || has_explicit_userinfo(url_str);
    if !scheme_ok || parsed.host_str().is_none() || has_creds {
        return Err(if solo_https {
            "las fuentes deben ser URL HTTPS sin credenciales"
        } else {
            "La URL debe usar HTTP o HTTPS y no incluir credenciales."
        });
    }
    Ok(url_str.to_string())
}

/// Detecta `https://@host` donde url::Url deja username vacio pero Python urlsplit pone username="" (not None).
fn has_explicit_userinfo(url_str: &str) -> bool {
    if let Some(after_scheme) = url_str.split_once("://").map(|x| x.1) {
        let authority = after_scheme
            .split(['/', '?', '#'])
            .next()
            .unwrap_or("");
        return authority.contains('@');
    }
    false
}

fn validar_url_video(valor: &str) -> Result<String, &'static str> {
    let url_str = valor.trim();
    if url_str.is_empty() {
        return Ok(String::new());
    }
    // Coincide con urlsplit: scheme exacto en ("http", "https") y netloc no vacio.
    let Some((scheme, rest)) = url_str.split_once("://") else {
        return Err("El link del video debe empezar con http:// o https://.");
    };
    let scheme_lower = scheme.to_ascii_lowercase();
    if scheme_lower != "http" && scheme_lower != "https" {
        return Err("El link del video debe empezar con http:// o https://.");
    }
    let netloc = rest.split(['/', '?', '#']).next().unwrap_or("");
    if netloc.is_empty() {
        return Err("El link del video debe empezar con http:// o https://.");
    }
    Ok(url_str.to_string())
}

fn json_to_py(py: Python<'_>, val: &serde_json::Value) -> PyResult<PyObject> {
    match val {
        serde_json::Value::Null => Ok(py.None()),
        serde_json::Value::Bool(b) => Ok(b.into_pyobject(py)?.to_owned().into_any().unbind()),
        serde_json::Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Ok(i.into_pyobject(py)?.into_any().unbind())
            } else if let Some(u) = n.as_u64() {
                Ok(u.into_pyobject(py)?.into_any().unbind())
            } else if let Some(f) = n.as_f64() {
                Ok(f.into_pyobject(py)?.into_any().unbind())
            } else {
                Ok(py.None())
            }
        }
        serde_json::Value::String(s) => Ok(s.into_pyobject(py)?.into_any().unbind()),
        serde_json::Value::Array(arr) => {
            let list = PyList::empty(py);
            for item in arr {
                list.append(json_to_py(py, item)?)?;
            }
            Ok(list.into_any().unbind())
        }
        serde_json::Value::Object(map) => {
            let dict = PyDict::new(py);
            for (k, v) in map {
                dict.set_item(k, json_to_py(py, v)?)?;
            }
            Ok(dict.into_any().unbind())
        }
    }
}

fn extract_int_lax(obj: &Bound<'_, PyAny>) -> Option<i64> {
    if obj.is_instance_of::<PyBool>() {
        return obj.extract::<bool>().ok().map(|b| if b { 1 } else { 0 });
    }
    if obj.is_instance_of::<PyInt>() {
        return obj.extract::<i64>().ok();
    }
    if obj.is_instance_of::<PyFloat>() {
        if let Ok(f) = obj.extract::<f64>() {
            if f.is_finite() && f.fract() == 0.0 && f >= i64::MIN as f64 && f <= i64::MAX as f64 {
                return Some(f as i64);
            }
        }
        return None;
    }
    if let Ok(s) = obj.extract::<String>() {
        return s.trim().parse::<i64>().ok();
    }
    None
}

fn extract_float_lax(obj: &Bound<'_, PyAny>) -> Option<f64> {
    if obj.is_instance_of::<PyBool>() {
        return obj.extract::<bool>().ok().map(|b| if b { 1.0 } else { 0.0 });
    }
    if obj.is_instance_of::<PyInt>() {
        return obj.extract::<i64>().ok().map(|i| i as f64);
    }
    if obj.is_instance_of::<PyFloat>() {
        return obj.extract::<f64>().ok();
    }
    if let Ok(s) = obj.extract::<String>() {
        return s.trim().parse::<f64>().ok();
    }
    None
}

fn extract_bool_lax(obj: &Bound<'_, PyAny>) -> Option<bool> {
    if obj.is_instance_of::<PyBool>() {
        return obj.extract::<bool>().ok();
    }
    if obj.is_instance_of::<PyInt>() {
        return match obj.extract::<i64>().ok()? {
            0 => Some(false),
            1 => Some(true),
            _ => None,
        };
    }
    if let Ok(s) = obj.extract::<String>() {
        return match s.trim().to_ascii_lowercase().as_str() {
            "true" | "1" | "yes" | "y" | "t" | "on" => Some(true),
            "false" | "0" | "no" | "n" | "f" | "off" => Some(false),
            _ => None,
        };
    }
    None
}

impl SchemaRegistry {
    fn validate_str(
        &self,
        val: &Bound<'_, PyAny>,
        spec: &FieldSpec,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> Option<String> {
        if !val.is_instance_of::<PyString>() {
            issues.push(ValidationIssue::new(
                loc.to_vec(),
                "Input should be a valid string",
                "string_type",
            ));
            return None;
        }
        let s: String = val.extract().ok()?;
        let char_len = s.chars().count();
        if let Some(min_l) = spec.min_length {
            if char_len < min_l {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("String should have at least {min_l} characters"),
                    "string_too_short",
                ));
                return None;
            }
        }
        if let Some(max_l) = spec.max_length {
            if char_len > max_l {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("String should have at most {max_l} characters"),
                    "string_too_long",
                ));
                return None;
            }
        }
        if let Some(ref re) = spec.pattern {
            if !re.is_match(&s) {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("String should match pattern '{}'", re.as_str()),
                    "string_pattern_mismatch",
                ));
                return None;
            }
        }
        Some(s)
    }

    fn validate_int(
        &self,
        val: &Bound<'_, PyAny>,
        spec: &FieldSpec,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> Option<i64> {
        let Some(n) = extract_int_lax(val) else {
            issues.push(ValidationIssue::new(
                loc.to_vec(),
                "Input should be a valid integer",
                "int_type",
            ));
            return None;
        };
        if let Some(ge) = spec.ge {
            if (n as f64) < ge {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("Input should be greater than or equal to {}", ge as i64),
                    "greater_than_equal",
                ));
                return None;
            }
        }
        if let Some(le) = spec.le {
            if (n as f64) > le {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("Input should be less than or equal to {}", le as i64),
                    "less_than_equal",
                ));
                return None;
            }
        }
        Some(n)
    }

    fn validate_float(
        &self,
        val: &Bound<'_, PyAny>,
        spec: &FieldSpec,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> Option<f64> {
        let Some(f) = extract_float_lax(val) else {
            issues.push(ValidationIssue::new(
                loc.to_vec(),
                "Input should be a valid number",
                "float_type",
            ));
            return None;
        };
        if let Some(ge) = spec.ge {
            if f < ge {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("Input should be greater than or equal to {ge}"),
                    "greater_than_equal",
                ));
                return None;
            }
        }
        if let Some(le) = spec.le {
            if f > le {
                issues.push(ValidationIssue::new(
                    loc.to_vec(),
                    format!("Input should be less than or equal to {le}"),
                    "less_than_equal",
                ));
                return None;
            }
        }
        Some(f)
    }

    fn validate_field_value(
        &self,
        py: Python<'_>,
        val: &Bound<'_, PyAny>,
        spec: &FieldSpec,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> PyResult<Option<PyObject>> {
        match spec.kind {
            FieldKind::Str => Ok(self
                .validate_str(val, spec, loc, issues)
                .map(|s| s.into_pyobject(py).unwrap().into_any().unbind())),
            FieldKind::OptStr => {
                if val.is_none() {
                    Ok(Some(py.None()))
                } else {
                    Ok(self
                        .validate_str(val, spec, loc, issues)
                        .map(|s| s.into_pyobject(py).unwrap().into_any().unbind()))
                }
            }
            FieldKind::Int => Ok(self
                .validate_int(val, spec, loc, issues)
                .map(|n| n.into_pyobject(py).unwrap().into_any().unbind())),
            FieldKind::OptInt => {
                if val.is_none() {
                    Ok(Some(py.None()))
                } else {
                    Ok(self
                        .validate_int(val, spec, loc, issues)
                        .map(|n| n.into_pyobject(py).unwrap().into_any().unbind()))
                }
            }
            FieldKind::Float => Ok(self
                .validate_float(val, spec, loc, issues)
                .map(|f| f.into_pyobject(py).unwrap().into_any().unbind())),
            FieldKind::OptFloat => {
                if val.is_none() {
                    Ok(Some(py.None()))
                } else {
                    Ok(self
                        .validate_float(val, spec, loc, issues)
                        .map(|f| f.into_pyobject(py).unwrap().into_any().unbind()))
                }
            }
            FieldKind::Bool => {
                if let Some(b) = extract_bool_lax(val) {
                    Ok(Some(b.into_pyobject(py)?.to_owned().into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid boolean",
                        "bool_type",
                    ));
                    Ok(None)
                }
            }
            FieldKind::OptBool => {
                if val.is_none() {
                    Ok(Some(py.None()))
                } else if let Some(b) = extract_bool_lax(val) {
                    Ok(Some(b.into_pyobject(py)?.to_owned().into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid boolean",
                        "bool_type",
                    ));
                    Ok(None)
                }
            }
            FieldKind::IntOrStr => {
                if val.is_instance_of::<PyString>() {
                    let s: String = val.extract()?;
                    Ok(Some(s.into_pyobject(py)?.into_any().unbind()))
                } else if let Some(n) = extract_int_lax(val) {
                    Ok(Some(n.into_pyobject(py)?.into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid integer or string",
                        "union_tag_invalid",
                    ));
                    Ok(None)
                }
            }
            FieldKind::StrOrListStr => {
                if val.is_instance_of::<PyString>() {
                    let s: String = val.extract()?;
                    Ok(Some(s.into_pyobject(py)?.into_any().unbind()))
                } else if val.is_instance_of::<PyList>() || val.is_instance_of::<PyTuple>() {
                    let out = PyList::empty(py);
                    for (idx, item) in val.try_iter()?.enumerate() {
                        let item = item?;
                        if !item.is_instance_of::<PyString>() {
                            let mut sub_loc = loc.to_vec();
                            sub_loc.push(idx.to_string());
                            issues.push(ValidationIssue::new(
                                sub_loc,
                                "Input should be a valid string",
                                "string_type",
                            ));
                            return Ok(None);
                        }
                        out.append(item)?;
                    }
                    Ok(Some(out.into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid string or list of strings",
                        "string_type",
                    ));
                    Ok(None)
                }
            }
            FieldKind::ListStr => {
                if !(val.is_instance_of::<PyList>() || val.is_instance_of::<PyTuple>()) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid list",
                        "list_type",
                    ));
                    return Ok(None);
                }
                let out = PyList::empty(py);
                let mut count = 0usize;
                for (idx, item) in val.try_iter()?.enumerate() {
                    let item = item?;
                    if !item.is_instance_of::<PyString>() {
                        let mut sub_loc = loc.to_vec();
                        sub_loc.push(idx.to_string());
                        issues.push(ValidationIssue::new(
                            sub_loc,
                            "Input should be a valid string",
                            "string_type",
                        ));
                        return Ok(None);
                    }
                    out.append(item)?;
                    count += 1;
                }
                if let Some(min_l) = spec.min_length {
                    if count < min_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at least {min_l} items"),
                            "too_short",
                        ));
                        return Ok(None);
                    }
                }
                if let Some(max_l) = spec.max_length {
                    if count > max_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at most {max_l} items"),
                            "too_long",
                        ));
                        return Ok(None);
                    }
                }
                Ok(Some(out.into_any().unbind()))
            }
            FieldKind::DictAny => {
                if let Ok(d) = val.downcast::<PyDict>() {
                    let out = PyDict::new(py);
                    for (k, v) in d.iter() {
                        if !k.is_instance_of::<PyString>() {
                            issues.push(ValidationIssue::new(
                                loc.to_vec(),
                                "Input should be a valid dictionary with string keys",
                                "dict_type",
                            ));
                            return Ok(None);
                        }
                        out.set_item(k, v)?;
                    }
                    Ok(Some(out.into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid dictionary",
                        "dict_type",
                    ));
                    Ok(None)
                }
            }
            FieldKind::ListDictAny | FieldKind::OptListDictAny => {
                if matches!(spec.kind, FieldKind::OptListDictAny) && val.is_none() {
                    return Ok(Some(py.None()));
                }
                if !(val.is_instance_of::<PyList>() || val.is_instance_of::<PyTuple>()) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid list",
                        "list_type",
                    ));
                    return Ok(None);
                }
                let out = PyList::empty(py);
                let mut count = 0usize;
                for (idx, item) in val.try_iter()?.enumerate() {
                    let item = item?;
                    if !item.is_instance_of::<PyDict>() {
                        let mut sub_loc = loc.to_vec();
                        sub_loc.push(idx.to_string());
                        issues.push(ValidationIssue::new(
                            sub_loc,
                            "Input should be a valid dictionary",
                            "dict_type",
                        ));
                        return Ok(None);
                    }
                    out.append(item)?;
                    count += 1;
                }
                if let Some(min_l) = spec.min_length {
                    if count < min_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at least {min_l} items"),
                            "too_short",
                        ));
                        return Ok(None);
                    }
                }
                if let Some(max_l) = spec.max_length {
                    if count > max_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at most {max_l} items"),
                            "too_long",
                        ));
                        return Ok(None);
                    }
                }
                Ok(Some(out.into_any().unbind()))
            }
            FieldKind::Literal => {
                if !val.is_instance_of::<PyString>() {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        format!("Input should be one of {:?}", spec.literals),
                        "literal_error",
                    ));
                    return Ok(None);
                }
                let s: String = val.extract()?;
                if spec.literals.iter().any(|lit| lit == &s) {
                    Ok(Some(s.into_pyobject(py)?.into_any().unbind()))
                } else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        format!("Input should be one of {:?}", spec.literals),
                        "literal_error",
                    ));
                    Ok(None)
                }
            }
            FieldKind::ListModel | FieldKind::OptListModel => {
                if matches!(spec.kind, FieldKind::OptListModel) && val.is_none() {
                    return Ok(Some(py.None()));
                }
                if !(val.is_instance_of::<PyList>() || val.is_instance_of::<PyTuple>()) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Input should be a valid list",
                        "list_type",
                    ));
                    return Ok(None);
                }
                let item_model_name = spec.item_model.as_deref().unwrap_or("");
                let Some(item_model) = self.modelos.get(item_model_name) else {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        format!("Unknown nested model {item_model_name}"),
                        "value_error",
                    ));
                    return Ok(None);
                };
                let out = PyList::empty(py);
                let mut count = 0usize;
                for (idx, item) in val.try_iter()?.enumerate() {
                    let item = item?;
                    let item_dict_owned: Py<PyDict>;
                    let item_dict_bound: Bound<'_, PyDict> =
                        if let Ok(d) = item.downcast::<PyDict>() {
                            d.clone()
                        } else if item.hasattr("model_dump")? {
                            let dumped = item.call_method0("model_dump")?;
                            item_dict_owned = dumped.downcast::<PyDict>()?.clone().unbind();
                            item_dict_owned.bind(py).clone()
                        } else {
                            let mut sub_loc = loc.to_vec();
                            sub_loc.push(idx.to_string());
                            issues.push(ValidationIssue::new(
                                sub_loc,
                                "Input should be a valid dictionary or model instance",
                                "model_type",
                            ));
                            return Ok(None);
                        };
                    let mut sub_loc = loc.to_vec();
                    sub_loc.push(idx.to_string());
                    let validated_item =
                        self.validate_model_dict(py, item_model, &item_dict_bound, &sub_loc, issues)?;
                    if let Some(vi) = validated_item {
                        out.append(vi)?;
                    }
                    count += 1;
                }
                if let Some(min_l) = spec.min_length {
                    if count < min_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at least {min_l} items"),
                            "too_short",
                        ));
                        return Ok(None);
                    }
                }
                if let Some(max_l) = spec.max_length {
                    if count > max_l {
                        issues.push(ValidationIssue::new(
                            loc.to_vec(),
                            format!("List should have at most {max_l} items"),
                            "too_long",
                        ));
                        return Ok(None);
                    }
                }
                Ok(Some(out.into_any().unbind()))
            }
        }
    }

    fn apply_before_validator(
        &self,
        py: Python<'_>,
        custom: &str,
        field: &str,
        val: &Bound<'_, PyAny>,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> PyResult<Option<PyObject>> {
        match (custom, field) {
            ("ParamControlMultimedia", "nivel") => {
                if val.is_none() {
                    return Ok(Some(py.None()));
                }
                if let Ok(s) = val.extract::<String>() {
                    if s.is_empty() {
                        return Ok(Some(py.None()));
                    }
                    if let Ok(n) = s.trim().parse::<i64>() {
                        return Ok(Some(n.into_pyobject(py)?.into_any().unbind()));
                    }
                    return Ok(Some(py.None()));
                }
                if let Some(n) = extract_int_lax(val) {
                    return Ok(Some(n.into_pyobject(py)?.into_any().unbind()));
                }
                // Python int(v) para float trunca hacia cero:
                if let Ok(f) = val.extract::<f64>() {
                    if f.is_finite() {
                        return Ok(Some((f as i64).into_pyobject(py)?.into_any().unbind()));
                    }
                }
                Ok(Some(py.None()))
            }
            ("ParamControlMultimedia", "app") => {
                let raw = py_to_str_or_empty(val)?;
                let texto = sin_acentos_nfkd(&raw);
                let out = if regex_multimedia_spotify().is_match(&texto) {
                    "spotify"
                } else if regex_multimedia_video().is_match(&texto) {
                    "video"
                } else {
                    ""
                };
                Ok(Some(out.into_pyobject(py)?.into_any().unbind()))
            }
            (
                "ParamControlYouTube"
                | "ParamNavegarNavegador"
                | "ParamLeerPaginaNavegador"
                | "ParamInteractuarPaginaNavegador",
                "navegador",
            ) => {
                let raw = py_to_str_or_empty(val)?;
                let norm = if raw.is_empty() {
                    "edge".to_string()
                } else {
                    raw.trim().to_lowercase()
                };
                Ok(Some(norm.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamControlYouTube", "consulta") => {
                let raw = py_to_str_or_empty(val)?;
                let consulta = raw.trim().to_string();
                if consulta.is_empty() || consulta.chars().any(|c| (c as u32) < 32) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Indica una búsqueda de YouTube válida.",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(consulta.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamAnalizarVideo", "url") => {
                let raw = py_to_str_or_empty(val)?;
                match validar_url_video(&raw) {
                    Ok(u) => Ok(Some(u.into_pyobject(py)?.into_any().unbind())),
                    Err(msg) => {
                        issues.push(ValidationIssue::new(loc.to_vec(), msg, "value_error"));
                        Ok(None)
                    }
                }
            }
            ("ParamAnalizarVideo", "enfoque") => {
                let raw = py_to_str_or_empty(val)?;
                let collapsed: String = raw.split_whitespace().collect::<Vec<_>>().join(" ");
                let truncated: String = collapsed.chars().take(500).collect();
                Ok(Some(truncated.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamControlOrbe", "emocion") => {
                let raw = py_to_str_or_empty(val)?;
                let valor = raw.trim().to_lowercase();
                if valor.is_empty() {
                    return Ok(Some("".into_pyobject(py)?.into_any().unbind()));
                }
                let sa = sin_acentos_nfkd(&valor);
                if matches!(sa.as_str(), "automatico" | "auto" | "normal") {
                    return Ok(Some("automatico".into_pyobject(py)?.into_any().unbind()));
                }
                let clave = orbe_resolver_emocion(&valor);
                if clave.is_empty() || clave == "automatico" {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "color de orbe no reconocido",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(clave.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamControlOrbe", "duracion") => {
                if val.is_none() {
                    return Ok(Some(30i64.into_pyobject(py)?.into_any().unbind()));
                }
                if let Ok(s) = val.extract::<String>() {
                    if s.is_empty() {
                        return Ok(Some(30i64.into_pyobject(py)?.into_any().unbind()));
                    }
                    let d = orbe_duracion_en_texto(&s);
                    let out = if d > 0 { d } else { 30 };
                    return Ok(Some(out.into_pyobject(py)?.into_any().unbind()));
                }
                let n = if let Some(i) = extract_int_lax(val) {
                    i.clamp(0, 600)
                } else if let Ok(f) = val.extract::<f64>() {
                    if f.is_finite() {
                        (f as i64).clamp(0, 600)
                    } else {
                        30
                    }
                } else {
                    30
                };
                Ok(Some(n.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamControlOrbe", "posicion") => {
                let raw = py_to_str_or_empty(val)?;
                let valor = raw.trim();
                if valor.is_empty() {
                    return Ok(Some("".into_pyobject(py)?.into_any().unbind()));
                }
                let pos = orbe_resolver_posicion(valor);
                if pos.is_empty() {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "posición de orbe no reconocida",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(pos.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamControlOrbe", "tamano") => {
                if val.is_none() {
                    return Ok(Some("".into_pyobject(py)?.into_any().unbind()));
                }
                if let Ok(s) = val.extract::<String>() {
                    if s.is_empty() {
                        return Ok(Some("".into_pyobject(py)?.into_any().unbind()));
                    }
                }
                if let Ok(i) = val.extract::<i64>() {
                    if i == 0 {
                        return Ok(Some("".into_pyobject(py)?.into_any().unbind()));
                    }
                }
                let px = orbe_resolver_tamano(val)?;
                if px <= 0 {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "tamaño de orbe no reconocido",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(px.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamSpotifyReproducir", "playlist" | "cancion" | "artista" | "opcion") => {
                let s = py_to_str_or_empty(val)?;
                Ok(Some(s.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamInvestigarYAbrir", "open_results") => {
                if val.is_instance_of::<PyInt>() && !val.is_instance_of::<PyBool>() {
                    let n: i64 = val.extract()?;
                    return Ok(Some((n > 0).into_pyobject(py)?.to_owned().into_any().unbind()));
                }
                Ok(Some(val.clone().unbind()))
            }
            ("ParamProponerAutorreparacion", "cambios") => {
                let mut current = val.clone().unbind();
                if let Ok(s) = val.extract::<String>() {
                    let trimmed = s.trim();
                    if trimmed.starts_with('[') || trimmed.starts_with('{') {
                        if let Ok(parsed) = serde_json::from_str::<serde_json::Value>(trimmed) {
                            current = json_to_py(py, &parsed)?;
                        }
                    }
                }
                if current.bind(py).is_instance_of::<PyDict>() {
                    let list = PyList::new(py, [current.bind(py)])?;
                    return Ok(Some(list.into_any().unbind()));
                }
                Ok(Some(current))
            }
            ("ParamProponerAutorreparacion", "como_lo_hara" | "pruebas_validar") => {
                if val.is_none() {
                    return Ok(Some(PyList::empty(py).into_any().unbind()));
                }
                if let Ok(s) = val.extract::<String>() {
                    let t = s.trim();
                    if t.is_empty() {
                        return Ok(Some(PyList::empty(py).into_any().unbind()));
                    }
                    let list = PyList::new(py, [t])?;
                    return Ok(Some(list.into_any().unbind()));
                }
                Ok(Some(val.clone().unbind()))
            }
            _ => Ok(Some(val.clone().unbind())),
        }
    }

    fn apply_after_field_validator(
        &self,
        py: Python<'_>,
        custom: &str,
        field: &str,
        val: PyObject,
        loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> PyResult<Option<PyObject>> {
        match (custom, field) {
            ("ParamGmailBuscar", "consulta") => {
                let s: String = val.bind(py).extract()?;
                let consulta = s.trim().to_string();
                if consulta.chars().any(|c| (c as u32) < 32) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "La búsqueda de Gmail contiene caracteres no permitidos.",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(consulta.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamGmailEnviar", "destinatario") => {
                let s: String = val.bind(py).extract()?;
                let dest = s.trim().to_string();
                if !regex_gmail_email().is_match(&dest) {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "Indica una sola dirección de correo válida.",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(dest.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamGmailEnviar", "asunto") => {
                let s: String = val.bind(py).extract()?;
                let asunto = s.trim().to_string();
                if asunto.contains('\r') || asunto.contains('\n') {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "El asunto no puede contener saltos de línea.",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(asunto.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamGmailEnviar", "cuerpo") => {
                let s: String = val.bind(py).extract()?;
                if s.trim().is_empty() {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "El cuerpo del correo no puede estar vacío.",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(s.into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamNavegarNavegador", "url") => {
                let s: String = val.bind(py).extract()?;
                match validar_url_http_interna(&s, false) {
                    Ok(u) => Ok(Some(u.into_pyobject(py)?.into_any().unbind())),
                    Err(msg) => {
                        issues.push(ValidationIssue::new(loc.to_vec(), msg, "value_error"));
                        Ok(None)
                    }
                }
            }
            ("ParamInteractuarPaginaNavegador", "objetivo") => {
                let s: String = val.bind(py).extract()?;
                Ok(Some(s.trim().into_pyobject(py)?.into_any().unbind()))
            }
            ("ParamCambioProyecto", "ruta_relativa") => {
                let s: String = val.bind(py).extract()?;
                let ruta = s.replace('\\', "/");
                if ruta.starts_with('/')
                    || regex_windows_drive().is_match(&ruta)
                    || ruta.split('/').any(|part| part == "..")
                {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "la ruta del cambio debe ser relativa al proyecto",
                        "value_error",
                    ));
                    return Ok(None);
                }
                Ok(Some(val))
            }
            ("ParamGuardarAprendizajeProgramacion", "fuentes") => {
                let list = val.bind(py).downcast::<PyList>()?;
                let mut normalizadas: Vec<String> = Vec::new();
                for item in list.iter() {
                    let s: String = item.extract()?;
                    match validar_url_http_interna(&s, true) {
                        Ok(u) => {
                            if !normalizadas.contains(&u) {
                                normalizadas.push(u);
                            }
                        }
                        Err(msg) => {
                            issues.push(ValidationIssue::new(loc.to_vec(), msg, "value_error"));
                            return Ok(None);
                        }
                    }
                }
                if normalizadas.len() < 2 {
                    issues.push(ValidationIssue::new(
                        loc.to_vec(),
                        "se requieren al menos dos fuentes distintas",
                        "value_error",
                    ));
                    return Ok(None);
                }
                let out = PyList::new(py, normalizadas)?;
                Ok(Some(out.into_any().unbind()))
            }
            _ => Ok(Some(val)),
        }
    }

    fn apply_model_validator(
        &self,
        _py: Python<'_>,
        custom: &str,
        out: &Bound<'_, PyDict>,
        base_loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> PyResult<()> {
        match custom {
            "ParamControlOrbe" => {
                let emocion: String = out
                    .get_item("emocion")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let posicion: String = out
                    .get_item("posicion")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let tamano_empty = match out.get_item("tamano")? {
                    None => true,
                    Some(v) => {
                        if let Ok(s) = v.extract::<String>() {
                            s.is_empty()
                        } else if let Ok(n) = v.extract::<i64>() {
                            n == 0
                        } else {
                            v.is_none()
                        }
                    }
                };
                let flotante_none = out.get_item("flotante")?.map_or(true, |v| v.is_none());
                let dx_none = out.get_item("dx")?.map_or(true, |v| v.is_none());
                let dy_none = out.get_item("dy")?.map_or(true, |v| v.is_none());
                let deriva_none = out.get_item("deriva")?.map_or(true, |v| v.is_none());
                if emocion.is_empty()
                    && posicion.is_empty()
                    && tamano_empty
                    && flotante_none
                    && dx_none
                    && dy_none
                    && deriva_none
                {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        "indica color, posición, tamaño o visibilidad del orbe",
                        "value_error",
                    ));
                }
            }
            "ParamInteractuarPaginaNavegador" => {
                let accion: String = out
                    .get_item("accion")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let texto_none = out.get_item("texto")?.map_or(true, |v| v.is_none());
                let objetivo: String = out
                    .get_item("objetivo")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                if accion == "escribir" && texto_none {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        "La acción escribir requiere el campo texto.",
                        "value_error",
                    ));
                } else if accion != "escribir" && !texto_none {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        "El campo texto solo aplica a la acción escribir.",
                        "value_error",
                    ));
                } else if objetivo.is_empty() {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        "Indica el nombre accesible del elemento web.",
                        "value_error",
                    ));
                }
            }
            "ParamAnalizarIngenieriaInversa" => {
                let accion: String = out
                    .get_item("accion")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let objetivo: String = out
                    .get_item("objetivo")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let comando_rea: String = out
                    .get_item("comando_rea")?
                    .map(|v| v.extract().unwrap_or_default())
                    .unwrap_or_default();
                let rea_ok = accion == "rea_cli"
                    && matches!(comando_rea.trim(), "providers" | "capabilities" | "doctor");
                if !rea_ok && accion != "estado_motor" && objetivo.trim().is_empty() {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        format!("La accion '{accion}' necesita una ruta en 'objetivo'."),
                        "value_error",
                    ));
                }
            }
            "ParamCambioProyecto" => {
                let contenido_none = out.get_item("contenido")?.map_or(true, |v| v.is_none());
                let ediciones_empty = match out.get_item("ediciones")? {
                    None => true,
                    Some(v) => {
                        if v.is_none() {
                            true
                        } else if let Ok(l) = v.downcast::<PyList>() {
                            l.is_empty()
                        } else {
                            false
                        }
                    }
                };
                if contenido_none && ediciones_empty {
                    issues.push(ValidationIssue::new(
                        base_loc.to_vec(),
                        "indica contenido completo o una lista de ediciones [{buscar, reemplazar}]",
                        "value_error",
                    ));
                }
            }
            _ => {}
        }
        Ok(())
    }

    fn validate_model_dict(
        &self,
        py: Python<'_>,
        model: &ModelSpec,
        input: &Bound<'_, PyDict>,
        base_loc: &[String],
        issues: &mut Vec<ValidationIssue>,
    ) -> PyResult<Option<Py<PyDict>>> {
        let out = PyDict::new(py);
        let initial_issues = issues.len();

        // 1. Rechazar campos extra (AT-06)
        if model.forbid_extra {
            for (k, _) in input.iter() {
                let key = k.str()?.to_string_lossy().into_owned();
                if !model.fields.contains_key(&key) {
                    let mut loc = base_loc.to_vec();
                    loc.push(key);
                    issues.push(ValidationIssue::new(
                        loc,
                        "Extra inputs are not permitted",
                        "extra_forbidden",
                    ));
                }
            }
        } else {
            for (k, v) in input.iter() {
                out.set_item(k, v)?;
            }
        }

        // 2. Validar campos definidos
        for (fname, fspec) in &model.fields {
            let mut loc = base_loc.to_vec();
            loc.push(fname.clone());
            match input.get_item(fname)? {
                Some(raw_val) => {
                    let pre = self.apply_before_validator(
                        py,
                        &model.custom,
                        fname,
                        &raw_val,
                        &loc,
                        issues,
                    )?;
                    let Some(pre_val) = pre else {
                        continue;
                    };
                    let typed = self.validate_field_value(
                        py,
                        pre_val.bind(py),
                        fspec,
                        &loc,
                        issues,
                    )?;
                    let Some(typed_val) = typed else {
                        continue;
                    };
                    let post = self.apply_after_field_validator(
                        py,
                        &model.custom,
                        fname,
                        typed_val,
                        &loc,
                        issues,
                    )?;
                    if let Some(final_val) = post {
                        out.set_item(fname, final_val)?;
                    }
                }
                None => {
                    if fspec.required {
                        issues.push(ValidationIssue::new(loc, "Field required", "missing"));
                    } else if let Some(ref factory) = fspec.default_factory {
                        match factory.as_str() {
                            "list" => out.set_item(fname, PyList::empty(py))?,
                            "dict" => out.set_item(fname, PyDict::new(py))?,
                            _ => out.set_item(fname, py.None())?,
                        }
                    } else if let Some(ref def_val) = fspec.default {
                        out.set_item(fname, json_to_py(py, def_val)?)?;
                    } else {
                        out.set_item(fname, py.None())?;
                    }
                }
            }
        }

        // 3. Validadores de modelo (solo si no hubo errores de campo)
        if issues.len() == initial_issues {
            self.apply_model_validator(py, &model.custom, &out, base_loc, issues)?;
        }

        if issues.len() > initial_issues {
            Ok(None)
        } else {
            Ok(Some(out.unbind()))
        }
    }
}

#[pymethods]
impl SchemaRegistry {
    #[staticmethod]
    fn from_json(spec_json: &str) -> PyResult<Self> {
        let doc: SpecDocument = serde_json::from_str(spec_json)
            .map_err(|e| PyValueError::new_err(format!("JSON de schema invalido: {e}")))?;
        let mut modelos = HashMap::with_capacity(doc.modelos.len());
        for (mname, mraw) in doc.modelos {
            let mut fields = HashMap::with_capacity(mraw.fields.len());
            for (fname, fraw) in mraw.fields {
                let kind = parse_kind(&fraw.kind).map_err(PyValueError::new_err)?;
                let pattern = match fraw.pattern {
                    Some(p) => Some(
                        Regex::new(&p)
                            .map_err(|e| PyValueError::new_err(format!("regex invalido {p}: {e}")))?,
                    ),
                    None => None,
                };
                fields.insert(
                    fname,
                    FieldSpec {
                        kind,
                        required: fraw.required,
                        default: fraw.default,
                        default_factory: fraw.default_factory,
                        min_length: fraw.min_length,
                        max_length: fraw.max_length,
                        ge: fraw.ge,
                        le: fraw.le,
                        pattern,
                        literals: fraw.literals.unwrap_or_default(),
                        item_model: fraw.item_model,
                    },
                );
            }
            modelos.insert(
                mname.clone(),
                ModelSpec {
                    name: mname,
                    forbid_extra: mraw.extra == "forbid",
                    custom: mraw.custom,
                    fields,
                },
            );
        }
        Ok(Self {
            acciones: doc.acciones,
            modelos,
            accion_modelo: doc.accion_modelo,
        })
    }

    /// Devuelve el nivel entero (0..3) de una accion. Accion desconocida -> KeyError.
    #[pyo3(signature = (accion, skills_dinamicas=None))]
    fn nivel_de(&self, accion: &str, skills_dinamicas: Option<Vec<String>>) -> PyResult<i32> {
        if let Some(&nivel) = self.acciones.get(accion) {
            return Ok(nivel);
        }
        if let Some(skills) = skills_dinamicas {
            let limpio = accion.strip_prefix("skill_").unwrap_or(accion);
            if skills.iter().any(|s| s == limpio) {
                return Ok(2);
            }
        }
        Err(PyKeyError::new_err(accion.to_string()))
    }

    /// Valida los parametros de una accion y devuelve el dict normalizado.
    #[pyo3(signature = (accion, parametros=None, skills_dinamicas=None))]
    fn validar(
        &self,
        py: Python<'_>,
        accion: &str,
        parametros: Option<&Bound<'_, PyDict>>,
        skills_dinamicas: Option<Vec<String>>,
    ) -> PyResult<Py<PyDict>> {
        let empty = PyDict::new(py);
        let input = parametros.unwrap_or(&empty);
        let Some(model_name) = self.accion_modelo.get(accion) else {
            if let Some(skills) = skills_dinamicas {
                let limpio = accion.strip_prefix("skill_").unwrap_or(accion);
                if skills.iter().any(|s| s == limpio) {
                    return Ok(input.copy()?.unbind());
                }
            }
            return Err(PyKeyError::new_err(accion.to_string()));
        };
        let Some(model) = self.modelos.get(model_name) else {
            return Err(PyKeyError::new_err(accion.to_string()));
        };
        let mut issues = Vec::new();
        let validated = self.validate_model_dict(py, model, input, &[], &mut issues)?;
        match validated {
            Some(dict) => Ok(dict),
            None => Err(raise_validation_error(py, &model.name, issues)),
        }
    }

    /// Valida la envolvente Propuesta (extra="forbid", accion, parametros, confianza in [0.0, 1.0]).
    fn validar_propuesta(
        &self,
        py: Python<'_>,
        datos: &Bound<'_, PyDict>,
    ) -> PyResult<(String, Py<PyDict>, f64)> {
        let mut issues = Vec::new();
        for (k, _) in datos.iter() {
            let key = k.str()?.to_string_lossy().into_owned();
            if !matches!(key.as_str(), "accion" | "parametros" | "confianza") {
                issues.push(ValidationIssue::new(
                    vec![key],
                    "Extra inputs are not permitted",
                    "extra_forbidden",
                ));
            }
        }

        let accion: Option<String> = match datos.get_item("accion")? {
            None => {
                issues.push(ValidationIssue::new(
                    vec!["accion".to_string()],
                    "Field required",
                    "missing",
                ));
                None
            }
            Some(v) => {
                if v.is_instance_of::<PyString>() {
                    Some(v.extract()?)
                } else {
                    issues.push(ValidationIssue::new(
                        vec!["accion".to_string()],
                        "Input should be a valid string",
                        "string_type",
                    ));
                    None
                }
            }
        };

        let parametros: Option<Py<PyDict>> = match datos.get_item("parametros")? {
            None => Some(PyDict::new(py).unbind()),
            Some(v) => {
                if let Ok(d) = v.downcast::<PyDict>() {
                    let out = PyDict::new(py);
                    let mut ok = true;
                    for (k, val) in d.iter() {
                        if !k.is_instance_of::<PyString>() {
                            ok = false;
                            break;
                        }
                        out.set_item(k, val)?;
                    }
                    if ok {
                        Some(out.unbind())
                    } else {
                        issues.push(ValidationIssue::new(
                            vec!["parametros".to_string()],
                            "Input should be a valid dictionary",
                            "dict_type",
                        ));
                        None
                    }
                } else {
                    issues.push(ValidationIssue::new(
                        vec!["parametros".to_string()],
                        "Input should be a valid dictionary",
                        "dict_type",
                    ));
                    None
                }
            }
        };

        let confianza: Option<f64> = match datos.get_item("confianza")? {
            None => Some(0.0),
            Some(v) => match extract_float_lax(&v) {
                Some(f) if f.is_finite() && (0.0..=1.0).contains(&f) => Some(f),
                Some(f) if f < 0.0 => {
                    issues.push(ValidationIssue::new(
                        vec!["confianza".to_string()],
                        "Input should be greater than or equal to 0",
                        "greater_than_equal",
                    ));
                    None
                }
                Some(f) if f > 1.0 => {
                    issues.push(ValidationIssue::new(
                        vec!["confianza".to_string()],
                        "Input should be less than or equal to 1",
                        "less_than_equal",
                    ));
                    None
                }
                _ => {
                    issues.push(ValidationIssue::new(
                        vec!["confianza".to_string()],
                        "Input should be a valid number",
                        "float_type",
                    ));
                    None
                }
            },
        };

        if !issues.is_empty() {
            return Err(raise_validation_error(py, "Propuesta", issues));
        }

        Ok((accion.unwrap(), parametros.unwrap(), confianza.unwrap()))
    }

    fn cantidad_acciones(&self) -> usize {
        self.acciones.len()
    }

    fn cantidad_modelos(&self) -> usize {
        self.modelos.len()
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("SchemaValidationError", m.py().get_type::<SchemaValidationError>())?;
    m.add_class::<SchemaRegistry>()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_orbe_helpers() {
        assert_eq!(orbe_resolver_emocion("rojo"), "enojada");
        assert_eq!(orbe_resolver_emocion("azul marino"), "triste");
        assert_eq!(orbe_resolver_emocion("cian"), "serena");
        assert_eq!(orbe_resolver_emocion("inexistente_xyz"), "");
        assert_eq!(orbe_duracion_en_texto("por 2 minutos"), 120);
        assert_eq!(orbe_duracion_en_texto("45 segundos"), 45);
        assert_eq!(orbe_resolver_posicion("arriba a la derecha"), "arriba_derecha");
        assert_eq!(orbe_resolver_posicion("esquina izquierda"), "abajo_izquierda");
        assert_eq!(orbe_tamano_en_texto("hazla grande"), 210);
        assert_eq!(orbe_tamano_en_texto("180 px"), 180);
    }

    #[test]
    fn test_url_validators() {
        assert!(validar_url_http_interna("https://example.com/a", false).is_ok());
        assert!(validar_url_http_interna("http://example.com/a", true).is_err());
        assert!(validar_url_http_interna("https://user:pass@example.com", false).is_err());
        assert!(validar_url_http_interna("https://@example.com", false).is_err());
        assert!(validar_url_http_interna("ftp://example.com", false).is_err());
        assert!(validar_url_video("https://youtu.be/abc").is_ok());
        assert!(validar_url_video("").is_ok());
        assert!(validar_url_video("javascript:alert(1)").is_err());
    }
}
