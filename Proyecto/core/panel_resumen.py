"""Datos del Resumen del panel de administración: indicadores, calidad del catálogo, actividad y catálogo SAG.
Las comprobaciones del sistema (comprobar_sistema) siguen disponibles en /panel-admin/comprobar-sistema/.

Todo sale de consultas a la base (solo lectura). Las comprobaciones del sistema llaman de verdad a cada servicio y
solo se ejecutan cuando el administrador las pide; nunca muestran credenciales.
"""

import smtplib
import time
import urllib.request

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import Count, Max, Q, Sum
from django.urls import reverse
from django.utils import timezone

from .models import (
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    RegistroListaSAG,
    RegistroPlaguicidaSAG,
    VariedadSAG,
)

EJEMPLOS = 3  # registros de muestra por hallazgo (con enlace a su ficha)
TIMEOUT_SALUD = 4  # segundos por servicio


def _nombre(cuenta):
    return cuenta.get_full_name() or cuenta.get_username() if cuenta else 'Sistema'


# ---------- Indicadores ----------


def indicadores():
    usuarios = get_user_model().objects
    predios = Predio.objects.aggregate(total=Count('pk'), superficie=Sum('superficie_ha'))
    return {
        'agricultores_activos': usuarios.filter(is_staff=False, is_active=True).count(),
        'predios': predios['total'],
        'superficie': predios['superficie'],  # superficie_ha es obligatoria y > 0 en cada predio
        'potreros': Potrero.objects.count(),
        'catalogo': Insumo.objects.filter(vigente=True).count(),
    }


# ---------- Calidad del catálogo ----------


def _hallazgo(nivel, titulo, explicacion, registros, url_lista=''):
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
    }


def _insumos_vencidos(hoy):
    insumos = Insumo.objects.filter(vigente=True, vigencia_hasta__lt=hoy).order_by('nombre')
    return [
        (f'{i.nombre}: vigencia hasta {i.vigencia_hasta:%d-%m-%Y}', reverse('admin_insumo_ficha', args=[i.pk]))
        for i in insumos
    ]


def _insumos_manuales_sin_fuente():
    """Productos cargados a mano (sin registro SAG) que siguen sin verificar contra una fuente."""
    insumos = Insumo.objects.filter(
        vigente=True, estado_verificacion='unverified', registro_sag__isnull=True, registro_plaguicida__isnull=True
    ).order_by('nombre')
    return [(i.nombre, reverse('admin_insumo_ficha', args=[i.pk])) for i in insumos]


def _sag_sin_dosis():
    return Insumo.objects.filter(vigente=True, dosis_hectarea__isnull=True).filter(
        Q(registro_sag__isnull=False) | Q(registro_plaguicida__isnull=False)
    ).count()


def calidad_catalogo():
    """Lo que requiere revisión en el catálogo. Lo informativo (SAG sin dosis publicada) va aparte y no es error."""
    insumos = reverse('admin_insumos')
    hallazgos = [
        h
        for h in (
            _hallazgo(
                'error', 'Productos vigentes con la vigencia vencida',
                'Siguen disponibles en las calculadoras aunque su fecha de vigencia ya pasó.',
                _insumos_vencidos(timezone.localdate()), f'{insumos}?vigencia=vencida',
            ),
            _hallazgo(
                'revision', 'Productos cargados a mano sin fuente verificada',
                'No vienen del SAG y no tienen una fuente confirmada.',
                _insumos_manuales_sin_fuente(), f'{insumos}?verificacion=unverified',
            ),
        )
        if h
    ]
    return {'hallazgos': hallazgos, 'sag_sin_dosis': _sag_sin_dosis(), 'insumos_url': insumos}


# ---------- Actividad reciente ----------

# Solo cambios reales guardados en PredioHistorial (predios, potreros y cuentas eliminadas desde el panel).
# Sin fuente: cambios en productos e insumos (Insumo no guarda fecha ni autor).
VERBOS = {
    'created': 'Creó el predio',
    'updated': 'Modificó el predio',
    'perimeter_updated': 'Cambió el perímetro de',
    'area_updated': 'Cambió la superficie de',
    'archived': 'Archivó el predio',
    'restored': 'Restauró el predio',
    'deleted': 'Eliminó un predio',
    'plot_created': 'Creó el potrero',
    'plot_updated': 'Modificó el potrero',
    'crop_assigned': 'Asignó cultivo a',
    'plot_archived': 'Archivó el potrero',
    'plot_restored': 'Restauró el potrero',
    'plot_deleted': 'Eliminó un potrero',
}


def actividad(limite=5):
    eventos = []
    for mov in PredioHistorial.objects.select_related('usuario', 'predio', 'potrero')[:limite]:
        url, objeto = '', ''
        if mov.accion == 'deleted' and not mov.predio_id and mov.resumen.startswith('Cuenta #'):
            accion, icono, objeto = 'Eliminó una cuenta', 'user-x', mov.resumen.split(' eliminada')[0]
        else:
            accion = VERBOS.get(mov.accion, mov.get_accion_display())
            icono = 'layers' if mov.potrero_id or mov.accion.startswith('plot_') else 'map-pin'
            if mov.potrero_id and mov.potrero:
                objeto, url = mov.potrero.nombre, reverse('admin_potrero_ficha', args=[mov.potrero_id])
            elif mov.predio_id and mov.predio:
                objeto, url = mov.predio.nombre, reverse('admin_predio_ficha', args=[mov.predio_id])
        if mov.accion in ('deleted', 'plot_deleted'):
            icono = 'trash-2' if icono != 'user-x' else icono
        eventos.append(
            {'cuando': mov.creado, 'accion': accion, 'objeto': objeto, 'url': url, 'icono': icono,
             'quien': _nombre(mov.usuario)}
        )
    return eventos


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
                'total': modelo.objects.count(),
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
            'total': variedades.count(),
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
