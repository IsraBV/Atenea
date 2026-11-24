/* Service worker del panel de Atenea: solo archivos estaticos del panel.
   Nunca intercepta /chat, /configuracion ni ninguna llamada con token. */
const CACHE = "atenea-panel-v28";
const ARCHIVOS = [
  "/panel",
  "/panel/manifest.webmanifest",
  "/panel/icon-192.png",
  "/panel/icon-512.png"
];

self.addEventListener("install", function (evento) {
  evento.waitUntil(
    caches.open(CACHE)
      .then(function (cache) { return cache.addAll(ARCHIVOS); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (evento) {
  evento.waitUntil(
    caches.keys()
      .then(function (claves) {
        return Promise.all(
          claves.filter(function (clave) { return clave !== CACHE; })
            .map(function (clave) { return caches.delete(clave); })
        );
      })
      .then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (evento) {
  var peticion = evento.request;
  var url = new URL(peticion.url);
  if (peticion.method !== "GET" ||
      url.origin !== self.location.origin ||
      url.pathname.indexOf("/panel") !== 0) {
    return;
  }
  evento.respondWith(
    fetch(peticion).then(function (respuesta) {
      if (respuesta.ok) {
        var copia = respuesta.clone();
        caches.open(CACHE).then(function (cache) { cache.put(peticion, copia); });
      }
      return respuesta;
    }).catch(function () {
      return caches.match(peticion).then(function (guardada) {
        return guardada || caches.match("/panel");
      });
    })
  );
});
