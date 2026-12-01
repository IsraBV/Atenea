# Análisis: build de consola Xbox (Scarlett) y su viabilidad en PC

Fecha: 2026-11-30
Herramienta: `skills/ingenieria_inversa.py` (Atenea, N2, solo lectura)
Muestras:

- `C:\Users\ifgom\Downloads\game_scarlett_master.exe`
- `C:\Users\ifgom\Downloads\GTA6.Xbox.v1.0.2.1-CYBERLEEK.torrent`

> Este documento describe evidencia estática. Ningún artefacto fue ejecutado,
> descargado ni extraído. Las conclusiones son técnicas; no son una autorización
> para usar una copia no licenciada.

---

## 1. Veredicto corto

1. **El ejecutable es un binario real de Xbox Series X (GDK), no un ejecutable de
   Windows.** Es x64, pero enlaza contra el sistema operativo y las librerías de
   la consola (`d3d12_xs.dll`, `xg_xs.dll`, `xmem.dll`, `AcpHal.dll`, etc.).
2. **No puede "abrir" en Windows tal cual.** El cargador de Windows fallaría antes
   de llegar a `main` porque las funciones que importa no existen en el SO de PC.
3. **El torrent es una build empaquetada de consola** (208.51 GiB, `.xvd`,
   `appxmanifest.xml`, `.rpf` de Rockstar). No es un instalador de PC.
4. **"Portarlo" no es envolver DLLs.** Requiere o el código fuente (no lo hay) o
   una capa de compatibilidad/emulación de Xbox Series X (no existe una pública),
   o recompilación estática del binario (investigación de años), además de
   descifrar/convertir 208 GB de assets.
5. **Atenea no va a ejecutar, descargar, descifrar ni parchear esta copia.**
   Puede seguir produciendo evidencia estática y un dossier de compatibilidad.

---

## 2. Evidencia del ejecutable

| Dato | Valor |
| --- | --- |
| SHA-256 | `E95020B2FA4A721DB3DF59FDECF75621730AC559D8835252F6C3B658D5A08993` |
| Tamaño | 120,181,760 bytes |
| Formato | PE32+ x64 (AMD64), subsistema Windows GUI |
| Firma Authenticode | **Ausente** (sin tabla de certificados) |
| Secciones | `.text` R-X, `.rdata`, `.data`, `.pdata`, `.retplne`, `.tls`, `.voltbl`, `.xbld` (x2), `.reloc` |
| W+X | Ninguna |
| Packers | Ninguno detectado |
| Overlay | 0 bytes |
| Mitigaciones | ASLR, DEP/NX, HighEntropyVA (sin CFG) |
| Timestamp | 0 (build reproducible / ofuscado) |
| Debug/PDB | Sin PDB |
| Plataforma inferida | **Xbox GDK (consola)** por `.xbld` y DLLs importadas |
| Riesgo Atenea | 30/100 — MEDIO (por combinar imports de red/anti-debug y no estar firmado) |
| Windows Defender | Sin amenazas por firma |

### 2.1 Imports que delatan la plataforma

| DLL | Funciones representativas | Qué implica |
| --- | --- | --- |
| `d3d12_xs.dll` | `D3D12XboxCreateDevice`, `D3D12ConfigureVirtualMemoryX`, `D3D12SerializeVersionedRootSignature` | D3D12 **variante Xbox**, no el D3D12 de PC |
| `xg_xs.dll` | `XGCreateTextureComputer`, `XGSuggestSwizzleMode` | Swizzle/tiling de texturas de consola |
| `xmem.dll` | `XMemAlloc`, `XMemAllocatePhysicalPages`, `XMemMapPhysicalPages`, `XMemTransferMemory` | Memoria unificada y páginas físicas de Xbox |
| `AcpHal.dll` | `AcpHalCreate`, `ApuAlloc`, `ApuCreateHeap`, `ApuMapApuAddress` | HAL del APU de audio de la consola |
| `xapu.dll` | `XApuConnect`, `XApuEnqueueCommand`, `XApuDequeueResult` | Cola de comandos del APU |
| `chad.dll` | `XDspActivate`, `XDspConnectWithMaximumStreamLimit`, `XDspSubmitCommand` | DSP de audio de Xbox |
| `XboxBvhBuilder.dll` | `XboxBvhBuilder::BuildRaytracingAccelerationStructureBatched2X`, tipos `D3D12XBOX_*` | Ray tracing XDXR de Xbox |
| `libHttpClient.GDK.dll` | `HCInitialize`, `HCHttpCallPerformAsync` | HTTP de Xbox Live (GDK) |
| `Bink2Scarlett.dll` | `BinkOpenWithOptions`, `BinkDoFrameAsyncMulti` | Video Bink2 compilado para Scarlett |
| `GameInput.dll` | ordinal `#1` | Entrada GameInput de Xbox |
| `amd_fidelityfx_loader_xbox.dll` | `ffxCreateContext`, `ffxDispatch` | FidelityFX para Xbox |
| `XCRDAPI.dll` | `DStorageGetFactory` | DirectStorage/XCRD de consola |

