"""Ayudas de las pruebas del catálogo: leen el HTML que ve la persona y guardan los textos que se esperan.

No importan Django: se pueden probar solas (con una página ya dibujada) y las usa ``test_catalogo.py``.
"""

import re
from html import unescape

# Textos que la ficha debe decir tal cual: están pedidos así y no se improvisan.
FRASE_LISTA_VIGENTE = 'Producto incluido en la lista SAG orgánica vigente.'
FRASE_SIN_DOSIS = 'La fuente consultada no documenta una dosis de aplicación.'
FRASE_ETIQUETA = 'Consulte la etiqueta o ficha técnica autorizada antes de utilizarlo.'
FRASE_HISTORICA = 'Este producto conserva su registro histórico, pero ya no figura en la lista SAG vigente.'
AVISO_LISTA_ORGANICA_SIN_DOSIS = f'{FRASE_LISTA_VIGENTE} {FRASE_SIN_DOSIS} {FRASE_ETIQUETA}'
AVISO_PLAGUICIDA_SIN_DATOS = (
    'Plaguicida con registro SAG vigente (N° 3121). La fuente consultada no documenta una dosis de aplicación, '
    f'los cultivos autorizados, los objetivos de control, el período de carencia ni el tiempo de reingreso. {FRASE_ETIQUETA}'
)

# Las cuatro formas de decir «sin dato»: no son intercambiables.
MENSAJES_DE_DATOS_FALTANTES = {
    'no_informado_sag': 'No informado por el SAG',
    'no_disponible_fuente': 'No disponible en la fuente consultada',
    'no_aplica': 'No aplica',
    'pendiente': 'Pendiente de verificación',
}
SECCIONES_DE_LA_FICHA = [
    ('identificacion', 'Identificación'),
    ('uso', 'Uso documentado'),
    ('dosis', 'Dosis y aplicación'),
    ('seguridad', 'Seguridad y medio ambiente'),
    ('fuentes', 'Fuentes y vigencia'),
]
CATEGORIAS = ['fertilizantes', 'bioestimulantes', 'fitosanitarios', 'semillas', 'otros']
PROHIBIDO_EN_LA_FICHA = ('No registrado', 'None', '--')


def _sin_etiquetas(html):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', html)).split())


def texto_visible(html):
    """Lo que ve la persona: sin comentarios, scripts, estilos ni etiquetas, con los espacios colapsados."""
    sin_comentarios = re.sub(r'<!--.*?-->', ' ', html, flags=re.S)
    sin_codigo = re.sub(r'<(script|style)\b.*?</\1>', ' ', sin_comentarios, flags=re.S | re.I)
    return _sin_etiquetas(sin_codigo)


def tarjetas_de_categoria(html):
    """Bloques ``<a class="category-card …">…</a>`` de las tarjetas de resumen del catálogo, en orden."""
    return re.findall(r'<a\b[^>]*?class="category-card[^"]*".*?</a>', html, flags=re.S)


def tarjetas_de_producto(html):
    """``{nombre: bloque}`` de las tarjetas ``<article class="product-card …">`` del catálogo."""
    tarjetas = {}
    for bloque in re.findall(r'<article class="product-card[^"]*">.*?</article>', html, flags=re.S):
        nombre = re.search(r'<h3>\s*<a[^>]*>(.*?)</a>', bloque, flags=re.S)
        tarjetas[unescape(nombre.group(1)).strip()] = bloque
    return tarjetas


def datos_de_la_tarjeta(bloque):
    """``[(etiqueta, valor)]`` de las filas de datos de una tarjeta de producto."""
    return [
        (_sin_etiquetas(etiqueta), _sin_etiquetas(valor))
        for etiqueta, valor in re.findall(r'<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>', bloque, flags=re.S)
    ]


def estados_de_la_tarjeta(bloque):
    """``[(tono, texto)]`` de los estados que lleva una tarjeta (lista SAG y dosis)."""
    return [
        (tono, _sin_etiquetas(texto))
        for tono, texto in re.findall(r'<li class="estado-dato estado-dato--(\w+)">.*?</i>(.*?)</li>', bloque, flags=re.S)
    ]


def secciones_de(html):
    """``[(clave, título)]`` de las secciones de la ficha, en el orden en que aparecen."""
    return [
        (clave, _sin_etiquetas(titulo))
        for clave, titulo in re.findall(
            r'<section class="sheet-section" id="seccion-(\w+)">\s*<h3>(.*?)</h3>', html, flags=re.S
        )
    ]


def faltantes_de(html):
    """Datos que faltan, agrupados por motivo: ``[{'estado', 'mensaje', 'datos'}]`` en el orden de la ficha."""
    grupos = []
    for estado, mensaje, resto in re.findall(
        r'<li class="faltante faltante--(\w+)">.*?<strong>(.*?)</strong>(.*?)</p>', html, flags=re.S
    ):
        grupos.append(
            {'estado': estado, 'mensaje': _sin_etiquetas(mensaje).rstrip(':').strip(), 'datos': _sin_etiquetas(resto)}
        )
    return grupos


def avisos_de(html):
    """``[(nivel, título, mensaje)]`` de los avisos de la ficha: ``'aviso'`` (amarillo) o ``'alerta'`` (rojo)."""
    avisos = []
    for clases, resto in re.findall(r'<div class="(sheet-alert[^"]*)"[^>]*>(.*?)</div>', html, flags=re.S):
        titulo = re.search(r'<strong>(.*?)</strong>', resto, flags=re.S)
        mensaje = re.search(r'<p>(.*?)</p>', resto, flags=re.S)
        avisos.append(
            (
                'alerta' if 'sheet-alert--alerta' in clases else 'aviso',
                _sin_etiquetas(titulo.group(1)) if titulo else '',
                _sin_etiquetas(mensaje.group(1)) if mensaje else '',
            )
        )
    return avisos


def celdas_vacias(html):
    """Celdas ``<dd>`` sin nada adentro (la ficha nunca debe mostrar un campo vacío)."""
    return re.findall(r'<dd[^>]*>\s*</dd>', html)


def celdas_con_relleno(html):
    """Celdas ``<dd>`` que solo dicen «--», «None» o «No registrado» (un dato que falta se explica, no se rellena)."""
    return re.findall(r'<dd[^>]*>\s*(?:--|—|None|No registrado)\s*</dd>', html)


def texto_de_la_ficha(html):
    """Texto de la ficha técnica en sí (sin el menú, la barra lateral ni los botones de la página)."""
    articulo = re.search(r'<article class="card sheet">.*?</article>', html, flags=re.S)
    return texto_visible(articulo.group(0)) if articulo else ''


def paginador_de(html):
    """Lo que muestra el paginador del catálogo, o ``None`` si la lista cabe en una sola página.

    ``{'actual': [páginas marcadas], 'numeros': [páginas listadas], 'enlaces': [href], 'anterior': bool,
    'siguiente': bool, 'texto': texto visible}``.
    """
    bloque = re.search(r'<nav class="pager"[^>]*>.*?</nav>', html, flags=re.S)
    if not bloque:
        return None
    nav = bloque.group(0)
    return {
        'actual': [int(n) for n in re.findall(r'aria-current="page">\s*(\d+)\s*<', nav)],
        'numeros': [int(n) for n in re.findall(r'class="pager-page[^"]*"[^>]*>\s*(\d+)\s*<', nav)],
        'enlaces': [unescape(h) for h in re.findall(r'<a\b[^>]*?href="([^"]+)"', nav)],
        'anterior': 'rel="prev"' in nav,
        'siguiente': 'rel="next"' in nav,
        'texto': _sin_etiquetas(nav),
    }
