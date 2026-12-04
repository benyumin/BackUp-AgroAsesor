"""Calendario: calendario de mes con siembras, cosechas y labores, lo que sigue, la lista de potreros y la línea de
tiempo del año.
"""

import calendar as calendar_lib
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import number_format

from ..models import (
    ActividadAgricola,
    Potrero,
    Predio,
)
from ..seasons import (
    planning_state,
)
from .base import render_page
from .contexto_predios import ACTIVITY_ICONS, EN_POTREROS_VIGENTES, farm_cards, plan_form_url


def _days_text(days):
    return f'{days} día' if days == 1 else f'{days} días'


def _cuenta(cantidad, uno, varios):
    """«1 labor», «3 labores»."""
    return f'{cantidad} {uno if cantidad == 1 else varios}'


def _sowing_next_steps(user, farms, today):
    """Próximas labores del agricultor y qué le falta completar en sus potreros."""
    pending = list(
        ActividadAgricola.objects.filter(
            EN_POTREROS_VIGENTES,
            usuario=user,
            estado=ActividadAgricola.Estado.PENDIENTE,
            potrero__predio__propietario=user,
        )
        .select_related('potrero', 'potrero__predio')
        .order_by('fecha_programada', 'pk')
    )
    upcoming = []
    for activity in pending[:6]:
        days = (activity.fecha_programada - today).days
        if days < 0:
            label, tone = f'Atrasada {_days_text(-days)}', 'late'
        elif days == 0:
            label, tone = 'Hoy', 'today'
        elif days == 1:
            label, tone = 'Mañana', 'soon'
        else:
            label, tone = f'En {_days_text(days)}', 'soon' if days <= 7 else 'later'
        upcoming.append(
            {
                'activity': activity,
                'label': label,
                'tone': tone,
                'icon': ACTIVITY_ICONS.get(activity.tipo, 'clipboard-list'),
            }
        )
    overdue = sum(1 for activity in pending if activity.fecha_programada < today)
    sowing_planned = {activity.potrero_id for activity in pending if activity.tipo == ActividadAgricola.Tipo.SIEMBRA}

    tasks = []
    for farm in farms:
        plots = list(farm.potreros.all())
        if not plots:
            tasks.append(
                {
                    'icon': 'layout-grid',
                    'tone': 'info',
                    'text': f'Agrega el primer potrero de «{farm.nombre}»',
                    'hint': 'Sin potreros no se puede planificar la siembra.',
                    'url': reverse('potrero_create', kwargs={'predio_pk': farm.pk}),
                    'cta': 'Agregar potrero',
                }
            )
            continue
        for plot in plots:
            state = planning_state(plot)
            edit_url = reverse('potrero_edit', kwargs={'predio_pk': farm.pk, 'pk': plot.pk})
            plan_url = plan_form_url(plot, state)  # las fechas se completan en la temporada vigente
            sowing_date = state['sowing_date']
            if not state['has_crop']:
                tasks.append(
                    {
                        'icon': 'sprout',
                        'tone': 'warn',
                        'text': f'Asigna un cultivo a «{plot.nombre}»',
                        'hint': f'{farm.nombre} · {number_format(plot.superficie_ha, decimal_pos=2)} ha',
                        'url': edit_url,
                        'cta': 'Asignar cultivo',
                    }
                )
            elif not state['steps'][1]:
                tasks.append(
                    {
                        'icon': 'calendar-plus',
                        'tone': 'warn',
                        'text': f'Registra la fecha de siembra de «{plot.nombre}»',
                        'hint': f'{plot.cultivo.nombre} · {farm.nombre}',
                        'url': plan_url,
                        'cta': 'Registrar fecha',
                    }
                )
            elif not state['steps'][2]:
                tasks.append(
                    {
                        'icon': 'wheat',
                        'tone': 'info',
                        'text': f'Agrega la cosecha prevista de «{plot.nombre}»',
                        'hint': f'{plot.cultivo.nombre} · siembra {sowing_date:%d/%m/%Y}',
                        'url': plan_url,
                        'cta': 'Agregar fecha',
                    }
                )
            if sowing_date and sowing_date >= today and plot.pk not in sowing_planned:
                query = urlencode({'potrero': plot.pk, 'tipo': 'siembra', 'fecha': sowing_date.isoformat()})
                tasks.append(
                    {
                        'icon': 'clipboard-list',
                        'tone': 'action',
                        'text': f'Programa la labor de siembra de «{plot.nombre}»',
                        'hint': f'Siembra prevista el {sowing_date:%d/%m/%Y}',
                        'url': reverse('actividad_create') + '?' + query,
                        'cta': 'Programar labor',
                    }
                )
    return {
        'upcoming': upcoming,
        'pending_total': len(pending),
        'overdue': overdue,
        'tasks': tasks[:8],
        'tasks_total': len(tasks),
    }


