"""``{% ayuda 'clave' %}``: consejo breve y plegable de una sección (contenidos en core/ayudas.py)."""

from django import template

from ..ayudas import AYUDAS

register = template.Library()


@register.inclusion_tag('partials/ayuda.html')
def ayuda(clave, plegada=False):
    """``plegada=True``: no se abre sola la primera vez (secciones donde el formulario es lo principal)."""
    return {'clave': clave, 'ayuda': AYUDAS.get(clave), 'plegada': plegada}
