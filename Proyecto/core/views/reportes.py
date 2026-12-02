"""Reportes del campo: resumen, cuaderno de campo, historial de cultivos y cálculos, con filtros y PDF/CSV.

``describe_calculation`` convierte un ``CalculoAgricola`` guardado (JSON de entrada y resultado) en un texto legible;
lo usan el inicio y los reportes.
"""

import csv
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.functions import Coalesce
from django.http import StreamingHttpResponse
from django.utils import timezone

from ..models import (
    ActividadAgricola,
    CalculoAgricola,
    Potrero,
    Predio,
    TemporadaCultivo,
)
from ..pdf import respuesta_pdf
from ..pdf.informes import informe_reporte
from .base import render_page
from .contexto_predios import plot_season_summary

REPORT_TYPES = [
    ('resumen', 'Resumen del predio', 'Superficie, potreros y estado general'),
    ('cuaderno', 'Cuaderno de campo', 'Labores, aplicaciones e insumos'),
    ('cultivos', 'Historial de cultivos', 'Temporadas, siembras y cosechas'),
    ('calculos', 'Cálculos guardados', 'Resultados y estimaciones agrícolas'),
]
REPORT_ICONS = {'resumen': 'layout-dashboard', 'cuaderno': 'notebook-pen', 'cultivos': 'sprout', 'calculos': 'calculator'}
CALCULOS_POR_PAGINA = 50
PDF_MAX_CALCULOS = 500  # el PDF lleva los más recientes; el CSV, el historial completo
# Una celda de texto que empieza así se abriría como fórmula en Excel; los números (con signo) no se tocan.
_INICIO_DE_FORMULA = ('=', '+', '-', '@', '\t', '\r')
_ES_NUMERO = re.compile(r'^[+-]?[\d.,]+(\s?%)?$')


def _fmt_number(value, digits=2):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ''
    text = f'{number:,.{digits}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return text.rstrip('0').rstrip(',') if ',' in text else text


ORIGEN_ETIQUETAS = {
    'documentado': 'Documentado',
    'catalogo': 'Catálogo',
    'usuario': 'Dato del usuario',
    'simulacion': 'Simulación',
    'ajustado': 'Ajustado',
}


def describe_calculation(calculation):
    """Resumen legible de un cálculo guardado (entrada y resultado JSON)."""
    data, entry = calculation.resultado or {}, calculation.entrada or {}
    operation = calculation.operacion
    detail, value = '', ''
    if operation == 'dose':
        value = f"{_fmt_number(data.get('amount'))} {data.get('unit', '')}"
        detail = (
            f"{_fmt_number(data.get('dose'), 3)} {data.get('dose_unit', '')} × {_fmt_number(entry.get('area_ha'), 4)} ha"
        )
    elif operation == 'coverage':
        value = f"{_fmt_number(data.get('percent'), 0)} % cubierto"
        detail = f"Necesario {_fmt_number(data.get('needed'))} {data.get('unit', '')} · disponible {_fmt_number(data.get('stock', entry.get('stock')))} {data.get('unit', '')}"
    elif operation == 'seed_population':
        value = f"{_fmt_number(data.get('amount'))} kg"
        detail = (
            f"{_fmt_number(data.get('rate'), 3)} kg/ha × {_fmt_number(entry.get('area_ha'), 4)} ha "
            '(por población objetivo)'
        )
    elif operation == 'fertilizer_nutrition':
        value = f"{_fmt_number(data.get('amount'))} {data.get('unit', 'kg')}"
        detail = f"{data.get('nutrient', '')}: {_fmt_number(data.get('nutrientNeedPerHa'))} kg/ha"
    elif operation == 'yield':
        value = f"{_fmt_number(data.get('production'))} ton"
        detail = f"{_fmt_number(data.get('rate'))} ton/ha × {_fmt_number(entry.get('area_ha'), 4)} ha"
    source = data.get('source') or data.get('nutrientSource') or ''
    kind = data.get('origin')
    if kind == 'adjusted' or (kind is None and data.get('adjusted')):
        origin_kind = 'ajustado'
        origin = f"Ajustado manualmente (catálogo: {_fmt_number(data.get('catalog_dose'), 3)} {data.get('catalog_unit', '')}) · simulación"
    elif kind == 'catalog':
        origin_kind = 'catalogo'
        origin = 'Dato de catálogo (sin respaldo completo)'
    elif kind == 'documented':
        origin_kind = 'documentado'
        origin = f'Documentado: {source}' if source else 'Documentado'
    elif data.get('simulation'):
        origin_kind = 'simulacion'
        origin = 'Simulación (dato sin fuente verificada)'
        if data.get('declared_source'):
            origin += f" · fuente indicada por la persona: {data['declared_source']}"
    elif data.get('verified') or data.get('source_verified'):
        origin_kind = 'documentado'
        origin = f'Documentado: {source}' if source else 'Documentado'
    else:
        origin_kind = 'usuario'
        origin = source or 'Dato ingresado por el usuario'
    return {
        'date': timezone.localtime(calculation.creado),
        'farm': calculation.potrero.predio.nombre,
        'plot': calculation.potrero.nombre,
        'operation': calculation.get_operacion_display(),
        'crop': entry.get('crop', ''),
        'product': data.get('product', '') or '',
        'value': value.strip(),
        'detail': detail.strip(),
        'origin': origin,
        'origin_kind': origin_kind,
        'origin_label': ORIGEN_ETIQUETAS[origin_kind],
    }


