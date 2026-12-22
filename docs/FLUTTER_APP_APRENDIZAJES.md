# Aprendizajes de la app Flutter Atenea DeskLink (PROVISIONAL)

Este archivo se inyecta en los tickets de Qwen. Sirve para que un error corregido
no se repita. Si Qwen comete un error nuevo, el supervisor lo añade aquí.

## Reglas duraderas

1. **SÍ usar `package:material_ui`** en Flutter 3.50.3: `package:flutter/material.dart`
   está deprecado y el analizador recomienda `material_ui/material_ui.dart`. Regla
   corregida el 2026-12-21 (la prohibición inicial era errónea).
2. **No inventar rutas ni estructuras**. Las rutas del hub son exactamente:
   `POST /api/emparejar`, `GET /api/archivos`, `GET /api/descargar/{id}?token=`,
   `POST /api/subir` (multipart field `archivo`, header `X-Desk-Token`),
   `GET/POST /api/portapapeles`, `POST /api/notificacion`,
   `GET /api/camara/estado`, `POST /api/camara/inicio`, `POST /api/camara/fin`,
   `POST /api/camara/frame`, `GET /api/dispositivos/estado` en el servidor principal.
3. **NO implementar control remoto de PC desde el celular** (trackpad/teclado/pantalla):
   el usuario lo excluyó explícitamente. Sí se mantienen archivos/imágenes, portapapeles,
   notificaciones/llamadas y ojos/cámara.
4. **Un ticket = un archivo**. Todo ticket debe entregar SOLO el contenido del archivo
   pedido, sin markdown fence, sin explicación y sin importar paquetes inexistentes.
5. **API real primero**: antes de escribir Dart/Kotlin, el ticket incluye las firmas reales
   del backend y del plugin nativo; Qwen no debe “imaginar” methods.
6. **D30/C1/D13 no se tocan**: el orquestador Python sigue siendo la única autoridad.
   La app es cliente del hub local; no ejecuta acciones de Atenea directamente.
7. **Llamadas**: en Android moderno contestar llamadas celulares desde una app de terceros
   depende de permisos/rol de marcador por defecto o permisos especiales. La app debe:
   detectar llamada, mostrar dock, intentar `acceptRingingCall`/`rejectRingingCall`,
   degradar con aviso claro si el sistema no lo permite, y ofrecer enrutamiento por
   Bluetooth SCO hacia la PC (PC emparejada como manos libres) para audio de llamada.
8. **Verificación obligatoria**: todo código generado se pasa por `flutter analyze` y
   `flutter test`; si falla, **Qwen corrige** con un ticket que contiene el error literal,
   el supervisor añade la regla aquí y solo entonces se sigue. El supervisor NO escribe
   código de la app; solo supervisa, prueba y alimenta los tickets.

## Errores corregidos

- 2026-12-21: Qwen alucinó rutas/estructura en ticket anterior del manifiesto de skills.
  Aplicación para Flutter: siempre dar rutas exactas y prohibir invención.
