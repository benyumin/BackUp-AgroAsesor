"""La página ya no es instalable. /service-worker.js queda solo para limpiar el service worker antiguo
de los navegadores que lo tenían: borra su caché y se da de baja solo."""

from django.http import HttpResponse
from django.views.decorators.http import require_safe

LIMPIEZA = """self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    for (const clave of await caches.keys()) await caches.delete(clave);
    await self.registration.unregister();
  })());
});
"""


@require_safe
def service_worker(request):
    respuesta = HttpResponse(LIMPIEZA, content_type='text/javascript; charset=utf-8')
    respuesta['Cache-Control'] = 'no-cache, max-age=0'
    return respuesta
