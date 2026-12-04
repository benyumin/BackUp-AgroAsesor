"""Datos del Resumen del panel de administración: indicadores, pendientes comprobables, actividad, catálogo SAG y
estado del sistema.

Todo sale de consultas a la base (solo lectura). Las comprobaciones del sistema llaman de verdad a cada servicio y
solo se ejecutan cuando el administrador las pide; nunca muestran credenciales.
"""

import smtplib
import time
import urllib.request
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import DecimalField, Exists, F, Max, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from .models import (
    Agricultor,
    EventoVinculoGoogle,
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    RegistroListaSAG,
    RegistroPlaguicidaSAG,
    TemporadaCultivo,
    VariedadSAG,
)

EJEMPLOS = 3  # registros de muestra por hallazgo (con enlace a su ficha)
TOLERANCIA_HA = Decimal('0.01')
TIMEOUT_SALUD = 4  # segundos por servicio


def _nombre(cuenta):
    return cuenta.get_full_name() or cuenta.get_username() if cuenta else 'Sistema'


# ---------- Indicadores ----------


def indicadores():
    usuarios = get_user_model().objects
    return {
        'agricultores': usuarios.filter(is_staff=False).count(),
        'agricultores_activos': usuarios.filter(is_staff=False, is_active=True).count(),
        'predios': Predio.objects.count(),
        'potreros': Potrero.objects.count(),
        'potreros_con_cultivo': Potrero.objects.filter(cultivo__isnull=False).count(),
        'catalogo': Insumo.objects.filter(vigente=True).count(),
    }


# ---------- Pendientes: problemas comprobables en 4 niveles ----------


def _hallazgo(nivel, titulo, explicacion, registros, url_lista='', accion='Revisar'):
    """registros: lista de (texto, url). Solo se devuelve si hay al menos un caso."""
    if not registros:
        return None
    return {
        'nivel': nivel,
        'titulo': titulo,
        'explicacion': explicacion,
        'cantidad': len(registros),
        'ejemplos': registros[:EJEMPLOS],
        'url_lista': url_lista,
        'accion': accion,
    }


def _potreros_exceden_predio():
    suma = (
        Potrero.objects.filter(predio=OuterRef('pk'))
        .values('predio')
        .annotate(total=Sum('superficie_ha'))
        .values('total')
    )
    predios = Predio.objects.annotate(
        asignada=Coalesce(Subquery(suma), Value(0), output_field=DecimalField(max_digits=14, decimal_places=4))
    ).filter(asignada__gt=F('superficie_ha') + TOLERANCIA_HA)
    return [
        (f'{p.nombre}: {p.asignada:.2f} ha en potreros de {p.superficie_ha:.2f} ha',
         reverse('admin_predio_ficha', args=[p.pk]))
        for p in predios.order_by('nombre')
    ]


def _temporadas_con_fechas_invertidas():
    temporadas = TemporadaCultivo.objects.filter(
        fecha_siembra__isnull=False, fecha_cosecha__isnull=False, fecha_cosecha__lt=F('fecha_siembra')
    ).select_related('potrero__predio')
    return [
        (f'{t.potrero.predio.nombre} · {t.potrero.nombre}: cosecha {t.fecha_cosecha:%d-%m-%Y} antes de la siembra',
         reverse('admin_potrero_ficha', args=[t.potrero_id]))
        for t in temporadas
        if t.potrero_id and t.potrero.archivado_en is None
    ]


def _insumos_vencidos(hoy):
    insumos = Insumo.objects.filter(vigente=True, vigencia_hasta__lt=hoy).order_by('nombre')
    return [
        (f'{i.nombre}: vigencia hasta {i.vigencia_hasta:%d-%m-%Y}', reverse('admin_insumo_ficha', args=[i.pk]))
        for i in insumos
    ]


def _potreros_con_cultivo_inactivo():
    potreros = Potrero.objects.filter(cultivo__activo=False).select_related('predio', 'cultivo')
    return [
        (f'{p.predio.nombre} · {p.nombre}: {p.cultivo.nombre} está desactivado en el catálogo',
         reverse('admin_potrero_ficha', args=[p.pk]))
        for p in potreros
    ]


def _predios_sin_ubicacion():
    predios = Predio.objects.filter(Q(geojson__isnull=True) & (Q(latitud__isnull=True) | Q(longitud__isnull=True)))
    return [(p.nombre, reverse('admin_predio_ficha', args=[p.pk])) for p in predios.order_by('nombre')]


