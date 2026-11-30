// Aplicación instalable (PWA): registra el service worker y muestra el aviso de versión nueva. Ver core/pwa.py.
// Ya no se ofrece instalar desde la página (sin botón en el menú de perfil ni aviso inferior en el celular):
// la app se sigue pudiendo instalar desde el menú del navegador.
// No guarda datos de la cuenta.
(function () {
  const script = document.currentScript;
  const urlServiceWorker = script?.dataset.sw;

  const instalada = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
  const esIphone = /iphone|ipad|ipod/i.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  let eventoInstalar = null;

  function crear(html) {
    const plantilla = document.createElement('template');
    plantilla.innerHTML = html.trim();
    return plantilla.content.firstElementChild;
  }

  function botonesInstalar() {
    return document.querySelectorAll('[data-pwa-install]');
  }

  function mostrarBotonesInstalar(visible) {
    botonesInstalar().forEach((boton) => {
      boton.hidden = !visible;
    });
  }

  // ── Hoja de pasos para iPhone: Safari no ofrece botón de instalar, se agrega desde «Compartir». ──
  let hoja = null;

  function abrirHojaIphone() {
    if (!hoja) {
      hoja = crear(`
        <div class="pwa-hoja-fondo" hidden>
          <div class="pwa-hoja" role="dialog" aria-modal="true" aria-labelledby="pwa-hoja-titulo">
            <h2 id="pwa-hoja-titulo">Instalar AgroAsesor</h2>
            <p>Agrégala a tu pantalla de inicio para abrirla como una aplicación.</p>
            <ol class="pwa-pasos">
              <li><span>Toca <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-label="Compartir"><path d="M12 3v12"/><path d="m8 7 4-4 4 4"/><path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/></svg> Compartir en la barra de Safari.</span></li>
              <li><span>Elige «Agregar a inicio».</span></li>
              <li><span>Toca «Agregar».</span></li>
            </ol>
            <button class="pwa-boton" type="button" data-pwa-cerrar-hoja>Entendido</button>
          </div>
        </div>`);
      document.body.appendChild(hoja);
      hoja.addEventListener('click', (evento) => {
        if (evento.target === hoja || evento.target.closest('[data-pwa-cerrar-hoja]')) cerrarHojaIphone();
      });
      document.addEventListener('keydown', (evento) => {
        if (evento.key === 'Escape' && hoja && !hoja.hidden) cerrarHojaIphone();
      });
    }
    hoja.hidden = false;
    hoja.querySelector('[data-pwa-cerrar-hoja]').focus();
  }

  function cerrarHojaIphone() {
    if (hoja) hoja.hidden = true;
  }

  async function instalar() {
    if (eventoInstalar) {
      eventoInstalar.prompt();
      await eventoInstalar.userChoice.catch(() => null);
      eventoInstalar = null;
      mostrarBotonesInstalar(false);
    } else if (esIphone) {
      abrirHojaIphone();
    }
  }

  // ── Aviso de versión nueva: el service worker nuevo toma el control y basta con recargar. ──
  function mostrarActualizacion() {
    if (document.querySelector('.pwa-actualizacion')) return;
    const panel = crear(`
      <div class="pwa-actualizacion" role="status">
        <div class="pwa-aviso-texto">
          <strong>Hay una versión nueva</strong>
          <span>Recarga para usar la última versión.</span>
        </div>
        <button class="pwa-boton" type="button">Actualizar</button>
      </div>`);
    panel.querySelector('button').addEventListener('click', () => window.location.reload());
    document.body.appendChild(panel);
  }

  botonesInstalar().forEach((boton) => boton.addEventListener('click', instalar));

  if (!instalada) {
    window.addEventListener('beforeinstallprompt', (evento) => {
      evento.preventDefault();
      eventoInstalar = evento;
      mostrarBotonesInstalar(true);
    });
    if (esIphone) {
      mostrarBotonesInstalar(true);
    }
  }

  window.addEventListener('appinstalled', () => {
    eventoInstalar = null;
    mostrarBotonesInstalar(false);
  });

  if ('serviceWorker' in navigator && urlServiceWorker) {
    const habiaControlador = Boolean(navigator.serviceWorker.controller);
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (habiaControlador) mostrarActualizacion();
    });
    window.addEventListener('load', () => {
      navigator.serviceWorker.register(urlServiceWorker, { scope: '/' }).catch(() => {
        // Sin service worker la página sigue funcionando igual, solo que no se puede instalar.
      });
    });
  }
})();
