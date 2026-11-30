"""Calendario (Django): calendario de mes con siembras, cosechas y labores, «lo que sigue» y la lista de potreros.

Corren sobre la base temporal que crea Django para las pruebas (SQLite aislada): no tocan Supabase ni la base oficial.
Hay que arrancarlas siempre con ``DATABASE_URL`` apuntando a SQLite (sin esa variable, Django usaría la base del
archivo ``.env``):

    DATABASE_URL=sqlite:////tmp/pruebas.sqlite3 python manage.py test core.tests.test_calendario

«Hoy» se fija en el lunes 30 de noviembre de 2026 para que las pruebas no dependan del día en que se corren.
"""

import re
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import ActividadAgricola, Cultivo, Potrero, Predio, Zona

User = get_user_model()
HOY = date(2026, 11, 30)  # lunes


def con_hoy_fijo():
    return mock.patch('django.utils.timezone.localdate', return_value=HOY)


class CalendarioBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('agricultora', email='agricultora@example.com', password='Clave-segura-123')
        cls.vecino = User.objects.create_user('vecino', email='vecino@example.com', password='Clave-segura-123')
        cls.zona = Zona.objects.get_or_create(nombre='Melipilla')[0]
        cls.trigo = Cultivo.objects.get_or_create(nombre='Trigo')[0]
        cls.poroto = Cultivo.objects.get_or_create(nombre='Poroto')[0]
        cls.predio = Predio.objects.create(
            propietario=cls.user, nombre='Fundo Norte', ubicacion='Melipilla', superficie_ha=Decimal('10'), zona=cls.zona
        )
        # Lote A: planificación completa. Lote B: falta la cosecha. Lote C: falta el cultivo.
        cls.lote_a = Potrero.objects.create(
            predio=cls.predio, nombre='Lote A', cultivo=cls.trigo, variedad='Pandora', superficie_ha=Decimal('3'),
            fecha_siembra=date(2026, 11, 25), fecha_cosecha=date(2027, 2, 20),
        )
        cls.lote_b = Potrero.objects.create(
            predio=cls.predio, nombre='Lote B', cultivo=cls.poroto, superficie_ha=Decimal('2'),
            fecha_siembra=date(2026, 12, 2),
        )
        cls.lote_c = Potrero.objects.create(predio=cls.predio, nombre='Lote C', superficie_ha=Decimal('1'))
        cls.riego = cls.labor('Riego', 'riego', date(2026, 11, 30))
        cls.abono = cls.labor('Fertilización', 'fertilizacion', date(2026, 11, 25))
        cls.visita = cls.labor('Monitoreo', 'monitoreo', date(2026, 11, 20), estado='completada')
        cls.labor('Control cancelado', 'control_fitosanitario', date(2026, 11, 18), estado='cancelada')
        # Lo de otra persona nunca se ve.
        otro = Predio.objects.create(
            propietario=cls.vecino, nombre='Fundo Vecino', ubicacion='Talagante', superficie_ha=Decimal('5')
        )
        ajeno = Potrero.objects.create(
            predio=otro, nombre='Lote Ajeno', cultivo=cls.trigo, superficie_ha=Decimal('1'),
            fecha_siembra=date(2026, 11, 12),
        )
        cls.labor('Riego del vecino', 'riego', date(2026, 11, 12), usuario=cls.vecino, potrero=ajeno)

    @classmethod
    def labor(cls, nombre, tipo, dia, estado='pendiente', usuario=None, potrero=None):
        extra = {'fecha_realizada': dia} if estado == 'completada' else {}
        return ActividadAgricola.objects.create(
            usuario=usuario or cls.user, potrero=potrero or cls.lote_a, nombre=nombre, tipo=tipo,
            fecha_programada=dia, estado=estado, **extra,
        )

    def setUp(self):
        self.client.force_login(self.user)

    def pagina(self, **parametros):
        with con_hoy_fijo():
            respuesta = self.client.get('/calendario/', parametros)
        self.assertEqual(respuesta.status_code, 200, parametros)
        return respuesta

    @staticmethod
    def dia(respuesta, iso):
        for semana in respuesta.context['cal']['semanas']:
            for dia in semana:
                if dia['iso'] == iso:
                    return dia
        raise AssertionError('el día %s no está en el calendario' % iso)

    @staticmethod
    def panel(respuesta, iso):
        return next(panel for panel in respuesta.context['cal']['paneles'] if panel['iso'] == iso)

    @staticmethod
    def titulos(dia_o_panel):
        return [evento['titulo'] for evento in dia_o_panel.get('eventos', dia_o_panel.get('visibles', []))]