def _sowing_timeline(farms, year, today):
    """Barras siembra -> cosecha de los potreros del usuario para un año (posiciones en %)."""
    import calendar as month_calendar

    def position(day):
        day = min(max(day, date(year, 1, 1)), date(year, 12, 31))
        days_in_month = month_calendar.monthrange(year, day.month)[1]
        return (day.month - 1 + (day.day - 1) / days_in_month) / 12 * 100

    rows, undated, outside = [], 0, 0
    for farm in farms:
        for plot in farm.potreros.all():
            sow, harvest = plot.fecha_siembra, plot.fecha_cosecha
            if not (sow or harvest):
                undated += 1
                continue
            start, end = sow or harvest, harvest or sow
            if end < date(year, 1, 1) or start > date(year, 12, 31):
                outside += 1
                continue
            left = position(start)
            right = position(end) + (100 / 12 / 30 if end.year == year else 0)
            width = max(right - left, 1.6)
            if sow and harvest:
                kind = 'range'
            elif sow:
                kind = 'sow'
            else:
                kind = 'harvest'
            rows.append(
                {
                    'farm': farm,
                    'plot': plot,
                    'kind': kind,
                    'start': start,
                    'end': end,
                    'left': f'{left:.2f}',
                    'width': f'{min(width, 100 - left):.2f}',
                    'cut_left': start.year < year,
                    'cut_right': end.year > year,
                    'crop': plot.cultivo.nombre if plot.cultivo_id else '',
                }
            )
    rows.sort(key=lambda row: (row['start'], row['farm'].nombre, row['plot'].nombre))
    return {
        'rows': rows,
        'undated': undated,
        'outside': outside,
        'year': year,
        'today': f'{position(today):.2f}' if today.year == year else '',
        'months': ['ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN', 'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC'],
    }


MESES = (
    'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
    'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
)  # fmt: skip
DIAS = ('lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo')
EVENTO_SIEMBRA, EVENTO_COSECHA, EVENTO_ATRASADA, EVENTO_LABOR, EVENTO_HECHA = (
    'siembra', 'cosecha', 'atrasada', 'labor', 'hecha',
)  # fmt: skip
# Orden dentro de un día: lo más importante primero (siembra y cosecha, después lo atrasado, lo pendiente y lo hecho).
ORDEN_DE_EVENTOS = (EVENTO_SIEMBRA, EVENTO_COSECHA, EVENTO_ATRASADA, EVENTO_LABOR, EVENTO_HECHA)
LEYENDA_DE_EVENTOS = (
    (EVENTO_SIEMBRA, 'Siembra'),
    (EVENTO_COSECHA, 'Cosecha'),
    (EVENTO_LABOR, 'Labor pendiente'),
    (EVENTO_ATRASADA, 'Atrasada'),
    (EVENTO_HECHA, 'Hecha'),
)


def _mes_pedido(texto, hoy):
    """Primer día del mes que se muestra: viene en ``?mes=AAAA-MM``; si no sirve, el mes de hoy."""
    try:
        anio, mes = str(texto or '').split('-')
        primero = date(int(anio), int(mes), 1)
    except (TypeError, ValueError):
        return hoy.replace(day=1)
    return primero if 2000 <= primero.year <= 2100 else hoy.replace(day=1)


def _dia_pedido(texto, mes):
    """Día elegido en ``?dia=AAAA-MM-DD``; solo vale si cae dentro del mes que se muestra."""
    try:
        dia = date.fromisoformat(str(texto or ''))
    except ValueError:
        return None
    return dia if (dia.year, dia.month) == (mes.year, mes.month) else None


def _titulo_del_dia(dia, hoy):
    """«Hoy · lunes 30 de noviembre», «Mañana · …» o «Miércoles 2 de diciembre»."""
    texto = f'{DIAS[dia.weekday()]} {dia.day} de {MESES[dia.month - 1]}'
    cerca = {hoy: 'Hoy', hoy + timedelta(days=1): 'Mañana', hoy - timedelta(days=1): 'Ayer'}.get(dia)
    return f'{cerca} · {texto}' if cerca else texto[0].upper() + texto[1:]


