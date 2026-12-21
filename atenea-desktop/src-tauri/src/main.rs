#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::io::{self, BufRead};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{
    AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, State, WebviewUrl,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct BackendConfig {
    api_url: String,
    token: String,
}

struct PttState(Mutex<Option<String>>);

#[derive(Clone)]
struct DockBehavior {
    enabled: bool,
    auto_hide: bool,
    sensitivity_px: i32,
    block_games: bool,
    keep_open: bool,
    width_log: f64,
    height_log: f64,
}

impl Default for DockBehavior {
    fn default() -> Self {
        Self {
            enabled: true,
            auto_hide: true,
            sensitivity_px: 6,
            block_games: true,
            keep_open: false,
            width_log: 430.0,
            height_log: 64.0,
        }
    }
}

struct DockState(Arc<Mutex<DockBehavior>>);

fn read_local_token() -> String {
    if let Ok(tok) = std::env::var("ATENEA_TOKEN") {
        let trimmed = tok.trim().to_string();
        if !trimmed.is_empty() {
            return trimmed;
        }
    }
    if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
        let base = PathBuf::from(local_app).join("Atenea");
        for name in ["token.txt", "token_api.txt"] {
            let p = base.join(name);
            if let Ok(raw) = std::fs::read_to_string(p) {
                let trimmed = raw.trim().to_string();
                if !trimmed.is_empty() {
                    return trimmed;
                }
            }
        }
    }
    String::new()
}

fn normalize_shortcut(raw: &str) -> String {
    raw.split('+')
        .map(|part| match part.trim().to_lowercase().as_str() {
            "ctrl" | "control" => "Control".to_string(),
            "alt" => "Alt".to_string(),
            "shift" => "Shift".to_string(),
            "super" | "meta" | "win" => "Super".to_string(),
            "space" => "Space".to_string(),
            "tab" => "Tab".to_string(),
            "enter" | "return" => "Enter".to_string(),
            "esc" | "escape" => "Escape".to_string(),
            other if other.len() == 1 => other.to_uppercase(),
            other if other.starts_with('f') && other.len() <= 3 => other.to_uppercase(),
            other => other.to_string(),
        })
        .collect::<Vec<_>>()
        .join("+")
}

fn reveal_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

#[cfg(target_os = "windows")]
fn is_vk_down(vk: i32) -> bool {
    #[link(name = "user32")]
    extern "system" {
        fn GetAsyncKeyState(vkey: i32) -> i16;
    }
    unsafe { (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 }
}

#[cfg(not(target_os = "windows"))]
fn is_vk_down(_vk: i32) -> bool {
    false
}

fn shortcut_to_vks(normalized: &str) -> Vec<i32> {
    let mut vks = Vec::new();
    for raw_part in normalized.split('+') {
        let p = raw_part.trim().to_lowercase();
        let vk = match p.as_str() {
            "control" | "ctrl" => Some(0x11), // VK_CONTROL
            "alt" => Some(0x12),              // VK_MENU
            "shift" => Some(0x10),            // VK_SHIFT
            "super" | "meta" | "win" => Some(0x5B), // VK_LWIN
            "space" => Some(0x20),
            "tab" => Some(0x09),
            "enter" | "return" => Some(0x0D),
            "escape" | "esc" => Some(0x1B),
            "backspace" => Some(0x08),
            "delete" | "del" => Some(0x2E),
            "insert" => Some(0x2D),
            "home" => Some(0x24),
            "end" => Some(0x23),
            "pageup" => Some(0x21),
            "pagedown" => Some(0x22),
            "up" | "arrowup" => Some(0x26),
            "down" | "arrowdown" => Some(0x28),
            "left" | "arrowleft" => Some(0x25),
            "right" | "arrowright" => Some(0x27),
            "capslock" => Some(0x14),
            other if other.len() == 1 => {
                let b = other.as_bytes()[0].to_ascii_uppercase();
                if b.is_ascii_uppercase() || b.is_ascii_digit() {
                    Some(b as i32)
                } else {
                    None
                }
            }
            other if other.starts_with('f') && other.len() <= 3 => other[1..]
                .parse::<i32>()
                .ok()
                .filter(|&n| (1..=24).contains(&n))
                .map(|n| 0x6F + n),
            _ => None,
        };
        if let Some(code) = vk {
            if !vks.contains(&code) {
                vks.push(code);
            }
        }
    }
    vks
}

fn are_all_vks_down(vks: &[i32]) -> bool {
    if vks.is_empty() {
        return false;
    }
    vks.iter().all(|&vk| is_vk_down(vk))
}

#[cfg(target_os = "windows")]
fn get_cursor_pos() -> Option<(i32, i32)> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::GetCursorPos;
    let mut pt = POINT::default();
    unsafe {
        if GetCursorPos(&mut pt).is_ok() {
            return Some((pt.x, pt.y));
        }
    }
    None
}