class MesTests(CalendarioBase):
    def test_se_abre_en_el_mes_de_hoy_con_semanas_de_lunes_a_domingo(self):
        respuesta = self.pagina()
        cal = respuesta.context['cal']
        self.assertEqual(cal['titulo'], 'Noviembre 2026')
        self.assertEqual(cal['dias_de_la_semana'], ('Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'))
        self.assertEqual([len(semana) for semana in cal['semanas']], [7] * 6)
        self.assertEqual(cal['semanas'][0][0]['iso'], '2026-10-26')  # el 1.º de noviembre es domingo: seis semanas
        self.assertEqual(cal['semanas'][-1][-1]['iso'], '2026-12-06')
        self.assertTrue(cal['es_el_mes_de_hoy'])

    def test_hoy_queda_marcado_y_elegido(self):
        respuesta = self.pagina()
        hoy = self.dia(respuesta, '2026-11-30')
        self.assertTrue(hoy['es_hoy'] and hoy['elegido'])
        self.assertEqual([dia['iso'] for semana in respuesta.context['cal']['semanas'] for dia in semana if dia['elegido']],
                         ['2026-11-30'])
        self.assertContains(respuesta, 'aria-current="date"', count=1)

    def test_cada_dia_dice_lo_que_hay_con_su_nombre_y_su_color(self):
        respuesta = self.pagina()
        siembra_y_atrasada = self.dia(respuesta, '2026-11-25')
        self.assertEqual(self.titulos(siembra_y_atrasada), ['Siembra · Trigo', 'Fertilización'])
        self.assertEqual(siembra_y_atrasada['tonos'], ['siembra', 'atrasada'])
        self.assertEqual(self.titulos(self.dia(respuesta, '2026-11-30')), ['Riego'])
        hecha = self.dia(respuesta, '2026-11-20')
        self.assertEqual(hecha['tonos'], ['hecha'])
        self.assertEqual(self.dia(respuesta, '2026-11-10')['tonos'], [])

    def test_los_estados_de_las_labores_se_dicen_con_palabras(self):
        respuesta = self.pagina()
        estados = {evento['titulo']: evento['estado'] for evento in self.panel(respuesta, '2026-11-25')['eventos']}
        self.assertEqual(estados['Fertilización'], 'Atrasada 5 días')
        self.assertEqual(self.panel(respuesta, '2026-11-30')['eventos'][0]['estado'], 'Hoy')
        self.assertEqual(self.panel(respuesta, '2026-11-20')['eventos'][0]['estado'], 'Hecha')

    def test_las_labores_canceladas_y_las_de_otra_persona_no_aparecen(self):
        respuesta = self.pagina()
        todo = [titulo for semana in respuesta.context['cal']['semanas'] for dia in semana for titulo in self.titulos(dia)]
        self.assertNotIn('Control cancelado', todo)
        self.assertNotIn('Riego del vecino', todo)
        self.assertNotIn('Siembra · Trigo', self.titulos(self.dia(respuesta, '2026-11-12')))
        self.assertNotContains(respuesta, 'Lote Ajeno')
        self.assertNotContains(respuesta, 'Fundo Vecino')

    def test_el_resumen_del_mes_cuenta_solo_lo_del_mes(self):
        resumen = self.pagina().context['cal']['resumen']
        # La siembra del Lote B es del 2 de diciembre: sale en la cuadrícula, pero no en el resumen de noviembre.
        self.assertEqual(resumen, [('siembra', '1 siembra'), ('labor', '3 labores'), ('atrasada', '1 atrasada')])

    def test_la_cosecha_aparece_en_su_mes(self):
        respuesta = self.pagina(mes='2027-02')
        self.assertEqual(respuesta.context['cal']['titulo'], 'Febrero 2027')
        self.assertEqual(self.titulos(self.dia(respuesta, '2027-02-20')), ['Cosecha · Trigo'])
        self.assertEqual(self.dia(respuesta, '2027-02-20')['tonos'], ['cosecha'])

    def test_navegacion_entre_meses(self):
        cal = self.pagina(mes='2026-12').context['cal']
        self.assertEqual((cal['anterior'], cal['siguiente']), ('2026-11', '2027-01'))
        self.assertFalse(cal['es_el_mes_de_hoy'])
        cal = self.pagina(mes='2026-01').context['cal']
        self.assertEqual((cal['anterior'], cal['siguiente']), ('2025-12', '2026-02'))
        html = self.pagina(mes='2026-12').content.decode()
        self.assertIn('href="?mes=2026-11"', html)
        self.assertIn('href="?mes=2026-11&amp;dia=2026-11-30#detalle-del-dia"', html)  # el botón «Hoy»
        self.assertNotIn('cal-nav-hoy', self.pagina().content.decode())  # en el mes de hoy no hace falta

    def test_valores_raros_en_la_direccion_no_rompen_nada(self):
        for parametros in ({'mes': 'abc'}, {'mes': '1999-01'}, {'mes': '2026-13'}, {'mes': '2026-11-05'},
                           {'mes': '2101-01'}, {'dia': 'x'}, {'dia': '2026-12-01'}, {'mes': '', 'dia': ''}):
            with self.subTest(parametros=parametros):
                cal = self.pagina(**parametros).context['cal']
                self.assertEqual(cal['titulo'], 'Noviembre 2026')
                self.assertEqual([dia['iso'] for semana in cal['semanas'] for dia in semana if dia['elegido']],
                                 ['2026-11-30'])

    def test_un_dia_pedido_en_la_direccion_queda_elegido(self):
        respuesta = self.pagina(mes='2026-11', dia='2026-11-25')
        self.assertTrue(self.dia(respuesta, '2026-11-25')['elegido'])
        self.assertFalse(self.dia(respuesta, '2026-11-30')['elegido'])
        self.assertEqual(self.panel(respuesta, '2026-11-25')['titulo'], 'Miércoles 25 de noviembre')

    def test_en_otro_mes_se_elige_el_primer_dia_con_algo(self):
        self.labor('Poda', 'otra', date(2026, 10, 14))
        self.assertEqual(
            [dia['iso'] for semana in self.pagina(mes='2026-10').context['cal']['semanas'] for dia in semana
             if dia['elegido']], ['2026-10-14'])
        # Un mes sin nada elige el primer día.
        self.assertEqual(
            [dia['iso'] for semana in self.pagina(mes='2026-09').context['cal']['semanas'] for dia in semana
             if dia['elegido']], ['2026-09-01'])

    def test_un_dia_con_muchas_cosas_muestra_dos_y_dice_cuantas_mas_hay(self):
        for numero in range(4):
            self.labor('Riego %d' % numero, 'riego', date(2026, 12, 10))
        respuesta = self.pagina(mes='2026-12')
        dia = self.dia(respuesta, '2026-12-10')
        self.assertEqual((len(dia['visibles']), dia['ocultos'], dia['cantidad']), (2, 2, 4))
        self.assertContains(respuesta, '+2 más')
        self.assertEqual(len(self.panel(respuesta, '2026-12-10')['eventos']), 4)  # el panel del día las muestra todas


