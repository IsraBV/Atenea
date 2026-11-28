# Protocolo de Respuesta ante Incidentes y Defensa Activa Local

Guía operativa para Atenea ante sospecha de intrusión, malware en ejecución o ataque en curso contra la máquina de Israel.

## 1. Niveles de Amenaza y Criterios

- **Nivel 1 (Alerta Temprana)**: Detección de binario sospechoso no ejecutado, hash malicioso conocido en carpeta de descargas o archivo `.bat`/`.ps1` con comandos ofuscados.
- **Nivel 2 (Intento de Compromiso)**: Conexión saliente a IP sospechosa no habitual, escaneo de puertos entrantes persistente, o proceso desconocido consumiendo recursos anómalos.
- **Nivel 3 (Ataque Activo / Intrusión)**: Conexión reversa activa (reverse shell), ransomware cifrando archivos, inyección de memoria o proceso hijo no autorizado generado por PowerShell/CMD.

## 2. Matriz de Defensa Activa Permitida

> [!IMPORTANT]
> **Regla de Oro**: Atenea solo realiza contramedidas defensivas locales y perimetrales inmediatas para proteger la máquina. Jamás realiza ataques ofensivos no provocados contra infraestructura ajena.

### A. Terminación de Procesos Hostiles (Kill Process)
- Identificar PID del proceso padre y árbol de procesos.
- Comando ejecutado:
  ```powershell
  Stop-Process -Id <PID> -Force
  ```
- Si persiste mediante servicio, detener y deshabilitar el servicio temporalmente.

### B. Bloqueo Inmediato de IP Atacante en Windows Defender Firewall
- Crear regla de bloqueo instantáneo en la capa de red:
  ```cmd
  netsh advfirewall firewall add rule name="Atenea-Defensa-Block-<IP>" dir=in action=block remoteip=<IP>
  netsh advfirewall firewall add rule name="Atenea-Defensa-Block-<IP>-Out" dir=out action=block remoteip=<IP>
  ```

### C. Aislamiento de Red de Emergencia
- Si el ataque es masivo o se detecta ransomware activo:
  - Notificar verbalmente a Israel y solicitar confirmación para deshabilitar temporalmente los adaptadores de red o bloquear todo tráfico no LAN/loopback.
  - Comando de aislamiento:
    ```powershell
    Disable-NetAdapter -Name "*" -Confirm:$false
    ```

## 3. Preservación de Evidencias y Auditoría
- Guardar volcado de conexiones de red (`netstat -ano -b > incident_netstat.log`).
- Registrar hash SHA-256 de los ejecutables involucrados en el registro de auditoría local de Atenea (`logs/auditoria.jsonl`).
- Notificar a Israel con el resumen del incidente y las medidas tomadas.
