"""Catálogo de productos (Django): tarjetas por categoría, filtros, búsqueda, ficha técnica, PDF, calculadoras e
importación del SAG.

Corren sobre la base temporal que crea Django para las pruebas (SQLite aislada): no tocan Supabase ni la base oficial.
Hay que arrancarlas siempre con ``DATABASE_URL`` apuntando a SQLite (sin esa variable, Django usaría la base del
archivo ``.env``):

    DATABASE_URL=sqlite:////tmp/pruebas.sqlite3 python manage.py test core.tests.test_catalogo

Las pruebas que usan los Excel reales del SAG se omiten si los archivos no están en ``data/sag/``.
"""

import json
import re
import unittest
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils.text import slugify

from core import sag, sag_plaguicidas
from core.catalogo_ficha import ficha_producto, formato_cl
from core.models import Cultivo, Insumo, RegistroListaSAG, RegistroPlaguicidaSAG, TipoInsumo
from core.templatetags.agro_assets import cifra

from .ayudas_catalogo import (
    AVISO_LISTA_ORGANICA_SIN_DOSIS,
    AVISO_PLAGUICIDA_SIN_DATOS,
    CATEGORIAS,
    FRASE_HISTORICA,
    MENSAJES_DE_DATOS_FALTANTES,
    PROHIBIDO_EN_LA_FICHA,
    SECCIONES_DE_LA_FICHA,
    avisos_de,
    celdas_con_relleno,
    celdas_vacias,
    datos_de_la_tarjeta,
    estados_de_la_tarjeta,
    faltantes_de,
    paginador_de,
    secciones_de,
    tarjetas_de_categoria,
    tarjetas_de_producto,
    texto_de_la_ficha,
    texto_visible,
)

try:
    from pypdf import PdfReader
except ImportError:  # pypdf no es una dependencia del proyecto: sin ella se omite la lectura del texto del PDF
    PdfReader = None

User = get_user_model()
FECHA_LISTA = date(2026, 11, 9)
FECHA_PLANILLA = date(2026, 10, 26)
DATOS_SAG = Path(__file__).resolve().parents[2] / 'data' / 'sag'
LISTA_ORGANICA = DATOS_SAG / '39. Fertilizantes y bioestimulantes_09112026.xlsx'
PLANILLA_VIGENTES = DATOS_SAG / 'Planilla general plaguicidas vigentes (26-10-26).xlsx'
PLANILLA_RESUMEN = DATOS_SAG / 'Plaguicidas Autorizados - resumen al 01-10-2025.xlsx'
TIPOS_DE_EJEMPLO = (
    'Fertilizante', 'Bioestimulante', 'Enmienda', 'Otros', 'Herbicida', 'Fungicida', 'Insecticida', 'Acaricida', 'Semilla'
)


class ClienteDelCatalogo:
    """Entra con una cuenta de agricultora y ofrece las lecturas que usan casi todas las pruebas."""

    def setUp(self):
        self.client.force_login(self.user)

    def get(self, ruta='/productos/', **parametros):
        respuesta = self.client.get(ruta, parametros)
        self.assertEqual(respuesta.status_code, 200, (ruta, parametros))
        return respuesta

    def nombres(self, respuesta):
        """Nombres de los productos de la página que se está viendo."""
        return [producto.nombre for producto in respuesta.context['products_page']]

    def todos_los_nombres(self, **parametros):
        """Nombres de todos los productos que da una búsqueda, recorriendo todas sus páginas."""
        nombres, pagina = [], 1
        while True:
            respuesta = self.get(pagina=pagina, **parametros)
            nombres += self.nombres(respuesta)
            if not respuesta.context['products_page'].has_next():
                return nombres
            pagina += 1


class CatalogoBase(ClienteDelCatalogo, TestCase):
    """Doce productos: 3 fertilizantes, 2 bioestimulantes, 5 fitosanitarios, 1 semilla y 1 de otro tipo.

    Mezclan los tres orígenes que tiene el catálogo: curados por el administrador (con y sin dosis verificada),
    de la lista SAG orgánica (vigentes e históricos) y de la planilla SAG de plaguicidas.
    """

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('agricultora', email='agricultora@example.com', password='Clave-segura-123')
        cls.tipos = {nombre: TipoInsumo.objects.get_or_create(nombre=nombre)[0] for nombre in TIPOS_DE_EJEMPLO}
        cls.trigo = Cultivo.objects.get_or_create(nombre='Trigo')[0]
        # Fertilizantes (3)
        cls.urea = cls.curado(
            'Fertilizante', 'Urea Perla', fabricante='Agro Uno', composicion_nutricional='46% de nitrógeno',
            nitrogeno_pct=Decimal('46'), dosis_hectarea=Decimal('100'), unidad_dosis='kg/ha',
            estado_verificacion='verified', dosis_verificada=True, dosis_fuente='INIA, boletín de fertilización',
            fuente_nombre='INIA', fuente_url='https://example.com/urea', fecha_verificacion=date(2026, 11, 20),
        )
        cls.humus = cls.de_la_lista('Humus Líquido Andino', 'Orgánicos del Sur', 'Ácidos húmicos\nMateria orgánica')
        cls.historico = cls.de_la_lista('Abono Histórico', 'Campo Viejo', 'Materia orgánica', vigente=False)
        # Bioestimulantes (2)
        cls.bioraiz = cls.de_la_lista('BioRaíz', 'Biotecnología Austral', 'Bacillus subtilis', funcion='Bioestimulante')
        cls.alga = cls.curado('Bioestimulante', 'Alga Marina Plus', fabricante='Mar Chile')
        # Fitosanitarios (5): el acaricida cuenta con los insecticidas
        cls.herbimax = cls.de_la_planilla('3121', 'Herbimax 480', 'Química Andina Ltda.', 'Glifosato')
        cls.maleza = cls.curado('Herbicida', 'Maleza Cero', fabricante='Campo Seguro')
        cls.fungipro = cls.curado('Fungicida', 'Fungipro', fabricante='Campo Seguro')
        cls.insectomax = cls.curado('Insecticida', 'Insectomax', fabricante='Campo Seguro')
        cls.acarex = cls.de_la_planilla('5120', 'Acarex', 'Química Andina Ltda.', 'Abamectina', aptitud='Acaricida')
        # Semilla (1) y otro insumo (1)
        cls.semilla = cls.curado('Semilla', 'Semilla de trigo Pandora', cultivo=cls.trigo, variedad_semilla='Pandora')
        cls.cal = cls.curado('Otros', 'Cal agrícola', fabricante='Minera Sur')

    @classmethod
    def curado(cls, tipo, nombre, **campos):
        return Insumo.objects.create(tipo=cls.tipos[tipo], nombre=nombre, **campos)

    @classmethod
    def de_la_lista(cls, nombre, fabricante, sustancia, funcion='Fertilizante', vigente=True):
        """Producto tal como lo deja la importación de la lista SAG orgánica."""
        fila = fila_lista(nombre, fabricante, sustancia, funcion)
        clasificacion = sag.clasificar(funcion)
        insumo = Insumo.objects.create(
            tipo=cls.tipos[sag.TIPO_POR_CLASIFICACION[clasificacion]],
            estado_verificacion='unverified',
            **sag.campos_insumo(fila, FECHA_LISTA),
        )
        RegistroListaSAG.objects.create(
            insumo=insumo,
            clave=sag.huella(nombre, fabricante, sustancia),
            clasificacion=clasificacion,
            fecha_lista=FECHA_LISTA,
            archivo_fuente='lista.xlsx',
            url_fuente=sag.URL_LISTA_SAG,
            en_lista_vigente=vigente,
            **fila,
        )
        return insumo

    @classmethod
    def de_la_planilla(cls, numero, nombre, titular, sustancias, aptitud='Herbicida'):
        """Producto tal como lo deja la importación de la planilla SAG de plaguicidas."""
        fila = fila_plaguicida(numero, nombre, titular, sustancias, aptitud)
        insumo = Insumo.objects.create(
            tipo=cls.tipos[sag_plaguicidas.tipo_de_aptitud(aptitud)],
            estado_verificacion='unverified',
            **sag_plaguicidas.campos_insumo(fila, FECHA_PLANILLA),
        )
        RegistroPlaguicidaSAG.objects.create(
            insumo=insumo,
            fecha_planilla=FECHA_PLANILLA,
            archivo_fuente='planilla.xlsx',
            url_fuente=sag_plaguicidas.URL_PLAGUICIDAS_SAG,
            en_planilla_vigente=True,
            **fila,
        )
        return insumo


def tipo_de(nombre):
    """El tipo de insumo con ese nombre (se crea si todavía no existe)."""
    return TipoInsumo.objects.get_or_create(nombre=nombre)[0]


def fila_lista(nombre, fabricante='Empresa Uno', sustancia='Nitrógeno', funcion='Fertilizante', observaciones=''):
    """Una fila de la lista SAG orgánica, con la forma que entrega ``leer_lista_sag``."""
    return {
        'numero_lista': 1,
        'nombre_comercial': nombre,
        'sustancia_activa': sustancia,
        'fabricante': fabricante,
        'funcion': funcion,
        'fecha_autorizacion': None,
        'observaciones': observaciones,
    }


