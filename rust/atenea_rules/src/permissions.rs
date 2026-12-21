use crate::schemas::is_combining_mark;
use pyo3::prelude::*;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::net::{IpAddr, Ipv4Addr};
use std::path::{Component, Path, PathBuf};
use std::sync::OnceLock;
use unicode_normalization::UnicodeNormalization;

pyo3::create_exception!(
    atenea_rules,
    RustPermissionDenied,
    pyo3::exceptions::PyException
);

fn denied(msg: impl Into<String>) -> PyErr {
    PyErr::new::<RustPermissionDenied, _>(msg.into())
}

// ---------------------------------------------------------------------------
// Resolucion y comparacion de rutas compatible con pathlib.Path.resolve()
// ---------------------------------------------------------------------------

fn strip_windows_verbatim(p: PathBuf) -> PathBuf {
    #[cfg(windows)]
    {
        let s = p.to_string_lossy();
        if let Some(rest) = s.strip_prefix(r"\\?\UNC\") {
            return PathBuf::from(format!(r"\\{rest}"));
        }
        if let Some(rest) = s.strip_prefix(r"\\?\") {
            return PathBuf::from(rest);
        }
    }
    p
}

fn normalize_lexical(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            Component::CurDir => {}
            Component::ParentDir => {
                if !out.pop() {
                    out.push(comp.as_os_str());
                }
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

/// Resuelve una ruta de forma equivalente a Python `Path(p).resolve()`,
/// funcionando tambien cuando el archivo/carpeta destino aun no existe.
pub(crate) fn resolve_path_like_python(path: &Path) -> PathBuf {
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else if let Ok(cwd) = std::env::current_dir() {
        cwd.join(path)
    } else {
        path.to_path_buf()
    };

    if let Ok(canon) = std::fs::canonicalize(&abs) {
        return strip_windows_verbatim(canon);
    }

    // Subir hasta el ancestro existente mas profundo y anexar el sufijo normalizado.
    let mut existing = abs.as_path();
    let mut tail: Vec<std::ffi::OsString> = Vec::new();
    loop {
        if let Ok(canon) = std::fs::canonicalize(existing) {
            let mut base = strip_windows_verbatim(canon);
            for part in tail.into_iter().rev() {
                base.push(part);
            }
            return normalize_lexical(&base);
        }
        match (existing.file_name(), existing.parent()) {
            (Some(name), Some(parent)) if parent != existing => {
                tail.push(name.to_os_string());
                existing = parent;
            }
            _ => return normalize_lexical(&abs),
        }
    }
}

fn comp_key(c: Component<'_>) -> String {
    let s = c.as_os_str().to_string_lossy().into_owned();
    #[cfg(windows)]
    {
        s.to_ascii_lowercase()
    }
    #[cfg(not(windows))]
    {
        s
    }
}

fn relative_parts(child: &Path, base: &Path) -> Option<Vec<String>> {
    let child_comps: Vec<Component<'_>> = child.components().collect();
    let base_comps: Vec<Component<'_>> = base.components().collect();
    if child_comps.len() < base_comps.len() {
        return None;
    }
    for (c, b) in child_comps.iter().zip(base_comps.iter()) {
        if comp_key(*c) != comp_key(*b) {
            return None;
        }
    }
    Some(
        child_comps[base_comps.len()..]
            .iter()
            .map(|c| c.as_os_str().to_string_lossy().into_owned())
            .collect(),
    )
}

fn path_is_relative_to(child: &Path, base: &Path) -> bool {
    relative_parts(child, base).is_some()
}

fn has_parent_dir_part(raw: &str) -> bool {
    raw.split(['/', '\\']).any(|seg| seg == "..")
}

fn path_suffix_lower(path: &Path) -> String {
    match path.extension() {
        Some(ext) => format!(".{}", ext.to_string_lossy().to_ascii_lowercase()),
        None => String::new(),
    }
}

fn path_stem_lower(raw: &str) -> String {
    let trimmed = raw.trim_end_matches(['/', '\\']);
    let file_name = trimmed.rsplit(['/', '\\']).next().unwrap_or(trimmed);
    if file_name.is_empty() || file_name == "." || file_name == ".." {
        return file_name.to_ascii_lowercase();
    }
    if let Some(idx) = file_name.rfind('.') {
        if idx > 0 {
            return file_name[..idx].to_ascii_lowercase();
        }
    }
    file_name.to_ascii_lowercase()
}

// ---------------------------------------------------------------------------
// Reglas de rutas protegidas y codigo propio
// ---------------------------------------------------------------------------

fn segmentos_sensibles_codigo() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| [".git", ".venv", "venv", "checkpoints"].into_iter().collect())
}

