/* Mapa base de AgroAsesor: Google Maps (Maps JavaScript API) debajo de las herramientas de dibujo.
 *
 * - Con GOOGLE_MAPS_API_KEY configurada, el fondo del mapa (normal y satélite) es Google Maps real.
 *   Leaflet sigue encima solo para dibujar, editar vértices y mostrar predios y potreros (GeoJSON);
 *   no se usa la Drawing Library de Google (retirada).
 * - Sin clave, o si Google rechaza la clave (restricciones, API no habilitada, facturación), se avisa en
 *   pantalla con el motivo y se usa el mapa de respaldo (OpenStreetMap / Esri) para poder seguir trabajando.
 *
 * Uso:  const base = AgroBasemap.create(map, config, { onNotice, onTileError, onTileLoad });  base.select('satellite');
 */
(() => {
  'use strict';
  const ESRI_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
  const ESRI_ATTRIBUTION = '&copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community';
  const MAX_ZOOM = 19;
  const LOAD_TIMEOUT_MS = 15000;
  // Si Google tarda más que esto, el mapa de respaldo se muestra mientras tanto (el fondo no queda vacío); cuando
  // Google llega, lo reemplaza. Solo después de LOAD_TIMEOUT_MS se avisa que Google no respondió.
  const PROVISIONAL_AFTER_MS = 2500;
  const GOOGLE_TYPES = { normal: 'roadmap', satellite: 'hybrid' };
  const authListeners = new Set();
  let authFailed = false;
  let loader = null;

  // Google llama a esta función global cuando la clave no es válida para esta página.
  const previousAuthFailure = window.gm_authFailure;
  window.gm_authFailure = () => {
    authFailed = true;
    authListeners.forEach((listener) => listener());
    if (typeof previousAuthFailure === 'function') previousAuthFailure();
  };

  function loadGoogle(key) {
    if (window.google && window.google.maps && window.google.maps.Map) return Promise.resolve(window.google.maps);
    if (loader) return loader;
    loader = new Promise((resolve, reject) => {
      const callbackName = '__agroGoogleMapsReady';
      const timer = window.setTimeout(() => reject(new Error('timeout')), LOAD_TIMEOUT_MS);
      window[callbackName] = () => {
        window.clearTimeout(timer);
        resolve(window.google.maps);
      };
      const script = document.createElement('script');
      script.src =
        'https://maps.googleapis.com/maps/api/js?key=' +
        encodeURIComponent(key) +
        '&v=weekly&loading=async&language=es&region=CL&callback=' +
        callbackName;
      script.async = true;
      script.onerror = () => {
        window.clearTimeout(timer);
        reject(new Error('network'));
      };
      document.head.appendChild(script);
    });
    return loader;
  }

  // Opciones del mapa de dibujo (Leaflet).
  // Zoom animado (0,25 s): el fondo de Google se escala junto con los polígonos mientras Google pinta el nivel nuevo.
  const MAP_OPTIONS = { zoomControl: true, zoomAnimation: true, scrollWheelZoom: false, zoomSnap: 1, zoomDelta: 1 };
  const GESTURES = ['dragging', 'touchZoom', 'doubleClickZoom', 'boxZoom', 'keyboard'];
  const WHEEL_STEP_DELTA = 50; // desplazamiento de rueda (px) que equivale a un nivel
  const WHEEL_MAX_QUEUE = 3; // niveles que se acumulan mientras termina la animación anterior

  // Rueda: cada «clic» de la rueda es un nivel de zoom, centrado en el puntero. Si llegan más clics mientras dura la
  // animación (0,25 s), se acumulan y se aplican seguidos: ningún giro de la rueda se pierde.
  function enableFastWheel(map, isGoogleNative) {
    const container = map.getContainer();
    let pending = 0;
    let queued = 0;
    let anchor = null;

    function step() {
      if (!queued || map._animatingZoom) return;
      const direction = queued > 0 ? 1 : -1;
      queued -= direction;
      const target = map.getZoom() + direction;
      if (target < map.getMinZoom() || target > map.getMaxZoom()) {
        queued = 0;
        return;
      }
      map.setZoomAround(anchor, target);
    }

    L.DomEvent.on(container, 'wheel', (event) => {
      if (isGoogleNative()) return; // zoom propio de Google (suave, como en Google Maps)
      L.DomEvent.preventDefault(event); // la rueda sobre el mapa hace zoom, no desplaza la página
      pending += L.DomEvent.getWheelDelta(event);
      if (Math.abs(pending) < WHEEL_STEP_DELTA) return;
      const direction = pending > 0 ? 1 : -1;
      pending = 0;
      anchor = map.mouseEventToContainerPoint(event);
      queued = Math.max(-WHEEL_MAX_QUEUE, Math.min(WHEEL_MAX_QUEUE, queued + direction));
      step();
    });
    map.on('zoomend', () => window.setTimeout(step, 0));
  }

  // ---------- Modo «nativo» (mapas solo de consulta) ----------
  // Google maneja los gestos y el zoom como en Google Maps, y dibuja él mismo cada polígono de Leaflet (un espejo):
  // así el terreno y los potreros nunca se separan. Leaflet sigue siendo el modelo (capas, estilos, clics), oculto.
  function anillos(latlngs, salida) {
    if (!Array.isArray(latlngs) || !latlngs.length) return salida;
    if (latlngs[0] instanceof L.LatLng) salida.push(latlngs.map((p) => ({ lat: p.lat, lng: p.lng })));
    else latlngs.forEach((item) => anillos(item, salida));
    return salida;
  }

  function espejo(maps, gmap, map) {
    const pares = new Map();
    let orden = 10;

    function estilo(layer) {
      const o = layer.options || {};
      return {
        strokeColor: o.color || '#3388ff',
        strokeOpacity: o.dashArray ? 0 : o.stroke === false ? 0 : (o.opacity ?? 1),
        strokeWeight: o.weight ?? 3,
        fillColor: o.fillColor || o.color || '#3388ff',
        fillOpacity: o.fill === false ? 0 : (o.fillOpacity ?? 0.2),
        clickable: o.interactive !== false,
      };
    }

    function trazoPunteado(layer, paths) {
      const o = layer.options || {};
      if (!o.dashArray || o.stroke === false) return [];
      const icono = { path: 'M 0,-1 0,1', strokeColor: o.color || '#3388ff', strokeOpacity: o.opacity ?? 1, scale: o.weight ?? 2 };
      return paths.map(
        (path) =>
          new maps.Polyline({
            map: gmap,
            path: path.concat([path[0]]),
            strokeOpacity: 0,
            clickable: false,
            zIndex: orden,
            icons: [{ icon: icono, offset: '0', repeat: (o.weight ?? 2) * 5 + 'px' }],
          }),
      );
    }

    function dibujar(layer) {
      (pares.get(layer) || []).forEach((item) => item.setMap(null));
      let objetos = [];
      if (layer instanceof L.CircleMarker) {
        const o = layer.options || {};
        const c = layer.getLatLng();
        objetos = [
          new maps.Marker({
            map: gmap,
            position: { lat: c.lat, lng: c.lng },
            clickable: o.interactive !== false,
            zIndex: orden,
            icon: {
              path: maps.SymbolPath.CIRCLE,
              scale: o.radius ?? 8,
              strokeColor: o.color || '#3388ff',
              strokeWeight: o.weight ?? 2,
              fillColor: o.fillColor || o.color || '#3388ff',
              fillOpacity: o.fillOpacity ?? 0.6,
            },
          }),
        ];
      } else if (layer instanceof L.Polygon) {
        const paths = anillos(layer.getLatLngs(), []);
        if (!paths.length) return;
        objetos = [new maps.Polygon(Object.assign({ map: gmap, paths, zIndex: orden }, estilo(layer)))].concat(
          trazoPunteado(layer, paths),
        );
      } else if (layer instanceof L.Polyline) {
        const o = layer.options || {};
        objetos = anillos(layer.getLatLngs(), []).map(
          (path) =>
            new maps.Polyline({
              map: gmap,
              path,
              strokeColor: o.color || '#3388ff',
              strokeOpacity: o.opacity ?? 1,
              strokeWeight: o.weight ?? 3,
              clickable: false,
              zIndex: orden,
            }),
        );
      } else {
        return;
      }
      objetos.forEach((objeto) => {
        if (!objeto.get || objeto.get('clickable') === false) return;
        objeto.addListener('click', (event) => {
          const latlng = L.latLng(event.latLng.lat(), event.latLng.lng());
          layer.fire('click', { latlng, originalEvent: event.domEvent }, true);
        });
      });
      pares.set(layer, objetos);
    }

    function agregar(layer) {
      if (!(layer instanceof L.Path) || pares.has(layer)) return;
      ['setStyle', 'setLatLngs', 'setLatLng', 'setRadius', 'redraw'].forEach((nombre) => {
        const original = layer[nombre];
        if (typeof original !== 'function') return;
        layer[nombre] = function () {
          const resultado = original.apply(this, arguments);
          if (pares.has(layer)) dibujar(layer);
          return resultado;
        };
      });
      const alFrente = layer.bringToFront;
      layer.bringToFront = function () {
        orden += 1;
        if (pares.has(layer)) dibujar(layer);
        return alFrente.apply(this, arguments);
      };
      dibujar(layer);
    }

    map.eachLayer(agregar);
    map.on('layeradd', (event) => agregar(event.layer));
    map.on('layerremove', (event) => {
      (pares.get(event.layer) || []).forEach((item) => item.setMap(null));
      pares.delete(event.layer);
    });
  }

  let estilosListos = false;
  function estilosNativos() {
    if (estilosListos) return;
    estilosListos = true;
    const css = document.createElement('style');
    css.textContent =
      '.leaflet-container.has-google-nativo .leaflet-overlay-pane{visibility:hidden}' +
      '.leaflet-container.is-google-moving .leaflet-marker-pane,' +
      '.leaflet-container.is-google-moving .leaflet-shadow-pane,' +
      '.leaflet-container.is-google-moving .leaflet-tooltip-pane{opacity:0}';
    document.head.appendChild(css);
  }

  function create(map, config, options) {
    const opts = options || {};
    enableFastWheel(map, () => state.engine === 'google' && Boolean(opts.nativo));
    const notice = (message, kind) => {
      if (opts.onNotice) opts.onNotice(message, kind || 'info');
      // Aviso visible sobre el mapa (no se oculta el problema detrás del mapa de respaldo).
      const container = map.getContainer();
      let box = container.querySelector('.map-base-notice');
      if (!box) {
        box = document.createElement('p');
        box.className = 'map-base-notice';
        box.setAttribute('role', 'status');
        container.appendChild(box);
      }
      box.dataset.kind = kind || 'info';
      box.textContent = message;
    };
    const state = {
      view: 'normal',
      engine: 'pending',
      provisional: false, // mapa de respaldo mostrado solo mientras Google termina de cargar
      gmap: null,
      holder: null,
      zoomControl: map.zoomControl,
    };
    const tiles = {
      normal: L.tileLayer(config.tile_url, { attribution: config.attribution, maxZoom: MAX_ZOOM, crossOrigin: true }),
      satellite: L.tileLayer(ESRI_URL, { attribution: ESRI_ATTRIBUTION, maxZoom: MAX_ZOOM, crossOrigin: true }),
    };
    Object.keys(tiles).forEach((view) => {
      tiles[view].on('tileerror', () => {
        if (state.engine === 'tiles' && state.view === view && opts.onTileError) opts.onTileError();
      });
      tiles[view].on('tileload', () => {
        if (state.engine === 'tiles' && state.view === view && opts.onTileLoad) opts.onTileLoad();
      });
    });
    map.setMaxZoom(MAX_ZOOM);

    function apply() {
      if (state.engine === 'google') {
        state.gmap.setMapTypeId(GOOGLE_TYPES[state.view]);
        return;
      }
      if (state.engine !== 'tiles') return;
      Object.keys(tiles).forEach((view) => {
        if (view !== state.view && map.hasLayer(tiles[view])) map.removeLayer(tiles[view]);
      });
      if (!map.hasLayer(tiles[state.view])) tiles[state.view].addTo(map);
    }

    function useTiles(provisional) {
      if (state.holder) state.holder.remove();
      state.holder = null;
      state.gmap = null;
      state.engine = 'tiles';
      state.provisional = Boolean(provisional);
      map.off('moveend zoomend viewreset resize', syncGoogle);
      map.off('zoomanim', animateGoogle);
      map.getContainer().classList.remove('has-google-base', 'has-google-nativo', 'is-google-moving');
      // Leaflet vuelve a manejar los gestos y muestra sus botones + y −.
      GESTURES.forEach((name) => map[name] && map[name].enable());
      map.options.zoomSnap = MAP_OPTIONS.zoomSnap;
      if (state.zoomControl && !state.zoomControl._map) state.zoomControl.addTo(map);
      if (map.attributionControl && !map.attributionControl._map) map.attributionControl.addTo(map);
      apply();
    }

    // Google va DENTRO de un panel de Leaflet: al arrastrar, el panel se desplaza entero y el fondo y los polígonos se
    // mueven juntos (nunca se desalinean). Al soltar o terminar el zoom, Google se recoloca en la vista nueva.
    // El fondo tiene un margen de 1/4 por lado (no el doble: menos imágenes que descargar en cada zoom).
    const MARGEN = 0.25;
    function syncGoogle() {
      if (!state.gmap || !state.holder) return;
      const size = map.getSize();
      if (!size.x || !size.y) return;
      const desde = L.point(-size.x * MARGEN, -size.y * MARGEN);
      const hasta = L.point(size.x * (1 + MARGEN), size.y * (1 + MARGEN));
      state.holder.style.width = hasta.x - desde.x + 'px';
      state.holder.style.height = hasta.y - desde.y + 'px';
      L.DomUtil.setPosition(state.holder, map.containerPointToLayerPoint(desde));
      state.bounds = L.latLngBounds(map.containerPointToLatLng(desde), map.containerPointToLatLng(hasta));
      try {
        const center = map.getCenter();
        state.gmap.moveCamera({ center: { lat: center.lat, lng: center.lng }, zoom: map.getZoom() });
      } catch (error) {
        /* el mapa todavía no tiene vista (se ajusta al cargar la geometría) */
      }
    }

    // Durante la animación de zoom el fondo actual se escala igual que los polígonos (como una imagen de Leaflet):
    // la respuesta es inmediata y, al terminar, Google pinta el nivel nuevo encima.
    function animateGoogle(event) {
      if (!state.holder || !state.bounds) return;
      const scale = map.getZoomScale(event.zoom);
      const offset = map._latLngBoundsToNewLayerBounds(state.bounds, event.zoom, event.center).min;
      L.DomUtil.setTransform(state.holder, offset, scale);
    }

    function useGoogle(maps) {
      if (opts.nativo) return useGoogleNativo(maps);
      // Si el respaldo provisional estaba a la vista, sus teselas se retiran: desde aquí el fondo es Google.
      Object.keys(tiles).forEach((view) => {
        if (map.hasLayer(tiles[view])) map.removeLayer(tiles[view]);
      });
      state.provisional = false;
      const pane = map.getPane('agroGoogle') || map.createPane('agroGoogle');
      pane.style.zIndex = 150; // bajo las teselas (200) y los polígonos (400)
      pane.style.pointerEvents = 'none';
      const holder = document.createElement('div');
      holder.className = 'agro-google-base leaflet-zoom-animated';
      holder.style.position = 'absolute';
      pane.appendChild(holder);
      state.holder = holder;
      const mapOptions = {
        center: { lat: -33.6866, lng: -71.2167 },
        zoom: 12,
        mapTypeId: GOOGLE_TYPES[state.view],
        // Google solo pinta el fondo: los gestos, los botones + y − y los toques los maneja Leaflet.
        disableDefaultUI: true,
        gestureHandling: 'none',
        keyboardShortcuts: false,
        clickableIcons: false,
        maxZoom: MAX_ZOOM,
      };
      if (config.google_map_id) mapOptions.mapId = config.google_map_id; // opcional: mapa vectorial
      state.gmap = new maps.Map(holder, mapOptions);
      state.engine = 'google';
      map.getContainer().classList.add('has-google-base');
      if (map.attributionControl) map.attributionControl.remove(); // la atribución la muestra Google
      map.on('moveend zoomend viewreset resize', syncGoogle);
      map.on('zoomanim', animateGoogle);
      syncGoogle();
      apply();
    }

    // Mapas solo de consulta: Google manda (gestos, zoom suave y botones + y − de Google) y dibuja los polígonos.
    // Leaflet se ajusta a la vista de Google cuando el mapa se detiene; sus etiquetas se ocultan mientras se mueve.
    function useGoogleNativo(maps) {
      const container = map.getContainer();
      Object.keys(tiles).forEach((view) => {
        if (map.hasLayer(tiles[view])) map.removeLayer(tiles[view]);
      });
      state.provisional = false;
      const holder = document.createElement('div');
      holder.className = 'agro-google-base';
      holder.style.cssText = 'position:absolute;inset:0;z-index:0';
      container.insertBefore(holder, container.firstChild);
      state.holder = holder;
      let start = { center: { lat: -33.6866, lng: -71.2167 }, zoom: 12 };
      try {
        const center = map.getCenter();
        start = { center: { lat: center.lat, lng: center.lng }, zoom: map.getZoom() };
      } catch (error) {
        /* sin vista todavía */
      }
      const mapOptions = {
        center: start.center,
        zoom: start.zoom,
        mapTypeId: GOOGLE_TYPES[state.view],
        disableDefaultUI: true,
        zoomControl: true,
        gestureHandling: 'greedy',
        clickableIcons: false,
        // Mapa chico (calculadoras): sin el enlace «Combinaciones de teclas». Los créditos, «Términos» y
        // «Notificar un problema» los exige Google y se mantienen.
        keyboardShortcuts: !opts.compacto,
        maxZoom: MAX_ZOOM,
      };
      if (config.google_map_id) mapOptions.mapId = config.google_map_id;
      const gmap = new maps.Map(holder, mapOptions);
      state.gmap = gmap;
      state.engine = 'google';
      container.classList.add('has-google-base', 'has-google-nativo');
      GESTURES.forEach((name) => map[name] && map[name].disable());
      map.options.zoomSnap = 0;
      if (state.zoomControl) state.zoomControl.remove();
      if (map.attributionControl) map.attributionControl.remove();

      let siguiendo = false;
      function seguir() {
        const center = gmap.getCenter();
        const zoom = gmap.getZoom();
        container.classList.remove('is-google-moving');
        if (!center || !Number.isFinite(zoom)) return;
        siguiendo = true;
        try {
          map.setView([center.lat(), center.lng()], zoom, { animate: false });
        } finally {
          siguiendo = false;
        }
      }
      // Leaflet → Google: solo cuando el programa mueve el mapa (encuadrar un predio, elegir un potrero).
      function empujar() {
        if (siguiendo) return;
        try {
          const center = map.getCenter();
          gmap.moveCamera({ center: { lat: center.lat, lng: center.lng }, zoom: map.getZoom() });
        } catch (error) {
          /* sin vista todavía */
        }
      }
      gmap.addListener('idle', seguir);
      gmap.addListener('bounds_changed', () => container.classList.add('is-google-moving'));
      map.on('moveend zoomend viewreset', empujar);
      empujar();
      estilosNativos();
      espejo(maps, gmap, map);
      apply();
    }

    function googleRejected() {
      if (state.engine === 'tiles' && !state.provisional) return;
      useTiles();
      notice(
        'Google Maps rechazó la clave de API. Revisa en Google Cloud que «Maps JavaScript API» esté habilitada, ' +
          'que la facturación esté activa y que la clave permita este sitio (' +
          window.location.origin +
          '). Mientras tanto se muestra el mapa de respaldo (OpenStreetMap).',
        'error',
      );
    }

    if (!config.google_maps_key) {
      useTiles();
      if (config.debug) {
        notice(
          'Google Maps no está configurado: falta GOOGLE_MAPS_API_KEY en el archivo .env. ' +
            'Se muestra el mapa de respaldo (OpenStreetMap).',
          'warning',
        );
      }
    } else if (authFailed) {
      googleRejected();
    } else {
      authListeners.add(googleRejected);
      const provisionalTimer = window.setTimeout(() => {
        if (state.engine === 'pending') useTiles(true);
      }, PROVISIONAL_AFTER_MS);
      loadGoogle(config.google_maps_key)
        .then((maps) => {
          window.clearTimeout(provisionalTimer);
          if (authFailed) return;
          useGoogle(maps);
        })
        .catch((error) => {
          window.clearTimeout(provisionalTimer);
          useTiles();
          notice(
            (error && error.message === 'timeout'
              ? 'Google Maps tardó demasiado en responder.'
              : 'No se pudo descargar Google Maps (revisa la conexión a internet).') +
              ' Se muestra el mapa de respaldo (OpenStreetMap).',
            'error',
          );
        });
    }

    return {
      select(view) {
        state.view = view === 'satellite' ? 'satellite' : 'normal';
        apply();
      },
      get view() {
        return state.view;
      },
      get engine() {
        return state.engine;
      },
    };
  }

  // Google Maps empieza a descargarse apenas se lee este archivo (en paralelo con el resto de la página), no cuando el
  // mapa termina de prepararse: el fondo real aparece antes y casi nunca hace falta el mapa de respaldo provisional.
  try {
    const nodo = document.getElementById('maps-config');
    const clave = nodo && JSON.parse(nodo.textContent).google_maps_key;
    if (clave) loadGoogle(clave).catch(() => {});
  } catch (error) {
    /* sin configuración en esta página */
  }

  window.AgroBasemap = { create, MAP_OPTIONS };
})();