def csv_seguro(valor):
    """Evita que Excel interprete un texto como fórmula (=, +, -, @…). Los números y unidades quedan iguales."""
    if isinstance(valor, str) and valor.startswith(_INICIO_DE_FORMULA) and not _ES_NUMERO.match(valor):
        return "'" + valor
    return valor


def _pct(parte, total):
    return float(parte / total * 100) if total else 0.0


def _fecha(valor):
    return valor.strftime('%d/%m/%Y') if valor else ''


def _leer_fecha(texto):
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _filtros(request, farms, plots_all):
    """Filtros validados contra los predios y potreros del propio usuario (un id ajeno o inválido se ignora)."""
    predios = {str(pk) for pk in farms.values_list('pk', flat=True)}
    potreros = {str(pk): str(predio) for pk, predio in plots_all.values_list('pk', 'predio_id')}
    predio = request.GET.get('predio', '')
    potrero = request.GET.get('potrero', '')
    if predio not in predios:
        predio = ''
    if potrero not in potreros or (predio and potreros[potrero] != predio):
        potrero = ''
    if potrero:
        predio = potreros[potrero]
    start, end = _leer_fecha(request.GET.get('desde', '')), _leer_fecha(request.GET.get('hasta', ''))
    if start and end and start > end:
        start, end = end, start
    filters = {
        'predio': predio,
        'potrero': potrero,
        'desde': start.isoformat() if start else '',
        'hasta': end.isoformat() if end else '',
        'incluir_pendientes': request.GET.get('incluir_pendientes') == '1',
    }
    return filters, start, end


def _query(filters, **extra):
    datos = {clave: filters[clave] for clave in ('predio', 'potrero', 'desde', 'hasta') if filters[clave]}
    if filters['incluir_pendientes']:
        datos['incluir_pendientes'] = '1'
    datos.update({clave: valor for clave, valor in extra.items() if valor})
    return urlencode(datos)