def _eventos_por_dia(user, farms, desde, hasta, hoy):
    """Siembras, cosechas y labores del agricultor entre dos fechas, agrupadas por día."""
    por_dia = {}

    def agrega(fecha, evento):
        por_dia.setdefault(fecha, []).append(evento)

    for farm in farms:
        for plot in farm.potreros.all():
            state = planning_state(plot)
            cultivo = plot.cultivo.nombre if plot.cultivo_id else ''
            for tipo, fecha, nombre, icono in (
                (EVENTO_SIEMBRA, state['sowing_date'], 'Siembra', 'sprout'),
                (EVENTO_COSECHA, state['harvest_date'], 'Cosecha', 'wheat'),
            ):
                if fecha and desde <= fecha <= hasta:
                    agrega(
                        fecha,
                        {
                            'tipo': tipo,
                            'icono': icono,
                            'titulo': f'{nombre} · {cultivo}' if cultivo else nombre,
                            'donde': f'{plot.nombre} · {farm.nombre}',
                            'estado': '',
                            'url': reverse('predio_detail', args=[farm.pk]) + f'?potrero={plot.pk}',
                        },
                    )
    labores = (
        ActividadAgricola.objects.filter(
            EN_POTREROS_VIGENTES,
            usuario=user,
            potrero__predio__propietario=user,
            fecha_programada__range=(desde, hasta),
        )
        .exclude(estado=ActividadAgricola.Estado.CANCELADA)
        .select_related('potrero', 'potrero__predio')
        .order_by('fecha_programada', 'pk')
    )
    for labor in labores:
        if labor.estado == ActividadAgricola.Estado.COMPLETADA:
            tipo, estado = EVENTO_HECHA, 'Hecha'
        elif labor.fecha_programada < hoy:
            tipo, estado = EVENTO_ATRASADA, f'Atrasada {_days_text((hoy - labor.fecha_programada).days)}'
        else:
            tipo, estado = EVENTO_LABOR, 'Hoy' if labor.fecha_programada == hoy else 'Pendiente'
        agrega(
            labor.fecha_programada,
            {
                'tipo': tipo,
                'icono': ACTIVITY_ICONS.get(labor.tipo, 'clipboard-list'),
                'titulo': labor.nombre,
                'donde': f'{labor.potrero.nombre} · {labor.potrero.predio.nombre}',
                'estado': estado,
                'url': reverse('actividad_detail', args=[labor.pk]),
            },
        )
    for lista in por_dia.values():
        lista.sort(key=lambda evento: ORDEN_DE_EVENTOS.index(evento['tipo']))  # estable: conserva el orden por hora de carga
    return por_dia


def _calendario_del_mes(user, farms, mes, dia_pedido, hoy):
    """Todo lo que dibuja el calendario de mes: semanas, un panel por día, resumen y enlaces de navegación."""
    semanas_de_fechas = calendar_lib.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month)
    desde, hasta = semanas_de_fechas[0][0], semanas_de_fechas[-1][-1]
    eventos = _eventos_por_dia(user, farms, desde, hasta, hoy)
    del_mes = [dia for semana in semanas_de_fechas for dia in semana if dia.month == mes.month]

    elegido = dia_pedido
    if elegido is None:
        if hoy in del_mes:
            elegido = hoy
        else:
            elegido = next((dia for dia in del_mes if eventos.get(dia)), mes)

    semanas, paneles = [], []
    for semana in semanas_de_fechas:
        fila = []
        for dia in semana:
            lista = eventos.get(dia, [])
            tonos = [tipo for tipo in ORDEN_DE_EVENTOS if any(evento['tipo'] == tipo for evento in lista)]
            fila.append(
                {
                    'iso': dia.isoformat(),
                    'numero': dia.day,
                    'del_mes': dia.month == mes.month,
                    'es_hoy': dia == hoy,
                    'elegido': dia == elegido,
                    'visibles': lista[:2],
                    'ocultos': max(len(lista) - 2, 0),
                    'tonos': tonos,
                    'cantidad': len(lista),
                    'url': f'?mes={dia:%Y-%m}&dia={dia.isoformat()}#detalle-del-dia',
                    'etiqueta': f'{dia.day} de {MESES[dia.month - 1]}: '
                    + (_cuenta(len(lista), 'cosa', 'cosas') if lista else 'sin nada'),
                }
            )
        semanas.append(fila)
    for dia in del_mes:
        paneles.append(
            {
                'iso': dia.isoformat(),
                'titulo': _titulo_del_dia(dia, hoy),
                'eventos': eventos.get(dia, []),
                'elegido': dia == elegido,
                'nueva_labor': reverse('actividad_create') + '?' + urlencode({'fecha': dia.isoformat()}),
            }
        )

    en_el_mes = [evento for dia in del_mes for evento in eventos.get(dia, [])]
    cuenta = Counter(evento['tipo'] for evento in en_el_mes)
    labores = cuenta[EVENTO_LABOR] + cuenta[EVENTO_ATRASADA] + cuenta[EVENTO_HECHA]
    resumen = []
    if cuenta[EVENTO_SIEMBRA]:
        resumen.append((EVENTO_SIEMBRA, _cuenta(cuenta[EVENTO_SIEMBRA], 'siembra', 'siembras')))
    if cuenta[EVENTO_COSECHA]:
        resumen.append((EVENTO_COSECHA, _cuenta(cuenta[EVENTO_COSECHA], 'cosecha', 'cosechas')))
    if labores:
        resumen.append((EVENTO_LABOR, _cuenta(labores, 'labor', 'labores')))
    if cuenta[EVENTO_ATRASADA]:
        resumen.append((EVENTO_ATRASADA, _cuenta(cuenta[EVENTO_ATRASADA], 'atrasada', 'atrasadas')))
    anterior = (mes - timedelta(days=1)).replace(day=1)
    siguiente = (mes + timedelta(days=32)).replace(day=1)
    return {
        'titulo': f'{MESES[mes.month - 1].capitalize()} {mes.year}',
        'mes': f'{mes:%Y-%m}',
        'anio': mes.year,
        'dias_de_la_semana': ('Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'),
        'semanas': semanas,
        'paneles': paneles,
        'resumen': resumen,
        'leyenda': LEYENDA_DE_EVENTOS,
        'anterior': f'{anterior:%Y-%m}' if anterior.year >= 2000 else '',
        'siguiente': f'{siguiente:%Y-%m}' if siguiente.year <= 2100 else '',
        'es_el_mes_de_hoy': (mes.year, mes.month) == (hoy.year, hoy.month),
        'hoy_url': f'?mes={hoy:%Y-%m}&dia={hoy.isoformat()}#detalle-del-dia',
    }




