/* Mapa real del potrero elegido en las calculadoras (Semillas, Insumos y ¿Me alcanza?).
 *
 * Usa el mismo mapa base que «Mis predios» (agro-basemap.js: Google Maps o el mapa de respaldo) con el selector
 * Normal / Satélite. Muestra el contorno del predio (punteado), los otros potreros (gris) y el potrero elegido
 * (verde; rojo si el cálculo supera un límite). Solo dibuja: no calcula ni guarda nada.
 */
(function () {
  'use strict';
  if (!window.L || !window.AgroBasemap) return;

  const leer = (id, vacio) => {
    try {
      return JSON.parse(document.getElementById(id).textContent);
    } catch (error) {
      return vacio;
    }
  };
  const datos = leer('agro-farms', { predios: [], plots: [] });
  const config = leer('maps-config', {});
  const VERDE = '#0b6b4b';
  const ROJO = '#c0392b';
  const activos = [];

  // [[lng, lat], ...] desde un GeoJSON (Feature o Polygon) o una lista de coordenadas → [[lat, lng], ...] para Leaflet.
  function anillo(valor) {
    let coords = valor;
    if (coords && coords.type === 'Feature') coords = coords.geometry;
    if (coords && coords.type === 'Polygon') coords = (coords.coordinates || [])[0];
    if (!Array.isArray(coords) || coords.length < 3) return null;
    return coords.map((punto) => [punto[1], punto[0]]);
  }

  function selectorDeVista(base) {
    const control = L.control({ position: 'topright' });
    control.onAdd = () => {
      const contenedor = L.DomUtil.create('div', 'leaflet-control map-view-switch');
      contenedor.setAttribute('role', 'group');
      contenedor.setAttribute('aria-label', 'Cambiar vista del mapa');
      const botones = new Map();
      const elegir = (vista) => {
        base.select(vista);
        botones.forEach((boton, clave) => {
          boton.classList.toggle('is-active', clave === vista);
          boton.setAttribute('aria-pressed', String(clave === vista));
        });
      };
      [
        ['Normal', 'normal'],
        ['Satélite', 'satellite'],
      ].forEach(([texto, vista]) => {
        const boton = L.DomUtil.create('button', '', contenedor);
        boton.type = 'button';
        boton.textContent = texto;
        boton.addEventListener('click', () => elegir(vista));
        botones.set(vista, boton);
      });
      L.DomEvent.disableClickPropagation(contenedor);
      elegir('satellite');
      return contenedor;
    };
    return control;
  }

  // box: contenedor del mapa · select: lista de potreros del formulario · hayError(): ¿el resultado excede un límite?
  function montar(box, select, hayError) {
    const lienzo = box && box.querySelector('.calc-mapa-lienzo');
    if (!lienzo || !select) return null;
    let mapa = null;
    let capas = null;
    let potreroActual = '';
    let enError = false;
    let ancho = 0;

    function dibujar() {
      const potrero = (datos.plots || []).find((item) => String(item.id) === select.value);
      const forma = potrero && anillo(potrero.geojson || potrero.coordinates);
      if (!forma) {
        box.hidden = true;
        potreroActual = '';
        return;
      }
      box.hidden = false;
      // Herramienta oculta (otra pestaña): se dibuja cuando se muestre.
      if (!lienzo.offsetWidth) {
        potreroActual = '';
        return;
      }
      const cambioTamano = lienzo.offsetWidth !== ancho;
      ancho = lienzo.offsetWidth;
      if (!mapa) {
        mapa = L.map(lienzo, window.AgroBasemap.MAP_OPTIONS);
        selectorDeVista(window.AgroBasemap.create(mapa, config, { nativo: true, compacto: true })).addTo(mapa);
        capas = L.layerGroup().addTo(mapa);
      }
      capas.clearLayers();
      const predio = (datos.predios || []).find((item) => String(item.id) === String(potrero.predio));
      const contorno = predio && anillo(predio.geojson);
      if (contorno) {
        L.polygon(contorno, { color: '#ffffff', weight: 2, dashArray: '6 5', fill: false, interactive: false }).addTo(capas);
      }
      (datos.plots || [])
        .filter((item) => String(item.predio) === String(potrero.predio) && String(item.id) !== String(potrero.id))
        .forEach((item) => {
          const otro = anillo(item.geojson || item.coordinates);
          if (otro) L.polygon(otro, { color: '#94a3b8', weight: 1, fillOpacity: 0.15, interactive: false }).addTo(capas);
        });
      const color = enError ? ROJO : VERDE;
      const capa = L.polygon(forma, { color, weight: 3, fillColor: color, fillOpacity: 0.3, interactive: false }).addTo(capas);
      mapa.invalidateSize();
      if (potreroActual !== select.value || cambioTamano) mapa.fitBounds(capa.getBounds(), { padding: [18, 18], maxZoom: 17 });
      potreroActual = select.value;
    }

    function revisar() {
      const error = Boolean(hayError());
      if (select.value !== potreroActual || error !== enError || (lienzo.offsetWidth && lienzo.offsetWidth !== ancho)) {
        enError = error;
        dibujar();
      }
    }
    dibujar();
    // El contenedor puede cambiar de alto (columna que crece con el formulario): Leaflet debe saberlo.
    if (window.ResizeObserver) new ResizeObserver(() => mapa && mapa.invalidateSize()).observe(lienzo);
    return { revisar, visible: () => !box.hidden };
  }

  // Semillas e Insumos (calc-panel.js avisa cada cambio con «calc:update»).
  const llevar = document.getElementById('tool-llevar');
  const mapaLlevar = montar(document.getElementById('calc-mapa'), document.getElementById('calc-plot'), () =>
    document.querySelector('#calc-result .calc-exceso'),
  );
  if (llevar && mapaLlevar) {
    llevar.addEventListener('calc:update', mapaLlevar.revisar);
    document.getElementById('calc-plot').addEventListener('change', mapaLlevar.revisar);
    // «Ver ubicación» llega plegado: el mapa se dibuja (o ajusta su tamaño) al abrirlo.
    const ubicacion = document.getElementById('calc-ubicacion');
    if (ubicacion) ubicacion.addEventListener('toggle', mapaLlevar.revisar);
    activos.push(mapaLlevar);
  }

  // ¿Me alcanza? (tool-flow.js): se revisa tras cada cambio del formulario.
  const cover = document.getElementById('cover-form');
  const mapaCover = cover && montar(document.getElementById('cover-mapa'), cover.querySelector('[data-role="plot"]'), () => false);
  if (mapaCover) {
    ['change', 'input', 'click'].forEach((tipo) =>
      cover.addEventListener(tipo, () => window.setTimeout(mapaCover.revisar, 0)),
    );
    // Al cambiar de herramienta el mapa estaba oculto: se recalcula su tamaño al mostrarse.
    document.addEventListener('click', () => window.setTimeout(mapaCover.revisar, 0));
  }

  window.AgroCalcMapa = { activo: () => activos.some((item) => item.visible()) };
})();
