"""Panel de administración propio de AgroAsesor (solo personal) y carga de los cultivos base.
"""

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..auth import administrador_requerido
from ..catalog import (
    CROP_GROUPS,
    ensure_base_crops,
)
from .admin_comun import tabs_admin
from .base import render_page


SESION_SALUD = 'panel_admin_salud'


@administrador_requerido
def admin_panel(request):
    """Resumen: indicadores, pendientes comprobables, actividad, catálogo SAG y estado del sistema."""
    from .. import panel_resumen as resumen

    salud = request.session.get(SESION_SALUD)
    return render_page(
        request,
        'admin.html',
        'admin_panel',
        {
            'indicadores': resumen.indicadores(),
            'pendientes': resumen.pendientes(),
            'actividad': resumen.actividad(),
            'listas_sag': resumen.catalogo_sag(),
            'salud': salud,
            'tabs': tabs_admin('resumen'),
            'base_crops_total': sum(len(names) for _group, names in CROP_GROUPS),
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