Además importa 47 DLLs de la API set de Windows (`api-ms-win-core-*`,
`api-ms-win-crt-*`), `WS2_32`, `WINHTTP`, `bcrypt`, `ADVAPI32` y el runtime de
VC++ (`MSVCP140`, `VCRUNTIME140`). Es decir: **el código de juego es x86-64
normal, pero la capa de plataforma es Xbox.**

---

## 3. Evidencia del torrent

| Dato | Valor |
| --- | --- |
| Nombre | `GTA6.Xbox.v1.0.2.1-CYBERLEEK` |
| Info-hash SHA-1 | `465d6a0eac381e68ca77115f44f19f0c968b9590` |
| Creado | 2026-11-19 19:54:02 UTC |
| Trackers | 20 |
| Piezas | 13,345 × 16 MiB |
| Archivos | 108 |
| Tamaño total | 223,880,932,870 bytes = **208.51 GiB** |
| Extensiones | 57 `.ttpf`, 22 `.rpf`, 16 `.dll`, 5 `.png`, 2 `.bin`, 2 `.xml`, 1 `.config`, 1 `.alignmentchunk`, 1 `.xvd`, 1 `.pri` |

Archivos mayores:

| Archivo | Tamaño |
| --- | --- |
| `levels.rpf` | 76,155,065,056 B (70.9 GiB) |
| `audio.rpf` | 28,543,454,672 B (26.6 GiB) |
| `pack/story000/story000.rpf` | 20,022,508,672 B (18.6 GiB) |
| `movies.rpf` | 8,832,481,776 B (8.2 GiB) |
| `pack/core_bvh4/core_bvh4.rpf` | 8,297,921,520 B (7.7 GiB) |
| `navmeshes.rpf` | 6,707,512,496 B (6.2 GiB) |

Señales de que es un paquete de consola y no de PC:

- `.xvd` = Xbox Virtual Disk (formato de paquete de Xbox One/Series).
- `appxmanifest.xml` + `MicrosoftGame.Config` = empaquetado GDK/Appx.
- `.rpf` = contenedor de archivos de Rockstar (el formato histórico de GTA).
- DLLs con sufijo de plataforma: `Bink2Scarlett.dll`,
  `amd_fidelityfx_upscaler_xbox.dll`, `XboxBvhBuilder.dll`, `XCurl.dll`,
  `libHttpClient.GDK.dll`.

Atenea **no descarga ni conecta a los trackers**; solo leyó el `.torrent`.

---

## 4. Por qué no arranca en Windows: las capas reales

"Que abra" no es el primer paso: es el más difícil. El binario depende de cinco
capas que Windows no tiene.

### Capa 0 — Cargador y ABI
Windows puede mapear el PE, pero al resolver imports no encuentra
`D3D12XboxCreateDevice`, `XMemAlloc`, `ApuCreateHeap`, `XGSuggestSwizzleMode`,
etc. Sin esas direcciones, el loader aborta antes del punto de entrada. No es un
problema de "faltan texturas": el proceso ni siquiera llega a inicializar el
juego.

### Capa 1 — Kernel e hipervisor
Xbox ejecuta un SO derivado de Windows bajo un hipervisor, con ABI de kernel,
servicios y modelo de seguridad distintos. Un binario retail está firmado y la
consola lo verifica. Este ejemplar está **sin firmar** (probablemente build de
desarrollo/filtración), pero aun así espera los servicios del sistema Xbox.

### Capa 2 — Runtime GDK / Xbox Live
`xg_xs.dll` (runtime de juego), `libHttpClient.GDK.dll` (HTTP de Xbox Live),
`GameInput.dll`, `XCRDAPI.dll` (DirectStorage de consola). Son APIs de plataforma,
no librerías de terceros que se puedan copiar a `System32`.

### Capa 3 — Gráficos
El juego crea el dispositivo con `D3D12XboxCreateDevice` y usa:
- memoria virtual y páginas físicas de Xbox (`D3D12ConfigureVirtualMemoryX`,
  `XMem*`),
- swizzle/tiling de texturas (`XGSuggestSwizzleMode`,
  `XGCreateTextureComputer`),
- ray tracing XDXR (`XboxBvhBuilder`, tipos `D3D12XBOX_*`),
- FidelityFX para Xbox.

El D3D12 de PC tiene otra creación de dispositivo, otro modelo de memoria y otro
layout de recursos. Traducir esto no es un `#define`: hay que reimplementar la
semántica de la API de consola sobre D3D12 de PC y convertir los assets al layout
de PC.

