"""Registrar y editar potrero: datos y superficie a la izquierda; el mapa, protagonista, a la derecha.

Cambio solo de presentación: mismos campos, botones, ids y reglas, sin código nuevo. El <form> envuelve las dos
columnas para que el contorno dibujado, la superficie y «Guardar potrero» se sigan enviando juntos. El campo
«Superficie (ha)» es a la vez el resultado del dibujo (queda de solo lectura) y la superficie a mano si no se dibuja.
«Usar lo que queda» y las coordenadas siguen existiendo, plegadas en «Opciones avanzadas».
"""

import json
import re
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Cultivo, Potrero, Predio

User = get_user_model()
PASSWORD = 'Clave-segura-123'
CORE = Path(__file__).resolve().parent.parent
CSS = (CORE / 'static' / 'css' / 'predios.css').read_text(encoding='utf-8').replace('\r\n', '\n')
JS = (CORE / 'static' / 'js' / 'predios-map.js').read_text(encoding='utf-8').replace('\r\n', '\n')
BLOCK_START = 'Potrero: datos y superficie a la izquierda, mapa protagonista a la derecha'
NEXT_BLOCK = '/predios/ compacto (28-nov)'
INITIAL_HINT = 'Toca «Dibujar potrero» y marca sus esquinas dentro del límite del predio.'

# Todo lo que existía en la pantalla y debe seguir existiendo, con el mismo id.
# La variedad y las fechas de siembra y cosecha pasaron a la planificación de la temporada.
MOVED_TO_PLANNING = ('id_variedad', 'id_fecha_siembra', 'id_fecha_cosecha')
FIELD_IDS = (
    'id_nombre',
    'id_cultivo',
    'id_superficie_ha',
    'id_latitud',
    'id_longitud',
    'id_perimetro',
)
BUTTON_IDS = (
    'draw-perimeter',
    'undo-point',
    'finish-perimeter',
    'finish-line',
    'cancel-drawing',
    'toggle-edit',
    'clear-perimeter',
    'measure-line',
    'clear-measurement',
    'locate-me',
    'center-map',
)


def section(html, marker, until):
    start = html.index(marker)
    return html[start : html.index(until, start)]


class PotreroTwoColumnsBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('agricultor', email='a@example.com', password=PASSWORD)
        self.crop = Cultivo.objects.create(nombre='Zanahoria prueba')
        self.predio = Predio.objects.create(
            propietario=self.user, nombre='Mi campo', ubicacion='Melipilla', superficie_ha=10
        )
        self.potrero = Potrero.objects.create(predio=self.predio, nombre='Lote A', superficie_ha=2, cultivo=self.crop)
        self.client.force_login(self.user)
        self.new_url = f'/predios/{self.predio.pk}/potreros/nuevo/'
        self.edit_url = f'/predios/{self.predio.pk}/potreros/{self.potrero.pk}/editar/'

    def page(self, url=None):
        response = self.client.get(url or self.new_url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def data(self, **values):
        return {
            'nombre': 'Lote B',
            'cultivo': self.crop.pk,
            'variedad': 'Nantes',
            'superficie_ha': '1.5',
            'fecha_siembra': '2026-11-10',
            'fecha_cosecha': '2027-03-10',
            'latitud': '-33.6',
            'longitud': '-71.2',
            'perimetro': '[]',
            **values,
        }


class LayoutOrderTests(PotreroTwoColumnsBase):
    def test_data_then_map_then_surface_advanced_options_and_save(self):
        for url in (self.new_url, self.edit_url):
            with self.subTest(url=url):
                html = self.page(url)
                order = [
                    html.index(marker)
                    for marker in (
                        'id="id_nombre"',
                        'id="id_cultivo"',
                        'id="draw-perimeter"',
                        'id="farm-map"',
                        'id="id_superficie_ha"',
                        'Opciones avanzadas',
                        'data-fill-available',
                        'id="id_latitud"',
                        'id="id_longitud"',
                        'Guardar potrero',
                    )
                ]
                self.assertEqual(order, sorted(order))
                for gone in MOVED_TO_PLANNING + ('Agregar más detalles', '¿Qué vas a plantar?', '¿Dónde queda?'):
                    self.assertNotIn(gone, html)

    def test_each_element_lives_in_its_own_block(self):
        html = self.page(self.edit_url)
        plant = section(html, 'potrero-plant-card', 'potrero-where-card')
        where = section(html, 'potrero-where-card', 'potrero-footer')
        footer = section(html, 'potrero-footer', '</form>')
        for field in ('id_nombre', 'id_cultivo'):
            self.assertIn(f'id="{field}"', plant)
        for element_id in ('farm-map', 'map-status') + BUTTON_IDS:
            self.assertIn(f'id="{element_id}"', where)
        for element_id in ('id_superficie_ha', 'live-area', 'live-perimeter', 'id_latitud', 'id_longitud'):
            self.assertIn(f'id="{element_id}"', footer)
        self.assertIn('data-fill-available', footer)
        self.assertIn('Guardar potrero', footer)
        # El predio se nombra en una línea arriba de los datos, no en una tarjeta grande.
        self.assertIn('Predio <strong>Mi campo</strong>', plant)
        self.assertNotIn('Predio <strong>', where + footer)

    def test_big_new_potrero_card_and_repeated_headings_are_gone(self):
        html = self.page()
        for gone in ('potrero-identity', '>Potrero nuevo</strong>', '<h2>Información del potrero</h2>',
                     '<h2>Ubicación y superficie</h2>', 'Ubicación exacta (avanzado)',
                     'o escribe las hectáreas abajo', 'potrero-body'):
            self.assertNotIn(gone, html)

    def test_advanced_options_are_folded_by_default_and_open_with_their_errors(self):
        html = self.page()
        details = re.findall(r'<details class="more-details[^"]*"([^>]*)>', html)
        self.assertEqual(len(details), 1)  # solo «Opciones avanzadas», contraída
        self.assertFalse(any('open' in attrs for attrs in details))
        bad = self.client.post(self.new_url, self.data(latitud='999'))
        opened = re.findall(r'<details class="more-details[^"]*"[^>]*open[^>]*>', bad.content.decode())
        self.assertEqual(len(opened), 1)

    def test_shortcut_and_coordinates_live_inside_advanced_options_and_the_surface_stays_visible(self):
        html = self.page()
        advanced = section(html, 'class="more-details is-advanced"', '</details>')
        for inside in ('data-fill-available', 'Usar lo que queda (8,00 ha)', 'id="id_latitud"', 'id="id_longitud"'):
            self.assertIn(inside, advanced)
        self.assertNotIn('id="id_superficie_ha"', advanced)  # la superficie se ve siempre, fuera del pliegue
        outside = html.replace(advanced, '')
        for not_outside in ('data-fill-available', 'id="id_latitud"', 'id="id_longitud"'):
            self.assertNotIn(not_outside, outside)


class NothingNewTests(PotreroTwoColumnsBase):
    def test_same_elements_and_nothing_added(self):
        html = self.page()
        for element_id in FIELD_IDS + BUTTON_IDS + ('farm-map', 'map-status', 'live-perimeter', 'live-area',
                                                     'terrain-form'):
            self.assertEqual(html.count(f'id="{element_id}"'), 1, element_id)
        for added in ('<progress', 'role="progressbar"', 'step-indicator', 'summary-card', 'kpi', 'stat-card',
                      'Siguiente paso', 'Recomendación', 'Resumen de planificación'):
            self.assertNotIn(added, html)
        # Fuera del <form> solo quedan los formularios del marco general (buscador y salir): el de la página es uno solo.
        self.assertEqual(html.count('<form'), 3)
        form = section(html, 'id="terrain-form"', '</form>')
        self.assertEqual(form.count('<form'), 0)
        self.assertEqual(form.count('type="submit"'), 1)
        for element_id in MOVED_TO_PLANNING:
            self.assertNotIn(f'id="{element_id}"', html)

    def test_every_field_and_the_save_button_belong_to_the_same_form(self):
        html = self.page(self.edit_url)
        form = section(html, 'id="terrain-form"', '</form>')
        for element_id in FIELD_IDS + ('farm-map', 'draw-perimeter'):
            self.assertIn(f'id="{element_id}"', form)
        self.assertIn('type="submit"', form)
        self.assertIn('csrfmiddlewaretoken', form)

    def test_toolbar_buttons_never_submit_the_form(self):
        html = self.page()
        toolbar = section(html, 'role="toolbar"', 'id="farm-map"')
        for button in re.findall(r'<button[^>]*>', toolbar):
            self.assertIn('type="button"', button)

    def test_predio_form_is_untouched(self):
        html = self.client.get('/predios/nuevo/').content.decode()
        self.assertIn('is-predio-layout', html)
        self.assertNotIn('potrero-form', html)
        self.assertNotIn('is-potrero-heading', html)
        self.assertIn('Guardar predio', html)
        self.assertIn('Dibujar mi campo', html)
        edit = self.client.get(f'/predios/{self.predio.pk}/editar/').content.decode()
        self.assertNotIn('potrero-form', edit)
        self.assertIn('Guardar predio', edit)

    def test_full_predio_still_shows_the_no_space_notice_instead_of_the_form(self):
        Potrero.objects.create(predio=self.predio, nombre='Resto', superficie_ha=Decimal('8'))
        html = self.page()
        self.assertIn('Este predio ya no tiene superficie libre', html)
        self.assertNotIn('id="terrain-form"', html)


class SavingStillWorksTests(PotreroTwoColumnsBase):
    def test_create_saves_every_field_from_both_columns(self):
        response = self.client.post(self.new_url, self.data())
        self.assertRedirects(response, f'/predios/{self.predio.pk}/')
        saved = Potrero.objects.get(nombre='Lote B')
        self.assertEqual(saved.superficie_ha, Decimal('1.5'))
        self.assertEqual(saved.cultivo, self.crop)
        # Aunque el envío traiga variedad y fechas, el potrero no las guarda: van en la planificación.
        self.assertEqual((saved.variedad, saved.fecha_siembra, saved.fecha_cosecha), ('', None, None))
        self.assertEqual(saved.temporadas.count(), 1)
        self.assertEqual((saved.latitud, saved.longitud), (-33.6, -71.2))

    def test_drawn_perimeter_sets_the_surface_on_the_server(self):
        square = [[-71.2160, -33.6870], [-71.2150, -33.6870], [-71.2150, -33.6860], [-71.2160, -33.6860]]
        response = self.client.post(self.new_url, self.data(nombre='Dibujado', superficie_ha='', perimetro=json.dumps(square)))
        self.assertRedirects(response, f'/predios/{self.predio.pk}/')
        saved = Potrero.objects.get(nombre='Dibujado')
        self.assertGreater(saved.superficie_ha, Decimal('0'))  # calculada con el contorno, no escrita a mano

    def test_edit_updates_the_potrero(self):
        response = self.client.post(self.edit_url, self.data(nombre='Lote A editado', superficie_ha='3'))
        self.assertRedirects(response, f'/predios/{self.predio.pk}/')
        self.potrero.refresh_from_db()
        self.assertEqual((self.potrero.nombre, self.potrero.superficie_ha), ('Lote A editado', Decimal('3')))

    def test_optional_fields_stay_optional(self):
        response = self.client.post(
            self.new_url,
            self.data(nombre='Mínimo', cultivo='', variedad='', fecha_siembra='', fecha_cosecha='', latitud='', longitud=''),
        )
        self.assertRedirects(response, f'/predios/{self.predio.pk}/')
        saved = Potrero.objects.get(nombre='Mínimo')
        self.assertIsNone(saved.cultivo)
        self.assertIsNone(saved.fecha_siembra)

    def test_surface_rules_are_unchanged(self):
        for values, message in (
            ({'superficie_ha': ''}, 'Ingresa la superficie o dibuja el perímetro.'),
            ({'nombre': ''}, 'This field is required.'),
        ):
            with self.subTest(values=values):
                response = self.client.post(self.new_url, self.data(**values))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="terrain-form"')
        html = self.client.post(self.new_url, self.data(superficie_ha='')).content.decode()
        surface = section(html, 'class="potrero-area"', 'class="measurement-readout"')
        self.assertIn('Ingresa la superficie o dibuja el perímetro.', surface)  # el error queda junto a la superficie
        self.assertEqual(html.count('Ingresa la superficie o dibuja el perímetro.'), 1)
        self.assertFalse(Potrero.objects.filter(nombre='Lote B').exists())
        too_big = self.client.post(self.new_url, self.data(superficie_ha='50'))
        self.assertEqual(too_big.status_code, 200)
        self.assertFalse(Potrero.objects.filter(nombre='Lote B').exists())

    def test_surface_keeps_the_remaining_area_limit_for_the_browser(self):
        response = self.client.get(self.new_url)
        self.assertEqual(response.context['form'].fields['superficie_ha'].widget.attrs['max'], '8.0000')
        self.assertContains(response, 'Usar lo que queda (8,00 ha)')

    def test_other_accounts_cannot_open_the_form(self):
        other = User.objects.create_user('otro', email='o@example.com', password=PASSWORD)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.new_url).status_code, 404)
        self.assertEqual(self.client.get(self.edit_url).status_code, 404)