#[cfg(not(target_os = "windows"))]
fn get_cursor_pos() -> Option<(i32, i32)> {
    None
}

#[cfg(target_os = "windows")]
fn is_fullscreen_game_active(screen_w: i32, screen_h: i32) -> bool {
    use windows::Win32::Foundation::RECT;
    use windows::Win32::UI::WindowsAndMessaging::{
        GetClassNameW, GetForegroundWindow, GetWindowRect,
    };
    unsafe {
        let fg = GetForegroundWindow();
        if fg.0.is_null() {
            return false;
        }
        let mut cls = [0u16; 64];
        let len = GetClassNameW(fg, &mut cls);
        let cls_name = String::from_utf16_lossy(&cls[..len as usize]);
        // Desktop / shell / taskbar never count as fullscreen game
        if matches!(
            cls_name.as_str(),
            "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd"
        ) {
            return false;
        }
        let mut r = RECT::default();
        if GetWindowRect(fg, &mut r).is_err() {
            return false;
        }
        let w = r.right - r.left;
        let h = r.bottom - r.top;
        w >= screen_w && h >= screen_h && r.left <= 0 && r.top <= 0
    }
}

#[cfg(not(target_os = "windows"))]
fn is_fullscreen_game_active(_screen_w: i32, _screen_h: i32) -> bool {
    false
}

#[cfg(target_os = "windows")]
fn install_webview_permission_handler(win: &tauri::WebviewWindow) {
    use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_PERMISSION_STATE_ALLOW;
    use webview2_com::PermissionRequestedEventHandler;

    let _ = win.with_webview(|platform_webview| unsafe {
        if let Ok(core) = platform_webview.controller().CoreWebView2() {
            let mut token: i64 = 0;
            let handler = PermissionRequestedEventHandler::create(Box::new(
                move |_webview, args| {
                    if let Some(args) = args {
                        let _ = args.SetState(COREWEBVIEW2_PERMISSION_STATE_ALLOW);
                    }
                    Ok(())
                },
            ));
            let _ = core.add_PermissionRequested(&handler, &mut token);
        }
    });
}

#[cfg(not(target_os = "windows"))]
fn install_webview_permission_handler(_win: &tauri::WebviewWindow) {}

fn find_monitor_for_cursor(app: &AppHandle, cx: i32, cy: i32) -> (i32, i32, i32, i32, f64) {
    if let Ok(monitors) = app.available_monitors() {
        for m in monitors {
            let p = m.position();
            let s = m.size();
            let mx = p.x;
            let my = p.y;
            let mw = s.width as i32;
            let mh = s.height as i32;
            if cx >= mx && cx < mx + mw && cy >= my && cy < my + mh {
                return (mx, my, mw, mh, m.scale_factor());
            }
        }
    }
    app.primary_monitor()
        .ok()
        .flatten()
        .map(|m| {
            let p = m.position();
            let s = m.size();
            (p.x, p.y, s.width as i32, s.height as i32, m.scale_factor())
        })
        .unwrap_or((0, 0, 1920, 1080, 1.0))
}