class HtmlDelCalendarioTests(CalendarioBase):
    def test_hay_un_panel_por_dia_del_mes_y_solo_uno_visible(self):
        html = self.pagina().content.decode()
        paneles = re.findall(r'<section class="cal-panel" id="dia-(\d{4}-\d{2}-\d{2})"( hidden)?>', html)
        self.assertEqual(len(paneles), 30)
        self.assertEqual([iso for iso, oculto in paneles if not oculto], ['2026-11-30'])
        self.assertIn('Hoy · lunes 30 de noviembre', html)

    def test_cada_dia_es_un_enlace_que_funciona_sin_javascript(self):
        html = self.pagina().content.decode()
        self.assertIn('href="?mes=2026-11&amp;dia=2026-11-25#detalle-del-dia"', html)
        # Un día de otro mes no tiene panel: es un enlace normal a su mes.
        self.assertIn('href="?mes=2026-12&amp;dia=2026-12-02#detalle-del-dia"', html)
        self.assertEqual(len(re.findall(r'data-dia="', html)), 30)

    def test_cada_dia_tiene_nombre_para_lectores_de_pantalla_y_el_color_no_va_solo(self):
        html = self.pagina().content.decode()
        self.assertIn('aria-label="25 de noviembre: 2 cosas"', html)
        self.assertIn('aria-label="10 de noviembre: sin nada"', html)
        for nombre in ('Siembra', 'Cosecha', 'Labor pendiente', 'Atrasada', 'Hecha'):
            self.assertIn(nombre, re.search(r'<ul class="cal-leyenda".*?</ul>', html, flags=re.S).group(0))

    def test_un_dia_vacio_ofrece_programar_una_labor_para_esa_fecha(self):
        html = self.pagina(dia='2026-11-10').content.decode()
        self.assertIn('No hay nada este día.', html)
        self.assertIn('href="/actividades/nueva/?fecha=2026-11-10"', html)

    def test_lo_que_sigue_muestra_las_labores_en_orden_y_con_palabras(self):
        respuesta = self.pagina()
        self.assertContains(respuesta, 'Lo que sigue')
        self.assertContains(respuesta, 'Atrasada 5 días')
        self.assertContains(respuesta, '1 atrasada')
        self.assertContains(respuesta, 'Te falta completar')

    def test_las_secciones_viejas_ya_no_estan(self):
        texto = re.sub(r'<[^>]+>', ' ', self.pagina().content.decode())
        for retirado in ('Mis predios y potreros', 'Lo que sigue en tus potreros', 'Cuándo sembrar según el catálogo',
                         'Superficie total', 'Con siembra y cultivo'):
            self.assertNotIn(retirado, texto)

    def test_la_ayuda_explica_el_calendario_nuevo(self):
        self.assertContains(self.pagina(), 'Toca un día para ver sus siembras')