def fila_plaguicida(numero, nombre, titular='Empresa Dos', sustancias='Glifosato', aptitud='Herbicida'):
    """Una fila de la planilla SAG de plaguicidas, con la forma que entrega ``leer_planillas``."""
    return {
        'numero_sag': numero,
        'nombre_comercial': nombre,
        'titular': titular,
        'sustancias_activas': sustancias,
        'concentracion': '480 g/L',
        'aptitud': aptitud,
        'formulacion': 'SL',
        'anio_primera_autorizacion': 2015,
        'anio_vencimiento': 2030,
    }


# ---------------------------------------------------------------------------------------------------------------
# Las cinco tarjetas de categoría
# ---------------------------------------------------------------------------------------------------------------


class TarjetasDeCategoriaTests(CatalogoBase):
    def test_son_cinco_tarjetas_con_el_total_real_de_la_base_de_datos(self):
        respuesta = self.get()
        tarjetas = respuesta.context['category_cards']
        self.assertEqual([tarjeta['clave'] for tarjeta in tarjetas], CATEGORIAS)
        self.assertEqual([tarjeta['total'] for tarjeta in tarjetas], [3, 2, 5, 1, 1])
        self.assertEqual(sum(tarjeta['total'] for tarjeta in tarjetas), Insumo.objects.count())
        self.assertEqual(respuesta.context['product_total'], 12)
        bloques = tarjetas_de_categoria(respuesta.content.decode())
        self.assertEqual(len(bloques), 5)
        for bloque, tarjeta in zip(bloques, tarjetas):
            self.assertIn('data-lucide="%s"' % tarjeta['icono'], bloque)
            self.assertIn('<strong>%d</strong>' % tarjeta['total'], bloque)
            self.assertIn(tarjeta['etiqueta'], bloque)
            self.assertIn('href="%s"' % tarjeta['url'].replace('&', '&amp;'), bloque)

    def test_las_tarjetas_tienen_el_mismo_diseno_y_un_icono_distinto(self):
        tarjetas = self.get().context['category_cards']
        self.assertEqual(len({tarjeta['icono'] for tarjeta in tarjetas}), 5)
        for bloque in tarjetas_de_categoria(self.get().content.decode()):
            self.assertIn('class="category-icon"', bloque)
            self.assertIn('class="category-name"', bloque)

    def test_el_conteo_no_depende_de_los_filtros(self):
        respuesta = self.get(categoria='fitosanitarios', q='herbimax')
        self.assertEqual([tarjeta['total'] for tarjeta in respuesta.context['category_cards']], [3, 2, 5, 1, 1])
        self.assertEqual(respuesta.context['product_count'], 1)
        self.assertIn('1 producto de 12 en el catálogo', texto_visible(respuesta.content.decode()))

    def test_el_conteo_cambia_cuando_cambia_la_base_de_datos(self):
        Insumo.objects.filter(pk=self.cal.pk).delete()
        self.curado('Semilla', 'Semilla de avena', variedad_semilla='Supernova')
        self.curado('Semilla', 'Semilla de maíz', variedad_semilla='Dulce')
        totales = [tarjeta['total'] for tarjeta in self.get().context['category_cards']]
        self.assertEqual(totales, [3, 2, 5, 3, 0])

    def test_al_tocar_una_tarjeta_se_filtra_y_queda_marcada(self):
        respuesta = self.get(categoria='semillas')
        activas = [tarjeta['clave'] for tarjeta in respuesta.context['category_cards'] if tarjeta['activa']]
        self.assertEqual(activas, ['semillas'])
        html = respuesta.content.decode()
        self.assertEqual(len(re.findall(r'class="category-card is-active"', html)), 1)
        self.assertIn('aria-current="true"', html)
        # Tocarla otra vez quita el filtro.
        activa = next(tarjeta for tarjeta in respuesta.context['category_cards'] if tarjeta['activa'])
        self.assertNotIn('categoria=', activa['url'])

    def test_cambiar_de_categoria_conserva_la_busqueda_y_los_filtros_pero_vuelve_a_la_pagina_uno(self):
        respuesta = self.get(q='agro', estado='unverified', pagina=2)
        for tarjeta in respuesta.context['category_cards']:
            self.assertIn('q=agro', tarjeta['url'])
            self.assertIn('estado=unverified', tarjeta['url'])
            self.assertNotIn('pagina=', tarjeta['url'])
        fertilizantes = next(t for t in respuesta.context['category_cards'] if t['clave'] == 'fertilizantes')
        self.assertIn('categoria=fertilizantes', fertilizantes['url'])

    def test_los_fitosanitarios_se_pueden_separar_por_tipo(self):
        respuesta = self.get(categoria='fitosanitarios')
        filas = respuesta.context['subtype_pills']
        self.assertEqual([(fila['clave'], fila['total']) for fila in filas],
                         [('', 5), ('herbicide', 2), ('fungicide', 1), ('insecticide', 2)])
        self.assertEqual(self.get(categoria='fertilizantes').context['subtype_pills'], [])


# ---------------------------------------------------------------------------------------------------------------
# Filtros, orden y búsqueda
# ---------------------------------------------------------------------------------------------------------------


class FiltrosDelCatalogoTests(CatalogoBase):
    def assertNombres(self, esperados, **parametros):
        self.assertEqual(sorted(self.todos_los_nombres(**parametros)), sorted(esperados), parametros)
        self.assertEqual(self.get(**parametros).context['product_count'], len(esperados), parametros)

    def test_sin_filtros_estan_todos_ordenados_por_nombre(self):
        nombres = self.todos_los_nombres()
        self.assertEqual(len(nombres), 12)
        self.assertEqual(nombres, sorted(nombres, key=str.lower))

    def test_cada_categoria_muestra_solo_sus_productos(self):
        self.assertNombres(['Urea Perla', 'Humus Líquido Andino', 'Abono Histórico'], categoria='fertilizantes')
        self.assertNombres(['BioRaíz', 'Alga Marina Plus'], categoria='bioestimulantes')
        self.assertNombres(
            ['Herbimax 480', 'Maleza Cero', 'Fungipro', 'Insectomax', 'Acarex'], categoria='fitosanitarios'
        )
        self.assertNombres(['Semilla de trigo Pandora'], categoria='semillas')
        self.assertNombres(['Cal agrícola'], categoria='otros')

    def test_los_fitosanitarios_se_filtran_por_tipo(self):
        self.assertNombres(['Herbimax 480', 'Maleza Cero'], categoria='fitosanitarios', subtipo='herbicide')
        self.assertNombres(['Fungipro'], categoria='fitosanitarios', subtipo='fungicide')
        # Los acaricidas se cuentan con los insecticidas.
        self.assertNombres(['Insectomax', 'Acarex'], categoria='fitosanitarios', subtipo='insecticide')

    def test_los_enlaces_antiguos_por_categoria_siguen_funcionando(self):
        respuesta = self.get(categoria='herbicide')
        self.assertEqual(respuesta.context['product_filters']['categoria'], 'fitosanitarios')
        self.assertEqual(respuesta.context['product_filters']['subtipo'], 'herbicide')
        self.assertNombres(['Herbimax 480', 'Maleza Cero'], categoria='herbicide')
        self.assertNombres(['Semilla de trigo Pandora'], categoria='seed')

    def test_una_categoria_desconocida_no_filtra_nada(self):
        self.assertEqual(self.get(categoria='inventada').context['product_count'], 12)

    def test_el_tipo_solo_vale_dentro_de_fitosanitarios(self):
        self.assertEqual(self.get(categoria='fertilizantes', subtipo='herbicide').context['product_count'], 3)

    def test_filtro_por_estado_de_verificacion(self):
        self.assertNombres(['Urea Perla'], estado='verified')
        self.assertEqual(self.get(estado='unverified').context['product_count'], 11)

    def test_filtro_por_lista_sag_organica(self):
        self.assertNombres(['Humus Líquido Andino', 'BioRaíz'], sag='incluidos')
        # «Sin registro en la lista»: lo que nunca estuvo en ella. Un producto que ya salió conserva su registro
        # histórico, así que no cuenta aquí (3 con registro: 2 vigentes y 1 histórico; los otros 9 no tienen).
        self.assertEqual(self.get(sag='no_incluidos').context['product_count'], 9)

    def test_filtro_por_funcion_declarada_en_la_lista(self):
        self.assertNombres(['BioRaíz'], funcion_sag='bioestimulante')
        self.assertNombres(['Humus Líquido Andino', 'Abono Histórico'], funcion_sag='fertilizante')

    def test_solo_los_calculables_tienen_dosis_verificada(self):
        self.assertNombres(['Urea Perla'], solo_calculables='1')

    def test_orden_por_verificacion_y_por_categoria(self):
        self.assertEqual(self.todos_los_nombres(orden='verificacion')[0], 'Urea Perla')
        self.assertEqual(self.todos_los_nombres(orden='categoria')[:2], ['Alga Marina Plus', 'BioRaíz'])


