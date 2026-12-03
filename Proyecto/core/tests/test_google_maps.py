"""Google Maps JavaScript API como mapa base de predios y potreros.

La clave se lee de variables de entorno y llega a la página solo dentro de la configuración del mapa. Las
herramientas de dibujo siguen siendo las propias (no la Drawing Library de Google, retirada).
"""

import json
import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from core.models import Predio

CORE = Path(__file__).resolve().parent.parent
RAIZ = CORE.parent
GEOJSON = {
    'type': 'Polygon',
    'coordinates': [[[-71.22, -33.69], [-71.21, -33.69], [-71.21, -33.68], [-71.22, -33.68], [-71.22, -33.69]]],
}


def fuente(*partes):
    return (CORE / 'static').joinpath(*partes).read_text(encoding='utf-8').replace('\r\n', '\n')


def config_del_mapa(response):
    bloque = re.search(r'<script id="maps-config" type="application/json">(.*?)</script>', response.content.decode(), re.S)
    return json.loads(bloque.group(1))


class GoogleMapsConfigTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('ana', email='ana@example.com', password='Campo-Seguro-2026!')
        self.predio = Predio.objects.create(
            propietario=self.user, nombre='Campo', ubicacion='Melipilla', superficie_ha=5, geojson=GEOJSON
        )
        self.client.force_login(self.user)
        self.paginas = ('/predios/', '/predios/nuevo/', f'/predios/{self.predio.pk}/', f'/predios/{self.predio.pk}/editar/')

    @override_settings(GOOGLE_MAPS_API_KEY='clave-de-prueba-123')
    def test_la_clave_llega_a_las_pantallas_de_predios_dentro_de_la_configuracion(self):
        for url in self.paginas:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual(config_del_mapa(r)['google_maps_key'], 'clave-de-prueba-123', url)
            self.assertContains(r, 'js/agro-basemap.js', msg_prefix=url)
            html = r.content.decode()
            self.assertLess(html.index('leaflet.js'), html.index('js/agro-basemap.js'), url)
            self.assertEqual(html.count('clave-de-prueba-123'), 1, url)  # solo en la configuración del mapa

    @override_settings(GOOGLE_MAPS_API_KEY='clave-de-prueba-123')
    def test_con_clave_las_pantallas_del_mapa_abren_antes_la_conexion_con_google(self):
        for url in self.paginas:
            self.assertContains(self.client.get(url), '<link rel="preconnect" href="https://maps.googleapis.com">', msg_prefix=url)
        for url in ('/', '/calendario/'):
            self.assertNotContains(self.client.get(url), 'maps.googleapis.com', msg_prefix=url)

    @override_settings(GOOGLE_MAPS_API_KEY='')
    def test_sin_clave_no_se_abre_conexion_con_google(self):
        self.assertNotContains(self.client.get('/predios/'), 'maps.googleapis.com')

    def test_listado_y_formularios_comparten_la_misma_version_de_los_scripts_del_mapa(self):
        # Una sola URL por archivo: el navegador lo descarga una vez y lo reutiliza al pasar del listado al formulario.
        versiones = set()
        for url in ('/predios/', '/predios/nuevo/', f'/predios/{self.predio.pk}/editar/'):
            html = self.client.get(url).content.decode()
            versiones.add(tuple(re.findall(r'js/(?:agro-basemap|predios-map)\.js\?v=\d+', html)))
        self.assertEqual(len(versiones), 1, versiones)

    @override_settings(GOOGLE_MAPS_API_KEY='')
    def test_sin_clave_la_configuracion_queda_vacia_y_conserva_el_mapa_de_respaldo(self):
        config = config_del_mapa(self.client.get('/predios/'))
        self.assertEqual(config['google_maps_key'], '')
        self.assertTrue(config['tile_url'].startswith('https://'))

    @override_settings(GOOGLE_MAPS_API_KEY='clave-de-prueba-123')
    def test_la_clave_no_aparece_en_otros_modulos(self):
        # La calculadora (/decisiones/) también la usa: muestra el mapa del potrero en «Resultado».
        for url in ('/', '/calendario/', '/productos/'):
            self.assertNotContains(self.client.get(url), 'clave-de-prueba-123', msg_prefix=url)

    def test_la_clave_no_esta_escrita_en_el_codigo_ni_en_el_ejemplo_de_entorno(self):
        settings_src = (RAIZ / 'AgroAsesor' / 'settings.py').read_text(encoding='utf-8')
        self.assertIn("os.getenv('GOOGLE_MAPS_API_KEY') or os.getenv('VITE_GOOGLE_MAPS_API_KEY')", settings_src)
        self.assertRegex((RAIZ / '.env.example').read_text(encoding='utf-8'), r'(?m)^GOOGLE_MAPS_API_KEY=$')
        self.assertIn('GOOGLE_MAPS_API_KEY: ${GOOGLE_MAPS_API_KEY:-', (RAIZ / 'docker-compose.yml').read_text(encoding='utf-8'))
        for archivo in (('js', 'agro-basemap.js'), ('js', 'predios-map.js'), ('js', 'predio-detail.js')):
            self.assertNotRegex(fuente(*archivo), r'AIza[0-9A-Za-z_\-]{20,}')  # formato de las claves de Google


