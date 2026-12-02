"""Reportes del campo (resumen, cuaderno de campo, historial de cultivos y cálculos), filtros y exportaciones.

Corren sobre la base temporal que crea Django para las pruebas (SQLite aislada), nunca sobre Supabase:

    DATABASE_URL=sqlite:////tmp/pruebas.sqlite3 python manage.py test core.tests.test_reportes
"""

import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import ActividadAgricola, CalculoAgricola, Cultivo, Potrero, Predio, TemporadaCultivo
from core.views.reportes import CALCULOS_POR_PAGINA, csv_seguro

User = get_user_model()
CLAVE = 'Clave-segura-123'
Estado = ActividadAgricola.Estado
Tipo = ActividadAgricola.Tipo


class BaseReportes(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('agricultora', email='agricultora@example.com', password=CLAVE)
        cls.vecino = User.objects.create_user('vecino', email='vecino@example.com', password=CLAVE)
        cls.trigo = Cultivo.objects.get_or_create(nombre='Trigo')[0]
        cls.maiz = Cultivo.objects.get_or_create(nombre='Maíz')[0]
        cls.roble = Predio.objects.create(propietario=cls.user, nombre='El Roble', superficie_ha=Decimal('10'))
        cls.lomas = Predio.objects.create(propietario=cls.user, nombre='Las Lomas', superficie_ha=Decimal('5'))
        cls.norte = Potrero.objects.create(predio=cls.roble, nombre='Norte', superficie_ha=Decimal('4'), cultivo=cls.trigo)
        cls.sur = Potrero.objects.create(predio=cls.roble, nombre='Sur', superficie_ha=Decimal('2'))
        cls.loma = Potrero.objects.create(predio=cls.lomas, nombre='Loma Uno', superficie_ha=Decimal('3'), cultivo=cls.maiz)
        cls.ajeno = Predio.objects.create(propietario=cls.vecino, nombre='Fundo Ajeno', superficie_ha=Decimal('8'))
        cls.potrero_ajeno = Potrero.objects.create(predio=cls.ajeno, nombre='Potrero Ajeno', superficie_ha=Decimal('2'))

    def setUp(self):
        self.client.force_login(self.user)
        self.hoy = timezone.localdate()

    def get(self, **params):
        return self.client.get(reverse('reportes'), params)

    def csv_de(self, **params):
        respuesta = self.get(formato='csv', **params)
        self.assertEqual(respuesta.status_code, 200)
        texto = b''.join(respuesta.streaming_content).decode('utf-8').lstrip('﻿')
        return list(csv.reader(io.StringIO(texto), delimiter=';'))

    def labor(self, potrero=None, usuario=None, **extra):
        datos = {'usuario': usuario or self.user, 'potrero': potrero or self.norte, 'nombre': 'Labor',
                 'tipo': Tipo.FERTILIZACION, 'fecha_programada': self.hoy, 'estado': Estado.PENDIENTE}
        datos.update(extra)
        return ActividadAgricola.objects.create(**datos)


class AccesoYFiltrosTests(BaseReportes):
    def test_los_cuatro_reportes_responden(self):
        for tipo in ('resumen', 'cuaderno', 'cultivos', 'calculos'):
            with self.subTest(tipo=tipo):
                respuesta = self.get(tipo=tipo)
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.context['report_type'], tipo)
                self.assertContains(respuesta, 'Reportes del campo')

    def test_requiere_sesion(self):
        self.client.logout()
        self.assertEqual(self.get().status_code, 302)

    def test_un_predio_o_potrero_ajeno_se_ignora(self):
        self.labor(potrero=self.potrero_ajeno, usuario=self.vecino, nombre='Labor del vecino')
        respuesta = self.get(tipo='cuaderno', predio=self.ajeno.pk, potrero=self.potrero_ajeno.pk, incluir_pendientes=1)
        self.assertEqual(respuesta.context['report_filters']['predio'], '')
        self.assertEqual(respuesta.context['report_filters']['potrero'], '')
        self.assertNotContains(respuesta, 'Potrero Ajeno')
        self.assertNotContains(respuesta, 'Fundo Ajeno')
        filas = self.csv_de(tipo='cuaderno', predio=self.ajeno.pk, incluir_pendientes=1)
        self.assertNotIn('Potrero Ajeno', str(filas))

    def test_el_potrero_debe_ser_del_predio_elegido(self):
        respuesta = self.get(predio=self.lomas.pk, potrero=self.norte.pk)
        self.assertEqual(respuesta.context['report_filters']['potrero'], '')
        self.assertEqual(respuesta.context['summary_kpis']['potreros'], 1)

    def test_elegir_solo_potrero_fija_su_predio(self):
        respuesta = self.get(potrero=self.loma.pk)
        self.assertEqual(respuesta.context['report_filters']['predio'], str(self.lomas.pk))
        self.assertEqual(respuesta.context['summary_kpis']['predios'], 1)

    def test_fechas_invalidas_se_descartan_y_las_invertidas_se_ordenan(self):
        filtros = self.get(tipo='calculos', desde='no-es-fecha').context['report_filters']
        self.assertEqual(filtros['desde'], '')
        filtros = self.get(tipo='calculos', desde='2026-12-31', hasta='2026-01-01').context['report_filters']
        self.assertEqual((filtros['desde'], filtros['hasta']), ('2026-01-01', '2026-12-31'))

    def test_las_pestanas_conservan_los_filtros(self):
        respuesta = self.get(tipo='cuaderno', predio=self.roble.pk, desde='2026-01-01')
        for tab in respuesta.context['report_types']:
            self.assertIn(f'predio={self.roble.pk}', tab['url'])
            self.assertIn('desde=2026-01-01', tab['url'])

    def test_cuenta_sin_predios(self):
        nuevo = User.objects.create_user('nuevo', email='nuevo@example.com', password=CLAVE)
        self.client.force_login(nuevo)
        respuesta = self.get()
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Todavía no hay nada que reportar')
        self.assertNotContains(respuesta, 'class="report-charts"')