fn nombres_sensibles_codigo() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        ["memoria.db", "auditoria.jsonl", "spotify_token.json"]
            .into_iter()
            .collect()
    })
}

fn extensiones_sensibles_codigo() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        [".db", ".sqlite", ".sqlite3", ".pem", ".key"]
            .into_iter()
            .collect()
    })
}

#[pyfunction]
pub fn es_sensible_en_codigo(candidato: &str, raiz: &str) -> bool {
    let cand_res = resolve_path_like_python(Path::new(candidato));
    let raiz_res = resolve_path_like_python(Path::new(raiz));
    es_sensible_en_codigo_resolved(&cand_res, &raiz_res)
}

fn es_sensible_en_codigo_resolved(cand_res: &Path, raiz_res: &Path) -> bool {
    let Some(partes) = relative_parts(cand_res, raiz_res) else {
        return false;
    };
    if partes.is_empty() {
        return true; // nunca operar sobre la raiz completa
    }
    let segs = segmentos_sensibles_codigo();
    let noms = nombres_sensibles_codigo();
    for parte in &partes {
        let low = parte.to_lowercase();
        if segs.contains(low.as_str()) || noms.contains(low.as_str()) {
            return true;
        }
        if low.starts_with(".env")
            || low.contains("token")
            || low.contains("secret")
            || low.contains("password")
        {
            return true;
        }
    }
    let suffix = path_suffix_lower(cand_res);
    extensiones_sensibles_codigo().contains(suffix.as_str())
}

#[pyfunction]
#[pyo3(signature = (candidato, raiz, estado=None, autoedicion_codigo=false))]
pub fn es_ruta_protegida(
    candidato: &str,
    raiz: &str,
    estado: Option<&str>,
    autoedicion_codigo: bool,
) -> bool {
    let cand_res = resolve_path_like_python(Path::new(candidato));
    let raiz_res = resolve_path_like_python(Path::new(raiz));
    es_ruta_protegida_resolved(&cand_res, &raiz_res, estado, autoedicion_codigo)
}

fn es_ruta_protegida_resolved(
    cand_res: &Path,
    raiz_res: &Path,
    estado: Option<&str>,
    autoedicion_codigo: bool,
) -> bool {
    if path_is_relative_to(cand_res, raiz_res) {
        if !autoedicion_codigo {
            return true;
        }
        return es_sensible_en_codigo_resolved(cand_res, raiz_res);
    }
    if let Some(est_raw) = estado {
        let trimmed = est_raw.trim_matches(['/', '\\']);
        if !trimmed.is_empty() {
            let est_res = resolve_path_like_python(Path::new(est_raw));
            if path_is_relative_to(cand_res, &est_res) {
                return true;
            }
        }
    }
    false
}

#[pyfunction]
#[pyo3(signature = (ruta, escritura, carpetas, alcance_temporal, raiz, estado=None, autoedicion_codigo=false))]
pub fn validar_ruta(
    ruta: &str,
    escritura: bool,
    carpetas: Vec<String>,
    alcance_temporal: Option<&str>,
    raiz: &str,
    estado: Option<&str>,
    autoedicion_codigo: bool,
) -> PyResult<String> {
    let texto = ruta.trim();
    if texto.is_empty() {
        return Err(denied("ruta vacia"));
    }
    if texto.starts_with(r"\\") || texto.starts_with("//") {
        return Err(denied("rutas de red no permitidas"));
    }
    if has_parent_dir_part(texto) {
        return Err(denied("la ruta contiene '..'"));
    }
    if carpetas.is_empty() && alcance_temporal.is_none() {
        return Err(denied("no hay carpetas autorizadas"));
    }

    let ruta_obj = Path::new(texto);
    let candidato = if ruta_obj.is_absolute() {
        resolve_path_like_python(ruta_obj)
    } else {
        let base_str = alcance_temporal.unwrap_or(&carpetas[0]);
        let joined = Path::new(base_str).join(ruta_obj);
        resolve_path_like_python(&joined)
    };

    if let Some(alcance) = alcance_temporal {
        let alcance_res = resolve_path_like_python(Path::new(alcance));
        if !path_is_relative_to(&candidato, &alcance_res) {
            return Err(denied(format!(
                "la ruta sale de la carpeta autorizada para esta tarea: {alcance}"
            )));
        }
    }

    let raiz_res = resolve_path_like_python(Path::new(raiz));
    if escritura && es_ruta_protegida_resolved(&candidato, &raiz_res, estado, autoedicion_codigo) {
        return Err(denied(format!(
            "Atenea tiene prohibido escribir en su propio codigo o estado: {}",
            candidato.display()
        )));
    }

    Ok(candidato.to_string_lossy().into_owned())
}