def _lista_de_potreros(cards):
    """«Mis potreros»: por predio, cada potrero con su cultivo, sus fechas y UN estado dicho con palabras simples."""
    predios = []
    for card in cards:
        filas = []
        for item in card['plots']:
            plot, ui = item['plot'], item['ui']
            state = planning_state(plot)
            pasos = ui['plan_steps']  # cultivo, fecha de siembra, fecha de cosecha
            if not ui['has_crop']:
                tono, estado = 'falta', 'Falta el cultivo'
            elif not pasos[1]:
                tono, estado = 'falta', 'Falta la fecha de siembra'
            elif not pasos[2]:
                tono, estado = 'falta', 'Falta la fecha de cosecha'
            elif ui['overdue']:
                tono, estado = EVENTO_ATRASADA, _cuenta(ui['overdue'], 'labor atrasada', 'labores atrasadas')
            elif ui['pending']:
                tono, estado = EVENTO_LABOR, _cuenta(ui['pending'], 'labor pendiente', 'labores pendientes')
            else:
                tono, estado = 'ok', 'Todo al día'
            if ui['plan_complete']:
                boton = {'label': 'Programar labor', 'url': ui['task_url']}
            else:
                boton = ui['primary']  # asignar el cultivo o completar la planificación
            filas.append(
                {
                    'plot': plot,
                    'cultivo': plot.cultivo.nombre if plot.cultivo_id else '',
                    'variedad': plot.variedad if plot.cultivo_id else '',
                    'siembra': state['sowing_date'],
                    'cosecha': state['harvest_date'],
                    'tono': tono,
                    'estado': estado,
                    'boton': boton,
                    'ficha_url': reverse('predio_detail', args=[card['predio'].pk]) + f'?potrero={plot.pk}',
                                    }
            )
        predios.append({'predio': card['predio'], 'filas': filas})
    return predios






@login_required
def calendario(request):
    # Registro de siembra: todos los predios del usuario con sus potreros, siempre leídos de la
    # base de datos, para que cada predio/potrero recién creado aparezca aquí sin pasos extra.
    sowing_farms = list(
        Predio.objects.filter(propietario=request.user)
        .select_related('zona')
        .prefetch_related(
            Prefetch(
                'potreros',
                queryset=Potrero.objects.select_related('cultivo')
                .prefetch_related('temporadas__cultivo')
                .order_by('nombre', 'pk'),
            )
        )
        .order_by('nombre', 'pk')
    )
    hoy = timezone.localdate()
    mes = _mes_pedido(request.GET.get('mes'), hoy)
    cal = _calendario_del_mes(request.user, sowing_farms, mes, _dia_pedido(request.GET.get('dia'), mes), hoy)
    try:
        timeline_year = int(request.GET.get('anio', mes.year))
    except (TypeError, ValueError):
        timeline_year = mes.year
    if not 2000 <= timeline_year <= 2100:
        timeline_year = mes.year
    timeline = _sowing_timeline(sowing_farms, timeline_year, hoy)
    next_steps = _sowing_next_steps(request.user, sowing_farms, hoy)
    return render_page(
        request,
        'calendario.html',
        'calendario',
        {
            'sowing_farms': sowing_farms,
            'cal': cal,
            'potreros_por_predio': _lista_de_potreros(farm_cards(request.user, sowing_farms)),
            'timeline': timeline,
            'next_steps': next_steps,
            'timeline_prev': timeline_year - 1,
            'timeline_next': timeline_year + 1,
            'abrir_anio': 'anio' in request.GET,
        },
    )
