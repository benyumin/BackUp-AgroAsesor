"""Fijan cómo se escriben hoy los números en formato chileno (1.234,56) en los tres lugares que lo hacen.

Los tres redondean distinto a propósito (decimal exacto, texto→Decimal y float), así que estas pruebas
documentan también esas diferencias en los casos borde.
"""

from decimal import Decimal, InvalidOperation

from django.test import SimpleTestCase

from core.calculos import formato_superficie
from core.pdf.base import numero
from core.views.reportes import _fmt_number

NAN = float('nan')
INF = float('inf')


class FormatoSuperficieTests(SimpleTestCase):
    """core.calculos.formato_superficie: 4 decimales, sin ceros sobrantes."""

    def test_valores_normales(self):
        casos = [
            (0, '0'), (0.0, '0'), (5, '5'), (100.0, '100'), (1000, '1.000'), (1000000, '1.000.000'),
            ('12', '12'), ('1234.56', '1.234,56'), ('1e3', '1.000'),
            (-1234.5, '-1.234,5'), (1234567.891, '1.234.567,891'),
            (Decimal('1234.5000'), '1.234,5'), (Decimal('0.15'), '0,15'), (0.15, '0,15'),
            (2.675, '2,675'), (Decimal('1E+3'), '1.000'),
            (1e21, '1.000.000.000.000.000.000.000'),
        ]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(formato_superficie(valor), esperado)

    def test_redondeo_a_cuatro_decimales(self):
        casos = [
            (4e-05, '0'), (5e-05, '0,0001'), (Decimal('0.00005'), '0'), (Decimal('0.00015'), '0,0002'),
            (-0.00001, '-0'), (Decimal('-0.00001'), '-0'),
        ]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(formato_superficie(valor), esperado)

    def test_no_finitos(self):
        casos = [(NAN, 'NaN'), (INF, 'Infinity'), (-INF, '-Infinity'), ('Infinity', 'Infinity'), ('NaN', 'NaN')]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(formato_superficie(valor), esperado)

    def test_valores_invalidos_lanzan_error(self):
        with self.assertRaises(TypeError):
            formato_superficie(None)
        for valor in ('', 'abc', '1,5'):
            with self.subTest(valor=valor), self.assertRaises(InvalidOperation):
                formato_superficie(valor)


class NumeroPdfTests(SimpleTestCase):
    """core.pdf.base.numero: sin ceros sobrantes; inválido o no finito → «—»; -0 → «0»."""

    def test_valores_invalidos_o_no_finitos(self):
        for valor in (None, '', 'abc', '1,5', NAN, INF, -INF, 'Infinity', 'NaN'):
            for decimales in (0, 2, 4):
                with self.subTest(valor=valor, decimales=decimales):
                    self.assertEqual(numero(valor, decimales), '—')

    def test_dos_decimales(self):
        casos = [
            (-1234.5, '-1.234,5'), (-0.00001, '0'), (Decimal('-0.00001'), '0'), (0, '0'), (0.0, '0'), (5, '5'),
            (1234567.891, '1.234.567,89'), (Decimal('1234.5000'), '1.234,5'), ('1234.56', '1.234,56'),
            (0.15, '0,15'), (2.675, '2,68'), (Decimal('1E+3'), '1.000'), (1000, '1.000'), (100.0, '100'),
            ('1e3', '1.000'), (4e-05, '0'), (5e-05, '0'), (Decimal('0.00015'), '0'),
            (1e21, '1.000.000.000.000.000.000.000'),
        ]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(numero(valor, 2), esperado)

    def test_otros_decimales(self):
        self.assertEqual(numero(1234.5678, 0), '1.235')
        self.assertEqual(numero(1000, 0), '1.000')
        self.assertEqual(numero(0.4, 0), '0')
        self.assertEqual(numero(1234.5678, 3), '1.234,568')
        self.assertEqual(numero(1234.5, 4), '1.234,5')
        self.assertEqual(numero(5e-05, 4), '0')
        self.assertEqual(numero(Decimal('0.00005'), 4), '0')
        self.assertEqual(numero(-0.00001, 4), '0')
        self.assertEqual(numero(0.1496, 4), '0,1496')

    def test_decimales_por_defecto(self):
        self.assertEqual(numero(1234.567), '1.234,57')


class FmtNumberReportesTests(SimpleTestCase):
    """core.views.reportes._fmt_number: usa float; inválido → «»; no finitos en minúscula; -0 se conserva."""

    def test_valores_invalidos(self):
        for valor in (None, '', 'abc', '1,5'):
            with self.subTest(valor=valor):
                self.assertEqual(_fmt_number(valor), '')

    def test_no_finitos(self):
        casos = [(NAN, 'nan'), (INF, 'inf'), (-INF, '-inf'), ('Infinity', 'inf'), ('NaN', 'nan')]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(_fmt_number(valor), esperado)

    def test_dos_decimales(self):
        casos = [
            (-1234.5, '-1.234,5'), (-0.00001, '-0'), (Decimal('-0.00001'), '-0'), (0, '0'), (0.0, '0'), (5, '5'),
            (1234567.891, '1.234.567,89'), (Decimal('1234.5000'), '1.234,5'), ('1234.56', '1.234,56'),
            (0.15, '0,15'), (2.675, '2,67'), (Decimal('1E+3'), '1.000'), (1000, '1.000'), (100.0, '100'),
            ('1e3', '1.000'), (4e-05, '0'), (5e-05, '0'), (Decimal('0.00015'), '0'),
            (1e21, '1.000.000.000.000.000.000.000'),
        ]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(_fmt_number(valor), esperado)

    def test_otros_decimales(self):
        # Con 0 decimales no hay coma, así que no se quitan ceros: «1.000» sigue siendo mil.
        self.assertEqual(_fmt_number(1000, 0), '1.000')
        self.assertEqual(_fmt_number(1234.5678, 0), '1.235')
        self.assertEqual(_fmt_number(1234.5678, 3), '1.234,568')
        self.assertEqual(_fmt_number(0.1496, 4), '0,1496')
        self.assertEqual(_fmt_number(5e-05, 4), '0,0001')