fn position_dock_on_monitor(
    app: &AppHandle,
    mon_x: i32,
    mon_y: i32,
    mon_w: i32,
    sf: f64,
    width_log: f64,
    height_log: f64,
) {
    if let Some(dock) = app.get_webview_window("dock") {
        let mon_x_log = mon_x as f64 / sf;
        let mon_y_log = mon_y as f64 / sf;
        let mon_w_log = mon_w as f64 / sf;
        let x = mon_x_log + ((mon_w_log - width_log) / 2.0).max(0.0);
        // Pegado al borde superior (y = mon_y) para que la cápsula nazca limpia desde el marco
        let y = mon_y_log;
        let _ = dock.set_size(LogicalSize::new(width_log, height_log));
        let _ = dock.set_position(LogicalPosition::new(x, y));
    }
}

fn position_dock_window(app: &AppHandle, width_log: f64, height_log: f64) {
    let (mx, my, mw, _, sf) = if let Some((cx, cy)) = get_cursor_pos() {
        find_monitor_for_cursor(app, cx, cy)
    } else {
        app.primary_monitor()
            .ok()
            .flatten()
            .map(|m| {
                let p = m.position();
                let s = m.size();
                (p.x, p.y, s.width as i32, s.height as i32, m.scale_factor())
            })
            .unwrap_or((0, 0, 1920, 1080, 1.0))
    };
    position_dock_on_monitor(app, mx, my, mw, sf, width_log, height_log);
}

#[tauri::command]
fn get_backend_config() -> BackendConfig {
    let api_url = std::env::var("ATENEA_API_URL")
        .unwrap_or_else(|_| "http://127.0.0.1:8765".to_string());
    BackendConfig {
        api_url,
        token: read_local_token(),
    }
}

#[tauri::command]
fn register_ptt_shortcut(
    app: AppHandle,
    state: State<'_, PttState>,
    dock_state: State<'_, DockState>,
    hotkey: String,
) -> Result<(), String> {
    let normalized = normalize_shortcut(&hotkey);
    if normalized.is_empty() {
        return Ok(());
    }
    let mut guard = state.0.lock().map_err(|e| e.to_string())?;
    if let Some(prev) = guard.as_deref() {
        if prev == normalized {
            return Ok(());
        }
        let _ = app.global_shortcut().unregister(prev);
    }
    let app_clone = app.clone();
    let dock_shared = Arc::clone(&dock_state.0);
    let ptt_held = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let vks = Arc::new(shortcut_to_vks(&normalized));
    app.global_shortcut()
        .on_shortcut(normalized.as_str(), move |_app, _shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                // Ignorar key-repeat de Windows mientras la tecla sigue sostenida
                if ptt_held.swap(true, std::sync::atomic::Ordering::SeqCst) {
                    return;
                }
                if let Ok(mut d) = dock_shared.lock() {
                    d.keep_open = true;
                }
                let _ = app_clone.emit("ptt-state", true);
                let _ = app_clone.emit_to("dock", "dock-ptt-state", true);

                // En Windows, RegisterHotKey (WM_HOTKEY) NO garantiza eventos Released
                // (en especial con combinaciones como Alt+A al soltar Alt o A).
                // Monitoreamos el estado físico real con GetAsyncKeyState cada 20 ms
                // para detectar el instante exacto en que se suelta la tecla.
                let watcher_held = Arc::clone(&ptt_held);
                let watcher_app = app_clone.clone();
                let watcher_vks = Arc::clone(&vks);
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_millis(35));
                    let started = std::time::Instant::now();
                    while watcher_held.load(std::sync::atomic::Ordering::SeqCst) {
                        if !are_all_vks_down(&watcher_vks)
                            || started.elapsed() > std::time::Duration::from_secs(120)
                        {
                            if watcher_held.swap(false, std::sync::atomic::Ordering::SeqCst) {
                                let _ = watcher_app.emit("ptt-state", false);
                                let _ = watcher_app.emit_to("dock", "dock-ptt-state", false);
                            }
                            break;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(20));
                    }
                });
            } else if event.state() == ShortcutState::Released {
                if !ptt_held.swap(false, std::sync::atomic::Ordering::SeqCst) {
                    return;
                }
                let _ = app_clone.emit("ptt-state", false);
                let _ = app_clone.emit_to("dock", "dock-ptt-state", false);
            }
        })
        .map_err(|e| e.to_string())?;
    *guard = Some(normalized);
    Ok(())
}