def _resumen(user, today, plots, selected_farms, plot_ids, context):
    columns = ['Predio', 'Potrero', 'Superficie (ha)', 'Cultivo', 'Variedad', 'Temporada', 'Siembra',
               'Cosecha prevista', 'Estado']
    rows, farm_rows, crops = [], [], {}
    for farm in selected_farms:
        farm_plots = [plot for plot in plots if plot.predio_id == farm.pk]
        used = sum((plot.superficie_ha for plot in farm_plots), Decimal('0'))
        plot_rows = []
        for plot in farm_plots:
            summary = plot_season_summary(plot)
            plot_rows.append({'plot': plot, 'status': summary['status'], 'season': summary['season']})
            # El cultivo vigente del potrero (no sus temporadas pasadas): cada potrero se cuenta una sola vez.
            crop = plot.cultivo.nombre if plot.cultivo_id else 'Sin cultivo'
            crops[crop] = crops.get(crop, Decimal('0')) + plot.superficie_ha
            rows.append([farm.nombre, plot.nombre, _fmt_number(plot.superficie_ha, 4), crop, plot.variedad,
                         summary['season'], _fecha(plot.fecha_siembra), _fecha(plot.fecha_cosecha), summary['status']])
        total = farm.superficie_ha or Decimal('0')
        farm_rows.append({
            'farm': farm,
            'total': total,
            'plots': plot_rows,
            'used': used,
            'free': max(Decimal('0'), total - used),
            'use_pct': _pct(used, total),
            'bar_pct': min(_pct(used, total), 100.0),
            'over': bool(total) and used > total,
        })
    superficie = sum((row['total'] for row in farm_rows), Decimal('0'))
    # Superficie asignada a potreros (no es superficie cultivada); si un predio se pasa, cuenta hasta su total.
    asignada = sum((min(row['used'], row['total']) for row in farm_rows), Decimal('0'))
    estados = ActividadAgricola.objects.filter(usuario=user, potrero_id__in=plot_ids).aggregate(
        pendientes=Count('pk', filter=Q(estado=ActividadAgricola.Estado.PENDIENTE)),
        vencidas=Count('pk', filter=Q(estado=ActividadAgricola.Estado.PENDIENTE, fecha_programada__lt=today)),
        completadas=Count('pk', filter=Q(estado=ActividadAgricola.Estado.COMPLETADA)),
        canceladas=Count('pk', filter=Q(estado=ActividadAgricola.Estado.CANCELADA)),
    )
    total_labores = estados['pendientes'] + estados['completadas'] + estados['canceladas']
    area_plots = sum(crops.values(), Decimal('0'))
    context.update({
        'farm_rows': farm_rows,
        'summary_kpis': {
            'predios': len(farm_rows),
            'superficie': superficie,
            'potreros': len(plots),
            'con_cultivo': sum(1 for plot in plots if plot.cultivo_id),
            **estados,
        },
        'surface_chart': {
            'total': superficie,
            'asignada': asignada,
            'libre': max(Decimal('0'), superficie - asignada),
            'pct': _pct(asignada, superficie),
        } if superficie else None,
        'crop_chart': [
            {'name': name, 'ha': ha, 'pct': _pct(ha, area_plots), 'none': name == 'Sin cultivo'}
            for name, ha in sorted(crops.items(), key=lambda item: (item[0] == 'Sin cultivo', -item[1]))
        ] if area_plots else [],
        'activity_chart': [
            {'key': 'completadas', 'label': 'Completadas', 'n': estados['completadas'],
             'pct': _pct(estados['completadas'], total_labores)},
            {'key': 'pendientes', 'label': 'Pendientes', 'n': estados['pendientes'],
             'pct': _pct(estados['pendientes'], total_labores), 'vencidas': estados['vencidas']},
            {'key': 'canceladas', 'label': 'Canceladas', 'n': estados['canceladas'],
             'pct': _pct(estados['canceladas'], total_labores)},
        ] if total_labores else [],
    })
    indicadores = [
        ('Predios', len(farm_rows)),
        ('Superficie total', f'{_fmt_number(superficie, 4)} ha'),
        ('Superficie en potreros', f'{_fmt_number(asignada, 4)} ha ({_fmt_number(_pct(asignada, superficie), 0)} %)'),
        ('Potreros', len(plots)),
        ('Labores pendientes', f"{estados['pendientes']} ({estados['vencidas']} vencidas)"),
        ('Labores completadas', estados['completadas']),
    ]
    return columns, rows, indicadores


ES_APLICACION = (ActividadAgricola.Tipo.FERTILIZACION, ActividadAgricola.Tipo.CONTROL_FITOSANITARIO)