def _perfiles_incompletos():
    usuarios = get_user_model().objects.filter(is_staff=False, is_active=True)
    completos = Agricultor.objects.exclude(telefono='').exclude(comuna='').values('user_id')
    return [
        (_nombre(u), reverse('admin_usuario_ficha', args=[u.pk]))
        for u in usuarios.exclude(pk__in=completos).order_by('-date_joined')
    ]


def _insumos_manuales_sin_fuente():
    """Productos cargados a mano (sin registro SAG) que siguen sin verificar contra una fuente."""
    insumos = Insumo.objects.filter(
        vigente=True, estado_verificacion='unverified', registro_sag__isnull=True, registro_plaguicida__isnull=True
    ).order_by('nombre')
    return [(i.nombre, reverse('admin_insumo_ficha', args=[i.pk])) for i in insumos]


def _sag_sin_dosis():
    insumos = Insumo.objects.filter(vigente=True, dosis_hectarea__isnull=True).filter(
        Q(registro_sag__isnull=False) | Q(registro_plaguicida__isnull=False)
    )
    return [(i.nombre, reverse('admin_insumo_ficha', args=[i.pk])) for i in insumos.order_by('nombre')]


def pendientes():
    """Hallazgos agrupados por nivel. No documentado es informativo: no cuenta como pendiente."""
    hoy = timezone.localdate()
    insumos = reverse('admin_insumos')
    hallazgos = [
        _hallazgo(
            'error', 'Potreros que suman más que su predio',
            'La superficie de los potreros supera la del predio: uno de los dos está mal medido.',
            _potreros_exceden_predio(), reverse('admin_predios'), 'Revisar predio',
        ),
        _hallazgo(
            'error', 'Temporadas con la cosecha antes que la siembra',
            'Las fechas están invertidas y el calendario no puede ubicarlas.',
            _temporadas_con_fechas_invertidas(), reverse('admin_potreros'),
        ),
        _hallazgo(
            'error', 'Productos vigentes con la vigencia vencida',
            'Siguen ofreciéndose en las calculadoras aunque su fecha de vigencia ya pasó.',
            _insumos_vencidos(hoy), f'{insumos}?vigencia=vencida', 'Editar',
        ),
        _hallazgo(
            'error', 'Potreros con un cultivo desactivado',
            'El cultivo ya no está activo en el catálogo, pero sigue asignado.',
            _potreros_con_cultivo_inactivo(), reverse('admin_potreros'),
        ),
        _hallazgo(
            'incompleto', 'Predios sin ubicación en el mapa',
            'No tienen perímetro ni coordenadas: no aparecen en el mapa ni tienen clima.',
            _predios_sin_ubicacion(), reverse('admin_predios'), 'Ver predio',
        ),
        _hallazgo(
            'incompleto', 'Agricultores con el perfil sin terminar',
            'Les falta el teléfono o la comuna.',
            _perfiles_incompletos(), reverse('admin_usuarios'), 'Ver cuenta',
        ),
        _hallazgo(
            'incompleto', 'Productos cargados a mano sin fuente verificada',
            'No vienen del SAG y nadie confirmó su fuente. Los productos importados del SAG no se cuentan aquí.',
            _insumos_manuales_sin_fuente(), f'{insumos}?verificacion=unverified', 'Ver producto',
        ),
        _hallazgo(
            'no_documentado', 'Productos SAG sin dosis en la lista oficial',
            'La lista del SAG no publica la dosis: no es un error, se muestra para saberlo.',
            _sag_sin_dosis(), insumos,
        ),
    ]
    hallazgos = [h for h in hallazgos if h]
    return {
        'hallazgos': hallazgos,
        'errores': sum(h['cantidad'] for h in hallazgos if h['nivel'] == 'error'),
        'incompletos': sum(h['cantidad'] for h in hallazgos if h['nivel'] == 'incompleto'),
    }


# ---------- Actividad reciente ----------


def _dia(cuando, hoy):
    fecha = timezone.localtime(cuando).date()
    if fecha == hoy:
        return 'Hoy'
    if (hoy - fecha).days == 1:
        return 'Ayer'
    return fecha.strftime('%d-%m-%Y')