#[tauri::command]
fn hide_to_tray(app: AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.hide();
    }
}

#[tauri::command]
fn quit_app(app: AppHandle, free_memory: bool) {
    let code = if free_memory { 42 } else { 0 };
    app.exit(code);
}

#[tauri::command]
fn dock_set_size(app: AppHandle, state: State<'_, DockState>, width: f64, height: f64) {
    let w = width.clamp(280.0, 560.0);
    let h = height.clamp(56.0, 760.0);
    if let Ok(mut guard) = state.0.lock() {
        guard.width_log = w;
        guard.height_log = h;
    }
    position_dock_window(&app, w, h);
}

#[tauri::command]
fn dock_set_behavior(
    app: AppHandle,
    state: State<'_, DockState>,
    enabled: Option<bool>,
    auto_hide: Option<bool>,
    sensitivity_px: Option<i32>,
    block_games: Option<bool>,
    keep_open: Option<bool>,
) {
    let mut should_show = false;
    let mut should_hide = false;
    if let Ok(mut guard) = state.0.lock() {
        if let Some(v) = enabled {
            guard.enabled = v;
            if !v {
                should_hide = true;
            }
        }
        if let Some(v) = auto_hide {
            guard.auto_hide = v;
            if !v && guard.enabled {
                should_show = true;
            }
        }
        if let Some(v) = sensitivity_px {
            guard.sensitivity_px = v.clamp(2, 24);
        }
        if let Some(v) = block_games {
            guard.block_games = v;
        }
        if let Some(v) = keep_open {
            guard.keep_open = v;
            if v && guard.enabled {
                should_show = true;
            }
        }
    }
    if let Some(dock) = app.get_webview_window("dock") {
        if should_hide {
            let _ = dock.hide();
        } else if should_show {
            let _ = dock.show();
        }
    }
}

#[tauri::command]
fn dock_open_main_window(app: AppHandle, section: Option<String>) {
    reveal_main_window(&app);
    if let Some(sec) = section {
        let _ = app.emit("navigate-section", sec);
    }
}

#[tauri::command]
fn main_window_ready(app: AppHandle) {
    reveal_main_window(&app);
}

