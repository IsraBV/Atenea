#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::io::{self, BufRead};
use std::path::PathBuf;
use std::sync::Mutex;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, State, WindowEvent};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct BackendConfig {
    api_url: String,
    token: String,
}

struct PttState(Mutex<Option<String>>);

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
    app.global_shortcut()
        .on_shortcut(normalized.as_str(), move |_app, _shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                let _ = app_clone.emit("ptt-triggered", ());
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

#[cfg(target_os = "windows")]
fn install_webview_permission_handler(app: &AppHandle) {
    use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_PERMISSION_STATE_ALLOW;
    use webview2_com::PermissionRequestedEventHandler;

    if let Some(win) = app.get_webview_window("main") {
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
}

#[cfg(not(target_os = "windows"))]
fn install_webview_permission_handler(_app: &AppHandle) {}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .plugin(tauri_plugin_shell::init())
        .manage(PttState(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![
            get_backend_config,
            register_ptt_shortcut,
            hide_to_tray,
            quit_app,
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.emit("window-close-requested", ());
            }
        })
        .setup(|app| {
            // Silenciar los carteles nativos de WebView2 ("http://tauri.localhost wants to...")
            // para que únicamente se muestren nuestros propios diálogos de permisos de Atenea.
            install_webview_permission_handler(app.handle());

            // Native system tray icon
            let open_item = MenuItem::with_id(app, "open", "Abrir Atenea", true, None::<&str>)?;
            let overlay_item = MenuItem::with_id(
                app,
                "overlay",
                "Mostrar / ocultar Overlay 3D",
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
                &[&open_item, &overlay_item, &quit_item, &quit_free_item],
            )?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Atenea")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => reveal_main_window(app),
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