class SurfaceBlockTests(PotreroTwoColumnsBase):
    def test_surface_is_one_block_in_the_left_column_with_the_available_area(self):
        for url in (self.new_url, self.edit_url):
            with self.subTest(url=url):
                html = self.page(url)
                footer = section(html, 'potrero-footer', '</form>')
                self.assertEqual(html.count('class="potrero-area"'), 1)
                area = section(footer, 'class="potrero-area"', 'class="measurement-readout"')
                self.assertIn('for="id_superficie_ha">Superficie (ha)</label>', area)
                self.assertIn('class="area-input"', area)
                self.assertIn('id="id_superficie_ha"', area)
                self.assertEqual(html.count('id="id_superficie_ha"'), 1)
                self.assertEqual(html.count('data-fill-available'), 1)
        area = section(self.page(), 'class="potrero-area"', 'class="measurement-readout"')
        self.assertIn('Disponible en el predio: <strong>8,00 ha</strong>', area)

    def test_initial_hint_is_one_short_line(self):
        html = self.page()
        state = re.search(r'id="map-status"[^>]*>(.*?)</p>', html, re.S).group(1)
        self.assertEqual(state.strip(), INITIAL_HINT)
        for text in (
            'Escríbela, o dibuja tu potrero en el mapa y se calcula sola.',
            'Puedes dejarlo vacío y elegirlo después.',
            'Opcional: dibuja tu potrero dentro del límite verde',
        ):
            self.assertNotIn(text, html)
        self.assertEqual(html.count('Usar lo que queda'), 1)

    def test_measurement_readout_stays_in_the_page_for_the_map_script(self):
        html = self.page()
        readout = section(html, 'class="measurement-readout"', '</div>')
        self.assertIn('aria-live="polite"', readout)
        self.assertIn('id="live-perimeter"', readout)
        self.assertIn('id="live-area"', readout)

    def test_script_still_fills_and_locks_the_surface_field_when_a_contour_is_drawn(self):
        geometry = JS[JS.index('function setAreaAndGeometry()') : JS.index('function renderBoundaryVertices()')]
        self.assertIn('areaInput.value = hectares.toFixed(4);', geometry)
        self.assertIn('areaInput.readOnly = true;', geometry)
        clear = JS[JS.index('function clearPerimeter()') : JS.index('function exactLocationOpen()')]
        self.assertIn('areaInput.readOnly = false;', clear)  # sin contorno se puede escribir a mano
        self.assertIn(f"const PLOT_HINT = '{INITIAL_HINT}';", JS)