fn main() {
    let dock_shared = Arc::new(Mutex::new(DockBehavior::default()));

    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .plugin(tauri_plugin_shell::init())
        .manage(PttState(Mutex::new(None)))
        .manage(DockState(Arc::clone(&dock_shared)))
        .invoke_handler(tauri::generate_handler![
            get_backend_config,
            register_ptt_shortcut,
            hide_to_tray,
            quit_app,
            dock_set_size,
            dock_set_behavior,
            dock_open_main_window,
            main_window_ready,
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                if window.label() == "dock" {
                    let _ = window.hide();
                } else {
                    let _ = window.emit("window-close-requested", ());
                }
            }
        })
        .setup(move |app| {
            // Silenciar popups genéricos de WebView2 en ventana principal
            if let Some(main_win) = app.get_webview_window("main") {
                install_webview_permission_handler(&main_win);
            }
            // Respaldo de seguridad: mostrar la ventana principal si el frontend tarda >1.5s
            let fallback_handle = app.handle().clone();
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(1500));
                if let Some(win) = fallback_handle.get_webview_window("main") {
                    if !win.is_visible().unwrap_or(true) {
                        reveal_main_window(&fallback_handle);
                    }
                }
            });

            // Crear Dock Superior nativo (transparente, sin bordes, siempre arriba, auto-ocultable)
            let dock_win = WebviewWindowBuilder::new(
                app,
                "dock",
                WebviewUrl::App("index.html?view=dock".into()),
            )
            .title("Atenea Dock")
            .inner_size(430.0, 64.0)
            .transparent(true)
            .decorations(false)
            .shadow(false)
            .always_on_top(true)
            .resizable(false)
            .skip_taskbar(true)
            .visible(true)
            .build()?;

            install_webview_permission_handler(&dock_win);
            position_dock_window(app.handle(), 430.0, 64.0);

            // Hilo nativo de auto-ocultar y revelar con animación suave estilo Bloom (60fps CSS + multimonitor)
            let dock_handle = app.handle().clone();
            let dock_cfg = Arc::clone(&dock_shared);
            std::thread::spawn(move || {
                let mut hide_countdown_ms: i32 = 0;
                let mut closing_anim_ms: i32 = 0;
                let mut is_closing = false;
                let mut visible_state = true;
                let mut first_grace_ms: i32 = 3400;
                let mut active_mon: (i32, i32, i32, i32, f64) = (0, 0, 1920, 1080, 1.0);

                let emit_open = |h: &AppHandle| {
                    let _ = h.emit_to("dock", "dock-visibility", true);
                };
                let emit_close = |h: &AppHandle| {
                    let _ = h.emit_to("dock", "dock-visibility", false);
                };

                loop {
                    std::thread::sleep(std::time::Duration::from_millis(25));
                    let cfg = match dock_cfg.lock() {
                        Ok(g) => g.clone(),
                        Err(_) => continue,
                    };
                    let Some(dock) = dock_handle.get_webview_window("dock") else {
                        continue;
                    };

                    if !cfg.enabled {
                        if visible_state {
                            emit_close(&dock_handle);
                            let _ = dock.hide();
                            visible_state = false;
                            is_closing = false;
                        }
                        continue;
                    }

                    if first_grace_ms > 0 {
                        first_grace_ms -= 25;
                    }

                    let cursor = get_cursor_pos();
                    let cur_mon = if let Some((cx, cy)) = cursor {
                        find_monitor_for_cursor(&dock_handle, cx, cy)
                    } else {
                        active_mon
                    };
                    let (mon_x, mon_y, mon_w, mon_h, sf) = if visible_state {
                        active_mon
                    } else {
                        cur_mon
                    };

                    // Si se está ejecutando la animación de subida, esperar 205ms antes de hide()
                    if is_closing {
                        // Cancelar cierre al instante si el usuario vuelve al borde o fija el dock
                        let reentered = if let Some((cx, cy)) = cursor {
                            let dock_w_phys = (cfg.width_log * sf).round() as i32;
                            let dock_left = mon_x + (mon_w - dock_w_phys) / 2;
                            let dock_right = dock_left + dock_w_phys;
                            let sens_phys = ((cfg.sensitivity_px as f64) * sf).round() as i32;
                            cy <= mon_y + sens_phys + 8
                                && cx >= dock_left - 70
                                && cx <= dock_right + 70
                        } else {
                            false
                        };
                        if reentered || cfg.keep_open || !cfg.auto_hide {
                            is_closing = false;
                            closing_anim_ms = 0;
                            emit_open(&dock_handle);
                            continue;
                        }
                        closing_anim_ms += 25;
                        if closing_anim_ms >= 210 {
                            let _ = dock.hide();
                            visible_state = false;
                            is_closing = false;
                            closing_anim_ms = 0;
                        }
                        continue;
                    }

                    // Bloquear apertura en juegos a pantalla completa si no está fijado/forzado
                    if cfg.block_games && !cfg.keep_open && is_fullscreen_game_active(mon_w, mon_h) {
                        if visible_state {
                            emit_close(&dock_handle);
                            is_closing = true;
                            closing_anim_ms = 0;
                        }
                        continue;
                    }

                    if !cfg.auto_hide || cfg.keep_open || first_grace_ms > 0 {
                        if !visible_state {
                            active_mon = cur_mon;
                            position_dock_on_monitor(
                                &dock_handle,
                                active_mon.0,
                                active_mon.1,
                                active_mon.2,
                                active_mon.4,
                                cfg.width_log,
                                cfg.height_log,
                            );
                            let _ = dock.show();
                            emit_open(&dock_handle);
                            visible_state = true;
                        }
                        hide_countdown_ms = 0;
                        continue;
                    }

                    if let Some((cx, cy)) = cursor {
                        let (tx, ty, tw, _th, tsf) = if visible_state { active_mon } else { cur_mon };
                        let dock_w_phys = (cfg.width_log * tsf).round() as i32;
                        let dock_h_phys = (cfg.height_log * tsf).round() as i32;
                        let dock_left = tx + (tw - dock_w_phys) / 2;
                        let dock_right = dock_left + dock_w_phys;
                        let sens_phys = ((cfg.sensitivity_px as f64) * tsf).round() as i32;

                        let at_top_trigger = cy <= ty + sens_phys
                            && cx >= dock_left - 80
                            && cx <= dock_right + 80;
                        let inside_dock = visible_state
                            && cx >= dock_left - 24
                            && cx <= dock_right + 24
                            && cy >= ty
                            && cy <= ty + dock_h_phys + 24;

                        if at_top_trigger || inside_dock {
                            hide_countdown_ms = 0;
                            if !visible_state {
                                active_mon = cur_mon;
                                position_dock_on_monitor(
                                    &dock_handle,
                                    active_mon.0,
                                    active_mon.1,
                                    active_mon.2,
                                    active_mon.4,
                                    cfg.width_log,
                                    cfg.height_log,
                                );
                                let _ = dock.show();
                                emit_open(&dock_handle);
                                visible_state = true;
                            }
                        } else if visible_state {
                            hide_countdown_ms += 25;
                            if hide_countdown_ms >= 650 {
                                emit_close(&dock_handle);
                                is_closing = true;
                                closing_anim_ms = 0;
                                hide_countdown_ms = 0;
                            }
                        }
                    }
                }
            });

            // Native system tray icon
            let open_item = MenuItem::with_id(app, "open", "Abrir Atenea", true, None::<&str>)?;
            let dock_item = MenuItem::with_id(
                app,
                "dock",
                "Mostrar dock superior",
                true,
                None::<&str>,
            )?;
            let overlay_item = MenuItem::with_id(
                app,
                "overlay",
                "Mostrar / ocultar Avatar 3D",
                true,
                None::<&str>,
            )?;
            let quit_item = MenuItem::with_id(app, "quit", "Salir", true, None::<&str>)?;
            let quit_free_item = MenuItem::with_id(
                app,
                "quit_free",
                "Salir y liberar memoria",
                true,
                None::<&str>,
            )?;
            let menu = Menu::with_items(
                app,
                &[
                    &open_item,
                    &dock_item,
                    &overlay_item,
                    &quit_item,
                    &quit_free_item,
                ],
            )?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Atenea")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => reveal_main_window(app),
                    "dock" => {
                        if let Some(d) = app.get_webview_window("dock") {
                            let _ = d.show();
                        }
                    }
                    "overlay" => {
                        let _ = app.emit("tray-toggle-overlay", ());
                    }
                    "quit" => {
                        let _ = app.emit("tray-quit-requested", false);
                    }
                    "quit_free" => {
                        let _ = app.emit("tray-quit-requested", true);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        reveal_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            let _ = tray_builder.build(app);

            // Listen on stdin for parent launcher commands ("SHOW" / "QUIT")
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                let stdin = io::stdin();
                for line in stdin.lock().lines().map_while(Result::ok) {
                    match line.trim() {
                        "SHOW" => reveal_main_window(&handle),
                        "QUIT" => {
                            handle.exit(0);
                            break;
                        }
                        _ => {}
                    }
                }
            });

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error running Atenea Desktop");
}
