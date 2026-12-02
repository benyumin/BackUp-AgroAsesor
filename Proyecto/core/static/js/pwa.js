// Aplicación instalable (PWA): registra el service worker (ver core/pwa.py).
// Las versiones nuevas se aplican solas al abrir la siguiente página, sin avisos.
(function () {
  const urlServiceWorker = document.currentScript?.dataset.sw;
  if (!('serviceWorker' in navigator) || !urlServiceWorker) return;
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(urlServiceWorker, { scope: '/' }).catch(() => {
      // Sin service worker la página sigue funcionando igual, solo que no se puede instalar.
    });
  });
})();