def _insumos_aplicados(activities):
    """Insumos de labores completadas, agrupados por producto, labor y unidad (nunca se suman unidades distintas)."""
    grupos = {}
    for item in activities:
        if item.estado != ActividadAgricola.Estado.COMPLETADA or not item.producto_nombre:
            continue
        clave = (item.producto_nombre, item.get_tipo_display(), item.unidad_total)
        grupo = grupos.setdefault(clave, {'product': clave[0], 'labor': clave[1], 'unit': clave[2],
                                          'cantidad': Decimal('0'), 'con_cantidad': 0, 'sin_cantidad': 0,
                                          'superficie': Decimal('0'), 'aplicaciones': 0})
        grupo['aplicaciones'] += 1
        if item.superficie_ha:
            grupo['superficie'] += item.superficie_ha
        if item.cantidad_total is not None:
            grupo['cantidad'] += item.cantidad_total
            grupo['con_cantidad'] += 1
        else:
            grupo['sin_cantidad'] += 1
    return sorted(grupos.values(), key=lambda grupo: (grupo['product'].lower(), grupo['labor']))


def _cuaderno(user, filters, start, end, plot_ids, context):
    activities = (
        ActividadAgricola.objects.filter(usuario=user, potrero_id__in=plot_ids)
        .select_related('potrero__predio', 'potrero__cultivo', 'insumo__tipo', 'temporada__cultivo')
        # Fecha de cada labor: la de ejecución si se hizo; si sigue pendiente, la programada.
        .annotate(fecha_ref=Coalesce('fecha_realizada', 'fecha_programada'))
    )
    if filters['incluir_pendientes']:
        activities = activities.exclude(estado=ActividadAgricola.Estado.CANCELADA)
    else:
        activities = activities.filter(estado=ActividadAgricola.Estado.COMPLETADA)
    if start:
        activities = activities.filter(fecha_ref__gte=start)
    if end:
        activities = activities.filter(fecha_ref__lte=end)
    activities = list(activities.order_by('fecha_ref', 'pk'))
    completadas = [item for item in activities if item.estado == ActividadAgricola.Estado.COMPLETADA]
    conflictos = sum(1 for item in activities if item.conflicto_carencia)
    alertas = [
        (conflictos, 'labor(es) con cosecha antes del fin de carencia'),
        (sum(1 for item in activities if item.tipo in ES_APLICACION and item.producto_nombre and item.dosis is None),
         'aplicación(es) con producto y sin dosis'),
        (sum(1 for item in completadas if not item.responsable.strip()), 'labor(es) completada(s) sin responsable'),
        (sum(1 for item in completadas if item.tipo in ES_APLICACION and not item.superficie_ha),
         'aplicación(es) completada(s) sin superficie tratada'),
    ]
    context.update({
        'field_log': activities,
        'field_kpis': {
            'total': len(activities),
            'completadas': len(completadas),
            'fitosanitarias': sum(1 for item in activities if item.tipo == ActividadAgricola.Tipo.CONTROL_FITOSANITARIO),
            'conflictos': conflictos,
        },
        'field_alerts': [{'n': n, 'text': texto} for n, texto in alertas if n],
        'inputs_used': _insumos_aplicados(activities),
    })
    columns = ['Fecha', 'Predio', 'Potrero', 'Cultivo', 'Labor', 'Producto', 'Objetivo', 'Dosis', 'Unidad',
               'Superficie (ha)', 'Cantidad total', 'Responsable', 'Condiciones', 'Fin de carencia', 'Estado']
    rows = []
    for item in activities:
        crop = (item.temporada.cultivo.nombre if item.temporada_id
                else (item.potrero.cultivo.nombre if item.potrero.cultivo_id else ''))
        rows.append([
            _fecha(item.fecha_ref), item.potrero.predio.nombre, item.potrero.nombre, crop, item.get_tipo_display(),
            item.producto_nombre, item.objetivo, _fmt_number(item.dosis, 3) if item.dosis else '', item.unidad_dosis,
            _fmt_number(item.superficie_ha, 4) if item.superficie_ha else '',
            f'{_fmt_number(item.cantidad_total)} {item.unidad_total}' if item.cantidad_total else '',
            item.responsable, item.condiciones_clima, _fecha(item.fecha_fin_carencia), item.get_estado_display(),
        ])
    k = context['field_kpis']
    indicadores = [('Labores', k['total']), ('Completadas', k['completadas']),
                   ('Aplicaciones fitosanitarias', k['fitosanitarias']), ('Alertas de carencia', k['conflictos'])]
    return columns, rows, indicadores


