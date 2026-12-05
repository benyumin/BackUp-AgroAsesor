"""Calculadora agrícola (semillas e insumos)."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..calculos import ErrorCalculo, ejecutar_calculo
from ..models import CalculoAgricola, Potrero
from ..pdf import respuesta_pdf
from ..pdf.informes import informe_calculo
from .base import render_page
from .contexto_predios import decision_url, map_config


@login_required
@require_POST
def calculate(request):
    """Calcula desde la calculadora (POST JSON) y guarda el resultado en el historial del usuario."""
    if request.content_type != 'application/json':
        return JsonResponse({'error': 'Envía los datos como JSON.'}, status=415)
    if len(request.body) > 65536:
        return JsonResponse({'error': 'El cálculo supera el tamaño permitido.'}, status=413)
    try:
        payload = json.loads(request.body)
    except ValueError:
        return JsonResponse({'error': 'El cuerpo JSON no se pudo interpretar.'}, status=400)
    try:
        calculo = ejecutar_calculo(request.user, payload)
    except ErrorCalculo as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    if payload.get('preview') is True:
        # Vista previa en pantalla: se calcula con la misma lógica pero NO se guarda en el historial.
        return JsonResponse({'ok': True, 'calculation_id': None, 'preview': True, **calculo.resultado})
    guardado = CalculoAgricola.objects.create(
        usuario=request.user,
        potrero=calculo.potrero,
        operacion=calculo.operacion,
        entrada=calculo.entrada,
        resultado=calculo.resultado,
    )
    return JsonResponse({'ok': True, 'calculation_id': guardado.pk, **calculo.resultado})


@login_required
def calculo_pdf(request, pk):
    """Informe PDF de un cálculo guardado del usuario (solo el dueño puede descargarlo)."""
    calculo = get_object_or_404(
        CalculoAgricola.objects.select_related('potrero__predio', 'potrero__cultivo', 'usuario'),
        pk=pk,
        usuario=request.user,
    )
    tipo = (calculo.entrada or {}).get('calculation_type') or calculo.operacion
    return respuesta_pdf(informe_calculo(calculo), f'agroasesor-calculo-{tipo}-{calculo.pk}.pdf')


def decisiones(request):
    # «¿Me alcanza?» se retiró: los enlaces antiguos (?herramienta=alcanza) abren la calculadora de semillas e insumos.
    return render_page(request, 'decisiones.html', 'decisiones', {'initial_tool': 'llevar', 'maps_config': map_config()})


def calculadoras(request):
    """Página principal de «Calculadoras»: las dos calculadoras, accesos por potrero y los últimos cálculos."""
    base = reverse('decisiones')
    calculadoras = [
        {
            'icono': 'sprout',
            'titulo': 'Semillas',
            'texto': 'Cuánta semilla necesitas para sembrar tu potrero.',
            'necesitas': ['Potrero con cultivo', 'Semilla o variedad', 'Densidad por hectárea'],
            'obtienes': 'Total en kilos, semillas, tubérculos o plantas, con el desglose del cálculo.',
            'boton': 'Calcular semillas',
            'url': f'{base}?herramienta=llevar&tipo=semillas',
        },
        {
            'icono': 'flask-conical',
            'titulo': 'Fertilizantes e insumos',
            'texto': 'Cuánto producto aplicar en tu potrero.',
            'necesitas': ['Potrero con cultivo', 'Producto del catálogo', 'Dosis por hectárea'],
            'obtienes': 'Total en kilos o litros, con la fuente de la dosis y aviso si supera el máximo.',
            'boton': 'Calcular insumos',
            'url': f'{base}?herramienta=llevar&tipo=insumos',
        },
    ]
    potreros = [
        {
            'nombre': potrero.nombre,
            'predio': potrero.predio.nombre,
            'cultivo': potrero.cultivo.nombre,
            'superficie': potrero.superficie_ha,
            'semillas': decision_url('semillas', potrero),
            'insumos': decision_url('insumos', potrero),
        }
        # Potrero.objects ya excluye potreros y predios archivados.
        for potrero in Potrero.objects.filter(predio__propietario=request.user, cultivo__isnull=False)
        .select_related('predio', 'cultivo')
        .order_by('predio__nombre', 'nombre')[:6]
    ]
    ultimos = [
        {
            'tipo': 'Semillas' if (calculo.entrada or {}).get('calculation_type') == 'semillas' else 'Insumos',
            'potrero': calculo.potrero.nombre,
            'cantidad': (calculo.resultado or {}).get('amount'),
            'unidad': (calculo.resultado or {}).get('unit', ''),
            'creado': calculo.creado,
            'pdf': reverse('calculo_pdf', args=[calculo.pk]),
        }
        for calculo in CalculoAgricola.objects.filter(
            usuario=request.user, operacion=CalculoAgricola.Operacion.DOSIS
        ).select_related('potrero')[:5]
    ]
    return render_page(
        request,
        'calculadoras.html',
        'calculadoras',
        {'calculadoras': calculadoras, 'potreros': potreros, 'ultimos': ultimos},
    )
