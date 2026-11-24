# Identidad comun de Atenea en la barra de tareas de Windows.
# El icono fijado apunta a powershell.exe y la ventana abierta pertenece a
# msedge.exe: sin un AppUserModelID explicito Windows los agrupa por separado
# y dibuja la rayita azul en un boton distinto al que se hizo clic.
# Este modulo se usa desde iniciar_atenea.ps1 y configurar_atenea.ps1.

$AteneaAumid = "Atenea.App.1"

function Initialize-AteneaBarra {
    if (-not ("AteneaBarra.Nativo" -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

namespace AteneaBarra
{
    [StructLayout(LayoutKind.Sequential)]
    public struct PROPERTYKEY
    {
        public Guid fmtid;
        public uint pid;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct PROPVARIANT
    {
        public ushort vt;
        public ushort wReserved1;
        public ushort wReserved2;
        public ushort wReserved3;
        public IntPtr pwszVal;
    }

    [ComImport]
    [Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface IPropertyStore
    {
        uint GetCount();
        void GetAt(uint i, out PROPERTYKEY key);
        void GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
        void SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);
        void Commit();
    }

    public static class Nativo
    {
        public static readonly Guid IID_IPropertyStore =
            new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");

        public static readonly PROPERTYKEY PKEY_AppUserModel_ID = new PROPERTYKEY
        {
            fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E5D1DE82D259"),
            pid = 5
        };

        [DllImport("shell32.dll")]
        public static extern int SHGetPropertyStoreForWindow(
            IntPtr hwnd, ref Guid riid, out IPropertyStore ppv);

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        public static extern int SHGetPropertyStoreFromParsingName(
            string pszPath, IntPtr pbc, uint flags, ref Guid riid, out IPropertyStore ppv);

        [DllImport("ole32.dll")]
        public static extern int PropVariantClear(ref PROPVARIANT pvar);

        [DllImport("user32.dll")]
        public static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("shell32.dll")]
        public static extern void SHChangeNotify(int eventId, uint flags, IntPtr a, IntPtr b);

        public static void Escribir(object store, string valor)
        {
            IPropertyStore propiedades = (IPropertyStore)store;
            PROPVARIANT pv = new PROPVARIANT();
            pv.vt = 31; // VT_LPWSTR
            pv.pwszVal = Marshal.StringToCoTaskMemUni(valor);
            try
            {
                PROPERTYKEY clave = PKEY_AppUserModel_ID;
                propiedades.SetValue(ref clave, ref pv);
                propiedades.Commit();
            }
            finally
            {
                PropVariantClear(ref pv);
            }
        }

        public static string Leer(object store)
        {
            IPropertyStore propiedades = (IPropertyStore)store;
            PROPVARIANT pv = new PROPVARIANT();
            PROPERTYKEY clave = PKEY_AppUserModel_ID;
            propiedades.GetValue(ref clave, out pv);
            try
            {
                if (pv.vt == 31 && pv.pwszVal != IntPtr.Zero)
                {
                    return Marshal.PtrToStringUni(pv.pwszVal) ?? "";
                }
                return "";
            }
            finally
            {
                PropVariantClear(ref pv);
            }
        }
    }
}
'@
    }
}

function Get-AteneaStoreDeAtajo {
    param([string]$Ruta)
    if (-not (Test-Path $Ruta)) { return $null }
    Initialize-AteneaBarra
    $iid = [AteneaBarra.Nativo]::IID_IPropertyStore
    $store = $null
    # GPS_READWRITE = 0x2
    $resultado = [AteneaBarra.Nativo]::SHGetPropertyStoreFromParsingName(
        $Ruta, [IntPtr]::Zero, [uint32]2, [ref]$iid, [ref]$store)
    if ($resultado -ne 0 -or $null -eq $store) { return $null }
    return $store
}

function Get-AteneaStoreDeVentana {
    param([IntPtr]$Handle)
    if ($Handle -eq [IntPtr]::Zero) { return $null }
    Initialize-AteneaBarra
    $iid = [AteneaBarra.Nativo]::IID_IPropertyStore
    $store = $null
    $resultado = [AteneaBarra.Nativo]::SHGetPropertyStoreForWindow(
        $Handle, [ref]$iid, [ref]$store)
    if ($resultado -ne 0 -or $null -eq $store) { return $null }
    return $store
}

function Set-AteneaAumidEnAtajo {
    param([string]$Ruta)
    $store = Get-AteneaStoreDeAtajo -Ruta $Ruta
    if ($null -eq $store) { return $false }
    try {
        [AteneaBarra.Nativo]::Escribir($store, $script:AteneaAumid)
        return $true
    } catch {
        return $false
    } finally {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($store)
    }
}

function Set-AteneaAumidEnVentana {
    param([IntPtr]$Handle)
    $store = Get-AteneaStoreDeVentana -Handle $Handle
    if ($null -eq $store) { return $false }
    try {
        [AteneaBarra.Nativo]::Escribir($store, $script:AteneaAumid)
        # Avisar a Explorer de que cambio la asociacion para que reagrupe
        # la ventana con el boton fijado en la barra de tareas.
        [AteneaBarra.Nativo]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
        return $true
    } catch {
        return $false
    } finally {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($store)
    }
}

function Set-AteneaAumidEnFijados {
    $carpeta = Join-Path $env:APPDATA "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
    if (-not (Test-Path $carpeta)) { return 0 }
    $cantidad = 0
    foreach ($archivo in Get-ChildItem -Path $carpeta -Filter "Atenea*.lnk" -File) {
        if (Set-AteneaAumidEnAtajo -Ruta $archivo.FullName) { $cantidad++ }
    }
    return $cantidad
}

function Get-AteneaAumidDeAtajo {
    param([string]$Ruta)
    $store = Get-AteneaStoreDeAtajo -Ruta $Ruta
    if ($null -eq $store) { return "" }
    try { return [AteneaBarra.Nativo]::Leer($store) }
    catch { return "" }
    finally { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($store) }
}

function Get-AteneaAumidDeVentana {
    param([IntPtr]$Handle)
    $store = Get-AteneaStoreDeVentana -Handle $Handle
    if ($null -eq $store) { return "" }
    try { return [AteneaBarra.Nativo]::Leer($store) }
    catch { return "" }
    finally { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($store) }
}
