/* Mapa real del potrero en la tarjeta «Resultado» de la calculadora de semillas e insumos.
 *
 * Usa el mismo mapa base que «Mis predios» (agro-basemap.js: Google Maps o el mapa de respaldo) con el selector
 * Normal / Satélite. Muestra el contorno del predio (punteado), los otros potreros (gris) y el potrero elegido
 * (verde; rojo si el cálculo supera un límite). Solo dibuja: no calcula ni guarda nada.
 */
(function () {
  'use strict';
  const root = document.getElementById('tool-llevar');
  const box = document.getElementById('calc-mapa');
  const lienzo = document.getElementById('calc-mapa-lienzo');
  const select = document.getElementById('calc-plot');
  if (!root || !box || !lienzo || !select || !window.L || !window.AgroBasemap) return;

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

  // [[lng, lat], ...] desde un GeoJSON (Feature o Polygon) o una lista de coordenadas → [[lat, lng], ...] para Leaflet.
  function anillo(valor) {
    let coords = valor;
    if (coords && coords.type === 'Feature') coords = coords.geometry;
    if (coords && coords.type === 'Polygon') coords = (coords.coordinates || [])[0];
    if (!Array.isArray(coords) || coords.length < 3) return null;
    return coords.map((punto) => [punto[1], punto[0]]);
  }

  let mapa = null;
  let capas = null;
  let potreroActual = '';
  let enError = false;

  function crearMapa() {
    mapa = L.map(lienzo, Object.assign({}, window.AgroBasemap.MAP_OPTIONS, { scrollWheelZoom: false }));
    const base = window.AgroBasemap.create(mapa, config, {});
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
    control.addTo(mapa);
    capas = L.layerGroup().addTo(mapa);
  }

  function dibujar() {
    const potrero = (datos.plots || []).find((item) => String(item.id) === select.value);
    const forma = potrero && anillo(potrero.geojson || potrero.coordinates);
    if (!forma) {
      box.hidden = true;
      potreroActual = '';
      return;
    }
    box.hidden = false;
    if (!mapa) crearMapa();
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
    if (potreroActual !== select.value) mapa.fitBounds(capa.getBounds(), { padding: [18, 18], maxZoom: 17 });
    potreroActual = select.value;
  }

  root.addEventListener('calc:update', () => {
    const error = Boolean(document.querySelector('#calc-result .calc-exceso'));
    if (select.value !== potreroActual || error !== enError) {
      enError = error;
      dibujar();
    }
  });
  select.addEventListener('change', dibujar);
  dibujar();

  window.AgroCalcMapa = { activo: () => !box.hidden };
})();