def _linea_de_tiempo(seasons):
    """Barras por potrero solo con temporadas que tienen siembra y cosecha; sin fechas no se inventan períodos."""
    con_fechas = [s for s in seasons if s.fecha_siembra and s.fecha_cosecha and s.fecha_cosecha >= s.fecha_siembra]
    if not con_fechas:
        return None
    inicio = min(s.fecha_siembra for s in con_fechas)
    fin = max(s.fecha_cosecha for s in con_fechas)
    dias = max((fin - inicio).days, 1)
    filas = {}
    for s in sorted(con_fechas, key=lambda item: item.fecha_siembra):
        fila = filas.setdefault(s.potrero_id, {'plot': s.potrero, 'bars': []})
        fila['bars'].append({
            'season': s,
            'left': (s.fecha_siembra - inicio).days / dias * 100,
            'width': max((s.fecha_cosecha - s.fecha_siembra).days / dias * 100, 1.5),
            'cosechada': s.estado in (TemporadaCultivo.Estado.COSECHADA, TemporadaCultivo.Estado.CERRADA),
        })
    years = list(range(inicio.year + (inicio.month > 1 or inicio.day > 1), fin.year + 1))
    return {
        'rows': sorted(filas.values(), key=lambda fila: (fila['plot'].predio.nombre, fila['plot'].nombre)),
        'start': inicio,
        'end': fin,
        'ticks': [{'year': y, 'left': (date(y, 1, 1) - inicio).days / dias * 100} for y in years],
        'sin_fechas': len(seasons) - len(con_fechas),
    }


def _cultivos(filters, start, end, plot_ids, context):
    seasons = TemporadaCultivo.objects.filter(potrero_id__in=plot_ids).select_related('potrero__predio', 'cultivo')
    if start:
        seasons = seasons.filter(Q(fecha_siembra__gte=start) | Q(fecha_siembra__isnull=True, creado__date__gte=start))
    if end:
        seasons = seasons.filter(Q(fecha_siembra__lte=end) | Q(fecha_siembra__isnull=True, creado__date__lte=end))
    seasons = list(seasons.order_by('potrero__predio__nombre', 'potrero__nombre', '-creado'))
    for season in seasons:
        season.duration = (
            (season.fecha_cosecha - season.fecha_siembra).days if season.fecha_siembra and season.fecha_cosecha else None
        )
        season.cosechada = season.estado in (TemporadaCultivo.Estado.COSECHADA, TemporadaCultivo.Estado.CERRADA)
    context.update({
        'seasons': seasons,
        'timeline': _linea_de_tiempo(seasons),
        'season_kpis': {
            'temporadas': len(seasons),
            'potreros': len({s.potrero_id for s in seasons}),
            'cultivos': len({s.cultivo_id for s in seasons}),
            'en_curso': sum(1 for s in seasons if s.estado in (TemporadaCultivo.Estado.PLANIFICADA,
                                                               TemporadaCultivo.Estado.SEMBRADA)),
        },
    })
    columns = ['Predio', 'Potrero', 'Temporada', 'Cultivo', 'Variedad', 'Siembra', 'Cosecha (registrada o prevista)',
               'Días', 'Estado', 'Observaciones']
    rows = [[s.potrero.predio.nombre, s.potrero.nombre, s.temporada_agricola, s.cultivo.nombre, s.variedad,
             _fecha(s.fecha_siembra), _fecha(s.fecha_cosecha), s.duration if s.duration is not None else '',
             s.get_estado_display(), s.observaciones] for s in seasons]
    k = context['season_kpis']
    indicadores = [('Temporadas', k['temporadas']), ('Potreros', k['potreros']), ('Cultivos distintos', k['cultivos']),
                   ('Planificadas o sembradas', k['en_curso'])]
    return columns, rows, indicadores