class GoogleMapsScriptTests(TestCase):
    def test_usa_maps_javascript_api_sin_la_drawing_library(self):
        js = fuente('js', 'agro-basemap.js')
        self.assertIn('https://maps.googleapis.com/maps/api/js?key=', js)
        self.assertIn('encodeURIComponent(key)', js)
        self.assertIn('loading=async', js)
        self.assertIn("{ normal: 'roadmap', satellite: 'hybrid' }", js)
        for origen in (js, fuente('js', 'predios-map.js'), fuente('js', 'predio-detail.js')):
            self.assertNotIn('libraries=drawing', origen)
            self.assertNotIn('DrawingManager', origen)

    def test_los_errores_de_google_se_avisan_y_no_se_ocultan(self):
        js = fuente('js', 'agro-basemap.js')
        self.assertIn('window.gm_authFailure', js)
        self.assertIn('Google Maps rechazó la clave de API', js)
        self.assertIn('falta GOOGLE_MAPS_API_KEY', js)
        self.assertIn("box.className = 'map-base-notice'", js)

    def test_el_respaldo_se_muestra_mientras_google_termina_de_cargar(self):
        js = fuente('js', 'agro-basemap.js')
        self.assertIn('const PROVISIONAL_AFTER_MS = 2500;', js)  # el fondo no queda vacío esperando a Google
        self.assertIn('const LOAD_TIMEOUT_MS = 15000;', js)  # el aviso de «Google tardó demasiado» no cambia
        self.assertIn("if (state.engine === 'pending') useTiles(true);", js)
        self.assertIn('window.clearTimeout(provisionalTimer);', js)
        # Cuando Google llega, retira las teselas del respaldo provisional; si rechaza la clave, el aviso igual aparece.
        self.assertIn('if (map.hasLayer(tiles[view])) map.removeLayer(tiles[view]);', js)
        self.assertIn("if (state.engine === 'tiles' && !state.provisional) return;", js)

    def test_las_pantallas_usan_el_mapa_base_comun(self):
        for archivo in ('predios-map.js', 'predio-detail.js'):
            js = fuente('js', archivo)
            self.assertIn('window.AgroBasemap.create(map, config', js)
            self.assertNotIn('arcgisonline', js)  # el respaldo vive solo en agro-basemap.js

    def test_modos_mover_y_dibujar_para_pantallas_tactiles(self):
        js = fuente('js', 'predios-map.js')
        self.assertIn("['Dibujar', 'draw']", js)
        self.assertIn("['Mover mapa', 'pan']", js)
        self.assertIn('if (panMode) return;', js)
        css = fuente('css', 'mapa-google.css')
        regla = re.search(r'\.map-draw-mode button \{(.*?)\}', css, re.S).group(1)
        self.assertIn('min-height: 48px;', regla)
        self.assertIn('@media (pointer: coarse)', css)

    def test_google_va_dentro_de_leaflet_y_se_mueve_junto_con_los_poligonos(self):
        js = fuente('js', 'agro-basemap.js')
        # Google solo pinta el fondo: sin gestos propios ni botones; los maneja Leaflet.
        self.assertIn("gestureHandling: 'none'", js)
        self.assertIn('disableDefaultUI: true,', js)
        # El fondo vive en un panel de Leaflet bajo los polígonos: al arrastrar se mueven juntos.
        self.assertIn("map.createPane('agroGoogle')", js)
        self.assertIn('pane.style.zIndex = 150;', js)
        self.assertIn("map.on('moveend zoomend viewreset resize', syncGoogle);", js)
        self.assertIn('state.gmap.moveCamera({ center: { lat: center.lat, lng: center.lng }, zoom: map.getZoom() });', js)
        for viejo in ('followGoogle', 'fromGoogle', 'agroGoogleMaster'):
            self.assertNotIn(viejo, js)
        self.assertNotIn('agroGoogleMaster', fuente('js', 'predios-map.js'))

    def test_mapas_de_consulta_usan_el_zoom_de_google_y_google_dibuja_los_poligonos(self):
        js = fuente('js', 'agro-basemap.js')
        self.assertIn('if (opts.nativo) return useGoogleNativo(maps);', js)
        self.assertIn("gestureHandling: 'greedy',", js)  # gestos y zoom suave de Google Maps
        self.assertIn('new maps.Polygon(', js)  # el polígono lo pinta Google: no se separa del terreno
        self.assertIn("gmap.addListener('idle', seguir);", js)
        self.assertIn('nativo: !form,', fuente('js', 'predios-map.js'))  # los formularios de dibujo siguen con Leaflet
        self.assertIn('nativo: true,', fuente('js', 'predio-detail.js'))
        self.assertIn('{ nativo: true, compacto: true }', fuente('js', 'calc-mapa.js'))
        self.assertIn('keyboardShortcuts: !opts.compacto,', js)
        for archivo in ('predios-map.js', 'predio-detail.js'):
            self.assertIn('window.AgroBasemap.MAP_OPTIONS', fuente('js', archivo))



