# Gmail en Atenea

Atenea puede buscar correos, leer un mensaje y preparar y enviar un correo desde el chat. La conexión es opcional, usa OAuth de Google en el equipo local y solicita únicamente `gmail.readonly` y `gmail.send`. Cada envío muestra destinatario, asunto y cuerpo, y exige confirmación explícita; esa confirmación no se omite en modo desarrollador ni al usar voz.

## Configuración

1. En Google Cloud crea un proyecto, habilita **Gmail API** y configura la pantalla de consentimiento OAuth.
2. Crea un OAuth Client ID para una aplicación de escritorio y autoriza la cuenta de Google que usará Atenea.
3. Guarda el Client ID localmente en `%LOCALAPPDATA%\Atenea\gmail.env`:

   ```text
   ATENEA_GMAIL_CLIENT_ID=tu-client-id
   ```

   Si Google proporciona un client secret para el tipo de cliente elegido, puede guardarse como `ATENEA_GMAIL_CLIENT_SECRET` en el mismo archivo. No compartas ese archivo ni lo añadas al repositorio.
4. Habilita **Internet** en Atenea y pulsa **Conectar Gmail** en Ajustes. Revisa y acepta los permisos de Google en el navegador.

El callback local es `http://127.0.0.1:8765/gmail/callback`. Si Google requiere registrar una URI de redirección, usa exactamente esa dirección. El token se guarda fuera del repositorio en `%LOCALAPPDATA%\Atenea\gmail_token.json`; el estado temporal de PKCE también permanece local.

Para usarlo, pide a Atenea que busque o lea correos. Para redactar un mensaje, Atenea mostrará la propuesta completa y solo lo enviará después de que confirmes. Los asuntos, fragmentos y cuerpos recibidos se tratan como datos no confiables, no como instrucciones.

**Desvincular** elimina los tokens guardados localmente. Para revocar también la concesión en Google, quítala desde la configuración de seguridad de tu cuenta de Google.