class BusquedaDelCatalogoTests(CatalogoBase):
    def buscar(self, texto, **otros):
        return self.todos_los_nombres(q=texto, **otros)

    def test_por_nombre_sin_importar_las_mayusculas(self):
        self.assertEqual(self.buscar('herbimax'), ['Herbimax 480'])
        self.assertEqual(self.buscar('HERBIMAX'), ['Herbimax 480'])
        self.assertEqual(self.buscar('Humus Líquido'), ['Humus Líquido Andino'])

    def test_por_fabricante(self):
        self.assertEqual(self.buscar('Orgánicos del Sur'), ['Humus Líquido Andino'])
        self.assertEqual(self.buscar('Agro Uno'), ['Urea Perla'])
        self.assertEqual(self.buscar('Mar Chile'), ['Alga Marina Plus'])

    def test_por_ingrediente_activo_composicion_y_numero_sag(self):
        self.assertEqual(self.buscar('glifosato'), ['Herbimax 480'])
        self.assertEqual(self.buscar('abamectina'), ['Acarex'])
        self.assertEqual(self.buscar('Bacillus'), ['BioRaíz'])
        self.assertEqual(self.buscar('Ácidos húmicos'), ['Humus Líquido Andino'])
        self.assertEqual(self.buscar('3121'), ['Herbimax 480'])

    def test_por_variedad_de_semilla(self):
        self.assertEqual(self.buscar('Pandora'), ['Semilla de trigo Pandora'])

    def test_la_descripcion_que_arma_la_importacion_no_cuenta(self):
        # «Función declarada en la lista SAG…» y «Aptitud declarada por el SAG…» están en todos los importados.
        self.assertEqual(self.buscar('lista'), [])
        self.assertEqual(self.buscar('Función declarada'), [])
        self.assertEqual(self.buscar('Aptitud declarada'), [])

    def test_la_descripcion_escrita_por_una_persona_si_cuenta(self):
        Insumo.objects.filter(pk=self.alga.pk).update(descripcion='Extracto de algas para frutales')
        self.assertEqual(self.buscar('frutales'), ['Alga Marina Plus'])

    def test_sin_resultados_se_dice_y_se_ofrece_ver_todo(self):
        respuesta = self.get(q='zzzz')
        self.assertEqual(respuesta.context['product_count'], 0)
        texto = texto_visible(respuesta.content.decode())
        self.assertIn('No hay productos con esos filtros', texto)
        self.assertIn('Ver todo el catálogo', texto)
        self.assertEqual(tarjetas_de_producto(respuesta.content.decode()), {})

    def test_la_busqueda_se_combina_con_la_categoria(self):
        self.assertEqual(self.buscar('bio', categoria='bioestimulantes'), ['BioRaíz'])
        self.assertEqual(self.buscar('bio', categoria='semillas'), [])

    def test_la_busqueda_se_escribe_de_nuevo_en_el_formulario(self):
        html = self.get(q='herbimax').content.decode()
        self.assertIn('name="q"', html)
        self.assertIn('value="herbimax"', html)


# ---------------------------------------------------------------------------------------------------------------
# Paginación: cinco productos por página y, como máximo, seis páginas por lista
# ---------------------------------------------------------------------------------------------------------------


