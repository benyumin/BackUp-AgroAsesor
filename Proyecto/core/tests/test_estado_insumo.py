"""Procedencia SAG, ficha técnica y dosis como estados independientes (core/estado_insumo.py)."""

from datetime import date
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.catalog import insumo_payload
from core.estado_insumo import CON_REGISTROS_SAG, estados
from core.models import Insumo, RegistroListaSAG, RegistroPlaguicidaSAG, TipoInsumo
from core.sag import URL_LISTA_SAG
from core.tests.test_panel_gestion import PanelBase


class EstadoInsumoTests(PanelBase):
    def sag(self, nombre, vigente=True, **campos):
        datos = {'fabricante': 'Coagra', 'composicion_nutricional': 'Algas marinas', 'fuente_nombre': 'Lista SAG',
                 'fuente_url': URL_LISTA_SAG}
        datos.update(campos)
        insumo = Insumo.objects.create(nombre=nombre, tipo=self.fertilizante, **datos)
        RegistroListaSAG.objects.create(
            insumo=insumo, clave=nombre, nombre_comercial=nombre, clasificacion='fertilizante',
            fecha_lista=date(2026, 11, 9), archivo_fuente='lista.xlsx', en_lista_vigente=vigente,
        )
        return Insumo.objects.select_related('tipo', *CON_REGISTROS_SAG).get(pk=insumo.pk)

    def manual(self, nombre, **campos):
        insumo = Insumo.objects.create(nombre=nombre, tipo=self.fertilizante, **campos)
        return Insumo.objects.select_related('tipo', *CON_REGISTROS_SAG).get(pk=insumo.pk)

    def resumen(self, insumo):
        e = estados(insumo)
        return e['procedencia'], e['sag'], e['ficha'], e['dosis']

    def test_1_sag_vigente_con_ficha_incompleta(self):
        insumo = self.sag('Agriful', composicion_nutricional='')
        self.assertEqual(self.resumen(insumo), ('sag_organica', 'vigente', 'incompleta', 'no_documentada'))
        self.assertEqual(estados(insumo)['faltan'], ['composición'])

    def test_1b_sag_vigente_completo_pero_sin_revisar_queda_pendiente(self):
        self.assertEqual(self.resumen(self.sag('Alga 600'))[2], 'pendiente')

    def test_2_sag_vigente_con_ficha_verificada(self):
        insumo = self.sag('Algachem', estado_verificacion='verified')
        self.assertEqual(self.resumen(insumo)[:3], ('sag_organica', 'vigente', 'verificada'))

    def test_3_retirado_de_la_lista_es_historico_sin_tocar_la_vigencia_en_agroasesor(self):
        insumo = self.sag('Viejo', vigente=False)
        self.assertEqual(self.resumen(insumo)[1], 'historico')
        self.assertTrue(insumo.vigente)

    def test_4_manual_sin_fuente_es_incompleto(self):
        insumo = self.manual('Casero', fabricante='X', composicion_nutricional='N')
        self.assertEqual(self.resumen(insumo)[:3], ('manual', 'sin_registro', 'incompleta'))
        self.assertEqual(estados(insumo)['faltan'], ['fuente'])

    def test_5_manual_con_fuente_queda_pendiente(self):
        insumo = self.manual(
            'Con fuente', fabricante='X', composicion_nutricional='N', fuente_nombre='Ficha del fabricante',
            fuente_url='https://example.com/ficha',
        )
        self.assertEqual(self.resumen(insumo)[:3], ('manual', 'sin_registro', 'pendiente'))

    def test_6_y_7_dosis_documentada_solo_con_respaldo(self):
        sin_dosis = self.sag('Sin dosis', estado_verificacion='verified')
        self.assertEqual(self.resumen(sin_dosis)[3], 'no_documentada')
        con_dosis = self.sag(
            'Con dosis', estado_verificacion='verified', dosis_hectarea=Decimal('2'), unidad_dosis='L/ha',
            dosis_verificada=True, dosis_fuente='Etiqueta', fecha_verificacion=date(2026, 12, 1),
        )
        self.assertEqual(self.resumen(con_dosis)[3], 'documentada')
        self.assertTrue(con_dosis.dosis_con_fuente)

    def test_plaguicida_y_restringido(self):
        plaguicida = TipoInsumo.objects.create(nombre='Fungicida')
        insumo = Insumo.objects.create(nombre='Fungi', tipo=plaguicida, estado_verificacion='restricted')
        RegistroPlaguicidaSAG.objects.create(
            insumo=insumo, numero_sag='1234', nombre_comercial='Fungi', aptitud='Fungicida',
            fecha_planilla=date(2026, 10, 26), archivo_fuente='p.xlsx', url_fuente='https://www.sag.gob.cl',
            en_planilla_vigente=True,
        )
        insumo = Insumo.objects.select_related('tipo', *CON_REGISTROS_SAG).get(pk=insumo.pk)
        self.assertEqual(self.resumen(insumo)[:3], ('sag_plaguicidas', 'vigente', 'restringida'))

    def test_panel_insumos_columnas_filtro_y_sin_n_mas_1(self):
        self.sag('Agriful')
        self.sag('Viejo', vigente=False)
        self.manual('Casero')
        url = reverse('admin_insumos')
        respuesta = self.client.get(url, {'estado': 'todos'})
        self.assertContains(respuesta, 'Estado SAG')
        self.assertContains(respuesta, 'Ficha técnica')
        self.assertContains(respuesta, 'Histórico')
        self.assertContains(respuesta, 'Sin registro SAG')
        self.assertNotContains(respuesta, 'Información no verificada</span>')
        nombres = lambda r: {f['titulo'] for f in r.context['filas']}  # noqa: E731
        self.assertEqual(nombres(self.client.get(url, {'estado': 'todos', 'sag': 'vigente'})), {'Agriful'})
        self.assertEqual(nombres(self.client.get(url, {'estado': 'todos', 'sag': 'historico'})), {'Viejo'})
        with CaptureQueriesContext(connection) as pocas:
            self.client.get(url, {'estado': 'todos'})
        for n in range(5):
            self.sag(f'Extra {n}')
        with CaptureQueriesContext(connection) as muchas:
            self.client.get(url, {'estado': 'todos'})
        self.assertEqual(len(pocas), len(muchas))

    def test_ficha_admin_muestra_los_cuatro_conceptos(self):
        insumo = self.sag('Agriful', composicion_nutricional='')
        respuesta = self.client.get(reverse('admin_insumo_ficha', args=[insumo.pk]))
        for texto in ('SAG (lista orgánica)', 'SAG vigente', 'Información incompleta', 'falta: composición',
                      'No documentada'):
            self.assertContains(respuesta, texto)

    def test_catalogo_usa_la_relacion_real_y_no_la_url(self):
        falso = self.manual('Con URL del SAG', fuente_url=URL_LISTA_SAG)
        datos = insumo_payload(falso)
        self.assertEqual((datos['origin'], datos['sagStatus']), ('manual', 'sin_registro'))
        self.assertNotIn('sagRegistered', datos)
        real = insumo_payload(self.sag('Agriful'))
        self.assertEqual((real['originLabel'], real['sagStatusLabel'], real['sheetLabel']),
                         ('SAG (lista orgánica)', 'Vigente', 'Pendiente de verificación'))
        self.assertFalse(real['verified'])


class ListaInsumosLimitadaTests(PanelBase):
    def test_maximo_50_en_5_paginas_y_categorias_mezcladas(self):
        fungicida = TipoInsumo.objects.create(nombre='Fungicida')
        for n in range(40):
            Insumo.objects.create(nombre=f'Fert {n:02}', tipo=self.fertilizante)
            Insumo.objects.create(nombre=f'Fungi {n:02}', tipo=fungicida)
        url = reverse('admin_insumos')
        primera = self.client.get(url)
        self.assertEqual(len(primera.context['filas']), 10)
        self.assertEqual(primera.context['pagina'].paginator.num_pages, 5)
        tipos = {f['celdas'][1]['texto'] for f in primera.context['filas']}
        self.assertEqual(tipos, {'Fertilizante', 'Fungicida'})
        self.assertContains(primera, 'Se muestran 50 de 80 productos')
        self.assertEqual(len(self.client.get(url, {'pagina': 9}).context['filas']), 10)  # página fuera de rango: la última
        buscado = self.client.get(url, {'q': 'Fungi 39'})
        self.assertEqual([f['titulo'] for f in buscado.context['filas']], ['Fungi 39'])