CALC_COLUMNS = ['Fecha', 'Predio', 'Potrero', 'Operación', 'Cultivo', 'Producto', 'Resultado', 'Detalle',
                'Origen del dato']


def _fila_de_calculo(item):
    return [item['date'].strftime('%d/%m/%Y %H:%M'), item['farm'], item['plot'], item['operation'], item['crop'],
            item['product'], item['value'], item['detail'], item['origin']]


def _calculos(request, start, end, plot_ids, context):
    Op = CalculoAgricola.Operacion
    calculations = CalculoAgricola.objects.filter(usuario=request.user, potrero_id__in=plot_ids)
    if start:
        calculations = calculations.filter(creado__date__gte=start)
    if end:
        calculations = calculations.filter(creado__date__lte=end)
    kpis = calculations.aggregate(
        total=Count('pk'),
        semillas=Count('pk', filter=Q(operacion=Op.POBLACION_SEMILLA)),
        fertilizacion=Count('pk', filter=Q(operacion=Op.NUTRICION)),
        dosis_cobertura=Count('pk', filter=Q(operacion__in=[Op.DOSIS, Op.COBERTURA])),
        rendimiento=Count('pk', filter=Q(operacion=Op.RENDIMIENTO)),
    )
    calculations = calculations.select_related('potrero__predio').order_by('-creado', '-pk')
    # La pantalla pagina; el CSV recorre el historial completo por partes; el PDF lleva los más recientes.
    page = Paginator(calculations, CALCULOS_POR_PAGINA).get_page(request.GET.get('pagina'))
    context.update({
        'calc_kpis': kpis,
        'calc_page': page,
        'calculations': [describe_calculation(item) for item in page.object_list],
    })
    indicadores = [('Cálculos guardados', kpis['total']), ('Semillas', kpis['semillas']),
                   ('Fertilización', kpis['fertilizacion']), ('Dosis y cobertura', kpis['dosis_cobertura'])]
    if kpis['rendimiento']:
        indicadores.append(('Rendimiento', kpis['rendimiento']))
    return calculations, indicadores


class _Eco:
    def write(self, valor):
        return valor