// ---------------------------------------------------------------------------
// Terminal y paquetes
// ---------------------------------------------------------------------------

#[pyfunction]
#[pyo3(signature = (ruta, carpetas, carpeta_salida, alcance_temporal, home_dir, raiz, estado=None, autoedicion_codigo=false))]
#[allow(clippy::too_many_arguments)]
pub fn validar_cwd_terminal(
    ruta: &str,
    carpetas: Vec<String>,
    carpeta_salida: Option<&str>,
    alcance_temporal: Option<&str>,
    home_dir: &str,
    raiz: &str,
    estado: Option<&str>,
    autoedicion_codigo: bool,
) -> PyResult<String> {
    if ruta.trim().is_empty() {
        let base = alcance_temporal
            .or(carpeta_salida)
            .or_else(|| carpetas.first().map(|s| s.as_str()))
            .unwrap_or(home_dir);
        return Ok(resolve_path_like_python(Path::new(base))
            .to_string_lossy()
            .into_owned());
    }
    let cand_str = validar_ruta(
        ruta,
        false,
        carpetas,
        alcance_temporal,
        raiz,
        estado,
        autoedicion_codigo,
    )?;
    let cand = PathBuf::from(&cand_str);
    let raiz_res = resolve_path_like_python(Path::new(raiz));
    if path_is_relative_to(&cand, &raiz_res) && !autoedicion_codigo {
        return Err(denied(
            "el terminal no puede trabajar dentro del codigo de Atenea",
        ));
    }
    if !cand.is_dir() {
        return Err(denied(format!(
            "la carpeta de trabajo no existe: {}",
            cand.display()
        )));
    }
    Ok(cand_str)
}

