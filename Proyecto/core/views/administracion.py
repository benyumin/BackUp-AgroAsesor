"""Panel de administración propio de AgroAsesor (solo personal) y carga de los cultivos base.
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..auth import administrador_requerido
from ..catalog import ensure_base_crops
from .admin_comun import tabs_admin
from .base import render_page


@administrador_requerido
def admin_panel(request):
    """Resumen: indicadores, actividad reciente, calidad del catálogo y catálogos oficiales SAG."""
    from .. import panel_resumen as resumen

    listas_sag = resumen.catalogo_sag()
    return render_page(
        request,
        'admin.html',
        'admin_panel',
        {
            'indicadores': resumen.indicadores(),
            'calidad': resumen.calidad_catalogo(),
            'actividad': resumen.actividad(),
            'listas_sag': listas_sag,
            'sag_importado': resumen.ultima_importacion_sag(listas_sag),
            'tabs': tabs_admin('resumen'),
        },
    )


@administrador_requerido
@require_POST
def admin_comprobar_sistema(request):
    """Diagnóstico técnico bajo demanda (fuera del Resumen): comprueba cada servicio de verdad, sin credenciales."""
    from ..panel_resumen import comprobar_sistema

    resultado = comprobar_sistema()
    return JsonResponse(
        {'hora': timezone.localtime(resultado['hora']).isoformat(), 'servicios': resultado['servicios']}
    )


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
