"""Panel de administración propio de AgroAsesor (solo personal) y carga de los cultivos base.
"""

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..auth import administrador_requerido
from ..catalog import (
    CROP_GROUPS,
    ensure_base_crops,
)
from .admin_comun import DIAS_POR_VENCER, tabs_admin
from .base import render_page


def _avisos(gestion):
    """Lo que el administrador debería mirar, con un enlace a la lista ya filtrada. Solo aparece lo que tiene casos."""
    insumos = reverse('admin_insumos')
    avisos = []
    if gestion['insumos_vencidos']:
        n = gestion['insumos_vencidos']
        avisos.append(
            {
                'cantidad': n,
                'texto': f'{"producto vigente" if n == 1 else "productos vigentes"} con la vigencia vencida',
                'url': f'{insumos}?vigencia=vencida',
            }
        )
    if gestion['insumos_por_vencer']:
        n = gestion['insumos_por_vencer']
        avisos.append(
            {
                'cantidad': n,
                'texto': f'{"producto vence" if n == 1 else "productos vencen"} en los próximos {DIAS_POR_VENCER} días',
                'url': f'{insumos}?vigencia=por_vencer',
            }
        )
    if gestion['insumos_sin_verificar']:
        n = gestion['insumos_sin_verificar']
        avisos.append(
            {
                'cantidad': n,
                'texto': f'{"producto vigente" if n == 1 else "productos vigentes"} sin verificar con fuente',
                'url': f'{insumos}?verificacion=unverified',
            }
        )
    if gestion['agricultores_sin_predios']:
        n = gestion['agricultores_sin_predios']
        avisos.append(
            {
                'cantidad': n,
                'texto': 'agricultor activo sin ningún predio' if n == 1 else 'agricultores activos sin ningún predio',
                'url': reverse('admin_usuarios'),
            }
        )
    if gestion['cuentas_desactivadas']:
        n = gestion['cuentas_desactivadas']
        avisos.append(
            {
                'cantidad': n,
                'texto': f'{"cuenta desactivada" if n == 1 else "cuentas desactivadas"}',
                'url': f"{reverse('admin_usuarios')}?estado=inactivos",
            }
        )
    return avisos


@administrador_requerido
def admin_panel(request):
    from ..estadisticas import resumen_administrador, resumen_gestion

    gestion = resumen_gestion(DIAS_POR_VENCER)
    return render_page(
        request,
        'admin.html',
        'admin_panel',
        {
            'stats': resumen_administrador(),
            'gestion': gestion,
            'avisos': _avisos(gestion),
            'tabs': tabs_admin('resumen'),
            'base_crops_total': sum(len(names) for _group, names in CROP_GROUPS),
        },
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