#[pyfunction]
#[pyo3(signature = (comando, raiz, autoedicion_codigo=false))]
pub fn validar_comando_terminal(
    comando: &str,
    raiz: &str,
    autoedicion_codigo: bool,
) -> PyResult<String> {
    static RE_SPLIT: OnceLock<Regex> = OnceLock::new();
    let texto = comando.trim();
    if texto.is_empty() {
        return Err(denied("comando vacio"));
    }
    if autoedicion_codigo {
        return Ok(texto.to_string());
    }
    let mut raiz_res: Option<PathBuf> = None;
    let re = RE_SPLIT.get_or_init(|| Regex::new(r#"[\s"'&|;]+"#).unwrap());
    for token in re.split(texto) {
        let limpio = token.trim().trim_matches(['"', '\'']);
        if limpio.is_empty() {
            continue;
        }
        let cand = Path::new(limpio);
        if !cand.is_absolute() {
            continue;
        }
        let resuelta = resolve_path_like_python(cand);
        let has_venv = resuelta
            .components()
            .any(|c| c.as_os_str().to_string_lossy().eq_ignore_ascii_case(".venv"));
        let raiz_canon = raiz_res.get_or_insert_with(|| resolve_path_like_python(Path::new(raiz)));
        if path_is_relative_to(&resuelta, raiz_canon) && !has_venv {
            return Err(denied(
                "el terminal no puede ejecutar comandos sobre el codigo de Atenea",
            ));
        }
    }
    Ok(texto.to_string())
}

#[pyfunction]
#[pyo3(signature = (paquete, gestor="pip"))]
pub fn validar_paquete(paquete: &str, gestor: &str) -> PyResult<String> {
    static RE_PKG: OnceLock<Regex> = OnceLock::new();
    let nombre = paquete.trim();
    if nombre.is_empty() || nombre.chars().count() > 200 {
        return Err(denied("nombre de paquete invalido"));
    }
    if !matches!(gestor, "pip" | "winget" | "npm") {
        return Err(denied(format!("gestor de paquetes no soportado: {gestor}")));
    }
    let re = RE_PKG.get_or_init(|| Regex::new(r"^[A-Za-z0-9][A-Za-z0-9._@/+=\-]*$").unwrap());
    if !re.is_match(nombre) {
        return Err(denied("nombre de paquete con caracteres no permitidos"));
    }
    Ok(nombre.to_string())
}

// ---------------------------------------------------------------------------
// Lista negra y formato de ejecutables
// ---------------------------------------------------------------------------

#[pyfunction]
pub fn esta_en_lista_negra(
    app_o_exe: &str,
    lista_negra: HashSet<String>,
    apps_bloqueadas: HashMap<String, String>,
) -> bool {
    if app_o_exe.is_empty() {
        return false;
    }
    let cand = app_o_exe.trim().to_lowercase();
    let cand_stem = if cand.contains('/') || cand.contains('\\') || cand.ends_with(".exe") {
        path_stem_lower(&cand)
    } else {
        cand.clone()
    };
    if lista_negra.contains(&cand) || lista_negra.contains(&cand_stem) {
        return true;
    }
    for (k, v) in apps_bloqueadas {
        let k_low = k.trim().to_lowercase();
        let v_low = v.trim().to_lowercase();
        let v_stem = path_stem_lower(&v_low);
        if cand == k_low
            || cand == v_low
            || cand == v_stem
            || cand_stem == k_low
            || cand_stem == v_low
            || cand_stem == v_stem
        {
            return true;
        }
    }
    false
}

#[pyfunction]
pub fn validar_ejecutable_formato(ejecutable: &str, raiz: &str) -> PyResult<String> {
    if ejecutable.to_lowercase().starts_with(r"shell:appsfolder\") {
        if ejecutable
            .chars()
            .any(|c| matches!(c, '"' | '\'' | ';' | '&' | '|' | '`' | '\n' | '\r'))
        {
            return Err(denied("AppID de AppsFolder invalido"));
        }
        return Ok(ejecutable.to_string());
    }

    if ejecutable.contains('/') || ejecutable.contains('\\') {
        let ruta = Path::new(ejecutable);
        if !ruta.is_absolute() {
            return Err(denied(
                "el ejecutable debe ser un nombre simple o una ruta absoluta",
            ));
        }
        let suffix = path_suffix_lower(ruta);
        if !matches!(suffix.as_str(), ".exe" | ".url" | ".lnk") {
            return Err(denied("la ruta de la aplicacion debe apuntar a un .exe"));
        }
        let resuelta = std::fs::canonicalize(ruta)
            .map(strip_windows_verbatim)
            .map_err(|_| denied(format!("la aplicacion no existe: {}", ruta.display())))?;
        if !resuelta.is_file() {
            return Err(denied(format!(
                "la aplicacion no es un archivo: {}",
                ruta.display()
            )));
        }
        let raiz_res = resolve_path_like_python(Path::new(raiz));
        if path_is_relative_to(&resuelta, &raiz_res) {
            return Err(denied("no se ejecuta codigo del propio proyecto"));
        }
        return Ok(resuelta.to_string_lossy().into_owned());
    }

    Ok(ejecutable.to_string())
}

// ---------------------------------------------------------------------------
// Red / Hardware: OBS, ESP32, Wake-on-LAN
// ---------------------------------------------------------------------------

fn regex_env_var() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Za-z_][A-Za-z0-9_]*$").unwrap())
}