class MisPotrerosTests(CalendarioBase):
    def filas(self):
        grupos = self.pagina().context['potreros_por_predio']
        self.assertEqual([grupo['predio'].nombre for grupo in grupos], ['Fundo Norte'])
        return {fila['plot'].nombre: fila for fila in grupos[0]['filas']}

    def test_cada_potrero_dice_en_una_frase_que_le_falta(self):
        filas = self.filas()
        self.assertEqual((filas['Lote C']['tono'], filas['Lote C']['estado']), ('falta', 'Falta el cultivo'))
        self.assertEqual((filas['Lote B']['tono'], filas['Lote B']['estado']), ('falta', 'Falta la fecha de cosecha'))
        self.assertEqual((filas['Lote A']['tono'], filas['Lote A']['estado']), ('atrasada', '1 labor atrasada'))

    def test_el_boton_depende_de_lo_que_falta(self):
        filas = self.filas()
        self.assertEqual(filas['Lote C']['boton']['label'], 'Asignar cultivo')
        self.assertEqual(filas['Lote B']['boton']['label'], 'Completar planificación')
        self.assertEqual(filas['Lote A']['boton']['label'], 'Programar labor')
        self.assertIn('potrero=%d' % self.lote_a.pk, filas['Lote A']['boton']['url'])

    def test_con_todo_hecho_y_sin_labores_el_potrero_esta_al_dia(self):
        ActividadAgricola.objects.filter(potrero=self.lote_a).delete()
        self.assertEqual((self.filas()['Lote A']['tono'], self.filas()['Lote A']['estado']), ('ok', 'Todo al día'))

    def test_las_fechas_y_el_cultivo_salen_de_la_planificacion(self):
        fila = self.filas()['Lote A']
        self.assertEqual((fila['cultivo'], fila['variedad']), ('Trigo', 'Pandora'))
        self.assertEqual((fila['siembra'], fila['cosecha']), (date(2026, 11, 25), date(2027, 2, 20)))
        self.assertIn('crop=%d' % self.trigo.pk, fila['epoca_url'])
        self.assertIn('zone=%d' % self.zona.pk, fila['epoca_url'])
        self.assertTrue(fila['epoca_url'].endswith('#ventanas'))
        self.assertEqual(self.filas()['Lote C']['epoca_url'], '')

    def test_la_lista_conserva_el_ancla_que_usan_las_otras_pantallas(self):
        self.assertContains(self.pagina(), 'id="siembra-registro"')
        for pantalla in ('/predios/', ):
            with self.subTest(pantalla=pantalla):
                self.assertEqual(self.client.get(pantalla).status_code, 200)

    def test_un_predio_sin_potreros_lo_dice_y_ofrece_agregar_uno(self):
        Predio.objects.create(propietario=self.user, nombre='Fundo Vacío', ubicacion='Melipilla', superficie_ha=Decimal('4'))
        html = self.pagina().content.decode()
        self.assertIn('Este predio aún no tiene potreros.', html)


