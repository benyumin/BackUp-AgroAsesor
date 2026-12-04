"""Estadísticas del panel de administración (RF-26), calculadas solo con datos que ya existen."""

from collections import Counter
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import (
    ActividadAgricola,
    Agricultor,
    CalculoAgricola,
    Cultivo,
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    TemporadaCultivo,
)


def _texto(valor):
    return valor.strip() if isinstance(valor, str) and valor.strip() else ''


def _ranking(contador, limite):
    total = sum(contador.values())
    filas = []
    for nombre, cantidad in contador.most_common(limite):
        filas.append(
            {'nombre': nombre, 'cantidad': cantidad, 'porcentaje': round(cantidad * 100 / total) if total else 0}
        )
    return filas


def resumen_administrador(limite=5):
    usuarios = get_user_model().objects
    cultivos_en_calculos = Counter()
    insumos_en_calculos = Counter()
    cantidad_por_operacion = Counter()
    calculos_sin_cultivo = calculos_sin_insumo = 0

    nombres_insumo = dict(Insumo.objects.values_list('pk', 'nombre'))
    for calculo in CalculoAgricola.objects.only('operacion', 'entrada', 'resultado').iterator():
        entrada = calculo.entrada if isinstance(calculo.entrada, dict) else {}
        resultado = calculo.resultado if isinstance(calculo.resultado, dict) else {}
        cantidad_por_operacion[calculo.operacion] += 1

        cultivo = _texto(resultado.get('crop')) or _texto(entrada.get('crop'))
        if cultivo:
            cultivos_en_calculos[cultivo] += 1
        else:
            calculos_sin_cultivo += 1

        insumo = _texto(resultado.get('product'))
        if not insumo:
            identificador = str(entrada.get('product_id') or '')
            insumo = nombres_insumo.get(int(identificador), '') if identificador.isdigit() else ''
        if insumo:
            insumos_en_calculos[insumo] += 1
        else:
            calculos_sin_insumo += 1

    etiquetas = dict(CalculoAgricola.Operacion.choices)
    por_operacion = [
        {'nombre': etiquetas.get(clave, clave), 'cantidad': cantidad}
        for clave, cantidad in cantidad_por_operacion.most_common()
    ]
    actividades = ActividadAgricola.objects
    por_estado = {estado: actividades.filter(estado=estado).count() for estado, _ in ActividadAgricola.Estado.choices}

    return {
        'agricultores': usuarios.filter(is_staff=False).count(),
        'administradores': usuarios.filter(is_staff=True).count(),
        'predios': Predio.objects.count(),
        'potreros': Potrero.objects.count(),
        'cultivos_catalogo': Cultivo.objects.filter(activo=True).count(),
        'potreros_con_cultivo': Potrero.objects.filter(cultivo__isnull=False).count(),
        'temporadas': TemporadaCultivo.objects.count(),
        'calculos': sum(cantidad_por_operacion.values()),
        'calculos_por_operacion': por_operacion,
        'cultivos_mas_usados': _ranking(cultivos_en_calculos, limite),
        'insumos_mas_usados': _ranking(insumos_en_calculos, limite),
        'calculos_sin_cultivo': calculos_sin_cultivo,
        'calculos_sin_insumo': calculos_sin_insumo,
        'actividades': actividades.count(),
        'actividades_pendientes': por_estado.get(ActividadAgricola.Estado.PENDIENTE, 0),
        'actividades_completadas': por_estado.get(ActividadAgricola.Estado.COMPLETADA, 0),
        'actividades_canceladas': por_estado.get(ActividadAgricola.Estado.CANCELADA, 0),
    }


def resumen_gestion(dias_por_vencer=60):
    """Datos del resumen del panel: lo que requiere atención y los últimos registros. Solo lecturas."""
    hoy = timezone.localdate()
    usuarios = get_user_model().objects
    vigentes = Insumo.objects.filter(vigente=True)
    sin_predios = (
        usuarios.filter(is_staff=False, is_active=True)
        .annotate(n_predios=Count('predios', filter=Q(predios__archivado_en__isnull=True), distinct=True))
        .filter(n_predios=0)
    )
    desde = timezone.now() - timedelta(days=30)
    por_comuna = Counter()
    for fila in (
        Agricultor.objects.filter(user__is_staff=False, user__is_active=True)
        .exclude(comuna='')
        .values('comuna')
        .annotate(cantidad=Count('pk'))
    ):
        por_comuna[fila['comuna']] += fila['cantidad']
    por_cultivo = Counter()
    for fila in Potrero.objects.filter(cultivo__isnull=False).values('cultivo__nombre').annotate(cantidad=Count('pk')):
        por_cultivo[fila['cultivo__nombre']] += fila['cantidad']
    return {
        'nuevos_usuarios_30_dias': usuarios.filter(is_staff=False, date_joined__gte=desde).count(),
        'nuevos_predios_30_dias': Predio.objects.filter(creado__gte=desde).count(),
        'comunas': _ranking(por_comuna, 5),
        'potreros_por_cultivo': _ranking(por_cultivo, 5),
        'ultimos_cambios': [
            {
                'creado': movimiento.creado,
                'etiqueta': movimiento.get_accion_display(),
                'resumen': movimiento.resumen,
                'quien': (movimiento.usuario.get_full_name() or movimiento.usuario.get_username())
                if movimiento.usuario_id
                else 'Sistema',
            }
            for movimiento in PredioHistorial.objects.select_related('usuario')[:6]
        ],
        'insumos_vigentes': vigentes.count(),
        'insumos_sin_verificar': vigentes.filter(estado_verificacion='unverified').count(),
        'insumos_vencidos': vigentes.filter(vigencia_hasta__lt=hoy).count(),
        'insumos_por_vencer': vigentes.filter(
            vigencia_hasta__gte=hoy, vigencia_hasta__lte=hoy + timedelta(days=dias_por_vencer)
        ).count(),
        'predios_archivados': Predio.todos.filter(archivado_en__isnull=False).count(),
        'superficie_total_ha': Predio.objects.aggregate(total=Sum('superficie_ha'))['total'] or 0,
        'potreros_sin_cultivo': Potrero.objects.filter(cultivo__isnull=True).count(),
        'cuentas_desactivadas': usuarios.filter(is_staff=False, is_active=False).count(),
        'agricultores_sin_predios': sin_predios.count(),
        'ultimos_usuarios': list(usuarios.filter(is_staff=False).order_by('-date_joined', '-pk')[:5]),
        'ultimos_predios': list(Predio.objects.select_related('propietario').order_by('-creado', '-pk')[:5]),
    }