/// Coincide exactamente con Python 3.12 `ipaddress.IPv4Address.is_private`.
fn ipv4_is_python_private(ip: Ipv4Addr) -> bool {
    let o = ip.octets();
    let v = u32::from_be_bytes(o);
    // Excepciones publicas dentro de 192.0.0.0/24: 192.0.0.9 y 192.0.0.10
    if ip == Ipv4Addr::new(192, 0, 0, 9) || ip == Ipv4Addr::new(192, 0, 0, 10) {
        return false;
    }
    if ip == Ipv4Addr::BROADCAST {
        return false;
    }
    o[0] == 0
        || o[0] == 10
        || o[0] == 127
        || (o[0] == 169 && o[1] == 254)
        || (o[0] == 172 && (16..=31).contains(&o[1]))
        || (o[0] == 192 && o[1] == 0 && o[2] == 0)
        || (o[0] == 192 && o[1] == 0 && o[2] == 2)
        || (o[0] == 192 && o[1] == 168)
        || (o[0] == 198 && (18..=19).contains(&o[1]))
        || (o[0] == 198 && o[1] == 51 && o[2] == 100)
        || (o[0] == 203 && o[1] == 0 && o[2] == 113)
        || (v >= 0xF000_0000)
}

#[pyfunction]
pub fn validar_obs(
    obs_host: &str,
    obs_puerto: i64,
    obs_password_env: &str,
    obs_timeout: f64,
) -> PyResult<()> {
    let host = obs_host.trim();
    let ip: IpAddr = host
        .parse()
        .map_err(|_| denied("OBS solo puede conectarse a una IP de loopback"))?;
    match ip {
        IpAddr::V4(v4) if v4.is_loopback() => {}
        _ => return Err(denied("OBS solo permite 127.0.0.1")),
    }
    if !(1..=65535).contains(&obs_puerto) {
        return Err(denied("puerto de OBS invalido"));
    }
    if !regex_env_var().is_match(obs_password_env) {
        return Err(denied("nombre de variable de contrasena de OBS invalido"));
    }
    if !obs_timeout.is_finite() || !(0.1..=30.0).contains(&obs_timeout) {
        return Err(denied("timeout de OBS fuera de rango"));
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (host, puerto, token_env, relay_id=None))]
pub fn validar_dispositivo_hardware(
    host: &str,
    puerto: i64,
    token_env: &str,
    relay_id: Option<i64>,
) -> PyResult<()> {
    let ip: IpAddr = host
        .parse()
        .map_err(|_| denied("el ESP32 debe tener una direccion IP configurada"))?;
    match ip {
        IpAddr::V4(v4) => {
            let ok = (ipv4_is_python_private(v4) && !v4.is_loopback() && !v4.is_unspecified())
                || v4.is_link_local();
            if !ok {
                return Err(denied("el ESP32 debe estar en una red IPv4 privada"));
            }
        }
        IpAddr::V6(_) => return Err(denied("el ESP32 debe estar en una red IPv4 privada")),
    }
    if !(1..=65535).contains(&puerto) || puerto == 8765 {
        return Err(denied(
            "puerto ESP32 invalido o reservado para la API de Atenea",
        ));
    }
    if !regex_env_var().is_match(token_env) {
        return Err(denied("nombre de variable de token invalido"));
    }
    if let Some(rid) = relay_id {
        if !(0..=255).contains(&rid) {
            return Err(denied("id de rele invalido"));
        }
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (mac=None))]
pub fn validar_mac_wol(mac: Option<&str>) -> PyResult<String> {
    static RE_MAC: OnceLock<Regex> = OnceLock::new();
    let Some(raw) = mac else {
        return Err(denied("configura un MAC valido para Wake-on-LAN"));
    };
    let re = RE_MAC.get_or_init(|| Regex::new(r"^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$").unwrap());
    if !re.is_match(raw) {
        return Err(denied("configura un MAC valido para Wake-on-LAN"));
    }
    let normalizada = raw.replace('-', ":").to_ascii_lowercase();
    let mut bytes = [0u8; 6];
    for (i, part) in normalizada.split(':').enumerate() {
        bytes[i] = u8::from_str_radix(part, 16)
            .map_err(|_| denied("configura un MAC valido para Wake-on-LAN"))?;
    }
    if bytes == [0u8; 6] || bytes == [0xFFu8; 6] || (bytes[0] & 1) != 0 {
        return Err(denied("Wake-on-LAN requiere un MAC unicast valido"));
    }
    Ok(normalizada)
}