- 2026-12-21: `flutter create` se ejecutó desde `mobile\`, por lo que el root real del
  proyecto es `mobile\` y no `mobile\atenea_desklink\`. No crear código en la subcarpeta vacía.
- 2026-12-21: Qwen generó `descargarBytes` con `_handleResponse` (jsonDecode de bytes
  binarios), rompiendo imágenes/archivos. Regla: descargas binarias usan `bodyBytes`
  directo y solo validan status; no jsonDecode.
- 2026-12-21: Qwen usó `e.message ?? e.code ?? '...'` en `PlatformException`; `message`
  es non-null y el segundo `??` es dead code. Regla: `(e.message ?? e.code).toString()`.
- 2026-12-21: Qwen "corrigió" `desklink_api.dart` e inventó `sessionId`, `pcName`,
  `/api/archivos/descargar`, `?sessionId=` y `json['archivos']`. El hub real devuelve
  `token`, `/api/descargar/{id}?token=`, `/ws?token=` y `json['compartidos']`.
  Regla: antes de reescribir un archivo, re-leer el contrato real del servidor y
  prohibir explícitamente los nombres alucinados en el ticket.
- 2026-12-21: Qwen puso acentos en identificadores Dart (`_puenteAcción`) -> error
  `Illegal character '243'`. Regla: identificadores SOLO ASCII; los acentos van en textos UI.
- 2026-12-21: Qwen inventó `FilePicker.platform.pickFiles(allowMultiple: true)`.
  En `file_picker 13.6.3` la API real es `static FilePicker.pickFiles({...})` sin
  `allowMultiple` y devuelve `List<PlatformFile>` (vacía si cancela).
- 2026-12-21: Qwen inventó `DefaultTabController.length(4)` -> `static_access_to_instance_member`
  y `extra_positional_arguments`. Regla: `DefaultTabController` es un widget; solo
  se usa como `DefaultTabController(length: 4, child: ...)`.
- 2026-12-21: Qwen puso `return` dentro de `finally` en `_run`; regla: en `finally`
  solo se usa `if (mounted) setState(...)`, nunca `return`.
- 2026-12-21: el test de scaffold seguía probando el contador y `MyApp`. Regla:
  test obsoleto se reescribe contra la app real, no se deja muerto.
- 2026-12-21: Qwen reescribió `CallBridge.kt` con una arquitectura inventada usando
  `android.telecom.Call`, `Call.STATE_IDLE`, `Call.STATE_SELECT_CALL_DEVICE`,
  `RoleManager.hasRole`, `R.string.Computer`, `activeCall.answer(String)`,
  `activeCall.reject(Boolean,String)` y `activeCall.disconnect(String)`. Nada de eso
  compila. Regla: llamadas entrantes SOLO con `TelephonyManager.ACTION_PHONE_STATE_CHANGED`;
  contestar SOLO `TelecomManager.acceptRingingCall()` (API 26+); colgar con
  `TelecomManager.endCall()` (está en android.jar 36) porque `rejectRingingCall()`
  NO existe en SDK 36; rol con `defaultDialerPackage` y `getSystemService(RoleManager::class.java)`
  + import `android.app.role.RoleManager`; strings literales, nunca `R.string.*`
  inventados; el plugin se llama EXACTAMENTE `CallBridgePlugin`.
- 2026-12-21: Qwen usó `activity.roleManager` (no existe) y `FLAG_SYSTEM_UI_LAYOUT`
  (no existe). Regla: `getSystemService(RoleManager::class.java)`; en el dock solo
  `FLAG_NOT_FOCUSABLE` con `TYPE_APPLICATION_OVERLAY`.
- 2026-12-21: `permission_handler: ^13.1.1` exige compileSdk 37 pero no se usa en la
  app. Regla: dependencias sin uso se eliminan del pubspec antes de subir compileSdk.
- 2026-12-21: Qwen, al eliminar esa línea, reescribió TODO el pubspec e inventó
  `name: atenea`, `sdk: ^3.7.2`, `flutter_lints: ^5.0.0` y perdió los comentarios.
  Regla: en tickets de un solo archivo, dar el contenido exacto completo; prohibir
  "resumir" o "reconstruir" archivos que no se han pedido cambiar.
- 2026-12-21: Qwen cambió `CallBridgePlugin` a `FlutterPlugin`/`ActivityAware`, rompiendo
  `register(activity, engine)`; además escribió `companion` sin `object`, puso
  constructor a `CallMonitorService` y olvidó `import android.graphics.PixelFormat`.
  Regla: el plugin es una clase simple con `companion object`, `register(Activity, FlutterEngine)`
  y `MethodChannel.setMethodCallHandler { ... }`; Service sin constructores; importar PixelFormat.
- 2026-12-21: Qwen escribió `mapOf("k" -> v)`; en Kotlin los mapas usan `"k" to v`.
  El `->` solo vale en `when`. Además inventó métodos `marcarNumero`, `alternarSilencio`
  y `alternarAltavoz` fuera del contrato. Regla: `mapOf` siempre con `to`; el handler
  solo atiende los 9 métodos acordados.
- 2026-12-21: Qwen declaró `private constructor`, quitó `instancia`, acortó el canal a
  `call_bridge`, e inventó `TelephonyManager.dialerPackages`, `R.layout.layout_call_dock`
  y `R.id.*`. Regla: constructor público, `instancia` público en `companion object`,
  canal completo `com.atenea.atenea_desklink/call_bridge`, rol vía `defaultDialerPackage`,
  dock construido con `LinearLayout/Button/TextView` (nunca `R.*`).
- 2026-12-21: Qwen intentó `map["mensaje"] = ...` sobre `Map<String, Any>` inmutable y
  cambió el evento a `onCallStateChanged`. Regla: `estadoMap()` devuelve `MutableMap`,
  y los eventos al canal son EXACTAMENTE `onLlamada` y `onError`.
