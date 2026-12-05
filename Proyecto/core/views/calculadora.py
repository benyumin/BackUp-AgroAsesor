"""Calculadora agrícola (semillas, insumos y «¿Me alcanza?»)."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..calculos import ErrorCalculo, ejecutar_calculo
from ..models import CalculoAgricola
from ..pdf import respuesta_pdf
from ..pdf.informes import informe_calculo
from .base import render_page
from .contexto_predios import map_config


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
    tool = request.GET.get('herramienta', 'llevar')
    if tool not in {'llevar', 'alcanza'}:
        tool = 'llevar'
    return render_page(request, 'decisiones.html', 'decisiones', {'initial_tool': tool, 'maps_config': map_config()})


def calculadoras(request):
    """Página principal de «Calculadoras»: tres tarjetas que abren las calculadoras de ``decisiones``."""
    base = reverse('decisiones')
    calculadoras = [
        {'icono': 'sprout', 'titulo': 'Semillas', 'boton': 'Calcular semillas',
         'texto': 'Cuánta semilla necesitas para sembrar tu potrero, en kilos, semillas, tubérculos o plantas.',
         'url': f'{base}?herramienta=llevar&tipo=semillas'},
        {'icono': 'flask-conical', 'titulo': 'Fertilizantes e insumos', 'boton': 'Calcular insumos',
         'texto': 'Cuánto producto aplicar según su dosis por hectárea y la superficie del potrero.',
         'url': f'{base}?herramienta=llevar&tipo=insumos'},
        {'icono': 'scale', 'titulo': '¿Me alcanza?', 'boton': 'Comprobar',
         'texto': 'Si el producto que tienes alcanza para tu potrero: cobertura, faltante o sobrante.',
         'url': f'{base}?herramienta=alcanza'},
    ]
    return render_page(request, 'calculadoras.html', 'calculadoras', {'calculadoras': calculadoras})