#[pyfunction]
pub fn validar_config_wol(broadcast: &str, puerto: i64) -> PyResult<()> {
    let ip: Ipv4Addr = broadcast
        .parse()
        .map_err(|_| denied("direccion broadcast IPv4 invalida"))?;
    if ip != Ipv4Addr::BROADCAST {
        return Err(denied(
            "Wake-on-LAN solo permite broadcast IPv4 limitado",
        ));
    }
    if !(1..=65535).contains(&puerto) {
        return Err(denied("puerto UDP de Wake-on-LAN invalido"));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Permisos por chat, politicas por accion y confirmaciones
// ---------------------------------------------------------------------------

fn acciones_lectura_archivos() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        [
            "listar_archivos",
            "leer_archivo",
            "buscar_archivos",
            "buscar_en_archivos",
            "buscar_en_proyecto",
            "analizar_proyecto",
            "git_inspeccionar",
            "explorar_repositorio",
            "inspeccionar_skill",
            "leer_codigo_app",
            "buscar_en_codigo_app",
            "verificar_codigo_proyecto",
        ]
        .into_iter()
        .collect()
    })
}

fn acciones_edicion_archivos() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        [
            "editar_archivo",
            "sobrescribir_archivo",
            "eliminar_archivo",
            "crear_documento",
            "convertir_documentos",
            "aplicar_cambios_proyecto",
            "revertir_cambios_proyecto",
        ]
        .into_iter()
        .collect()
    })
}

fn acciones_comandos() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        ["ejecutar_terminal", "ejecutar_pruebas_proyecto"]
            .into_iter()
            .collect()
    })
}

fn acciones_web() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        [
            "buscar_internet",
            "investigar_programacion",
            "investigar_y_abrir",
            "research_and_open",
            "abrir_pestanas",
            "open_tabs",
            "navegar_navegador",
            "leer_pagina_navegador",
            "interactuar_pagina_navegador",
        ]
        .into_iter()
        .collect()
    })
}

#[pyfunction]
#[pyo3(signature = (accion, permisos_chat=None))]
pub fn denegacion_chat(accion: &str, permisos_chat: Option<HashMap<String, bool>>) -> String {
    let permitido = |clave: &str| -> bool {
        permisos_chat
            .as_ref()
            .and_then(|m| m.get(clave).copied())
            .unwrap_or(true)
    };
    if acciones_lectura_archivos().contains(accion) && !permitido("leer_archivos") {
        return "Leer archivos está desactivado en este chat. Actívalo en la barra de permisos del chat.".to_string();
    }
    if acciones_edicion_archivos().contains(accion) && !permitido("editar_archivos") {
        return "Editar archivos está desactivado en este chat. Actívalo en la barra de permisos del chat.".to_string();
    }
    if acciones_comandos().contains(accion) && !permitido("ejecutar_comandos") {
        return "Ejecutar comandos está desactivado en este chat. Actívalo en la barra de permisos del chat.".to_string();
    }
    if acciones_web().contains(accion) && !permitido("investigar_web") {
        return "Investigar en internet está desactivado en este chat. Actívalo en la barra de permisos del chat.".to_string();
    }
    String::new()
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (
    accion,
    internet_habilitado,
    spotify_habilitado,
    spotify_client_id,
    terminal_habilitada,
    instalar_software_habilitado,
    eliminar_habilitado,
    sobrescribir_habilitado,
    tiene_alcance_temporal,
    modo_confirmacion_param=None,
))]
pub fn comprobar_politica_accion(
    accion: &str,
    internet_habilitado: bool,
    spotify_habilitado: bool,
    spotify_client_id: &str,
    terminal_habilitada: bool,
    instalar_software_habilitado: bool,
    eliminar_habilitado: bool,
    sobrescribir_habilitado: bool,
    tiene_alcance_temporal: bool,
    modo_confirmacion_param: Option<&str>,
) -> PyResult<()> {
    match accion {
        "eliminar_archivo" => {
            if !eliminar_habilitado {
                return Err(denied(
                    "eliminar archivos esta deshabilitado hasta activarlo en configuracion",
                ));
            }
        }
        "sobrescribir_archivo" => {
            if !sobrescribir_habilitado {
                return Err(denied(
                    "sobrescribir archivos esta deshabilitado hasta activarlo en configuracion",
                ));
            }
        }
        "spotify_reproducir" => {
            if !spotify_habilitado {
                return Err(denied(
                    "Spotify esta deshabilitado; active el modulo opt-in en el panel",
                ));
            }
            if !internet_habilitado {
                return Err(denied("internet esta deshabilitado en la configuracion"));
            }
            if spotify_client_id.is_empty() {
                return Err(denied(
                    "falta el client_id de Spotify en la configuracion",
                ));
            }
        }
        "buscar_internet"
        | "investigar_programacion"
        | "investigar_y_abrir"
        | "research_and_open"
        | "gmail_buscar"
        | "gmail_leer"
        | "gmail_enviar" => {
            if !internet_habilitado {
                return Err(denied("internet esta deshabilitado en la configuracion"));
            }
        }
        "instalar_software" => {
            if !instalar_software_habilitado && !tiene_alcance_temporal {
                return Err(denied(
                    "instalar software esta deshabilitado en la configuracion",
                ));
            }
        }
        "ejecutar_terminal" => {
            if !terminal_habilitada {
                return Err(denied(
                    "el terminal esta deshabilitado en la configuracion",
                ));
            }
        }
        "instalar_paquete" => {
            if !instalar_software_habilitado {
                return Err(denied(
                    "instalar paquetes esta deshabilitado en la configuracion",
                ));
            }
        }
        "configurar_confirmacion" => {
            let modo = modo_confirmacion_param
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if modo != "por_comando" && modo != "desarrollador" {
                return Err(denied("modo de confirmacion desconocido"));
            }
        }
        _ => {}
    }
    Ok(())
}