class ResumenTests(BaseReportes):
    def test_indicadores_y_estados_de_las_labores(self):
        self.labor(estado=Estado.PENDIENTE, fecha_programada=self.hoy - timedelta(days=3))
        self.labor(estado=Estado.PENDIENTE, fecha_programada=self.hoy + timedelta(days=3))
        self.labor(estado=Estado.COMPLETADA, fecha_realizada=self.hoy)
        self.labor(estado=Estado.CANCELADA)
        self.labor(potrero=self.potrero_ajeno, usuario=self.vecino, estado=Estado.COMPLETADA)
        k = self.get().context['summary_kpis']
        self.assertEqual((k['predios'], k['potreros'], k['con_cultivo']), (2, 3, 2))
        self.assertEqual(k['superficie'], Decimal('15'))
        self.assertEqual((k['pendientes'], k['vencidas'], k['completadas'], k['canceladas']), (2, 1, 1, 1))

    def test_superficie_asignada_y_porcentaje(self):
        grafico = self.get().context['surface_chart']
        self.assertEqual(grafico['asignada'], Decimal('9'))
        self.assertEqual(grafico['libre'], Decimal('6'))
        self.assertAlmostEqual(grafico['pct'], 60.0)

    def test_cultivos_sin_contar_temporadas_historicas_dos_veces(self):
        TemporadaCultivo.objects.create(potrero=self.norte, cultivo=self.maiz)
        TemporadaCultivo.objects.create(potrero=self.norte, cultivo=self.trigo)
        cultivos = {item['name']: item['ha'] for item in self.get().context['crop_chart']}
        self.assertEqual(cultivos, {'Trigo': Decimal('4'), 'Maíz': Decimal('3'), 'Sin cultivo': Decimal('2')})


class CuadernoTests(BaseReportes):
    def test_completadas_por_fecha_real_y_pendientes_por_fecha_programada(self):
        hecha = self.labor(estado=Estado.COMPLETADA, fecha_programada=date(2026, 1, 5), fecha_realizada=date(2026, 3, 10))
        plan = self.labor(estado=Estado.PENDIENTE, fecha_programada=date(2026, 3, 20))
        self.labor(estado=Estado.COMPLETADA, fecha_programada=date(2026, 3, 5), fecha_realizada=date(2026, 5, 1))
        solo_hechas = self.get(tipo='cuaderno', desde='2026-03-01', hasta='2026-03-31').context['field_log']
        self.assertEqual([item.pk for item in solo_hechas], [hecha.pk])
        con_plan = self.get(tipo='cuaderno', desde='2026-03-01', hasta='2026-03-31', incluir_pendientes=1)
        self.assertEqual([item.pk for item in con_plan.context['field_log']], [hecha.pk, plan.pk])

    def test_insumos_aplicados_sin_mezclar_unidades_ni_contar_pendientes(self):
        comun = {'estado': Estado.COMPLETADA, 'fecha_realizada': self.hoy, 'insumo_otro': 'Urea'}
        self.labor(dosis=Decimal('100'), unidad_dosis='kg/ha', superficie_ha=Decimal('2'), **comun)
        self.labor(dosis=Decimal('50'), unidad_dosis='kg/ha', superficie_ha=Decimal('1'), **comun)
        self.labor(dosis=Decimal('3'), unidad_dosis='L/ha', superficie_ha=Decimal('1'), **comun)
        self.labor(insumo_otro='Urea', dosis=Decimal('999'), unidad_dosis='kg/ha', superficie_ha=Decimal('9'))
        grupos = {g['unit']: g for g in self.get(tipo='cuaderno').context['inputs_used']}
        self.assertEqual(set(grupos), {'kg', 'L'})
        self.assertEqual(grupos['kg']['cantidad'], Decimal('250'))
        self.assertEqual(grupos['kg']['aplicaciones'], 2)
        self.assertEqual(grupos['L']['cantidad'], Decimal('3'))

    def test_alertas_de_datos_incompletos(self):
        self.labor(estado=Estado.COMPLETADA, fecha_realizada=self.hoy, insumo_otro='Urea', responsable='')
        textos = ' '.join(a['text'] for a in self.get(tipo='cuaderno').context['field_alerts'])
        self.assertIn('sin dosis', textos)
        self.assertIn('sin responsable', textos)


