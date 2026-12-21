export type AppPermissionKind = "microphone" | "camera" | "clipboard";

export interface PermissionRequestPayload {
  kind: AppPermissionKind;
  resolve: (allowed: boolean) => void;
}

const STORAGE_PREFIX = "atenea_perm_";

type Listener = (req: PermissionRequestPayload) => void;
let listener: Listener | null = null;

export function setPermissionListener(fn: Listener | null): void {
  listener = fn;
}

export function getSavedPermission(kind: AppPermissionKind): "granted" | "ask" {
  try {
    return localStorage.getItem(STORAGE_PREFIX + kind) === "granted"
      ? "granted"
      : "ask";
  } catch {
    return "ask";
  }
}

export function setSavedPermission(
  kind: AppPermissionKind,
  state: "granted" | "ask"
): void {
  try {
    if (state === "granted") {
      localStorage.setItem(STORAGE_PREFIX + kind, "granted");
    } else {
      localStorage.removeItem(STORAGE_PREFIX + kind);
    }
  } catch {
    // ignore storage error
  }
}

/**
 * Checks saved permission and, if needed, opens Atenea's own Spatial Glass permission modal.
 */
export function requestAppPermission(kind: AppPermissionKind): Promise<boolean> {
  if (getSavedPermission(kind) === "granted") {
    return Promise.resolve(true);
  }
  if (!listener) {
    return Promise.resolve(true);
  }
  return new Promise<boolean>((resolve) => {
    listener!({ kind, resolve });
  });
}