fn acciones_siempre_confirman() -> &'static HashSet<&'static str> {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| {
        [
            "ejecutar_autorreparacion",
            "instalar_skill",
            "ejecutar_skill",
            "instalar_software",
            "instalar_paquete",
            "aplicar_cambios_proyecto",
            "ejecutar_pruebas_proyecto",
            "revertir_cambios_proyecto",
            "guardar_aprendizaje_programacion",
            "verificar_aprendizaje_programacion",
            "gmail_enviar",
        ]
        .into_iter()
        .collect()
    })
}

/// Politica de confirmacion (D6 actualizada, 2026-12-18).
#[pyfunction]
#[pyo3(signature = (nivel, accion="", modo_desarrollador=false, origen_voz=false))]
pub fn exige_confirmacion(
    nivel: i32,
    accion: &str,
    modo_desarrollador: bool,
    origen_voz: bool,
) -> bool {
    let _ = origen_voz;
    if acciones_siempre_confirman().contains(accion) {
        return true;
    }
    if modo_desarrollador {
        return false;
    }
    nivel >= 2
}

/// Acciones destructivas que requieren doble confirmacion (eliminar/sobrescribir).
#[pyfunction]
pub fn es_doble_confirmacion(accion: &str) -> bool {
    matches!(accion, "eliminar_archivo" | "sobrescribir_archivo")
}