class CultivosTests(BaseReportes):
    def test_linea_de_tiempo_solo_con_fechas_completas(self):
        TemporadaCultivo.objects.create(potrero=self.norte, cultivo=self.trigo, fecha_siembra=date(2025, 5, 1),
                                        fecha_cosecha=date(2025, 12, 1))
        TemporadaCultivo.objects.create(potrero=self.sur, cultivo=self.maiz)
        contexto = self.get(tipo='cultivos').context
        self.assertEqual(len(contexto['seasons']), 2)
        self.assertEqual(len(contexto['timeline']['rows']), 1)
        self.assertEqual(contexto['timeline']['sin_fechas'], 1)

    def test_sin_fechas_no_hay_linea_de_tiempo(self):
        TemporadaCultivo.objects.create(potrero=self.sur, cultivo=self.maiz)
        self.assertIsNone(self.get(tipo='cultivos').context['timeline'])


class CalculosTests(BaseReportes):
    def calculo(self, operacion=CalculoAgricola.Operacion.DOSIS, **resultado):
        return CalculoAgricola.objects.create(usuario=self.user, potrero=self.norte, operacion=operacion,
                                              entrada={'area_ha': 4}, resultado={'amount': 10, 'unit': 'kg', **resultado})

    def test_paginacion_y_csv_completo(self):
        for _ in range(CALCULOS_POR_PAGINA + 5):
            self.calculo()
        contexto = self.get(tipo='calculos').context
        self.assertEqual(contexto['calc_kpis']['total'], CALCULOS_POR_PAGINA + 5)
        self.assertEqual(len(contexto['calculations']), CALCULOS_POR_PAGINA)
        self.assertEqual(len(self.get(tipo='calculos', pagina=2).context['calculations']), 5)
        self.assertEqual(len(self.csv_de(tipo='calculos')), CALCULOS_POR_PAGINA + 5 + 1)  # + encabezado

    def test_indicadores_por_operacion_y_origen(self):
        Op = CalculoAgricola.Operacion
        self.calculo(Op.POBLACION_SEMILLA, simulation=True)
        self.calculo(Op.NUTRICION, origin='documented', source='INIA')
        self.calculo(Op.COBERTURA)
        k = self.get(tipo='calculos').context['calc_kpis']
        self.assertEqual((k['total'], k['semillas'], k['fertilizacion'], k['dosis_cobertura']), (3, 1, 1, 1))
        origenes = {c['origin_kind'] for c in self.get(tipo='calculos').context['calculations']}
        self.assertEqual(origenes, {'simulacion', 'documentado', 'usuario'})

    def test_cuenta_ajena_no_aparece(self):
        CalculoAgricola.objects.create(usuario=self.vecino, potrero=self.potrero_ajeno, operacion='dose',
                                       entrada={}, resultado={})
        self.assertEqual(self.get(tipo='calculos').context['calc_kpis']['total'], 0)


class ExportacionTests(BaseReportes):
    def test_csv_neutraliza_formulas_y_no_toca_numeros(self):
        self.assertEqual(csv_seguro('=HYPERLINK("x")'), '\'=HYPERLINK("x")')
        self.assertEqual(csv_seguro('@SUMA'), "'@SUMA")
        self.assertEqual(csv_seguro('-2,5'), '-2,5')
        self.assertEqual(csv_seguro('12,5 kg'), '12,5 kg')
        self.assertEqual(csv_seguro(7), 7)
        self.labor(estado=Estado.COMPLETADA, fecha_realizada=self.hoy, objetivo='=1+1')
        filas = self.csv_de(tipo='cuaderno')
        self.assertIn("'=1+1", filas[1])

    def test_csv_y_pantalla_tienen_las_mismas_filas(self):
        self.labor(estado=Estado.COMPLETADA, fecha_realizada=self.hoy)
        self.labor(estado=Estado.COMPLETADA, fecha_realizada=self.hoy, potrero=self.loma)
        pantalla = self.get(tipo='cuaderno', predio=self.roble.pk).context['row_count']
        filas = self.csv_de(tipo='cuaderno', predio=self.roble.pk)
        self.assertEqual(len(filas) - 1, pantalla)
        self.assertEqual(pantalla, 1)

    def test_pdf_de_cada_reporte(self):
        for tipo in ('resumen', 'cuaderno', 'cultivos', 'calculos'):
            with self.subTest(tipo=tipo):
                respuesta = self.get(tipo=tipo, formato='pdf')
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta['Content-Type'], 'application/pdf')
                self.assertTrue(respuesta.content.startswith(b'%PDF'))
