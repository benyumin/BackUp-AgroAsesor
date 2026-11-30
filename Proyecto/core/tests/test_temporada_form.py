"""«Completar planificación» (formulario de temporada) y el texto del panel de acceso.

Corren sobre la base temporal que crea Django para las pruebas (SQLite aislada): no tocan Supabase ni la base oficial.
Hay que arrancarlas siempre con ``DATABASE_URL`` apuntando a SQLite (sin esa variable, Django usaría la base del
archivo ``.env``):

    DATABASE_URL=sqlite:////tmp/pruebas.sqlite3 python manage.py test core.tests.test_temporada_form

Se prueba lo que ve la persona (secciones, columna lateral, avisos) y que guardar y validar siga funcionando igual:
las reglas de las fechas, del estado y de la temporada agrícola viven en el modelo y no cambiaron.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.forms import sowing_date_label
from core.models import Cultivo, Potrero, Predio, TemporadaCultivo

from .ayudas_catalogo import texto_visible

User = get_user_model()
CLAVE = 'Clave-segura-123'


def _cultivo(nombre):
    return Cultivo.objects.get_or_create(nombre=nombre)[0]


def _formulario(html):
    """El bloque ``<form id="season-form">…</form>``: lo que se envía al guardar."""
    return re.search(r'<form[^>]*id="season-form".*?</form>', html, flags=re.S).group(0)


def _columna_lateral(html):
    """El bloque ``<aside class="activity-aside season-aside">…</aside>``."""
    return re.search(r'<aside[^>]*season-aside.*?</aside>', html, flags=re.S).group(0)


class BaseTemporadaForm(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user('agricultor', email='agricultor@example.com', password=CLAVE)
        cls.vecino = User.objects.create_user('vecino', email='vecino@example.com', password=CLAVE)
        cls.trigo = _cultivo('Trigo')
        cls.manzano = _cultivo('Manzano')
        cls.tomate = _cultivo('Tomate')
        cls.predio = Predio.objects.create(
            propietario=cls.usuario, nombre='Fundo Los Aromos', ubicacion='Melipilla', superficie_ha=Decimal('12')
        )
        cls.potrero = Potrero.objects.create(predio=cls.predio, nombre='Lote Norte', superficie_ha=Decimal('4'))

    def setUp(self):
        self.client.force_login(self.usuario)

    def url_nueva(self, potrero=None):
        potrero = potrero or self.potrero
        return reverse('temporada_create', args=[potrero.predio_id, potrero.pk])

    def url_editar(self, temporada):
        return reverse('temporada_edit', args=[self.predio.pk, temporada.potrero_id, temporada.pk])

    def temporada(self, cultivo=None, **extra):
        datos = {'potrero': self.potrero, 'cultivo': cultivo or self.trigo}
        datos.update(extra)
        return TemporadaCultivo.objects.create(**datos)

    def datos_validos(self, **extra):
        datos = {
            'cultivo': self.trigo.pk,
            'variedad': 'Pandora',
            'temporada_agricola': '2026-2027',
            'fecha_siembra': '2026-09-15',
            'fecha_cosecha': '2027-01-20',
            'estado': 'planned',
            'observaciones': '',
        }
        datos.update(extra)
        return datos


class PantallaTests(BaseTemporadaForm):
    def test_exige_iniciar_sesion(self):
        self.client.logout()
        respuesta = self.client.get(self.url_nueva())
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn('login', respuesta['Location'])

    def test_el_potrero_de_otra_persona_no_se_puede_abrir_ni_guardar(self):
        self.client.force_login(self.vecino)
        self.assertEqual(self.client.get(self.url_nueva()).status_code, 404)
        self.assertEqual(self.client.post(self.url_nueva(), self.datos_validos()).status_code, 404)
        self.assertFalse(TemporadaCultivo.objects.exists())

    def test_tiene_tres_secciones_numeradas_como_el_formulario_de_labores(self):
        html = self.client.get(self.url_nueva()).content.decode()
        formulario = _formulario(html)
        self.assertEqual(re.findall(r'<span class="step-badge">(\d)</span>', formulario), ['1', '2', '3'])
        for titulo in ('Cultivo y variedad', 'Fechas y temporada', 'Estado y observaciones'):
            self.assertIn(f'<h2>{titulo}</h2>', formulario)
        self.assertEqual(formulario.count('class="card form-section"'), 3)
        self.assertIn('activity-layout', html)
        self.assertIn('Planificación del potrero', html)

    def test_todos_los_campos_estan_dentro_del_formulario(self):
        formulario = _formulario(self.client.get(self.url_nueva()).content.decode())
        for campo in (
            'id_cultivo',
            'id_variedad',
            'id_temporada_agricola',
            'id_fecha_siembra',
            'id_fecha_cosecha',
            'id_estado',
            'id_observaciones',
            'csrfmiddlewaretoken',
        ):
            self.assertIn(f'id="{campo}"' if campo != 'csrfmiddlewaretoken' else campo, formulario, campo)

    def test_la_barra_de_botones_va_dentro_del_formulario_y_explica_los_obligatorios(self):
        formulario = _formulario(self.client.get(self.url_nueva()).content.decode())
        self.assertIn('class="form-actions card"', formulario)
        self.assertIn('Guardar planificación', formulario)
        self.assertIn('Cancelar', formulario)
        self.assertIn('Los campos con <span class="req">*</span> son obligatorios.', formulario)
        self.assertIn('type="submit"', formulario)

    def test_volver_y_cancelar_llevan_al_potrero_dentro_del_predio(self):
        html = self.client.get(self.url_nueva()).content.decode()
        destino = f'{reverse("predio_detail", args=[self.predio.pk])}#potrero-{self.potrero.pk}'
        self.assertEqual(html.count(f'href="{destino}"'), 2)  # «Volver al predio» y «Cancelar»

    def test_carga_los_estilos_y_el_script_nuevos_y_ya_no_lleva_el_codigo_en_la_pagina(self):
        html = self.client.get(self.url_nueva()).content.decode()
        self.assertIn('css/temporada-form.css?v=3', html)
        self.assertIn('js/temporada-form.js?v=1', html)
        self.assertIn('id="variedades-por-cultivo"', html)
        self.assertIn('id="etiquetas-siembra"', html)
        self.assertNotIn('// «Variedad»: muestra como botones', html)

    def test_los_campos_de_fecha_son_de_tipo_fecha_y_traen_su_valor(self):
        temporada = self.temporada(fecha_siembra=date(2026, 9, 15), fecha_cosecha=date(2027, 1, 20))
        html = self.client.get(self.url_editar(temporada)).content.decode()
        self.assertRegex(html, r'<input[^>]*type="date"[^>]*id="id_fecha_siembra"|<input[^>]*id="id_fecha_siembra"[^>]*type="date"')
        self.assertIn('value="2026-09-15"', html)
        self.assertIn('value="2027-01-20"', html)

    def test_el_nombre_de_la_primera_fecha_sigue_al_cultivo_elegido(self):
        for cultivo, esperado in ((self.manzano, 'Fecha de plantación'), (self.trigo, 'Fecha de siembra')):
            temporada = self.temporada(cultivo=cultivo)
            html = self.client.get(self.url_editar(temporada)).content.decode()
            self.assertIn(f'>{esperado}</label>', html)
            self.assertIn(f'<strong data-step-label>{esperado}</strong>', html)

    def test_entrega_al_navegador_el_nombre_de_la_primera_fecha_de_cada_cultivo(self):
        etiquetas = self.client.get(self.url_nueva()).context['etiquetas_siembra']
        self.assertEqual(etiquetas[str(self.manzano.pk)], 'Fecha de plantación')
        self.assertEqual(etiquetas[str(self.tomate.pk)], 'Fecha de siembra o trasplante')
        self.assertEqual(etiquetas[str(self.trigo.pk)], 'Fecha de siembra')
        self.assertEqual(etiquetas, {str(c.pk): sowing_date_label(c.nombre) for c in Cultivo.objects.filter(activo=True)})

    def test_no_incluye_cultivos_retirados_en_las_etiquetas(self):
        retirado = Cultivo.objects.create(nombre='Cultivo retirado de prueba', activo=False)
        etiquetas = self.client.get(self.url_nueva()).context['etiquetas_siembra']
        self.assertNotIn(str(retirado.pk), etiquetas)


class TituloTests(BaseTemporadaForm):
    def titulo(self, url):
        return re.search(r'<h1 class="page-title">(.*?)</h1>', self.client.get(url).content.decode()).group(1)

    def test_potrero_sin_temporadas_completa_la_planificacion(self):
        self.assertEqual(self.titulo(self.url_nueva()), 'Completar planificación')

    def test_con_una_temporada_previa_se_planifica_una_nueva(self):
        self.temporada()
        self.assertEqual(self.titulo(self.url_nueva()), 'Planificar nueva temporada')

    def test_corregir_una_anterior_lo_dice(self):
        anterior = self.temporada(temporada_agricola='2024-2025')
        self.temporada(cultivo=self.tomate, temporada_agricola='2025-2026')
        self.assertEqual(self.titulo(self.url_editar(anterior)), 'Corregir temporada anterior')

    def test_la_vigente_incompleta_se_completa_y_la_completa_se_edita(self):
        vigente = self.temporada(fecha_siembra=date(2026, 9, 15))
        self.potrero.cultivo = self.trigo
        self.potrero.fecha_siembra = date(2026, 9, 15)
        self.potrero.save()
        self.assertEqual(self.titulo(self.url_editar(vigente)), 'Completar planificación')
        vigente.fecha_cosecha = date(2027, 1, 20)
        vigente.save()
        self.potrero.fecha_cosecha = date(2027, 1, 20)
        self.potrero.save()
        self.assertEqual(self.titulo(self.url_editar(vigente)), 'Editar planificación')


class ColumnaLateralTests(BaseTemporadaForm):
    def test_muestra_los_datos_del_potrero(self):
        self.potrero.cultivo = self.trigo
        self.potrero.variedad = 'Pandora'
        self.potrero.save()
        lateral = texto_visible(_columna_lateral(self.client.get(self.url_nueva()).content.decode()))
        self.assertIn('Predio Fundo Los Aromos', lateral)
        self.assertIn('Potrero Lote Norte', lateral)
        self.assertIn('Superficie 4 ha', lateral)
        self.assertIn('Cultivo vigente Trigo · Pandora', lateral)

    def test_un_potrero_sin_cultivo_dice_sin_cultivo(self):
        lateral = texto_visible(_columna_lateral(self.client.get(self.url_nueva()).content.decode()))
        self.assertIn('Cultivo vigente Sin cultivo', lateral)

    def test_el_avance_usa_los_mismos_tres_pasos_que_la_ficha_del_predio(self):
        lateral = _columna_lateral(self.client.get(self.url_nueva()).content.decode())
        self.assertIn('data-plan-card', lateral)
        self.assertIn('Avance de la planificación', lateral)
        self.assertEqual(lateral.count('<i></i>'), 3)  # las tres barras del medidor
        self.assertRegex(lateral, r'data-step="cultivo"')
        self.assertRegex(lateral, r'data-step="siembra"')
        self.assertRegex(lateral, r'data-step="cosecha"')
        self.assertIn('Planificación <strong data-plan-count>0 de 3</strong> pasos', lateral)

    def test_el_avance_empieza_oculto_hasta_que_el_script_lo_calcula(self):
        lateral = _columna_lateral(self.client.get(self.url_nueva()).content.decode())
        self.assertRegex(lateral, r'<section[^>]*data-plan-card[^>]*\bhidden\b')

    def test_al_guardar_explica_que_pasa_con_la_temporada(self):
        lateral = texto_visible(_columna_lateral(self.client.get(self.url_nueva()).content.decode()))
        self.assertIn('Queda como la temporada vigente del potrero.', lateral)
        self.assertIn('Las temporadas anteriores se conservan: no se borran.', lateral)
        self.assertIn('Con cultivo, siembra y cosecha completas ya puedes calcular semillas.', lateral)

    def test_sin_temporadas_no_aparece_la_lista(self):
        lateral = _columna_lateral(self.client.get(self.url_nueva()).content.decode())
        self.assertNotIn('Temporadas del potrero', lateral)

    def test_lista_las_temporadas_y_marca_la_que_se_edita(self):
        anterior = self.temporada(cultivo=self.tomate, temporada_agricola='2024-2025', variedad='Cherry')
        vigente = self.temporada(temporada_agricola='2025-2026', estado='sown', fecha_siembra=date(2025, 9, 1))
        lateral = _columna_lateral(self.client.get(self.url_editar(vigente)).content.decode())
        texto = texto_visible(lateral)
        self.assertIn('Temporadas del potrero', texto)
        self.assertIn('Tomate · Cherry 2024-2025 · Planificada', texto)
        self.assertIn('Trigo 2025-2026 · Sembrada', texto)
        self.assertEqual(lateral.count('Editando'), 1)
        self.assertIn(f'href="{self.url_editar(anterior)}"', lateral)
        self.assertNotIn(f'href="{self.url_editar(vigente)}"', lateral)

    def test_una_temporada_sin_nombre_de_temporada_agricola_lo_dice(self):
        self.temporada(temporada_agricola='')
        texto = texto_visible(_columna_lateral(self.client.get(self.url_nueva()).content.decode()))
        self.assertIn('Sin temporada · Planificada', texto)

    def test_la_lista_muestra_cinco_y_enlaza_al_resto_en_el_predio(self):
        for numero in range(7):
            self.temporada(temporada_agricola=f'{2018 + numero}-{2019 + numero}', fecha_siembra=date(2018 + numero, 9, 1))
        lateral = _columna_lateral(self.client.get(self.url_nueva()).content.decode())
        self.assertEqual(lateral.count('class="text-link"'), 5)
        self.assertIn('Ver todas en el predio', lateral)
        self.assertIn('2024-2025', lateral)  # las más recientes
        self.assertNotIn('2018-2019', lateral)

    def test_con_cinco_o_menos_no_hay_enlace_de_ver_todas(self):
        for numero in range(5):
            self.temporada(temporada_agricola=f'{2020 + numero}-{2021 + numero}', fecha_siembra=date(2020 + numero, 9, 1))
        lateral = _columna_lateral(self.client.get(self.url_nueva()).content.decode())
        self.assertEqual(lateral.count('class="text-link"'), 5)
        self.assertNotIn('Ver todas en el predio', lateral)

    def test_otro_potrero_no_ve_las_temporadas_de_este(self):
        otro = Potrero.objects.create(predio=self.predio, nombre='Lote Sur', superficie_ha=Decimal('2'))
        self.temporada(temporada_agricola='2025-2026')
        lateral = _columna_lateral(self.client.get(self.url_nueva(otro)).content.decode())
        self.assertNotIn('Temporadas del potrero', lateral)

    def test_una_temporada_anterior_avisa_y_no_muestra_el_avance(self):
        anterior = self.temporada(temporada_agricola='2024-2025')
        self.temporada(cultivo=self.tomate, temporada_agricola='2025-2026')
        html = self.client.get(self.url_editar(anterior)).content.decode()
        lateral = _columna_lateral(html)
        self.assertIn('Esta es una temporada anterior.', html)
        self.assertNotIn('data-plan-card', lateral)
        texto = texto_visible(lateral)
        self.assertIn('Solo se corrige esta temporada: el potrero sigue con su temporada vigente.', texto)
        self.assertNotIn('Queda como la temporada vigente del potrero.', texto)
        self.assertNotIn('ya puedes calcular semillas', texto)

    def test_la_vigente_no_muestra_el_aviso_de_temporada_anterior(self):
        vigente = self.temporada()
        html = self.client.get(self.url_editar(vigente)).content.decode()
        self.assertNotIn('Esta es una temporada anterior.', html)
        self.assertIn('data-plan-card', _columna_lateral(html))


class NotasEnPantallaTests(BaseTemporadaForm):
    """Los textos que el script reemplaza ya traen un valor útil sin JavaScript."""

    def test_las_notas_de_apoyo_existen_con_un_texto_de_partida(self):
        html = self.client.get(self.url_nueva()).content.decode()
        self.assertIn('data-season-note', html)
        self.assertIn('data-estado-note', html)
        self.assertIn('data-cycle', html)
        self.assertIn('La temporada agrícola va de julio a junio y se propone según la fecha de siembra.', unescape(html))

    def test_el_ciclo_empieza_oculto(self):
        html = self.client.get(self.url_nueva()).content.decode()
        self.assertRegex(html, r'<p[^>]*data-cycle[^>]*\bhidden\b')

    def test_las_notas_se_anuncian_a_lectores_de_pantalla(self):
        html = self.client.get(self.url_nueva()).content.decode()
        for marca in ('data-season-note', 'data-estado-note', 'data-cycle'):
            bloque = re.search(rf'<p[^>]*{marca}[^>]*>', html).group(0)
            self.assertIn('role="status"', bloque, marca)
            self.assertIn('aria-live="polite"', bloque, marca)


class GuardarTests(BaseTemporadaForm):
    def test_guardar_crea_la_temporada_y_vuelve_a_la_ficha_del_predio(self):
        respuesta = self.client.post(self.url_nueva(), self.datos_validos())
        self.assertRedirects(respuesta, reverse('predio_detail', args=[self.predio.pk]), fetch_redirect_response=False)
        temporada = TemporadaCultivo.objects.get()
        self.assertEqual(temporada.potrero, self.potrero)
        self.assertEqual(temporada.cultivo, self.trigo)
        self.assertEqual(temporada.variedad, 'Pandora')
        self.assertEqual(temporada.temporada_agricola, '2026-2027')
        self.assertEqual(temporada.fecha_siembra, date(2026, 9, 15))
        self.assertEqual(temporada.fecha_cosecha, date(2027, 1, 20))
        self.assertEqual(temporada.estado, 'planned')

    def test_la_temporada_vigente_deja_el_potrero_al_dia(self):
        self.client.post(self.url_nueva(), self.datos_validos())
        self.potrero.refresh_from_db()
        self.assertEqual(self.potrero.cultivo, self.trigo)
        self.assertEqual(self.potrero.variedad, 'Pandora')
        self.assertEqual(self.potrero.fecha_siembra, date(2026, 9, 15))
        self.assertEqual(self.potrero.fecha_cosecha, date(2027, 1, 20))

    def test_con_los_tres_pasos_el_mensaje_avisa_que_ya_se_puede_calcular(self):
        respuesta = self.client.post(self.url_nueva(), self.datos_validos(), follow=True)
        mensajes = [str(m) for m in respuesta.context['messages']]
        self.assertEqual(len(mensajes), 1)
        self.assertIn('La temporada quedó guardada. Las temporadas anteriores se conservan.', mensajes[0])
        self.assertIn('La planificación quedó completa: ya puedes calcular semillas.', mensajes[0])

    def test_si_falta_la_cosecha_el_mensaje_no_dice_que_esta_completa(self):
        respuesta = self.client.post(self.url_nueva(), self.datos_validos(fecha_cosecha=''), follow=True)
        mensajes = ' '.join(str(m) for m in respuesta.context['messages'])
        self.assertIn('La temporada quedó guardada.', mensajes)
        self.assertNotIn('ya puedes calcular semillas', mensajes)

    def test_las_fechas_pueden_quedar_vacias(self):
        datos = self.datos_validos(fecha_siembra='', fecha_cosecha='', temporada_agricola='')
        self.assertEqual(self.client.post(self.url_nueva(), datos).status_code, 302)
        temporada = TemporadaCultivo.objects.get()
        self.assertIsNone(temporada.fecha_siembra)
        self.assertIsNone(temporada.fecha_cosecha)

    def test_corregir_una_anterior_no_cambia_los_datos_vigentes_del_potrero(self):
        anterior = self.temporada(temporada_agricola='2024-2025', fecha_siembra=date(2024, 9, 1))
        vigente = self.temporada(cultivo=self.tomate, temporada_agricola='2025-2026', fecha_siembra=date(2025, 10, 1))
        self.potrero.cultivo = self.tomate
        self.potrero.fecha_siembra = date(2025, 10, 1)
        self.potrero.save()
        datos = self.datos_validos(temporada_agricola='2024-2025', fecha_siembra='2024-09-05', fecha_cosecha='')
        self.assertEqual(self.client.post(self.url_editar(anterior), datos).status_code, 302)
        anterior.refresh_from_db()
        self.assertEqual(anterior.fecha_siembra, date(2024, 9, 5))
        self.potrero.refresh_from_db()
        self.assertEqual(self.potrero.cultivo, self.tomate)
        self.assertEqual(self.potrero.fecha_siembra, date(2025, 10, 1))
        vigente.refresh_from_db()
        self.assertEqual(vigente.fecha_siembra, date(2025, 10, 1))

    def test_una_temporada_de_otro_potrero_no_se_puede_editar_desde_esta_ruta(self):
        otro = Potrero.objects.create(predio=self.predio, nombre='Lote Sur', superficie_ha=Decimal('2'))
        ajena = TemporadaCultivo.objects.create(potrero=otro, cultivo=self.trigo)
        respuesta = self.client.get(reverse('temporada_edit', args=[self.predio.pk, self.potrero.pk, ajena.pk]))
        self.assertEqual(respuesta.status_code, 404)


class ErroresTests(BaseTemporadaForm):
    def enviar(self, **cambios):
        respuesta = self.client.post(self.url_nueva(), self.datos_validos(**cambios))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(TemporadaCultivo.objects.exists())
        return respuesta.content.decode()

    def campo(self, html, nombre):
        return re.search(rf'<div class="field[^"]*"[^>]*>(?:(?!</div>).)*?id="id_{nombre}".*?</div>', html, flags=re.S).group(0)

    def test_la_cosecha_antes_de_la_siembra_se_marca_en_su_campo(self):
        html = self.enviar(fecha_siembra='2026-10-10', fecha_cosecha='2026-09-01')
        campo = self.campo(html, 'fecha_cosecha')
        self.assertIn('has-error', campo)
        self.assertIn('La cosecha no puede ser anterior a la siembra.', campo)

    def test_sembrada_sin_fecha_de_siembra_pide_la_fecha(self):
        html = self.enviar(estado='sown', fecha_siembra='')
        self.assertIn('Registra la fecha de siembra para marcar la temporada como sembrada.', self.campo(html, 'fecha_siembra'))

    def test_cosechada_sin_fecha_de_cosecha_pide_la_fecha(self):
        html = self.enviar(estado='harvested', fecha_cosecha='')
        self.assertIn('Registra la fecha de cosecha para cerrar la temporada como cosechada.', self.campo(html, 'fecha_cosecha'))

    def test_la_temporada_agricola_debe_tener_anios_consecutivos(self):
        html = self.enviar(temporada_agricola='2026-2028')
        self.assertIn('Usa el formato AAAA-AAAA con años consecutivos', unescape(self.campo(html, 'temporada_agricola')))

    def test_sin_cultivo_no_se_guarda(self):
        html = self.enviar(cultivo='')
        self.assertIn('has-error', self.campo(html, 'cultivo'))

    def test_al_fallar_la_pantalla_conserva_lo_escrito_y_la_estructura(self):
        html = self.enviar(estado='sown', fecha_siembra='', variedad='Variedad escrita a mano', observaciones='Nota del campo')
        self.assertIn('value="Variedad escrita a mano"', html)
        self.assertIn('Nota del campo', html)
        self.assertEqual(re.findall(r'<span class="step-badge">(\d)</span>', html), ['1', '2', '3'])
        self.assertIn('data-plan-card', _columna_lateral(html))

    def test_un_error_no_cambia_el_titulo_ni_pierde_la_columna_lateral(self):
        html = self.enviar(fecha_siembra='2026-10-10', fecha_cosecha='2026-09-01')
        self.assertIn('<h1 class="page-title">Completar planificación</h1>', html)
        self.assertIn('Cultivo vigente', _columna_lateral(html))


class PartePotreroConCultivoAntiguoTests(BaseTemporadaForm):
    def test_un_potrero_con_cultivo_y_sin_temporadas_parte_de_lo_que_ya_tiene(self):
        self.potrero.cultivo = self.trigo
        self.potrero.variedad = 'Pandora'
        self.potrero.fecha_siembra = date(2026, 9, 15)
        self.potrero.save()
        respuesta = self.client.get(self.url_nueva())
        formulario = respuesta.context['form']
        self.assertEqual(formulario.initial['cultivo'], self.trigo.pk)
        self.assertEqual(formulario.initial['variedad'], 'Pandora')
        self.assertEqual(formulario.initial['fecha_siembra'], date(2026, 9, 15))
        self.assertEqual(formulario.initial['temporada_agricola'], '2026-2027')
        self.assertIn('value="2026-09-15"', respuesta.content.decode())


class PanelDeAccesoTests(TestCase):
    """El panel verde de las pantallas de acceso ya no muestra el número de versión del módulo."""

    def test_el_inicio_de_sesion_no_dice_modulo_de_acceso_ni_la_version(self):
        html = self.client.get(reverse('login')).content.decode()
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)
        self.assertNotIn('Módulo de Acceso', unescape(html))
        self.assertNotIn('v2.1', html)

    def test_el_panel_conserva_la_ubicacion(self):
        html = self.client.get(reverse('login')).content.decode()
        self.assertIn('access-meta', html)
        self.assertIn('<span>Melipilla, Chile</span>', html)

    def test_tampoco_aparece_en_las_otras_pantallas_de_acceso(self):
        for nombre in ('password_reset', 'password_reset_done'):
            respuesta = self.client.get(reverse(nombre))
            self.assertEqual(respuesta.status_code, 200, nombre)
            self.assertNotIn('Módulo de Acceso', unescape(respuesta.content.decode()), nombre)
