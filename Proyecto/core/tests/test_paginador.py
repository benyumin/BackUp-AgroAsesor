"""Paginador del catálogo: cinco productos por página y, como máximo, seis páginas por lista.

No usa la base de datos ni Django: solo la función pura ``paginador`` de ``core.catalogo_ficha``.
"""

import unittest
from core.catalogo_ficha import paginador


def url(n):
    return f'/productos/?q=abono&pagina={n}'


class PaginadorTests(unittest.TestCase):
    def datos(self, total, pagina=1, por_pagina=5, maximo=6):
        return paginador(total, pagina, por_pagina, maximo, url)

    def test_sin_productos_hay_una_pagina_vacia(self):
        d = self.datos(0)
        self.assertEqual((d['pagina'], d['paginas'], d['visibles'], d['desde'], d['hasta']), (1, 1, 0, 0, 0))
        self.assertEqual((d['anterior'], d['siguiente'], d['recortado']), ('', '', False))
        self.assertEqual([e['numero'] for e in d['enlaces']], [1])

    def test_pocos_productos_caben_en_una_pagina(self):
        d = self.datos(3)
        self.assertEqual((d['paginas'], d['desde'], d['hasta'], d['recortado']), (1, 1, 3, False))
        self.assertEqual(self.datos(5)['paginas'], 1)

    def test_cinco_por_pagina(self):
        d = self.datos(6)
        self.assertEqual(d['paginas'], 2)
        self.assertEqual((self.datos(6, 1)['desde'], self.datos(6, 1)['hasta']), (1, 5))
        self.assertEqual((self.datos(6, 2)['desde'], self.datos(6, 2)['hasta']), (6, 6))

    def test_el_tope_son_seis_paginas_de_cinco_productos(self):
        d = self.datos(30)
        self.assertEqual((d['paginas'], d['visibles'], d['recortado']), (6, 30, False))
        d = self.datos(31)
        self.assertEqual((d['paginas'], d['visibles'], d['recortado'], d['total']), (6, 30, True, 31))
        d = self.datos(1207, 6)
        self.assertEqual((d['paginas'], d['visibles'], d['recortado'], d['total']), (6, 30, True, 1207))
        self.assertEqual((d['desde'], d['hasta']), (26, 30))

    def test_nunca_hay_una_pagina_siete(self):
        d = self.datos(1207, 7)
        self.assertEqual(d['pagina'], 6)
        self.assertEqual(d['siguiente'], '')
        self.assertEqual(d['enlaces'][-1]['numero'], 6)
        self.assertEqual(self.datos(1207, 99)['pagina'], 6)

    def test_un_numero_de_pagina_que_no_sirve_cae_en_el_rango(self):
        self.assertEqual(self.datos(100, 'abc')['pagina'], 1)
        self.assertEqual(self.datos(100, None)['pagina'], 1)
        self.assertEqual(self.datos(100, 0)['pagina'], 1)
        self.assertEqual(self.datos(100, -3)['pagina'], 1)
        self.assertEqual(self.datos(100, '3')['pagina'], 3)

    def test_anterior_y_siguiente(self):
        primera = self.datos(100, 1)
        self.assertEqual((primera['anterior'], primera['siguiente']), ('', url(2)))
        media = self.datos(100, 3)
        self.assertEqual((media['anterior'], media['siguiente']), (url(2), url(4)))
        ultima = self.datos(100, 6)
        self.assertEqual((ultima['anterior'], ultima['siguiente']), (url(5), ''))

    def test_los_enlaces_marcan_solo_la_pagina_actual_y_llevan_los_filtros(self):
        d = self.datos(100, 4)
        self.assertEqual([e['numero'] for e in d['enlaces']], [1, 2, 3, 4, 5, 6])
        self.assertEqual([e['numero'] for e in d['enlaces'] if e['actual']], [4])
        self.assertTrue(all('q=abono' in e['url'] for e in d['enlaces']))
        self.assertEqual(d['enlaces'][2]['url'], url(3))

    def test_el_tope_se_puede_cambiar(self):
        d = self.datos(500, 10, maximo=10)
        self.assertEqual((d['paginas'], d['visibles'], d['recortado']), (10, 50, True))
        self.assertEqual((d['desde'], d['hasta']), (46, 50))
        self.assertEqual(self.datos(51, 1, maximo=10)['paginas'], 10)
        self.assertEqual(self.datos(12, 1, por_pagina=10, maximo=2)['paginas'], 2)


if __name__ == '__main__':
    unittest.main()