class PageHeadingTests(PotreroTwoColumnsBase):
    def test_page_heading_is_just_the_title_for_potreros_and_unchanged_for_predios(self):
        html = self.page(self.edit_url)
        heading = html[html.index('terrain-page-heading') : html.index('id="terrain-form"')]
        self.assertIn('Editar potrero', heading)
        for gone in ('page-sub', 'terrain-parent', 'quedan'):
            self.assertNotIn(gone, heading)
        self.assertIn('Dibuja el contorno de tu campo en el mapa.', self.client.get('/predios/nuevo/').content.decode())
        self.assertIn(
            'Corrige el contorno o los datos de tu predio.',
            self.client.get(f'/predios/{self.predio.pk}/editar/').content.decode(),
        )

    def test_after_a_server_error_what_was_typed_is_kept(self):
        response = self.client.post(self.edit_url, self.data(nombre='Nombre sin guardar', superficie_ha=''))
        self.assertEqual(response.status_code, 200)
        self.assertIn('value="Nombre sin guardar"', response.content.decode())


class MoreToolsMenuTests(PotreroTwoColumnsBase):
    def test_every_auxiliary_tool_is_still_inside_more_tools(self):
        tools = section(self.page(), 'class="more-tools"', '</details>')
        for element_id in ('measure-line', 'clear-measurement', 'locate-me', 'center-map'):
            self.assertIn(f'id="{element_id}"', tools)

    def test_script_closes_the_floating_menu_without_touching_the_map_logic(self):
        snippet = JS[JS.index("document.querySelector('.potrero-form .more-tools')") :]
        self.assertIn("event.key !== 'Escape'", snippet)
        self.assertIn('menu.open = false', snippet)
        for map_logic in ('currentLayer', 'areaInput', 'geojson', 'setStatus', 'map.', 'L.'):
            self.assertNotIn(map_logic, snippet)