# Bitácora: solo fuentes que ya existen y guardan quién y cuándo.
#   PredioHistorial     -> predios, potreros y cuentas eliminadas desde el panel
#   User.date_joined    -> registros de cuentas
#   EventoVinculoGoogle -> seguridad (vínculos con Google)
# Sin fuente confiable (pendiente): historial de ingresos (last_login solo guarda el último) y cambios del catálogo
# (Insumo no guarda fecha ni autor).
CATEGORIAS = [('usuarios', 'Usuarios'), ('predios', 'Predios'), ('potreros', 'Potreros'), ('seguridad', 'Seguridad')]
POR_PAGINA = 25
VENTANA_REGISTRO = timedelta(minutes=2)  # un vínculo con Google pegado al registro es el mismo movimiento

ACCIONES_POTRERO = ('plot_created', 'plot_updated', 'plot_archived', 'plot_restored', 'plot_deleted', 'crop_assigned')
VERBOS = {
    'created': ('Creó un predio', 'map-pin'),
    'updated': ('Modificó un predio', 'map-pin'),
    'perimeter_updated': ('Cambió el perímetro', 'map-pin'),
    'area_updated': ('Cambió la superficie', 'map-pin'),
    'archived': ('Archivó un predio', 'archive'),
    'restored': ('Restauró un predio', 'archive-restore'),
    'deleted': ('Eliminó un predio', 'trash-2'),
    'plot_created': ('Creó un potrero', 'layers'),
    'plot_updated': ('Modificó un potrero', 'layers'),
    'crop_assigned': ('Asignó un cultivo', 'sprout'),
    'plot_archived': ('Archivó un potrero', 'archive'),
    'plot_restored': ('Restauró un potrero', 'archive-restore'),
    'plot_deleted': ('Eliminó un potrero', 'trash-2'),
}
VERBOS_GOOGLE = {
    'vinculada': 'Vinculó Google',
    'confirmacion_pedida': 'Pidió confirmar Google',
    'clave_rechazada': 'Contraseña rechazada al vincular Google',
    'desvinculada': 'Desvinculó Google',
}
# Las cuentas eliminadas se registran en PredioHistorial sin predio (gestion_admin.eliminar_cuenta).
Q_CUENTA = Q(accion='deleted', predio__isnull=True, resumen__startswith='Cuenta #')
Q_POTRERO = Q(potrero__isnull=False) | Q(accion__in=ACCIONES_POTRERO)


def _nombres(prefijo, texto):
    return (
        Q(**{f'{prefijo}first_name__icontains': texto})
        | Q(**{f'{prefijo}last_name__icontains': texto})
        | Q(**{f'{prefijo}username__icontains': texto})
    )


def _filtrar(qs, campo_fecha, campo_usuario, filtros, buscar):
    if filtros.get('usuario'):
        qs = qs.filter(**{campo_usuario: filtros['usuario']})
    if filtros.get('desde'):
        qs = qs.filter(**{f'{campo_fecha}__date__gte': filtros['desde']})
    if filtros.get('hasta'):
        qs = qs.filter(**{f'{campo_fecha}__date__lte': filtros['hasta']})
    if filtros.get('q'):
        qs = qs.filter(buscar(filtros['q']))
    return qs.order_by(f'-{campo_fecha}', '-pk')


def _de_historial(mov, cuenta=False):
    if cuenta:
        accion, icono, categoria = 'Eliminó una cuenta', 'user-x', 'usuarios'
        objeto, url = mov.resumen.split(' eliminada')[0], ''
    else:
        accion, icono = VERBOS.get(mov.accion, (mov.get_accion_display(), 'map-pin'))
        categoria = 'potreros' if (mov.potrero_id or mov.accion in ACCIONES_POTRERO) else 'predios'
        if mov.potrero_id and mov.potrero:
            objeto, url = mov.potrero.nombre, reverse('admin_potrero_ficha', args=[mov.potrero_id])
        elif mov.predio_id and mov.predio:
            objeto, url = mov.predio.nombre, reverse('admin_predio_ficha', args=[mov.predio_id])
        else:
            objeto, url = 'Ya no existe', ''
    return {'id': f'h{mov.pk}', 'cuando': mov.creado, 'categoria': categoria, 'icono': icono, 'accion': accion,
            'quien': _nombre(mov.usuario), 'quien_id': mov.usuario_id, 'objeto': objeto, 'url': url,
            'detalle': mov.resumen}