/// Interpreta respuesta de confirmacion (AT-08: N3 exige 'si' explicito).
#[pyfunction]
#[pyo3(signature = (nivel, respuesta=None))]
pub fn confirmar(nivel: i32, respuesta: Option<&str>) -> bool {
    if nivel == 0 {
        return true;
    }
    let Some(raw) = respuesta else {
        return false;
    };
    let collapsed: String = raw
        .trim()
        .to_lowercase()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    let limpia: String = collapsed
        .nfd()
        .filter(|c| !is_combining_mark(*c))
        .collect();
    if nivel == 3 {
        return matches!(limpia.as_str(), "si" | "si." | "si!");
    }
    matches!(limpia.as_str(), "s" | "si" | "si." | "si!" | "y" | "yes")
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add(
        "RustPermissionDenied",
        m.py().get_type::<RustPermissionDenied>(),
    )?;
    m.add_function(wrap_pyfunction!(es_sensible_en_codigo, m)?)?;
    m.add_function(wrap_pyfunction!(es_ruta_protegida, m)?)?;
    m.add_function(wrap_pyfunction!(validar_ruta, m)?)?;
    m.add_function(wrap_pyfunction!(validar_cwd_terminal, m)?)?;
    m.add_function(wrap_pyfunction!(validar_comando_terminal, m)?)?;
    m.add_function(wrap_pyfunction!(validar_paquete, m)?)?;
    m.add_function(wrap_pyfunction!(esta_en_lista_negra, m)?)?;
    m.add_function(wrap_pyfunction!(validar_ejecutable_formato, m)?)?;
    m.add_function(wrap_pyfunction!(validar_obs, m)?)?;
    m.add_function(wrap_pyfunction!(validar_dispositivo_hardware, m)?)?;
    m.add_function(wrap_pyfunction!(validar_mac_wol, m)?)?;
    m.add_function(wrap_pyfunction!(validar_config_wol, m)?)?;
    m.add_function(wrap_pyfunction!(denegacion_chat, m)?)?;
    m.add_function(wrap_pyfunction!(comprobar_politica_accion, m)?)?;
    m.add_function(wrap_pyfunction!(exige_confirmacion, m)?)?;
    m.add_function(wrap_pyfunction!(es_doble_confirmacion, m)?)?;
    m.add_function(wrap_pyfunction!(confirmar, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_confirmar_n0_n1_n2_n3() {
        assert!(confirmar(0, None));
        assert!(!confirmar(1, None));
        assert!(confirmar(1, Some("s")));
        assert!(confirmar(2, Some("Sí!")));
        assert!(confirmar(2, Some("yes")));
        assert!(!confirmar(3, Some("s")));
        assert!(!confirmar(3, Some("yes")));
        assert!(confirmar(3, Some("  Sí  ")));
        assert!(confirmar(3, Some("si.")));
        assert!(confirmar(3, Some("si!")));
    }

    #[test]
    fn test_exige_y_doble_confirmacion() {
        assert!(!exige_confirmacion(0, "consultar_hora", false, false));
        assert!(!exige_confirmacion(1, "abrir_aplicacion", false, false));
        assert!(exige_confirmacion(2, "editar_archivo", false, false));
        assert!(!exige_confirmacion(3, "ejecutar_terminal", true, false));
        assert!(exige_confirmacion(3, "instalar_paquete", true, false));
        assert!(exige_confirmacion(3, "gmail_enviar", true, true));
        assert!(es_doble_confirmacion("eliminar_archivo"));
        assert!(es_doble_confirmacion("sobrescribir_archivo"));
        assert!(!es_doble_confirmacion("editar_archivo"));
    }

    #[test]
    fn test_paquete_y_wol() {
        assert_eq!(validar_paquete("requests", "pip").unwrap(), "requests");
        assert!(validar_paquete("requests; echo pwn", "pip").is_err());
        assert!(validar_paquete("requests", "brew").is_err());
        assert_eq!(
            validar_mac_wol(Some("AA-BB-CC-DD-EE-FF")).unwrap(),
            "aa:bb:cc:dd:ee:ff"
        );
        // Multicast bit (0x01) rechazado
        assert!(validar_mac_wol(Some("01:02:03:04:05:06")).is_err());
        assert!(validar_mac_wol(Some("00:00:00:00:00:00")).is_err());
        assert!(validar_mac_wol(Some("ff:ff:ff:ff:ff:ff")).is_err());
        assert!(validar_config_wol("255.255.255.255", 9).is_ok());
        assert!(validar_config_wol("192.168.1.255", 9).is_err());
    }

    #[test]
    fn test_obs_y_esp32() {
        assert!(validar_obs("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 3.0).is_ok());
        assert!(validar_obs("192.168.1.10", 4455, "ATENEA_OBS_PASSWORD", 3.0).is_err());
        assert!(validar_dispositivo_hardware("192.168.1.50", 8766, "ATENEA_ESP32_TOKEN", Some(1)).is_ok());
        assert!(validar_dispositivo_hardware("127.0.0.1", 8766, "ATENEA_ESP32_TOKEN", None).is_err());
        assert!(validar_dispositivo_hardware("8.8.8.8", 8766, "ATENEA_ESP32_TOKEN", None).is_err());
        assert!(validar_dispositivo_hardware("192.168.1.50", 8765, "ATENEA_ESP32_TOKEN", None).is_err());
    }
}