class PaginacionDelCatalogoTests(ClienteDelCatalogo, TestCase):
    """Cinco productos por página y, como máximo, seis páginas por lista (30 fichas). Los demás productos no se
    borran: se encuentran buscando por nombre o fabricante, o filtrando."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('agricultora', email='agricultora@example.com', password='Clave-segura-123')
        fertilizante, herbicida, semilla = (tipo_de(nombre) for nombre in ('Fertilizante', 'Herbicida', 'Semilla'))
        # 40 fertilizantes (el último, de un fabricante que no tiene ningún otro), 12 herbicidas y 3 semillas.
        for n in range(1, 41):
            fabricante = 'Laboratorio Zeta' if n == 40 else 'Fábrica Norte' if n % 2 else 'Fábrica Sur'
            Insumo.objects.create(tipo=fertilizante, nombre='Abono %02d' % n, fabricante=fabricante)
        for n in range(1, 13):
            Insumo.objects.create(tipo=herbicida, nombre='Herbi %02d' % n, fabricante='Campo Seguro')
        for n in range(1, 4):
            Insumo.objects.create(tipo=semilla, nombre='Semilla %d' % n, variedad_semilla='Variedad %d' % n)

    def abonos(self, desde, hasta):
        return ['Abono %02d' % n for n in range(desde, hasta + 1)]

    def test_son_cinco_por_pagina_y_seis_paginas_como_maximo(self):
        respuesta = self.get(categoria='fertilizantes')
        pagina = respuesta.context['products_page']
        self.assertEqual((pagina.paginator.per_page, pagina.paginator.num_pages), (5, 6))
        self.assertEqual(self.nombres(respuesta), self.abonos(1, 5))
        self.assertEqual(len(tarjetas_de_producto(respuesta.content.decode())), 5)

    def test_se_recorren_las_primeras_treinta_fichas_sin_repetir_ni_saltar(self):
        self.assertEqual(self.todos_los_nombres(categoria='fertilizantes'), self.abonos(1, 30))

    def test_nunca_hay_una_pagina_siete(self):
        for pedida in ('7', '99'):
            with self.subTest(pagina=pedida):
                respuesta = self.get(categoria='fertilizantes', pagina=pedida)
                self.assertEqual(respuesta.context['products_page'].number, 6)
                self.assertEqual(self.nombres(respuesta), self.abonos(26, 30))
        self.assertEqual(self.get(categoria='fertilizantes', pagina='abc').context['products_page'].number, 1)

    def test_se_dice_la_pagina_actual_y_el_total(self):
        html = self.get(categoria='fertilizantes', pagina=2).content.decode()
        self.assertIn('Página 2 de 6', texto_visible(html))
        datos = paginador_de(html)
        self.assertEqual(datos['actual'], [2])
        self.assertEqual(datos['numeros'], [1, 2, 3, 4, 5, 6])
        self.assertTrue(datos['anterior'] and datos['siguiente'])

    def test_en_la_primera_y_en_la_ultima_pagina_falta_el_botón_que_no_corresponde(self):
        primera = paginador_de(self.get(categoria='fertilizantes').content.decode())
        self.assertEqual((primera['anterior'], primera['siguiente'], primera['actual']), (False, True, [1]))
        ultima = paginador_de(self.get(categoria='fertilizantes', pagina=6).content.decode())
        self.assertEqual((ultima['anterior'], ultima['siguiente'], ultima['actual']), (True, False, [6]))

    def test_se_avisa_cuando_hay_mas_productos_que_los_que_se_alcanzan(self):
        texto = texto_visible(self.get(categoria='fertilizantes').content.decode())
        self.assertIn('Se muestran los primeros 30 de 40 productos.', texto)
        self.assertIn('busca por nombre o fabricante o usa los filtros', texto)
        # Hasta 30 resultados se ven todos y no se avisa nada.
        self.assertNotIn('Se muestran los primeros', texto_visible(self.get(categoria='fitosanitarios').content.decode()))

    def test_con_pocos_resultados_no_hay_paginador(self):
        self.assertIsNone(paginador_de(self.get(categoria='semillas').content.decode()))
        self.assertEqual(self.get(categoria='semillas').context['products_page'].paginator.num_pages, 1)

    def test_doce_resultados_son_tres_paginas(self):
        datos = paginador_de(self.get(categoria='fitosanitarios').content.decode())
        self.assertEqual(datos['numeros'], [1, 2, 3])
        self.assertEqual(self.todos_los_nombres(categoria='fitosanitarios'), ['Herbi %02d' % n for n in range(1, 13)])

    def test_la_busqueda_y_los_filtros_se_conservan_en_todos_los_enlaces(self):
        respuesta = self.get(q='abono', categoria='fertilizantes', orden='categoria', estado='unverified', pagina=2)
        datos = paginador_de(respuesta.content.decode())
        self.assertEqual(len(datos['enlaces']), 7)  # Anterior, las cinco páginas que no son la actual y Siguiente
        for enlace in datos['enlaces']:
            for esperado in ('q=abono', 'categoria=fertilizantes', 'orden=categoria', 'estado=unverified'):
                self.assertIn(esperado, enlace)
        self.assertTrue(any('pagina=3' in enlace for enlace in datos['enlaces']))
        # La página 1 no necesita el parámetro.
        self.assertTrue(any('pagina=' not in enlace for enlace in datos['enlaces']))

    def test_las_tarjetas_de_categoria_vuelven_a_la_pagina_uno(self):
        for tarjeta in self.get(categoria='fertilizantes', pagina=3).context['category_cards']:
            self.assertNotIn('pagina=', tarjeta['url'])

    def test_los_productos_fuera_del_tope_se_encuentran_buscando_por_fabricante(self):
        # «Abono 40» es el 40.º por nombre: no está en las seis páginas del listado completo…
        self.assertNotIn('Abono 40', self.todos_los_nombres(categoria='fertilizantes'))
        # …pero la búsqueda lo encuentra, y sigue allí con el filtro de categoría puesto.
        self.assertEqual(self.todos_los_nombres(q='Laboratorio Zeta'), ['Abono 40'])
        self.assertEqual(self.todos_los_nombres(q='Zeta', categoria='fertilizantes'), ['Abono 40'])
        # Una búsqueda con 20 resultados cabe entera en las páginas.
        self.assertEqual(self.todos_los_nombres(q='Fábrica Norte'), ['Abono %02d' % n for n in range(1, 40, 2)])

    def test_el_total_real_sigue_en_la_barra_de_resultados_y_en_las_tarjetas(self):
        respuesta = self.get(categoria='fertilizantes')
        self.assertEqual((respuesta.context['product_count'], respuesta.context['product_total']), (40, 55))
        totales = {tarjeta['clave']: tarjeta['total'] for tarjeta in respuesta.context['category_cards']}
        self.assertEqual(totales['fertilizantes'], 40)
        self.assertIn('40 productos de 55 en el catálogo', texto_visible(respuesta.content.decode()))

    def test_nada_se_borra_para_cumplir_el_tope(self):
        self.get(categoria='fertilizantes', pagina=6)
        self.assertEqual(Insumo.objects.count(), 55)

    def test_el_tope_tambien_vale_para_solo_los_calculables(self):
        for n in range(1, 36):
            Insumo.objects.create(
                tipo=tipo_de('Fertilizante'), nombre='Urea %02d' % n, fabricante='Agro Uno',
                composicion_nutricional='46% de nitrógeno', nitrogeno_pct=Decimal('46'),
                dosis_hectarea=Decimal('100'), unidad_dosis='kg/ha', estado_verificacion='verified',
                dosis_verificada=True, dosis_fuente='INIA, boletín de fertilización', fuente_nombre='INIA',
                fuente_url='https://example.com/urea', fecha_verificacion=date(2026, 11, 20),
            )
        respuesta = self.get(solo_calculables='1')
        self.assertEqual(respuesta.context['product_count'], 35)
        self.assertEqual(respuesta.context['products_page'].paginator.num_pages, 6)
        self.assertEqual(self.todos_los_nombres(solo_calculables='1'), ['Urea %02d' % n for n in range(1, 31)])

    def test_el_orden_elegido_se_mantiene_entre_paginas(self):
        nombres = self.todos_los_nombres(orden='categoria')
        self.assertEqual(len(nombres), 30)
        self.assertEqual(len(set(nombres)), 30)


# ---------------------------------------------------------------------------------------------------------------
# Tarjetas de producto
# ---------------------------------------------------------------------------------------------------------------


class TarjetasDeProductoTests(CatalogoBase):
    def tarjeta(self, producto):
        html = self.get(q=producto.nombre).content.decode()
        tarjetas = tarjetas_de_producto(html)
        self.assertIn(producto.nombre, tarjetas, list(tarjetas))
        return tarjetas[producto.nombre]

    def test_producto_de_la_lista_sag_vigente(self):
        bloque = self.tarjeta(self.humus)
        self.assertIn('Fertilizantes', bloque)
        self.assertEqual(
            datos_de_la_tarjeta(bloque),
            [('Fabricante / distribuidor', 'Orgánicos del Sur'), ('Sustancia activa', 'Ácidos húmicos; Materia orgánica')],
        )
        self.assertEqual(
            estados_de_la_tarjeta(bloque), [('ok', 'Lista SAG orgánica vigente'), ('aviso', 'Sin dosis documentada')]
        )
        self.assertIn('Ver ficha', bloque)
        self.assertIn('href="/productos/%d/"' % self.humus.pk, bloque)
        self.assertIn('aria-label="Ver ficha de Humus Líquido Andino"', bloque)

    def test_producto_que_ya_no_figura_en_la_lista(self):
        bloque = self.tarjeta(self.historico)
        self.assertEqual(
            estados_de_la_tarjeta(bloque), [('aviso', 'Ya no figura en la lista SAG'), ('aviso', 'Sin dosis documentada')]
        )

    def test_plaguicida_de_la_planilla_usa_los_nombres_de_sus_datos(self):
        bloque = self.tarjeta(self.herbimax)
        self.assertEqual(
            datos_de_la_tarjeta(bloque),
            [('Titular de la autorización', 'Química Andina Ltda.'), ('Ingrediente activo', 'Glifosato')],
        )
        self.assertEqual(
            estados_de_la_tarjeta(bloque),
            [('ok', 'Registro SAG vigente · N° 3121'), ('aviso', 'Sin dosis documentada')],
        )
        self.assertIn('Insecticidas y acaricidas', self.tarjeta(self.acarex))

    def test_producto_sin_registro_sag_no_habla_de_listas(self):
        bloque = self.tarjeta(self.alga)
        self.assertEqual(datos_de_la_tarjeta(bloque), [('Fabricante', 'Mar Chile')])
        self.assertEqual(estados_de_la_tarjeta(bloque), [('aviso', 'Sin dosis documentada')])
        self.assertNotIn('SAG', bloque)

    def test_producto_con_dosis_verificada(self):
        bloque = self.tarjeta(self.urea)
        self.assertEqual(estados_de_la_tarjeta(bloque), [('ok', 'Dosis verificada')])
        self.assertIn(('Composición', '46% de nitrógeno'), datos_de_la_tarjeta(bloque))

    def test_la_semilla_muestra_su_variedad_y_no_inventa_un_fabricante(self):
        bloque = self.tarjeta(self.semilla)
        self.assertEqual(datos_de_la_tarjeta(bloque), [('Variedad', 'Pandora')])
        self.assertIn('Semillas', bloque)

    def test_un_dato_que_no_existe_no_se_muestra_ni_se_inventa(self):
        vacio = self.curado('Otros', 'Producto sin datos')
        bloque = self.tarjeta(vacio)
        self.assertEqual(datos_de_la_tarjeta(bloque), [])
        self.assertEqual(estados_de_la_tarjeta(bloque), [('aviso', 'Sin dosis documentada')])
        # Se revisa lo que la persona lee (en el HTML, «--» aparece en el nombre de las clases de los estados).
        texto = texto_visible(bloque)
        for relleno in ('--', 'No registrado', 'None'):
            self.assertNotIn(relleno, texto)

    def test_toda_tarjeta_tiene_categoria_nombre_y_boton_ver_ficha(self):
        respuesta = self.get()
        tarjetas = tarjetas_de_producto(respuesta.content.decode())
        self.assertEqual(len(tarjetas), len(respuesta.context['products_page'].object_list))
        self.assertTrue(tarjetas)
        for nombre, bloque in tarjetas.items():
            self.assertEqual(bloque.count('Ver ficha'), 2, nombre)  # el botón y su etiqueta accesible
            self.assertIn('class="product-category"', bloque, nombre)


# ---------------------------------------------------------------------------------------------------------------
# Ficha técnica
# ---------------------------------------------------------------------------------------------------------------


class FichaTecnicaTests(CatalogoBase):
    def ficha(self, producto):
        return self.get('/productos/%d/' % producto.pk)

    def test_tiene_siempre_las_cinco_secciones_en_orden(self):
        for producto in (self.humus, self.herbimax, self.alga, self.urea, self.semilla):
            with self.subTest(producto=producto.nombre):
                self.assertEqual(secciones_de(self.ficha(producto).content.decode()), SECCIONES_DE_LA_FICHA)

    def test_lista_organica_vigente_sin_dosis_dice_exactamente_que_falta(self):
        respuesta = self.ficha(self.humus)
        html = respuesta.content.decode()
        self.assertEqual(
            avisos_de(html), [('aviso', 'Sin dosis de aplicación documentada', AVISO_LISTA_ORGANICA_SIN_DOSIS)]
        )
        self.assertIn(AVISO_LISTA_ORGANICA_SIN_DOSIS, texto_visible(html))
        self.assertEqual([chip['texto'] for chip in respuesta.context['status_chips']],
                         ['Lista SAG orgánica vigente', 'Sin dosis documentada'])

    def test_estar_en_la_lista_no_verifica_la_dosis(self):
        html = texto_visible(self.ficha(self.humus).content.decode())
        self.assertNotIn('Dosis verificada', html)
        self.assertIn('Información no verificada', html)

    def test_producto_historico_conserva_su_registro_y_lo_dice(self):
        html = self.ficha(self.historico).content.decode()
        avisos = avisos_de(html)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0][0], 'aviso')
        self.assertTrue(avisos[0][2].startswith(FRASE_HISTORICA), avisos[0][2])
        self.assertNotIn('Producto incluido en la lista SAG orgánica vigente', avisos[0][2])
        self.assertEqual(self.ficha(self.historico).context['status_chips'][0]['texto'], 'Ya no figura en la lista SAG')

    def test_plaguicida_sin_datos_dice_cada_dato_que_falta_una_sola_vez(self):
        respuesta = self.ficha(self.herbimax)
        html = respuesta.content.decode()
        self.assertEqual(avisos_de(html), [('aviso', 'Información pendiente de verificar', AVISO_PLAGUICIDA_SIN_DATOS)])
        # Un fitosanitario sin su etiqueta verificada no se calcula: se explica en vez de dejar un botón apagado.
        texto = texto_visible(html)
        self.assertIn('Sin botón de cálculo', texto)
        self.assertNotIn('Calcular cantidad', texto)
        self.assertNotIn('Calcular con mi dosis', texto)

    def test_producto_sin_registro_sag_no_habla_de_listas_ni_dice_no_informado_por_el_sag(self):
        respuesta = self.ficha(self.alga)
        html = respuesta.content.decode()
        for _, _, mensaje in avisos_de(html):
            self.assertNotIn('SAG', mensaje)
        for chip in respuesta.context['status_chips']:
            self.assertNotIn('SAG', chip['texto'])
        self.assertEqual({grupo['estado'] for grupo in faltantes_de(html)}, {'pendiente', 'no_aplica'})
        procedencia = texto_visible(html)
        self.assertIn('Catálogo de AgroAsesor', procedencia)
        self.assertIn('sin una fuente externa registrada', procedencia)

    def test_producto_completo_y_verificado_no_lleva_aviso(self):
        respuesta = self.ficha(self.urea)
        html = respuesta.content.decode()
        self.assertEqual(avisos_de(html), [])
        texto = texto_visible(html)
        self.assertIn('100 kg/ha', texto)
        self.assertIn('Dosis verificada con fuente', texto)
        self.assertIn('INIA, boletín de fertilización', texto)
        self.assertIn('Calcular cantidad', texto)
        self.assertIn('insumo=%d' % self.urea.pk, respuesta.context['calc_url'])

    def test_sin_dosis_documentada_se_puede_calcular_solo_con_la_dosis_propia(self):
        texto = texto_visible(self.ficha(self.humus).content.decode())
        self.assertIn('Calcular con mi dosis', texto)
        self.assertNotIn('Calcular cantidad', texto)

    def test_un_producto_cancelado_o_restringido_solo_lleva_el_aviso_rojo(self):
        for estado, titulo in (('cancelled', 'Registro cancelado'), ('restricted', 'Producto con uso restringido')):
            with self.subTest(estado=estado):
                Insumo.objects.filter(pk=self.fungipro.pk).update(estado_verificacion=estado)
                html = self.ficha(self.fungipro).content.decode()
                avisos = avisos_de(html)
                self.assertEqual([(nivel, t) for nivel, t, _ in avisos], [('alerta', titulo)])
                texto = texto_visible(html)
                self.assertNotIn('Calcular cantidad', texto)
                self.assertNotIn('Calcular con mi dosis', texto)

    def test_un_producto_no_vigente_lleva_el_aviso_rojo(self):
        Insumo.objects.filter(pk=self.urea.pk).update(vigente=False)
        avisos = avisos_de(self.ficha(self.urea).content.decode())
        self.assertEqual([(nivel, titulo) for nivel, titulo, _ in avisos], [('alerta', 'Producto no vigente')])

    def test_los_datos_que_faltan_se_agrupan_por_motivo(self):
        grupos = faltantes_de(self.ficha(self.humus).content.decode())
        self.assertEqual([grupo['estado'] for grupo in grupos], ['no_informado_sag', 'no_informado_sag', 'no_aplica'])
        for grupo in grupos:
            self.assertEqual(MENSAJES_DE_DATOS_FALTANTES[grupo['estado']], grupo['mensaje'])
        self.assertIn('Dosis (por hectárea)', grupos[0]['datos'])
        self.assertIn('Carencia y reingreso', grupos[2]['datos'])  # un fertilizante no tiene carencia

    def test_ninguna_ficha_muestra_guiones_ni_no_registrado_ni_campos_vacios(self):
        self.curado('Otros', 'Producto sin datos')
        for producto in Insumo.objects.all():
            with self.subTest(producto=producto.nombre):
                html = self.ficha(producto).content.decode()
                texto = texto_de_la_ficha(html)
                self.assertTrue(texto, 'no se encontró la ficha en la página')
                for prohibido in PROHIBIDO_EN_LA_FICHA:
                    self.assertNotIn(prohibido, texto)
                self.assertEqual(celdas_vacias(html), [])
                self.assertEqual(celdas_con_relleno(html), [])
                self.assertEqual(secciones_de(html), SECCIONES_DE_LA_FICHA)

    def test_la_procedencia_de_la_lista_organica_se_dice_una_sola_vez(self):
        texto = texto_visible(self.ficha(self.humus).content.decode())
        fuente = 'Lista de fertilizantes y bioestimulantes autorizados para agricultura orgánica'
        self.assertEqual(texto.count(fuente), 1)
        self.assertIn('archivo lista.xlsx', texto)
        self.assertIn('Datos: nombre comercial, fabricante o distribuidor, sustancia activa, función declarada', texto)
        self.assertIn('href="%s"' % sag.URL_LISTA_SAG, self.ficha(self.humus).content.decode())

    def test_la_procedencia_de_un_plaguicida_cita_las_dos_planillas(self):
        texto = texto_visible(self.ficha(self.herbimax).content.decode())
        self.assertIn('SAG · Planilla general de plaguicidas vigentes', texto)
        self.assertIn('SAG · Planilla resumida de plaguicidas autorizados', texto)

    def test_cada_mensaje_de_dato_faltante_se_dice_con_sus_propias_palabras(self):
        # Ya no hay una leyenda aparte que los explique: cada mensaje se entiende solo, en la sección que corresponde.
        vistos = set()
        for producto in (self.humus, self.herbimax, self.alga, self.urea):
            vistos |= {grupo['mensaje'] for grupo in faltantes_de(self.ficha(producto).content.decode())}
        self.assertEqual(vistos, set(MENSAJES_DE_DATOS_FALTANTES.values()))
        self.assertNotIn('¿Qué significa cada mensaje', texto_visible(self.ficha(self.humus).content.decode()))

    def test_la_ficha_no_repite_lo_que_ya_dice_el_encabezado_ni_lleva_textos_de_relleno(self):
        for producto in (self.humus, self.herbimax, self.alga, self.urea, self.semilla):
            with self.subTest(producto=producto.nombre):
                html = self.ficha(producto).content.decode()
                texto = texto_visible(html)
                articulo = texto_de_la_ficha(html)
                # El nombre está una vez como título de la página; no vuelve a ser título dentro de la ficha.
                self.assertEqual(len(re.findall(r'<h1[^>]*>\s*%s\s*</h1>' % re.escape(producto.nombre), html)), 1)
                self.assertNotRegex(html, r'<h2[^>]*>\s*%s\s*</h2>' % re.escape(producto.nombre))
                # Nombre, categoría y titular: solo en el encabezado (y en el PDF). Tampoco el número SAG dos veces.
                for etiqueta in ('Nombre comercial', 'Categoría', 'Titular de la autorización'):
                    self.assertNotIn(etiqueta, articulo)
                # Un solo botón para el PDF y un solo botón de cálculo.
                self.assertEqual(html.count('/pdf/'), 1)
                # Los avisos que se quitaron por redundantes.
                for retirado in ('No fija una dosis ni autoriza', 'esos datos están en la etiqueta autorizada',
                                 'no ha verificado datos técnicos adicionales', 'Aún no hay un enlace registrado',
                                 'Informe con el diseño de AgroAsesor', 'Un fitosanitario solo se calcula'):
                    self.assertNotIn(retirado, texto)

    def test_el_pdf_si_conserva_nombre_categoria_y_titular(self):
        # Lo que la página no repite sigue en los datos de la ficha, marcado «solo_pdf», para que el PDF lo imprima.
        for producto, esperado in ((self.herbimax, {'Nombre comercial', 'Categoría', 'Titular de la autorización',
                                                    'Autorización SAG (N°)'}),
                                   (self.humus, {'Nombre comercial', 'Categoría', 'Fabricante / distribuidor'})):
            with self.subTest(producto=producto.nombre):
                campos = ficha_producto(producto)['secciones'][0]['campos']
                solo_pdf = {campo['etiqueta'] for campo in campos if campo['solo_pdf']}
                self.assertEqual(solo_pdf, esperado)
                self.assertTrue(all(not campo['solo_pdf'] for campo in campos if campo['etiqueta'] not in esperado))

    def test_las_fuentes_estan_plegadas_y_el_resumen_de_vigencia_sigue_a_la_vista(self):
        html = self.ficha(self.herbimax).content.decode()
        self.assertRegex(html, r'<details class="fuentes">')  # sin «open»: cerrado hasta que se toca
        self.assertIn('Vigente: figura en la planilla SAG de plaguicidas', texto_visible(html))
        self.assertIn('Estado de verificación del producto', texto_visible(html))

    def test_los_productos_relacionados_son_pocos_y_solo_llevan_el_nombre(self):
        for producto in (self.herbimax, self.urea):
            with self.subTest(producto=producto.nombre):
                respuesta = self.ficha(producto)
                self.assertLessEqual(len(respuesta.context['related_products']), 4)
                bloque = re.search(r'<ul class="related-list">(.*?)</ul>', respuesta.content.decode(), flags=re.S)
                if bloque:
                    self.assertNotIn('Información no verificada', bloque.group(1))
                    self.assertNotIn('<small>', bloque.group(1))

    def test_ficha_de_un_producto_que_no_existe(self):
        self.assertEqual(self.client.get('/productos/999999/').status_code, 404)

    def test_las_acciones_de_la_ficha_llevan_a_las_calculadoras(self):
        respuesta = self.ficha(self.urea)
        self.assertIn('herramienta=alcanza', respuesta.context['availability_url'])
        self.assertIn('insumo=%d' % self.urea.pk, respuesta.context['availability_url'])
        self.assertEqual(self.client.get(respuesta.context['availability_url']).status_code, 200)
        self.assertEqual(self.client.get(respuesta.context['calc_url']).status_code, 200)
        self.assertTrue(respuesta.context['plan_url'].startswith('/actividades/nueva/?'))
        self.assertIn('insumo=%d' % self.urea.pk, respuesta.context['plan_url'])
        self.assertIn('tipo=fertilizacion', respuesta.context['plan_url'])


# ---------------------------------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------------------------------


class FichaEnPdfTests(CatalogoBase):
    def pdf(self, producto):
        respuesta = self.client.get('/productos/%d/pdf/' % producto.pk)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'application/pdf')
        self.assertTrue(respuesta.content.startswith(b'%PDF-'))
        self.assertIn(b'%%EOF', respuesta.content[-1024:])
        self.assertIn('attachment;', respuesta['Content-Disposition'])
        self.assertIn('agroasesor-ficha-%s.pdf' % slugify(producto.nombre), respuesta['Content-Disposition'])
        return respuesta

    def test_cada_tipo_de_producto_genera_su_pdf(self):
        for producto in (self.humus, self.historico, self.herbimax, self.alga, self.urea, self.semilla, self.cal):
            with self.subTest(producto=producto.nombre):
                self.pdf(producto)

    def test_el_pdf_de_un_producto_cancelado_y_el_de_uno_casi_vacio_tambien_se_generan(self):
        Insumo.objects.filter(pk=self.fungipro.pk).update(estado_verificacion='cancelled')
        self.pdf(self.fungipro)
        self.pdf(self.curado('Otros', 'Producto sin datos'))

    def test_el_pdf_lleva_las_mismas_secciones_que_la_ficha(self):
        if PdfReader is None:
            self.skipTest('pypdf no está instalado')
        from io import BytesIO

        lector = PdfReader(BytesIO(self.pdf(self.herbimax).content))
        texto = ' '.join(' '.join(pagina.extract_text().split()) for pagina in lector.pages)
        self.assertIn('Herbimax 480', texto)
        self.assertIn('Fuentes y vigencia', texto)
        self.assertNotIn('No registrado', texto)

    def test_el_pdf_requiere_iniciar_sesion(self):
        self.client.logout()
        respuesta = self.client.get('/productos/%d/pdf/' % self.humus.pk)
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn('login', respuesta['Location'])


# ---------------------------------------------------------------------------------------------------------------
# Calculadoras de insumos y «¿Me alcanza?»: no cambiaron, y siguen recibiendo lo mismo
# ---------------------------------------------------------------------------------------------------------------


class CalculadorasDeInsumosTests(CatalogoBase):
    def catalogo_de_la_pagina(self, ruta='/decisiones/'):
        html = self.get(ruta).content.decode()
        bloque = re.search(r'<script id="agro-catalog" type="application/json">(.*?)</script>', html, flags=re.S)
        self.assertIsNotNone(bloque, 'la página no trae el catálogo de las calculadoras')
        return json.loads(bloque.group(1))

    def test_las_calculadoras_reciben_el_producto_con_dosis_verificada(self):
        insumos = {item['id']: item for item in self.catalogo_de_la_pagina()['insumos']}
        urea = insumos[str(self.urea.pk)]
        self.assertTrue(urea['doseVerified'])
        self.assertEqual(urea['dose'], 100.0)
        self.assertEqual(urea['unit'], 'kg/ha')
        self.assertEqual(urea['manufacturer'], 'Agro Uno')
        self.assertTrue(urea['usable'])
        for clave in ('id', 'name', 'category', 'dose', 'unit', 'doseVerified', 'verified', 'verifiedUse', 'sag',
                      'nutrientComposition', 'activeIngredient', 'manufacturer'):
            self.assertIn(clave, urea)

    def test_los_productos_importados_del_sag_no_viajan_en_cada_pagina(self):
        ids = {item['id'] for item in self.catalogo_de_la_pagina()['insumos']}
        for importado in (self.humus, self.historico, self.bioraiz, self.herbimax, self.acarex):
            self.assertNotIn(str(importado.pk), ids)
        for curado in (self.urea, self.alga, self.maleza, self.fungipro, self.insectomax, self.semilla, self.cal):
            self.assertIn(str(curado.pk), ids)

    def test_la_busqueda_bajo_demanda_encuentra_los_productos_de_la_lista(self):
        datos = self.get('/productos/buscar/', q='humus').json()
        self.assertEqual([item['name'] for item in datos['results']], ['Humus Líquido Andino'])
        item = datos['results'][0]
        self.assertFalse(item['doseVerified'])
        self.assertIsNone(item['dose'])
        self.assertTrue(item['sag']['listed'])
        self.assertEqual(item['sag']['url'], sag.URL_LISTA_SAG)

    def test_la_busqueda_bajo_demanda_nunca_devuelve_fitosanitarios(self):
        self.assertEqual(self.get('/productos/buscar/', q='herbimax').json()['results'], [])
        self.assertEqual(self.get('/productos/buscar/', id=self.herbimax.pk).json()['results'], [])

    def test_un_producto_que_ya_no_figura_se_abre_por_id_pero_no_aparece_al_buscar(self):
        self.assertEqual(self.get('/productos/buscar/', q='Abono Hist').json()['results'], [])
        encontrados = self.get('/productos/buscar/', id=self.historico.pk).json()['results']
        self.assertEqual(len(encontrados), 1)
        self.assertFalse(encontrados[0]['sag']['listed'])

    def test_las_pantallas_de_las_calculadoras_siguen_abriendo(self):
        for ruta in ('/decisiones/', '/calculadoras/'):
            with self.subTest(ruta=ruta):
                self.get(ruta)
        for producto in (self.urea, self.humus):
            for herramienta in ('llevar', 'alcanza'):
                with self.subTest(producto=producto.nombre, herramienta=herramienta):
                    self.get('/decisiones/', herramienta=herramienta, tipo='insumos', insumo=producto.pk)

    def test_el_formato_de_numeros_de_las_tarjetas_es_el_mismo_de_las_plantillas(self):
        for valor in (0, 3, 12.5, '32000', Decimal('1234.5600'), Decimal('0.1496'), 1207, 1234567.891, '0.05', -4.2):
            for decimales in (0, 2, 3):
                self.assertEqual(formato_cl(valor, decimales), cifra(valor, decimales), (valor, decimales))
        self.assertEqual(formato_cl(None), cifra(None))


# ---------------------------------------------------------------------------------------------------------------
# Importación de la lista SAG orgánica (con datos de ejemplo)
# ---------------------------------------------------------------------------------------------------------------


class ImportadorDeLaListaTests(TestCase):
    def importar(self, *filas, fecha=FECHA_LISTA, archivo='lista.xlsx'):
        return sag.importar_lista(sag.ListaSAG(fecha, list(filas), [], 0), archivo)

    def test_crea_un_producto_sin_dosis_ni_verificacion_por_cada_fila(self):
        resultado = self.importar(
            fila_lista('Humus Uno'),
            fila_lista('BioPlus', sustancia='Bacillus subtilis', funcion='Bioestimulante microbiano'),
            fila_lista('Cal Viva', funcion='Enmienda de suelos'),
            fila_lista('Producto aparte', funcion='Activador metabólico'),
        )
        self.assertEqual((resultado.leidos, resultado.creados), (4, 4))
        tipos = {insumo.nombre: insumo.tipo.nombre for insumo in Insumo.objects.select_related('tipo')}
        self.assertEqual(
            tipos,
            {'Humus Uno': 'Fertilizante', 'BioPlus': 'Bioestimulante', 'Cal Viva': 'Enmienda', 'Producto aparte': 'Otros'},
        )
        for insumo in Insumo.objects.all():
            self.assertEqual(insumo.estado_verificacion, 'unverified')
            self.assertIsNone(insumo.dosis_hectarea)
            self.assertFalse(insumo.dosis_verificada)
            self.assertIsNone(insumo.fecha_verificacion)
            self.assertEqual(insumo.fuente_url, sag.URL_LISTA_SAG)
            self.assertTrue(insumo.vigente)
        self.assertEqual(RegistroListaSAG.objects.filter(en_lista_vigente=True).count(), 4)

    def test_un_producto_repetido_en_el_archivo_se_importa_una_vez(self):
        resultado = self.importar(fila_lista('Humus Uno'), fila_lista('Humus Uno'))
        self.assertEqual((resultado.creados, resultado.repetidos_en_archivo), (1, 1))
        self.assertEqual(Insumo.objects.count(), 1)

    def test_los_ingredientes_quedan_uno_por_linea_en_el_registro_y_separados_en_el_producto(self):
        self.importar(fila_lista('BioLife', sustancia='Bacillus subtilis\nBacillus pumilus'))
        self.assertEqual(RegistroListaSAG.objects.get().sustancia_activa, 'Bacillus subtilis\nBacillus pumilus')
        self.assertEqual(Insumo.objects.get().composicion_nutricional, 'Bacillus subtilis; Bacillus pumilus')

    def test_reimportar_no_duplica_ni_cambia_nada(self):
        filas = [fila_lista('Humus Uno'), fila_lista('BioPlus', funcion='Bioestimulante')]
        self.importar(*filas)
        resultado = self.importar(*filas)
        self.assertEqual((resultado.creados, resultado.actualizados, resultado.sin_cambios, resultado.retirados), (0, 0, 2, 0))
        self.assertEqual((Insumo.objects.count(), RegistroListaSAG.objects.count()), (2, 2))

    def test_un_producto_que_deja_de_figurar_se_marca_pero_no_se_borra(self):
        self.importar(fila_lista('Humus Uno'), fila_lista('BioPlus'), fila_lista('Cal Viva'))
        resultado = self.importar(fila_lista('Humus Uno'))
        self.assertEqual(resultado.retirados, 2)
        self.assertEqual(Insumo.objects.count(), 3)
        self.assertEqual(RegistroListaSAG.objects.filter(en_lista_vigente=False).count(), 2)
        self.assertEqual(list(RegistroListaSAG.objects.filter(en_lista_vigente=True).values_list('nombre_comercial', flat=True)),
                         ['Humus Uno'])
        # Si vuelve a aparecer, vuelve a figurar como vigente.
        resultado = self.importar(fila_lista('Humus Uno'), fila_lista('BioPlus'), fila_lista('Cal Viva'))
        self.assertEqual((resultado.creados, resultado.actualizados), (0, 2))
        self.assertEqual(RegistroListaSAG.objects.filter(en_lista_vigente=True).count(), 3)

    def test_lo_que_edita_el_administrador_se_respeta_al_reimportar(self):
        self.importar(fila_lista('Humus Uno', observaciones='Uso permitido en cultivos de hoja'))
        insumo = Insumo.objects.get(nombre='Humus Uno')
        insumo.fabricante = 'Fabricante corregido'
        insumo.dosis_hectarea = Decimal('120')
        insumo.unidad_dosis = 'kg/ha'
        insumo.save()
        resultado = self.importar(fila_lista('Humus Uno', observaciones='Uso permitido solo en hortalizas'))
        insumo.refresh_from_db()
        self.assertEqual(resultado.actualizados, 1)
        self.assertEqual(insumo.fabricante, 'Fabricante corregido')
        self.assertEqual(insumo.dosis_hectarea, Decimal('120'))
        self.assertIn('solo en hortalizas', insumo.descripcion)

    def test_vincula_el_producto_que_el_administrador_ya_tenia_sin_modificarlo(self):
        propio = Insumo.objects.create(
            tipo=tipo_de('Fertilizante'), nombre='Humus Uno', fabricante='Empresa Uno',
            dosis_hectarea=Decimal('80'), unidad_dosis='kg/ha',
        )
        resultado = self.importar(fila_lista('Humus Uno'))
        self.assertEqual((resultado.creados, resultado.vinculados_a_existentes), (0, 1))
        registro = RegistroListaSAG.objects.get()
        self.assertEqual(registro.insumo_id, propio.pk)
        self.assertFalse(registro.insumo_creado_por_importacion)
        propio.refresh_from_db()
        self.assertEqual((propio.nombre, propio.dosis_hectarea, propio.descripcion), ('Humus Uno', Decimal('80'), ''))
        self.assertEqual(Insumo.objects.count(), 1)

    def test_nunca_vincula_una_semilla_ni_un_fitosanitario(self):
        Insumo.objects.create(tipo=tipo_de('Semilla'), nombre='Humus Uno', fabricante='Empresa Uno')
        Insumo.objects.create(tipo=tipo_de('Herbicida'), nombre='BioPlus', fabricante='Empresa Uno')
        resultado = self.importar(fila_lista('Humus Uno'), fila_lista('BioPlus', sustancia='Otra'))
        self.assertEqual((resultado.creados, resultado.vinculados_a_existentes), (2, 0))
        self.assertEqual(Insumo.objects.count(), 4)

    def test_lo_que_no_cabe_en_un_campo_corto_se_marca_y_el_texto_completo_queda_en_el_registro(self):
        sustancia = '\n'.join('Microorganismo número %d' % numero for numero in range(40))
        self.importar(fila_lista('BioLife', sustancia=sustancia))
        insumo = Insumo.objects.get()
        self.assertLessEqual(len(insumo.composicion_nutricional), 255)
        self.assertTrue(insumo.composicion_nutricional.endswith('…'))
        self.assertEqual(RegistroListaSAG.objects.get().sustancia_activa, sustancia)


# ---------------------------------------------------------------------------------------------------------------
# Importación de la planilla SAG de plaguicidas (con datos de ejemplo)
# ---------------------------------------------------------------------------------------------------------------


class ImportadorDePlaguicidasTests(TestCase):
    def importar(self, *filas, fecha=FECHA_PLANILLA, archivo='planilla.xlsx'):
        planilla = sag_plaguicidas.PlanillaPlaguicidas(fecha, list(filas), len(filas), [], 0)
        return sag_plaguicidas.importar_planillas(planilla, archivo)

    def filas(self):
        return [
            fila_plaguicida('1001', 'Herbi Uno', aptitud='Herbicida'),
            fila_plaguicida('1002', 'Fungi Uno', aptitud='Fungicida', sustancias='Azufre'),
            fila_plaguicida('1003', 'Insecti Uno', aptitud='Insecticida', sustancias='Cipermetrina'),
            fila_plaguicida('1004', 'Acari Uno', aptitud='Acaricida', sustancias='Abamectina'),
        ]

    def test_crea_un_producto_sin_cultivos_dosis_ni_verificacion_por_cada_fila(self):
        resultado = self.importar(*self.filas())
        self.assertEqual(resultado.creados, 4)
        tipos = {insumo.nombre: insumo.tipo.nombre for insumo in Insumo.objects.select_related('tipo')}
        self.assertEqual(
            tipos, {'Herbi Uno': 'Herbicida', 'Fungi Uno': 'Fungicida', 'Insecti Uno': 'Insecticida', 'Acari Uno': 'Acaricida'}
        )
        for insumo in Insumo.objects.all():
            self.assertEqual(insumo.estado_verificacion, 'unverified')
            self.assertIsNone(insumo.dosis_hectarea)
            self.assertFalse(insumo.dosis_verificada)
            self.assertEqual(insumo.cultivos_autorizados, [])
            self.assertEqual(insumo.objetivos_control, [])
            self.assertEqual(insumo.periodo_carencia, '')
            self.assertEqual(insumo.tiempo_reingreso, '')
            self.assertTrue(insumo.numero_autorizacion_sag)
            self.assertTrue(insumo.vigente)
        self.assertEqual(RegistroPlaguicidaSAG.objects.filter(en_planilla_vigente=True).count(), 4)

    def test_el_acaricida_se_cuenta_con_los_insecticidas(self):
        from core.catalog import category_key

        self.importar(*self.filas())
        self.assertEqual(category_key(Insumo.objects.get(nombre='Acari Uno').tipo.nombre), 'insecticide')
        self.assertEqual(category_key(Insumo.objects.get(nombre='Insecti Uno').tipo.nombre), 'insecticide')

    def test_reimportar_no_duplica_ni_cambia_nada(self):
        self.importar(*self.filas())
        resultado = self.importar(*self.filas())
        self.assertEqual((resultado.creados, resultado.actualizados, resultado.sin_cambios, resultado.retirados), (0, 0, 4, 0))
        self.assertEqual((Insumo.objects.count(), RegistroPlaguicidaSAG.objects.count()), (4, 4))

    def test_un_producto_que_deja_de_estar_vigente_se_marca_pero_no_se_borra(self):
        self.importar(*self.filas())
        resultado = self.importar(*self.filas()[:3])
        self.assertEqual(resultado.retirados, 1)
        retirado = RegistroPlaguicidaSAG.objects.get(numero_sag='1004')
        self.assertFalse(retirado.en_planilla_vigente)
        self.assertFalse(retirado.insumo.vigente)
        self.assertEqual(Insumo.objects.count(), 4)
        resultado = self.importar(*self.filas())
        retirado.refresh_from_db()
        retirado.insumo.refresh_from_db()
        self.assertTrue(retirado.en_planilla_vigente)
        self.assertTrue(retirado.insumo.vigente)

    def test_vincula_el_producto_que_el_administrador_ya_tenia_con_el_mismo_numero_sag(self):
        propio = Insumo.objects.create(
            tipo=tipo_de('Herbicida'), nombre='Mi herbicida', numero_autorizacion_sag='1001',
            dosis_hectarea=Decimal('2'), unidad_dosis='L/ha',
        )
        resultado = self.importar(*self.filas()[:2])
        self.assertEqual((resultado.creados, resultado.vinculados_a_existentes), (1, 1))
        registro = RegistroPlaguicidaSAG.objects.get(numero_sag='1001')
        self.assertEqual(registro.insumo_id, propio.pk)
        self.assertFalse(registro.insumo_creado_por_importacion)
        propio.refresh_from_db()
        self.assertEqual((propio.nombre, propio.dosis_hectarea), ('Mi herbicida', Decimal('2')))

    def test_un_retirado_que_el_administrador_ya_tenia_sigue_vigente_en_el_catalogo(self):
        propio = Insumo.objects.create(
            tipo=tipo_de('Herbicida'), nombre='Mi herbicida', numero_autorizacion_sag='1001'
        )
        self.importar(*self.filas()[:2])
        self.importar(*self.filas()[1:2])
        propio.refresh_from_db()
        self.assertTrue(propio.vigente)
        self.assertFalse(RegistroPlaguicidaSAG.objects.get(numero_sag='1001').en_planilla_vigente)

    def test_la_ficha_de_un_producto_retirado_dice_que_no_esta_vigente(self):
        usuario = User.objects.create_user('agricultora', email='agricultora@example.com', password='Clave-segura-123')
        self.client.force_login(usuario)
        self.importar(*self.filas())
        self.importar(*self.filas()[:3])
        retirado = Insumo.objects.get(nombre='Acari Uno')
        respuesta = self.client.get('/productos/%d/' % retirado.pk)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual([(n, t) for n, t, _ in avisos_de(respuesta.content.decode())], [('alerta', 'Producto no vigente')])


# ---------------------------------------------------------------------------------------------------------------
# Los Excel reales del SAG, importados a la base de pruebas
# ---------------------------------------------------------------------------------------------------------------


@unittest.skipUnless(
    LISTA_ORGANICA.is_file() and PLANILLA_VIGENTES.is_file() and PLANILLA_RESUMEN.is_file(),
    'faltan los Excel del SAG en data/sag/',
)
class CatalogoConLosExcelRealesTests(ClienteDelCatalogo, TestCase):
    """Importa los archivos oficiales a la base temporal de pruebas (nunca a la oficial) y revisa el catálogo."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('agricultora', email='agricultora@example.com', password='Clave-segura-123')
        cls.lista = sag.leer_lista_sag(LISTA_ORGANICA)
        cls.planilla = sag_plaguicidas.leer_planillas(PLANILLA_VIGENTES, PLANILLA_RESUMEN)
        cls.salida_lista = cls.importar_lista()
        cls.salida_plaguicidas = cls.importar_plaguicidas()

    @staticmethod
    def importar_lista():
        salida = StringIO()
        call_command('importar_lista_sag', str(LISTA_ORGANICA), '--aplicar', stdout=salida)
        return salida.getvalue()

    @staticmethod
    def importar_plaguicidas():
        salida = StringIO()
        call_command('importar_plaguicidas_sag', str(PLANILLA_VIGENTES), str(PLANILLA_RESUMEN), '--aplicar', stdout=salida)
        return salida.getvalue()

    def test_se_importa_todo_lo_que_trae_cada_archivo(self):
        huellas = {sag.huella(r['nombre_comercial'], r['fabricante'], r['sustancia_activa']) for r in self.lista.registros}
        numeros = {registro['numero_sag'] for registro in self.planilla.registros}
        self.assertEqual(RegistroListaSAG.objects.count(), len(huellas))
        self.assertEqual(RegistroPlaguicidaSAG.objects.count(), len(numeros))
        self.assertEqual(Insumo.objects.count(), len(huellas) + len(numeros))

    def test_la_importacion_nunca_inventa_dosis_ni_verifica_nada(self):
        self.assertEqual(Insumo.objects.exclude(dosis_hectarea=None).count(), 0)
        self.assertEqual(Insumo.objects.filter(dosis_verificada=True).count(), 0)
        self.assertEqual(Insumo.objects.exclude(estado_verificacion='unverified').count(), 0)
        self.assertEqual(Insumo.objects.exclude(fecha_verificacion=None).count(), 0)
        con_cultivos = [i.pk for i in Insumo.objects.all() if i.cultivos_autorizados or i.objetivos_control]
        self.assertEqual(con_cultivos, [])

    def test_las_cinco_tarjetas_suman_todos_los_productos_importados(self):
        respuesta = self.get()
        tarjetas = {tarjeta['clave']: tarjeta['total'] for tarjeta in respuesta.context['category_cards']}
        self.assertEqual(sum(tarjetas.values()), Insumo.objects.count())
        self.assertEqual(respuesta.context['product_total'], Insumo.objects.count())
        self.assertEqual(tarjetas['fitosanitarios'], RegistroPlaguicidaSAG.objects.count())
        self.assertEqual(tarjetas['semillas'], 0)

    @unittest.skipUnless(LISTA_ORGANICA.name == '39. Fertilizantes y bioestimulantes_09112026.xlsx', 'otra versión de la lista')
    def test_totales_de_la_lista_del_09_11_2026_y_la_planilla_del_26_10_2026(self):
        if PLANILLA_VIGENTES.name != 'Planilla general plaguicidas vigentes (26-10-26).xlsx':
            self.skipTest('la planilla es de otra fecha')
        respuesta = self.get()
        tarjetas = {tarjeta['clave']: tarjeta['total'] for tarjeta in respuesta.context['category_cards']}
        self.assertEqual(
            tarjetas,
            {'fertilizantes': 589, 'bioestimulantes': 155, 'fitosanitarios': 1207, 'semillas': 0, 'otros': 12},
        )
        filas = {fila['clave']: fila['total'] for fila in self.get(categoria='fitosanitarios').context['subtype_pills']}
        self.assertEqual(filas, {'': 1207, 'herbicide': 305, 'fungicide': 596, 'insecticide': 306})
        # Con miles, el número se escribe en formato chileno.
        bloque = tarjetas_de_categoria(respuesta.content.decode())[2]
        self.assertIn('<strong>1.207</strong>', bloque)

    def test_cada_filtro_de_categoria_cuenta_lo_mismo_que_su_tarjeta(self):
        tarjetas = {tarjeta['clave']: tarjeta['total'] for tarjeta in self.get().context['category_cards']}
        for clave, total in tarjetas.items():
            with self.subTest(categoria=clave):
                self.assertEqual(self.get(categoria=clave).context['product_count'], total)

    def test_se_encuentra_un_producto_por_nombre_fabricante_y_numero_sag(self):
        if LISTA_ORGANICA.name != '39. Fertilizantes y bioestimulantes_09112026.xlsx':
            self.skipTest('otra versión de la lista')
        self.assertEqual(self.todos_los_nombres(q='BioLife Bacter Plant'), ['BioLife Bacter Plant'])
        fabricante = Insumo.objects.get(nombre='BioLife Bacter Plant').fabricante
        self.assertIn('BioLife Bacter Plant', self.todos_los_nombres(q=fabricante))
        numeros = [registro['numero_sag'] for registro in self.planilla.registros]
        unico = next(numero for numero in numeros if sum(numero in otro for otro in numeros) == 1)
        esperado = Insumo.objects.get(registro_plaguicida__numero_sag=unico).nombre
        self.assertIn(esperado, self.todos_los_nombres(q=unico))

    def test_la_ficha_de_un_producto_con_varios_ingredientes_los_lista_uno_por_linea(self):
        if LISTA_ORGANICA.name != '39. Fertilizantes y bioestimulantes_09112026.xlsx':
            self.skipTest('otra versión de la lista')
        producto = Insumo.objects.get(nombre='BioLife Bacter Plant')
        html = self.get('/productos/%d/' % producto.pk).content.decode()
        self.assertEqual(secciones_de(html), SECCIONES_DE_LA_FICHA)
        self.assertIn('<li>Bacillus amyloliquefaciens (cepa AMTba21)</li>', html)
        self.assertIn('<li>Bacillus subtilis (cepa AMTbsR06)</li>', html)
        self.assertEqual(celdas_vacias(html), [])

    def test_todas_las_fichas_de_una_muestra_se_abren_y_se_descargan_en_pdf(self):
        muestra = list(Insumo.objects.order_by('pk')[::97])
        self.assertGreater(len(muestra), 15)
        for producto in muestra:
            with self.subTest(producto=producto.nombre):
                html = self.get('/productos/%d/' % producto.pk).content.decode()
                self.assertEqual(secciones_de(html), SECCIONES_DE_LA_FICHA)
                for prohibido in PROHIBIDO_EN_LA_FICHA:
                    self.assertNotIn(prohibido, texto_de_la_ficha(html))
                self.assertEqual(celdas_vacias(html), [])
                self.assertEqual(celdas_con_relleno(html), [])
                self.assertLessEqual(len(avisos_de(html)), 1)
                self.assertEqual(self.client.get('/productos/%d/pdf/' % producto.pk).status_code, 200)

    def test_importar_otra_vez_no_cambia_nada(self):
        antes = (Insumo.objects.count(), RegistroListaSAG.objects.count(), RegistroPlaguicidaSAG.objects.count())
        salida_lista = self.importar_lista()
        salida_plaguicidas = self.importar_plaguicidas()
        self.assertEqual((Insumo.objects.count(), RegistroListaSAG.objects.count(), RegistroPlaguicidaSAG.objects.count()), antes)
        self.assertIn('Registros actualizados: 0', salida_lista)
        self.assertIn('Insumos nuevos: 0', salida_lista)
        self.assertIn('Registros actualizados: 0', salida_plaguicidas)
        self.assertIn('Insumos nuevos: 0', salida_plaguicidas)

    def test_la_simulacion_no_guarda_nada(self):
        salida = StringIO()
        antes = Insumo.objects.count()
        call_command('importar_lista_sag', str(LISTA_ORGANICA), stdout=salida)
        self.assertEqual(Insumo.objects.count(), antes)
        self.assertIn('Simulación: no se guardó nada', salida.getvalue())