### Capa 4 — Assets
208.51 GiB en `.rpf`, `.ttpf`, `.xvd` y un `.pri`. Habría que extraer, convertir
y reempaquetar texturas, audio, animaciones, navegación y video. Sin el pipeline
de la desarrolladora, esto es ingeniería inversa de formatos a gran escala.

### Capa 5 — Servicios y protección
Aunque todo lo anterior funcionara, el juego espera Xbox Live/Rockstar services,
entitlements y posiblemente comprobaciones de integridad. Eso no se resuelve con
un shim gráfico.

---

## 5. Las tres rutas posibles (y su costo real)

| Ruta | Qué es | Viabilidad |
| --- | --- | --- |
| **A. Port nativo** | Recompilar el juego para PC con su código fuente y pipeline de arte | Imposible desde el binario; es el trabajo de un estudio durante años |
| **B. Emulador / capa de compatibilidad** | Implementar el SO, GDK, GPU, audio y assets de Xbox Series X sobre PC | No existe un emulador público de Series X; los emuladores comparables (Xenia para Xbox 360, RPCS3 para PS3) llevan más de una década y son de consolas más simples |
| **C. Recompilación estática** | Traducir el binario a un ejecutable de PC (estilo proyectos de recompilación de N64) | Investigación abierta: 120 MB de C++ optimizado, llamadas indirectas, vtables COM, intrínsecos de consola; y aun así faltaría GPU/assets |

Ninguna ruta permite "primero que abra y luego cargamos texturas" en el corto
plazo. El orden real sería: entender el binario → mapear la ABI → construir
shims → traducir el render → convertir assets → depurar. Meses o años, no días.

---

## 6. Qué puede hacer Atenea (legal y útil)

La skill `analizar_ingenieria_inversa` ya puede:

- Identificar formato real por firma (no por extensión).
- Parsear PE32/PE32+: secciones, permisos, entropía, imports/exports,
  delay-loads, TLS, certificados (presencia), debug/PDB, overlay y plataforma.
- Desensamblar estáticamente tramos acotados de código PE x86/x64, desde el
  punto de entrada o un RVA indicado; esto no reconstruye el código fuente.
- Extraer IOCs acotados: URLs, dominios, IPs públicas, rutas, claves de registro,
  correos y cadenas de técnicas conocidas.
- Inventariar `.torrent` (bencode) sin descargar: trackers, tamaño, extensiones,
  ejecutables, info-hash.
- Inventariar `.zip` sin extraer: traversal, cifrado, bombas de compresión.
- Preparar cuarentena verificada por SHA-256 + Defender, con manifiesto JSON.
- Detectar si la CLI oficial de REA está disponible y ejecutar solo comandos de
  inspección de una allowlist; `extract-artifact`, `setup` y `uninstall` están
  bloqueados.

Lo que Atenea **no** hace: ejecutar la muestra, descargar el torrent, descifrar
assets, parchear protecciones ni saltarse la firma/entitlements. El
desensamblado es estático y acotado; no busca neutralizar protecciones ni crear
modificaciones del juego.

### Dossier de compatibilidad (siguiente artefacto posible)

Un documento derivado de los imports, sin tocar el juego, que para cada API
responda:

1. módulo y función,
2. subsistema (gráficos, audio, memoria, entrada, red, runtime),
3. equivalente en Windows/PC (si existe),
4. tipo de trabajo necesario (shim trivial, traducción de estado, reescritura,
   sin equivalente),
5. riesgo/incertidumbre.

Eso convierte "hacerlo correr" en un mapa de esfuerzo real y medible, que es lo
que un proyecto de port/emulación necesita antes de escribir una línea.

---

## 7. Nota legal y de seguridad

El `.torrent` distribuye una build de consola de un juego comercial sin
autorización. Ayudar a descargarla, descifrarla, parchearla o ejecutarla sería
facilitar infracción de derechos de autor y eludir protecciones técnicas. Atenea
mantiene la muestra como evidencia y no da ese paso.

Si el objetivo es **aprender gráficos/emulación**, hay objetivos legales y
técnicamente ricos: código propio con D3D12/Vulkan, juegos de PC que ya poseas, o
proyectos de emulación de consolas anteriores. Si el objetivo es **jugar GTA6**,
la vía es la versión oficial para la plataforma que corresponda.

---

## 8. Recomendación

1. No descargar los 208.51 GiB.
2. Mantener el EXE en cuarentena con su hash y manifiesto.
3. Decidir el objetivo real:
   - **A)** dossier de compatibilidad API→PC (investigación, legal),
   - **B)** proyecto educativo de gráficos/emulación con un objetivo legal,
   - **C)** cerrar el caso y conservar solo la evidencia.