class StyleScopeTests(PotreroTwoColumnsBase):
    def block(self):
        start = CSS.rindex('/*', 0, CSS.index(BLOCK_START))
        # El bloque del potrero termina donde empieza el siguiente (el de Mis predios compacto).
        end = CSS.rindex('/*', 0, CSS.index(NEXT_BLOCK))
        return CSS[start:end]

    def test_new_rules_are_scoped_to_the_potrero_form(self):
        selectors = []
        for chunk in re.split(r'}\s*', re.sub(r'/\*.*?\*/', '', self.block(), flags=re.S)):
            if '{' not in chunk:
                continue
            head = chunk.split('{')[0].strip()
            if head.startswith('@media'):
                head = chunk.split('{')[1].strip()
            selectors += [part.strip() for part in head.split(',') if part.strip()]
        self.assertGreater(len(selectors), 40)
        for selector in selectors:
            self.assertRegex(selector, r'potrero-form|is-potrero-heading', selector)

    def test_two_columns_only_on_wide_screens_and_one_column_below(self):
        css = re.sub(r'\s+', ' ', self.block())
        self.assertIn('#terrain-form.potrero-form { display: grid; grid-template-columns: minmax(0, 1fr);', css)
        wide = css[css.index('@media (min-width: 1100px)') :]
        self.assertIn('grid-template-columns: minmax(300px, min(30%, 380px)) minmax(0, 1fr);', wide)
        self.assertIn('.potrero-form .potrero-where-card { grid-column: 2; grid-row: 1 / span 2; }', wide)
        self.assertIn('.potrero-form .potrero-footer { grid-column: 1; grid-row: 2;', wide)

    def test_each_drawing_tool_only_shows_when_it_is_useful(self):
        css = re.sub(r'\s+', ' ', self.block())
        for selector in (
            '.potrero-form .map-toolbar:not(:has(.is-active)) #undo-point',
            '.potrero-form .map-toolbar:not(:has(.is-active)) #finish-perimeter',
            '.potrero-form .map-toolbar #draw-perimeter.is-active',
            '.potrero-form .map-toolbar:not(:has(#toggle-edit:not([hidden]))) #clear-perimeter',
        ):
            self.assertIn(selector, css)

    def test_drawn_surface_disables_the_manual_shortcut(self):
        css = re.sub(r'\s+', ' ', self.block())
        self.assertIn('.potrero-form:has(#id_superficie_ha[readonly]) .more-details .link-btn { display: none; }', css)
        self.assertIn('.potrero-form .area-input input[readonly] {', css)

    def test_repeated_measurement_text_is_hidden_only_when_it_is_neither_an_error_nor_a_line_measurement(self):
        css = re.sub(r'\s+', ' ', self.block())
        selector = (
            '.potrero-form:not(:has(#measure-line.is-active)):not(:has(#clear-measurement:not([hidden]))) '
            '#live-area:not(.is-error) {'
        )
        self.assertIn(selector, css)
        rule = css[css.index(selector) : css.index('}', css.index(selector))]
        self.assertIn('clip: rect(0 0 0 0)', rule)
        self.assertNotIn('display: none', rule)  # sigue anunciándose a lectores de pantalla

    def test_more_tools_is_a_floating_menu_above_the_leaflet_controls(self):
        css = re.sub(r'\s+', ' ', self.block())
        rule = css[css.index('.potrero-form .more-tools .tool-group-aux {') :]
        rule = rule[: rule.index('}')]
        self.assertIn('position: absolute;', rule)
        self.assertRegex(rule, r'z-index: 1[1-9]\d\d;')  # Leaflet usa hasta 1000

    def test_map_is_the_largest_element_on_wide_screens(self):
        css = re.sub(r'\s+', ' ', self.block())
        self.assertIn('min-height: clamp(440px, calc(100vh - 300px), 640px);', css)

    def test_stylesheet_and_script_versions_were_bumped_so_browsers_reload_them(self):
        html = self.page()
        self.assertRegex(html, r'predios\.css\?v=(4[1-9]|[5-9]\d)')
        self.assertRegex(html, r'predios-map\.js\?v=(3[5-9]|[4-9]\d)')