class PlegablesTests(CalendarioBase):
    def test_el_ano_completo_esta_plegado_y_se_abre_al_pedirlo(self):
        self.assertRegex(self.pagina().content.decode(), r'<details class="card cal-plegable" id="anio">')
        self.assertRegex(self.pagina(anio='2027').content.decode(), r'<details class="card cal-plegable" id="anio" open>')

    def test_el_ano_conserva_el_mes_al_cambiar_de_ano(self):
        html = self.pagina(mes='2026-12').content.decode()
        self.assertIn('href="?anio=2027&amp;mes=2026-12#anio"', html)

    def test_las_fechas_del_ano_siguen_saliendo(self):
        respuesta = self.pagina()
        self.assertEqual(respuesta.context['timeline']['year'], 2026)
        self.assertEqual({fila['plot'].nombre for fila in respuesta.context['timeline']['rows']}, {'Lote A', 'Lote B'})
        # El año de la línea de tiempo sigue al mes que se mira.
        self.assertEqual(self.pagina(mes='2027-02').context['timeline']['year'], 2027)

    def test_cuando_sembrar_solo_lo_ve_el_administrador_si_no_hay_referencias(self):
        self.assertNotContains(self.pagina(), 'id="ventanas"')
        admin = User.objects.create_user('admin', email='admin@example.com', password='Clave-segura-123', is_staff=True)
        self.client.force_login(admin)
        self.assertContains(self.pagina(), 'id="ventanas"')
        self.assertContains(self.pagina(), 'Vista para administradores')
        self.assertRegex(self.pagina().content.decode(), r'<details class="card cal-plegable" id="ventanas">')
        self.assertRegex(self.pagina(crop='1').content.decode(), r'<details class="card cal-plegable" id="ventanas" open>')


class SinPrediosTests(CalendarioBase):
    def test_una_cuenta_sin_predios_ve_un_mensaje_y_no_un_calendario_vacio(self):
        nueva = User.objects.create_user('nueva', email='nueva@example.com', password='Clave-segura-123')
        self.client.force_login(nueva)
        respuesta = self.pagina()
        self.assertContains(respuesta, 'No tienes predios registrados.')
        self.assertNotContains(respuesta, 'class="cal-mes"')
        self.assertNotContains(respuesta, 'Programar labor')

    def test_hay_que_iniciar_sesion(self):
        self.client.logout()
        self.assertEqual(self.client.get('/calendario/').status_code, 302)