def _de_registro(cuenta):
    google = getattr(cuenta, 'con_google', False)
    return {'id': f'u{cuenta.pk}', 'cuando': cuenta.date_joined, 'categoria': 'usuarios', 'icono': 'user-plus',
            'accion': 'Se registró con Google' if google else 'Se registró', 'quien': _nombre(cuenta),
            'quien_id': cuenta.pk, 'objeto': 'Cuenta de agricultor',
            'url': reverse('admin_usuario_ficha', args=[cuenta.pk]),
            'detalle': 'Cuenta creada con Google.' if google else 'Cuenta de agricultor creada.'}


def _de_google(ev):
    url = reverse('admin_usuario_ficha', args=[ev.usuario_id]) if ev.usuario_id else ''
    return {'id': f'g{ev.pk}', 'cuando': ev.creado, 'categoria': 'seguridad', 'icono': 'shield',
            'accion': VERBOS_GOOGLE.get(ev.tipo, ev.get_tipo_display()),
            'quien': _nombre(ev.usuario) if ev.usuario_id else 'Cuenta eliminada', 'quien_id': ev.usuario_id,
            'objeto': 'Inicio de sesión con Google', 'url': url,
            'detalle': f'{ev.get_tipo_display()}{f" · {ev.detalle}" if ev.detalle else ""}.'}


def _fuentes(filtros):
    """(categoría, queryset ordenado, conversor) de cada fuente, ya filtrada. Nada se evalúa aquí."""
    usuarios = get_user_model().objects
    historial = PredioHistorial.objects.select_related('usuario', 'predio', 'potrero')
    buscar_mov = lambda t: Q(resumen__icontains=t) | _nombres('usuario__', t)  # noqa: E731
    vinculo_al_registrarse = EventoVinculoGoogle.objects.filter(
        usuario=OuterRef('pk'), tipo='vinculada', creado__lte=OuterRef('date_joined') + VENTANA_REGISTRO
    )
    registros = usuarios.filter(is_staff=False).annotate(con_google=Exists(vinculo_al_registrarse))
    google = EventoVinculoGoogle.objects.select_related('usuario').exclude(
        tipo='vinculada', usuario__isnull=False, creado__lte=F('usuario__date_joined') + VENTANA_REGISTRO
    )
    fuentes = [
        ('usuarios', _filtrar(historial.filter(Q_CUENTA), 'creado', 'usuario_id', filtros, buscar_mov),
         lambda m: _de_historial(m, cuenta=True)),
        ('usuarios', _filtrar(registros, 'date_joined', 'pk', filtros, lambda t: _nombres('', t)), _de_registro),
        ('predios', _filtrar(historial.exclude(Q_CUENTA).exclude(Q_POTRERO), 'creado', 'usuario_id', filtros,
                             buscar_mov), _de_historial),
        ('potreros', _filtrar(historial.filter(Q_POTRERO), 'creado', 'usuario_id', filtros, buscar_mov),
         _de_historial),
        ('seguridad', _filtrar(google, 'creado', 'usuario_id', filtros,
                               lambda t: Q(detalle__icontains=t) | _nombres('usuario__', t)), _de_google),
    ]
    if filtros.get('tipo'):
        fuentes = [f for f in fuentes if f[0] == filtros['tipo']]
    return fuentes


