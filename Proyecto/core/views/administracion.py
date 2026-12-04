"""Panel de administración propio de AgroAsesor (solo personal) y carga de los cultivos base.
"""

from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..auth import administrador_requerido
from ..catalog import ensure_base_crops
from .admin_comun import tabs_admin
from .base import render_page


SESION_SALUD = 'panel_admin_salud'


@administrador_requerido
def admin_panel(request):
    """Resumen: indicadores, pendientes comprobables, actividad, catálogo SAG y estado del sistema."""
    from .. import panel_resumen as resumen

    salud = request.session.get(SESION_SALUD)
    listas_sag = resumen.catalogo_sag()
    categorias = resumen.categorias_con_registros()
    tipo = request.GET.get('actividad', '')
    if tipo not in dict(categorias):
        tipo = ''
    return render_page(
        request,
        'admin.html',
        'admin_panel',
        {
            'indicadores': resumen.indicadores(),
            'pendientes': resumen.pendientes(),
            'actividad': resumen.movimientos({'tipo': tipo}, por_pagina=5)['filas'],
            'actividad_tipo': tipo,
            'actividad_categorias': categorias,
            'listas_sag': listas_sag,
            'sag_importado': resumen.ultima_importacion_sag(listas_sag),
            'salud': salud,
            'tabs': tabs_admin('resumen'),
        },
    )


def _fecha(texto):
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


@administrador_requerido
def admin_actividad(request):
    """Historial completo de movimientos, con búsqueda, filtros por GET y paginación."""
    from .. import panel_resumen as resumen

    categorias = resumen.categorias_con_registros()
    g = request.GET
    tipo = g.get('tipo', '') if g.get('tipo', '') in dict(categorias) else ''
    usuario = g.get('usuario', '')
    usuario = int(usuario) if usuario.isdigit() else None
    desde, hasta = _fecha(g.get('desde', '')), _fecha(g.get('hasta', ''))
    q = g.get('q', '').strip()[:80]
    try:
        pagina = int(g.get('pagina', 1))
    except ValueError:
        pagina = 1
    datos = resumen.movimientos({'tipo': tipo, 'usuario': usuario, 'desde': desde, 'hasta': hasta, 'q': q}, pagina)
    filtros = {'tipo': tipo, 'usuario': usuario or '', 'desde': desde or '', 'hasta': hasta or '', 'q': q}
    base = urlencode({k: v for k, v in filtros.items() if v})
    return render_page(
        request,
        'admin_actividad.html',
        'admin_panel',
        {
            **datos,
            'filtros': filtros,
            'base_qs': base,
            'categorias': categorias,
            'usuarios': get_user_model().objects.order_by('first_name', 'last_name', 'username').only(
                'pk', 'first_name', 'last_name', 'username'
            ),
            'tabs': tabs_admin('resumen'),
        },
    )


@administrador_requerido
@require_POST
def admin_comprobar_sistema(request):
    """Comprueba cada servicio de verdad (botón Comprobar ahora) y guarda el resultado en la sesión."""
    from ..panel_resumen import comprobar_sistema

    resultado = comprobar_sistema()
    request.session[SESION_SALUD] = {
        'hora': timezone.localtime(resultado['hora']).strftime('%d-%m-%Y %H:%M'),
        'servicios': resultado['servicios'],
    }
    return redirect(f"{reverse('admin_panel')}#sistema")


@administrador_requerido
@require_POST
def cultivos_base_cargar(request):
    """Acción explícita del administrador: carga los cultivos base que falten."""
    created = ensure_base_crops()
    if created:
        messages.success(request, f'Se cargaron {created} cultivos base. Ya aparecen al registrar potreros y cultivos.')
    else:
        messages.info(request, 'Los cultivos base ya estaban cargados; no se cambió nada.')
    return redirect('admin_panel')
