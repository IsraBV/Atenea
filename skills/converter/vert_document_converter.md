# VERT: Conversor Universal Local de Documentos
Basado en: `https://github.com/VERT-sh/VERT` (vert.sh)

VERT es un conversor de archivos y documentos de última generación que se ejecuta **100% en local** utilizando WebAssembly (WASM), sin enviar archivos a servidores externos ni depender de APIs de terceros.

## 1. Características Principales de VERT
- **Privacidad Absoluta**: Procesamiento local en memoria / dispositivo. Ningún archivo sale de la PC de Israel.
- **Sin límite de tamaño**: Al no depender de la nube, no hay cuotas de subida ni límites artificiales.
- **Soporte de +250 Formatos**:
  - **Documentos**: `DOCX ➔ PDF`, `PDF ➔ TXT/MD`, `ODT ➔ PDF`, `EPUB ➔ PDF/TXT`, `HTML ➔ PDF`.
  - **Imágenes**: `PNG`, `JPG`, `WEBP`, `SVG`, `TIFF`, `HEIC`.
  - **Multimedia**: Extracción de audio de video, transcodificación local vía FFmpeg WASM.

## 2. Arquitectura de Conversión Integrada en Atenea
Atenea implementa un flujo dual para conversión de documentos:
1. **Motor Nativo Local (Office 16 / Word COM Headless)**:
   - Para documentos `.docx` y `.doc`, Atenea utiliza la automatización headless de Word 16 instalada en el sistema para renderizado tipográfico perfecto a PDF (`wdFormatPDF = 17`).
2. **Motor WebAssembly / VERT**:
   - Para conversiones multipropósito (imágenes, markdown, texto plano y formatos abiertos), Atenea puede ejecutar VERT en contenedor local o mediante su runtime WASM/CLI.

## 3. Comandos Soportados por Atenea
- *"Atenea convierte este documento a PDF: C:\Users\...\archivo.docx"*
- *"Convierte todos los archivos Word de la carpeta Descargas a PDF"*
- *"Pasa estas notas de markdown a PDF"*