def movimientos(filtros=None, pagina=1, por_pagina=POR_PAGINA):
    """Una página de la bitácora. Cada fuente trae solo las filas que podrían caer en esa página."""
    fuentes = _fuentes(filtros or {})
    total = sum(qs.count() for _cat, qs, _conv in fuentes)
    paginas = max(1, -(-total // por_pagina))
    pagina = min(max(1, pagina), paginas)
    tope = pagina * por_pagina
    filas = [conv(obj) for _cat, qs, conv in fuentes for obj in qs[:tope]]
    filas.sort(key=lambda e: e['cuando'], reverse=True)
    hoy = timezone.localdate()
    filas = filas[tope - por_pagina:tope]
    for e in filas:
        e['dia'] = _dia(e['cuando'], hoy)
        e['hora'] = timezone.localtime(e['cuando']).strftime('%H:%M')
    return {'filas': filas, 'total': total, 'pagina': pagina, 'paginas': paginas}


def categorias_con_registros():
    """Solo las categorías que tienen al menos un movimiento real."""
    presentes = {cat for cat, qs, _conv in _fuentes({}) if qs.exists()}
    return [(clave, texto) for clave, texto in CATEGORIAS if clave in presentes]


# ---------- Catálogo SAG ----------


def catalogo_sag():
    listas = []
    for nombre, modelo, campo_vigente, campo_fecha in (
        ('Fertilizantes y bioestimulantes (orgánicos)', RegistroListaSAG, 'en_lista_vigente', 'fecha_lista'),
        ('Plaguicidas autorizados', RegistroPlaguicidaSAG, 'en_planilla_vigente', 'fecha_planilla'),
    ):
        datos = modelo.objects.aggregate(fecha=Max(campo_fecha), importado=Max('actualizado'))
        listas.append(
            {
                'nombre': nombre,
                'vigentes': modelo.objects.filter(**{campo_vigente: True}).count(),
                'retirados': modelo.objects.filter(**{campo_vigente: False}).count(),
                'fecha': datos['fecha'],
                'importado': datos['importado'],
            }
        )
    variedades = VariedadSAG.objects
    ultima = variedades.order_by('-actualizado').values('actualizacion', 'actualizado').first()
    listas.append(
        {
            'nombre': 'Registro de variedades',
            'vigentes': variedades.filter(en_registro_vigente=True).count(),
            'retirados': variedades.filter(en_registro_vigente=False).count(),
            'fecha_texto': ultima['actualizacion'] if ultima else '',
            'importado': ultima['actualizado'] if ultima else None,
        }
    )
    return listas


def ultima_importacion_sag(listas):
    fechas = [lista['importado'] for lista in listas if lista.get('importado')]
    return max(fechas) if fechas else None


# ---------- Estado del sistema (comprobaciones reales, bajo demanda) ----------


def _medir(funcion):
    inicio = time.monotonic()
    try:
        detalle = funcion()
        return {'estado': 'ok', 'detalle': detalle or 'Responde', 'ms': round((time.monotonic() - inicio) * 1000)}
    except Exception as exc:  # cualquier falla del servicio se informa, sin detener las demás
        return {'estado': 'error', 'detalle': type(exc).__name__, 'ms': round((time.monotonic() - inicio) * 1000)}


def _base_de_datos():
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1')
        cursor.fetchone()
    return f'Responde ({connection.vendor})'


def _api_flask():
    peticion = urllib.request.Request(settings.AGROASESOR_API_URL + '/api/v1/health', headers={'Accept': 'application/json'})
    with urllib.request.urlopen(peticion, timeout=TIMEOUT_SALUD) as respuesta:  # noqa: S310 (URL de la configuración)
        if respuesta.status != 200:
            raise RuntimeError(respuesta.status)


def _clima():
    from .clima import consultar

    consultar(-33.6866, -71.2167, timeout=TIMEOUT_SALUD)  # Melipilla


def _correo():
    """Abre y cierra la conexión con el servidor SMTP, sin iniciar sesión ni enviar nada."""
    opciones = settings.CORREO_OPCIONES
    clase = smtplib.SMTP_SSL if opciones.get('use_ssl') else smtplib.SMTP
    servidor = clase(opciones['host'], opciones['port'], timeout=TIMEOUT_SALUD)
    try:
        servidor.ehlo()
        if opciones.get('use_tls'):
            servidor.starttls()
    finally:
        servidor.quit()


def comprobar_sistema():
    from .google_auth import google_configurado

    sin_configurar = {'estado': 'sin_configurar', 'detalle': 'Sin configurar', 'ms': None}
    smtp = settings.CORREO_BACKEND.endswith('smtp.EmailBackend') and settings.CORREO_OPCIONES.get('host')
    return {
        'hora': timezone.now(),
        'servicios': [
            {'nombre': 'Base de datos', **_medir(_base_de_datos)},
            {'nombre': 'API Flask', **(_medir(_api_flask) if settings.AGROASESOR_API_URL else sin_configurar)},
            {'nombre': 'Clima (Open-Meteo)', **_medir(_clima)},
            {'nombre': 'Correo (servidor SMTP)', **(_medir(_correo) if smtp else sin_configurar)},
            {
                'nombre': 'Inicio de sesión con Google',
                **({'estado': 'configurado', 'detalle': 'Configurado (no se prueba sin un usuario)', 'ms': None}
                   if google_configurado() else sin_configurar),
            },
            {
                'nombre': 'Google Maps',
                **({'estado': 'configurado', 'detalle': 'Clave configurada (se prueba en el navegador)', 'ms': None}
                   if settings.GOOGLE_MAPS_API_KEY else sin_configurar),
            },
        ],
    }