def _respuesta_csv(columns, rows, nombre):
    escritor = csv.writer(_Eco(), delimiter=';')

    def lineas():
        yield '﻿'  # BOM: Excel abre las tildes bien
        yield escritor.writerow(columns)
        for row in rows:
            yield escritor.writerow([csv_seguro(valor) for valor in row])

    response = StreamingHttpResponse(lineas(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return response


def _pdf_del_reporte(context, columns, rows, plots_all, farms, autor, indicadores, nota=''):
    """PDF del reporte con las mismas filas que la tabla y el CSV, más los filtros e indicadores."""
    filtros = context['report_filters']
    predio = next((f.nombre for f in farms if str(f.pk) == filtros['predio']), 'Todos')
    potrero = next((p.nombre for p in plots_all if str(p.pk) == filtros['potrero']), 'Todos')
    desde = date.fromisoformat(filtros['desde']).strftime('%d/%m/%Y') if filtros['desde'] else 'Sin límite'
    hasta = date.fromisoformat(filtros['hasta']).strftime('%d/%m/%Y') if filtros['hasta'] else 'Sin límite'
    datos_filtro = [('Predio', predio), ('Potrero', potrero), ('Desde', desde), ('Hasta', hasta)]
    if context['report_type'] == 'cuaderno':
        datos_filtro.append(
            ('Labores incluidas', 'Pendientes y realizadas' if filtros['incluir_pendientes'] else 'Solo realizadas')
        )
    if nota:
        datos_filtro.append(('Nota', nota))
    descripcion = next(help_text for key, _label, help_text in REPORT_TYPES if key == context['report_type'])
    return informe_reporte(context['report_title'], descripcion, columns, rows, datos_filtro, autor=autor,
                           indicadores=indicadores)


@login_required
def reportes(request):
    today = timezone.localdate()
    report_type = request.GET.get('tipo', 'resumen')
    if report_type not in {key for key, _label, _help in REPORT_TYPES}:
        report_type = 'resumen'
    farms = Predio.objects.filter(propietario=request.user).order_by('nombre')
    plots_all = (
        Potrero.objects.filter(predio__propietario=request.user)
        .select_related('predio')
        .order_by('predio__nombre', 'nombre')
    )
    filters, start, end = _filtros(request, farms, plots_all)
    plots = plots_all.select_related('cultivo').prefetch_related('temporadas__cultivo')
    if filters['predio']:
        plots = plots.filter(predio_id=filters['predio'])
    if filters['potrero']:
        plots = plots.filter(pk=filters['potrero'])
    plots = list(plots)
    plot_ids = [plot.pk for plot in plots]
    selected_farms = farms.filter(pk=filters['predio']) if filters['predio'] else farms
    owner = request.user.get_full_name() or request.user.get_username()

    context = {
        'report_types': [
            {'key': key, 'label': label, 'help': help_text, 'icon': REPORT_ICONS[key],
             'url': '?' + _query(filters, tipo=key)}
            for key, label, help_text in REPORT_TYPES
        ],
        'report_type': report_type,
        'report_title': dict((key, label) for key, label, _help in REPORT_TYPES)[report_type],
        'report_filters': filters,
        'report_farms': farms,
        'report_plots': plots_all,
        'generated_at': timezone.localtime(),
        'owner_name': owner,
        'today': today,
    }
    formato = request.GET.get('formato')
    nombre = f'agroasesor-{report_type}-{today:%Y%m%d}'
    if report_type == 'resumen':
        columns, rows, indicadores = _resumen(request.user, today, plots, selected_farms, plot_ids, context)
    elif report_type == 'cuaderno':
        columns, rows, indicadores = _cuaderno(request.user, filters, start, end, plot_ids, context)
    elif report_type == 'cultivos':
        columns, rows, indicadores = _cultivos(filters, start, end, plot_ids, context)
    else:
        calculations, indicadores = _calculos(request, start, end, plot_ids, context)
        columns = CALC_COLUMNS
        if formato == 'csv':
            rows = (_fila_de_calculo(describe_calculation(item)) for item in calculations.iterator(chunk_size=500))
        elif formato == 'pdf':
            rows = [_fila_de_calculo(describe_calculation(item)) for item in calculations[:PDF_MAX_CALCULOS]]
        else:
            rows = [_fila_de_calculo(item) for item in context['calculations']]

    if formato == 'pdf':
        nota = ''
        if report_type == 'calculos' and context['calc_kpis']['total'] > PDF_MAX_CALCULOS:
            nota = f'Se incluyen los {PDF_MAX_CALCULOS} cálculos más recientes; el CSV trae el historial completo.'
        return respuesta_pdf(
            _pdf_del_reporte(context, columns, rows, plots_all, farms, owner, indicadores, nota),
            f'{nombre}.pdf',
        )
    if formato == 'csv':
        return _respuesta_csv(columns, rows, f'{nombre}.csv')

    context.update({
        'csv_query': _query(filters, tipo=report_type, formato='csv'),
        'pdf_query': _query(filters, tipo=report_type, formato='pdf'),
        'row_count': context['calc_kpis']['total'] if report_type == 'calculos' else len(rows),
    })
    if report_type == 'calculos':
        page = context['calc_page']
        context['page_links'] = {
            'previous': '?' + _query(filters, tipo='calculos', pagina=page.previous_page_number())
            if page.has_previous() else '',
            'next': '?' + _query(filters, tipo='calculos', pagina=page.next_page_number()) if page.has_next() else '',
        }
    return render_page(request, 'reportes.html', 'reportes', context)
