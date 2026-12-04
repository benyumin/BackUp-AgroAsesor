"""Fichas de detalle del panel de administración: todo lo que hay de una cuenta, un predio, un potrero o un insumo.

Son pantallas de lectura. Desde cada ficha el administrador salta a lo relacionado (el predio de un potrero, los
potreros de un predio, el propietario…), edita el registro o lo archiva, desactiva o elimina con
``admin_gestion.admin_accion``.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from ..auth import administrador_requerido
from ..estado_insumo import CON_REGISTROS_SAG, estados
from ..estado_insumo import insignia as insignia_estado
from ..models import (
    ActividadAgricola,
    CalculoAgricola,
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    TemporadaCultivo,
)
from ..gestion_admin import impacto
from ..validators import formatear_telefono
from .admin_comun import (
    bloque_datos,
    bloque_linea,
    bloque_tabla,
    boton,
    celda,
    cifra,
    dia,
    dia_hora,
    ficha,
    ha,
    insignia,
    menu_acciones,
    nombre_cuenta,
    numero,
)

User = get_user_model()

LIMITE_FILAS = 8


def _con_consulta(url, **parametros):
    return f'{url}?{urlencode(parametros)}'


def _historial(consulta, limite=LIMITE_FILAS, breve=False):
    """Últimos movimientos del historial (que nunca se modifica ni se borra) como línea de tiempo."""
    eventos = []
    for movimiento in consulta.select_related('usuario')[:limite]:
        eventos.append(
            {
                'cuando': dia_hora(movimiento.creado),
                'etiqueta': movimiento.get_accion_display(),
                'texto': '' if breve else movimiento.resumen,
                'quien': nombre_cuenta(movimiento.usuario) if movimiento.usuario_id else 'Sistema',
            }
        )
    return eventos


def _estado_actividad(actividad):
    if actividad.estado == ActividadAgricola.Estado.COMPLETADA:
        return celda('Completada', insignia='ok')
    if actividad.estado == ActividadAgricola.Estado.CANCELADA:
        return celda('Cancelada', insignia='apagado')
    return celda('Atrasada' if actividad.vencida else 'Pendiente', insignia='aviso' if actividad.vencida else '')


def _tabla_actividades(actividades, vacio, con_potrero=True):
    encabezados = ['Actividad', 'Potrero', 'Fecha', 'Estado'] if con_potrero else ['Actividad', 'Tipo', 'Fecha', 'Estado']
    filas = []
    for actividad in actividades:
        segunda = (
            celda(actividad.potrero.nombre, url=reverse('admin_potrero_ficha', args=[actividad.potrero_id]))
            if con_potrero
            else celda(actividad.get_tipo_display())
        )
        filas.append(
            [
                celda(actividad.nombre, actividad.get_tipo_display() if con_potrero else ''),
                segunda,
                celda(dia(actividad.fecha_programada)),
                _estado_actividad(actividad),
            ]
        )
    return filas, encabezados, vacio


def _tabla_calculos(calculos):
    return [
        [
            celda(calculo.get_operacion_display()),
            celda(calculo.potrero.nombre, url=reverse('admin_potrero_ficha', args=[calculo.potrero_id])),
            celda(dia(calculo.creado)),
        ]
        for calculo in calculos
    ]


def _coordenadas(latitud, longitud):
    if latitud is None or longitud is None:
        return ''
    return f'{numero(latitud, 5)}, {numero(longitud, 5)}'


# ----------------------------------------------------------------- cuenta


@administrador_requerido
def admin_usuario_ficha(request, pk):
    cuenta = get_object_or_404(User.objects.select_related('agricultor'), pk=pk)
    perfil = getattr(cuenta, 'agricultor', None)
    identidad = getattr(cuenta, 'identidad_google', None)
    politicas = cuenta.aceptaciones_politicas.first()
    es_admin = cuenta.is_staff
    volver = request.get_full_path()

    predios = Predio.objects.filter(propietario=cuenta)
    superficie = predios.aggregate(total=Sum('superficie_ha'))['total'] or Decimal(0)
    n_potreros = Potrero.objects.filter(predio__propietario=cuenta).count()
    n_actividades = ActividadAgricola.objects.filter(usuario=cuenta).count()
    n_calculos = CalculoAgricola.objects.filter(usuario=cuenta).count()
    predios_url = _con_consulta(reverse('admin_predios'), usuario=cuenta.pk)
    potreros_url = _con_consulta(reverse('admin_potreros'), usuario=cuenta.pk)

    filas_predios = []
    mis_predios = (
        Predio.todos.filter(propietario=cuenta)
        .select_related('zona')
        .annotate(n=Count('potreros', filter=Q(potreros__archivado_en__isnull=True), distinct=True))
        .order_by('-creado', '-pk')
    )
    for predio in mis_predios[:LIMITE_FILAS]:
        archivado = predio.archivado_en is not None
        filas_predios.append(
            [
                celda(predio.nombre, predio.ubicacion, url=reverse('admin_predio_ficha', args=[predio.pk])),
                celda(ha(predio.superficie_ha)),
                celda(str(predio.n)),
                celda('Archivado' if archivado else 'Vigente', insignia='apagado' if archivado else 'ok'),
            ]
        )
    filas_act, enc_act, vacio_act = _tabla_actividades(
        ActividadAgricola.objects.filter(usuario=cuenta).select_related('potrero').order_by('-fecha_programada', '-pk')[
            :LIMITE_FILAS
        ],
        'Todavía no registró actividades.',
    )
    bloques = [
        bloque_datos(
            'Cuenta',
            [
                ('Nombre', nombre_cuenta(cuenta)),
                ('Correo', cuenta.email or cuenta.get_username()),
                ('Teléfono', formatear_telefono(perfil.telefono) if perfil else ''),
                ('Comuna', perfil.comuna if perfil else ''),
                ('Tipo de cuenta', 'Administrador' if es_admin else 'Agricultor'),
                ('Estado', 'Activa' if cuenta.is_active else 'Desactivada: no puede ingresar'),
            ],
        ),
        bloque_datos(
            'Actividad en la plataforma',
            [
                ('Se registró', dia_hora(cuenta.date_joined)),
                ('Último ingreso', dia_hora(cuenta.last_login) or 'Nunca ha ingresado'),
                (
                    'Políticas aceptadas',
                    f'Versión {politicas.version} · {dia(politicas.aceptada_en)}' if politicas else 'Sin registro',
                ),
                (
                    'Ingreso con Google',
                    f'{identidad.get_metodo_display()} · desde {dia(identidad.vinculada_en)}'
                    if identidad
                    else 'No vinculada',
                ),
            ],
        ),
        bloque_tabla(
            'Predios',
            ['Predio', 'Superficie', 'Potreros', 'Estado'],
            filas_predios,
            'Todavía no tiene predios.',
            enlace=(predios_url + '&estado=todos', 'Ver todos sus predios') if filas_predios else None,
        ),
        bloque_tabla('Últimas actividades', enc_act, filas_act, vacio_act),
        bloque_tabla(
            'Últimos cálculos',
            ['Cálculo', 'Potrero', 'Fecha'],
            _tabla_calculos(CalculoAgricola.objects.filter(usuario=cuenta).select_related('potrero')[:5]),
            'Todavía no guardó cálculos.',
        ),
        bloque_linea(
            'Movimientos recientes',
            _historial(PredioHistorial.objects.filter(Q(usuario=cuenta) | Q(predio__propietario=cuenta)), breve=True),
            'Sin movimientos registrados.',
        ),
    ]
    if es_admin:
        botones, acciones = [], []
        aviso = 'Es una cuenta de administrador: se gestiona desde el servidor, no desde este panel.'
    else:
        botones = [
            boton('Editar datos', reverse('admin_usuario_editar', args=[cuenta.pk]), 'btn-secondary-agro', 'pencil'),
            boton(
                'Agregar predio',
                _con_consulta(reverse('admin_predio_nuevo'), propietario=cuenta.pk),
                'btn-secondary-agro',
                'plus',
            ),
        ]
        acciones = menu_acciones(
            'usuarios', cuenta.pk, ['desactivar' if cuenta.is_active else 'activar', 'eliminar'], volver
        )
        aviso = ''
    return ficha(
        request,
        'usuarios',
        reverse('admin_usuarios'),
        {
            'titulo': nombre_cuenta(cuenta),
            'subtitulo': cuenta.email or cuenta.get_username(),
            'insignias': [
                insignia('Administrador' if es_admin else 'Agricultor', 'aviso' if es_admin else ''),
                insignia('Activa' if cuenta.is_active else 'Desactivada', 'ok' if cuenta.is_active else 'apagado'),
            ],
            'aviso': aviso,
            'botones': botones,
            'acciones': acciones,
            'cifras': [
                cifra(predios.count(), 'predios vigentes', predios_url),
                cifra(n_potreros, 'potreros', potreros_url),
                cifra(ha(superficie), 'en predios'),
                cifra(n_actividades, 'actividades'),
                cifra(n_calculos, 'cálculos guardados'),
            ],
            'bloques': bloques,
        },
    )


# ------------------------------------------------------------------ predio


@administrador_requerido
def admin_predio_ficha(request, pk):
    predio = get_object_or_404(Predio.todos.select_related('propietario', 'zona'), pk=pk)
    dueno = predio.propietario
    archivado = predio.archivado_en is not None
    volver = request.get_full_path()

    potreros = Potrero.todos.filter(predio=predio)
    vigentes = potreros.filter(archivado_en__isnull=True)
    en_potreros = vigentes.aggregate(total=Sum('superficie_ha'))['total'] or Decimal(0)
    total_potreros = potreros.count()
    conteos = impacto('predios', [predio.pk])
    potreros_url = _con_consulta(reverse('admin_potreros'), predio=predio.pk, estado='todos')

    filas_potreros = []
    for potrero in potreros.select_related('cultivo').order_by('nombre', 'pk')[:LIMITE_FILAS]:
        apagado = potrero.archivado_en is not None
        filas_potreros.append(
            [
                celda(potrero.nombre, potrero.variedad, url=reverse('admin_potrero_ficha', args=[potrero.pk])),
                celda(ha(potrero.superficie_ha)),
                celda(potrero.cultivo.nombre if potrero.cultivo_id else 'Sin cultivo'),
                celda('Archivado' if apagado else 'Vigente', insignia='apagado' if apagado else 'ok'),
            ]
        )
    bloques = [
        bloque_datos(
            'Predio',
            [
                (
                    'Propietario',
                    f'{nombre_cuenta(dueno)} · {dueno.email}' if dueno.email else nombre_cuenta(dueno),
                    reverse('admin_usuario_ficha', args=[dueno.pk]),
                ),
                ('Ubicación', predio.ubicacion),
                ('Zona', predio.zona.nombre if predio.zona_id else ''),
                ('Coordenadas', _coordenadas(predio.latitud, predio.longitud)),
                ('Perímetro en el mapa', 'Dibujado' if predio.geojson else 'Sin dibujar'),
                ('Descripción', predio.descripcion),
                ('Observaciones', predio.observaciones),
            ],
        ),
        bloque_datos(
            'Superficie y registro',
            [
                ('Superficie del predio', ha(predio.superficie_ha)),
                ('Repartida en potreros', ha(en_potreros)),
                ('Sin asignar', ha(predio.superficie_ha - en_potreros)),
                ('Creado', dia_hora(predio.creado)),
                ('Última modificación', dia_hora(predio.actualizado)),
                ('Archivado el', dia_hora(predio.archivado_en) if archivado else ''),
            ],
        ),
        bloque_tabla(
            'Potreros',
            ['Potrero', 'Superficie', 'Cultivo', 'Estado'],
            filas_potreros,
            'Este predio todavía no tiene potreros.',
            enlace=(potreros_url, f'Ver los {total_potreros} potreros') if total_potreros > LIMITE_FILAS else None,
        ),
        bloque_linea(
            'Historial del predio',
            _historial(PredioHistorial.objects.filter(predio=predio), 10),
            'Sin movimientos registrados.',
        ),
    ]
    return ficha(
        request,
        'predios',
        reverse('admin_predios'),
        {
            'titulo': predio.nombre,
            'subtitulo': predio.ubicacion,
            'insignias': [insignia('Archivado' if archivado else 'Vigente', 'apagado' if archivado else 'ok')],
            'aviso': 'Está archivado: no aparece para el agricultor, pero conserva todos sus datos.' if archivado else '',
            'botones': [
                boton('Editar', reverse('admin_predio_editar', args=[predio.pk]), 'btn-secondary-agro', 'pencil'),
                boton(
                    'Agregar potrero',
                    _con_consulta(reverse('admin_potrero_nuevo'), predio=predio.pk),
                    'btn-secondary-agro',
                    'plus',
                ),
            ],
            'acciones': menu_acciones(
                'predios', predio.pk, ['restaurar' if archivado else 'archivar', 'eliminar'], volver
            ),
            'cifras': [
                cifra(ha(predio.superficie_ha), 'de superficie'),
                cifra(vigentes.count(), 'potreros vigentes', potreros_url),
                cifra(conteos['temporadas'], 'temporadas de cultivo'),
                cifra(conteos['actividades'], 'actividades'),
                cifra(conteos['calculos'], 'cálculos guardados'),
            ],
            'bloques': bloques,
        },
    )


# ----------------------------------------------------------------- potrero


def _perimetro(potrero):
    """Resumen del perímetro dibujado. Una ficha no debe romperse por un perímetro dañado: el administrador la usa para arreglarlo."""
    if not potrero.perimetro:
        return 'Sin dibujar'
    try:
        return f'Dibujado · {len(potrero.perimetro)} puntos · {numero(potrero.perimetro_m, 0)} m de contorno'
    except (ValidationError, ArithmeticError, KeyError, TypeError, ValueError, IndexError):
        return 'Dibujado (no se pudo medir)'


@administrador_requerido
def admin_potrero_ficha(request, pk):
    potrero = get_object_or_404(Potrero.todos.select_related('predio', 'predio__propietario', 'cultivo'), pk=pk)
    predio = potrero.predio
    dueno = predio.propietario
    archivado = potrero.archivado_en is not None
    volver = request.get_full_path()

    conteos = impacto('potreros', [potrero.pk])
    pendientes = ActividadAgricola.objects.filter(
        potrero=potrero, estado=ActividadAgricola.Estado.PENDIENTE
    ).count()

    filas_temporadas = [
        [
            celda(temporada.cultivo.nombre, temporada.variedad),
            celda(temporada.temporada_agricola or '—'),
            celda(dia(temporada.fecha_siembra) or '—'),
            celda(dia(temporada.fecha_cosecha) or '—'),
            celda(temporada.get_estado_display()),
        ]
        for temporada in TemporadaCultivo.objects.filter(potrero=potrero).select_related('cultivo')[:LIMITE_FILAS]
    ]
    filas_act, enc_act, vacio_act = _tabla_actividades(
        ActividadAgricola.objects.filter(potrero=potrero).order_by('-fecha_programada', '-pk')[:LIMITE_FILAS],
        'Este potrero no tiene actividades.',
        con_potrero=False,
    )
    bloques = [
        bloque_datos(
            'Potrero',
            [
                ('Predio', predio.nombre, reverse('admin_predio_ficha', args=[predio.pk])),
                (
                    'Propietario',
                    f'{nombre_cuenta(dueno)} · {dueno.email}' if dueno.email else nombre_cuenta(dueno),
                    reverse('admin_usuario_ficha', args=[dueno.pk]),
                ),
                ('Cultivo', potrero.cultivo.nombre if potrero.cultivo_id else 'Sin cultivo'),
                ('Variedad', potrero.variedad),
                ('Siembra', dia(potrero.fecha_siembra)),
                ('Cosecha', dia(potrero.fecha_cosecha)),
            ],
        ),
        bloque_datos(
            'Superficie y ubicación',
            [
                ('Superficie', ha(potrero.superficie_ha)),
                ('Perímetro en el mapa', _perimetro(potrero)),
                ('Coordenadas', _coordenadas(potrero.latitud, potrero.longitud)),
                ('Creado', dia_hora(potrero.creado)),
                ('Última modificación', dia_hora(potrero.actualizado)),
                ('Archivado el', dia_hora(potrero.archivado_en) if archivado else ''),
            ],
        ),
        bloque_tabla(
            'Temporadas de cultivo',
            ['Cultivo', 'Temporada', 'Siembra', 'Cosecha', 'Estado'],
            filas_temporadas,
            'Este potrero no tiene temporadas registradas.',
        ),
        bloque_tabla('Actividades', enc_act, filas_act, vacio_act),
        bloque_tabla(
            'Cálculos guardados',
            ['Cálculo', 'Potrero', 'Fecha'],
            _tabla_calculos(CalculoAgricola.objects.filter(potrero=potrero).select_related('potrero')[:5]),
            'No hay cálculos guardados para este potrero.',
        ),
        bloque_linea(
            'Historial del potrero',
            _historial(PredioHistorial.objects.filter(potrero=potrero)),
            'Sin movimientos registrados.',
        ),
    ]
    en_predio_archivado = predio.archivado_en is not None and not archivado
    aviso = ''
    if archivado:
        aviso = 'Está archivado: no aparece para el agricultor, pero conserva todos sus datos.'
    elif en_predio_archivado:
        aviso = 'El predio está archivado, por eso el agricultor tampoco ve este potrero.'
    return ficha(
        request,
        'potreros',
        reverse('admin_potreros'),
        {
            'titulo': potrero.nombre,
            'subtitulo': f'{predio.nombre} · {nombre_cuenta(dueno)}',
            'insignias': [
                insignia('Archivado' if archivado else 'Vigente', 'apagado' if archivado else 'ok'),
                *([insignia('Predio archivado', 'apagado')] if en_predio_archivado else []),
            ],
            'aviso': aviso,
            'botones': [
                boton('Editar', reverse('admin_potrero_editar', args=[potrero.pk]), 'btn-secondary-agro', 'pencil'),
                boton('Ver el predio', reverse('admin_predio_ficha', args=[predio.pk]), 'btn-ghost-agro', 'map'),
            ],
            'acciones': menu_acciones(
                'potreros', potrero.pk, ['restaurar' if archivado else 'archivar', 'eliminar'], volver
            ),
            'cifras': [
                cifra(ha(potrero.superficie_ha), 'de superficie'),
                cifra(conteos['temporadas'], 'temporadas de cultivo'),
                cifra(conteos['actividades'], 'actividades'),
                cifra(pendientes, 'pendientes'),
                cifra(conteos['calculos'], 'cálculos guardados'),
            ],
            'bloques': bloques,
        },
    )


# ------------------------------------------------------------------ insumo


def _cantidad(valor, unidad='', decimales=3):
    if valor is None:
        return ''
    return f'{numero(valor, decimales)} {unidad}'.strip()


def _porcentaje(valor, decimales=2):
    return f'{numero(valor, decimales)} %' if valor is not None else ''


def _lista(valores):
    return ', '.join(str(valor) for valor in valores) if isinstance(valores, (list, tuple)) else ''


def _bloque_opcional(titulo, pares):
    """Bloque con solo los datos que existen; ``None`` si no hay ninguno (no se muestra)."""
    bloque = bloque_datos(titulo, pares, ocultar_vacios=True)
    return bloque if bloque['datos'] else None


def _falta_para_calcular(insumo):
    """Lo que le falta al producto para que su dosis cuente como verificada (Insumo.dosis_con_fuente)."""
    if insumo.dosis_con_fuente:
        return 'Listo: dosis verificada con fuente'
    faltas = [
        texto
        for falta, texto in (
            (not insumo.vigente_en, 'estar vigente'),
            (insumo.estado_verificacion != 'verified', 'marcar el estado como Verificado con fuente'),
            (not insumo.fuente_url, 'el enlace de la fuente'),
            (not (insumo.dosis_hectarea and insumo.dosis_hectarea > 0), 'la dosis por hectárea'),
            (not insumo.dosis_fuente, 'la fuente de la dosis'),
            (not insumo.dosis_verificada, 'marcar Dosis verificada con la fuente'),
        )
        if falta
    ]
    return 'Falta: ' + ', '.join(faltas)


def _bloques_insumo(insumo, hoy, estado):
    vencido = insumo.vigencia_hasta is not None and insumo.vigencia_hasta < hoy
    ficha_texto = estado['ficha_texto']
    if estado['faltan']:
        ficha_texto += f" · falta: {', '.join(estado['faltan'])}"
    bloques = [
        bloque_datos(
            'Procedencia y verificación',
            [
                ('Procedencia', estado['procedencia_texto']),
                ('Estado SAG', estado['sag_texto']),
                ('Ficha técnica', ficha_texto),
                ('Dosis', estado['dosis_texto']),
            ],
        ),
        bloque_datos(
            'Producto',
            [
                ('Tipo', insumo.tipo.nombre),
                ('Cultivo', insumo.cultivo.nombre if insumo.cultivo_id else ''),
                ('Zona', insumo.zona.nombre if insumo.zona_id else ''),
                ('Fabricante', insumo.fabricante),
                ('Presentación', _cantidad(insumo.presentacion_cantidad, insumo.presentacion_unidad)),
                ('Descripción', insumo.descripcion),
            ],
        ),
        bloque_datos(
            'Fuente y vigencia',
            [
                ('Fuente', insumo.fuente_nombre, insumo.fuente_url),
                ('Fecha de verificación', dia(insumo.fecha_verificacion)),
                ('Etiqueta', 'Ver etiqueta' if insumo.etiqueta_url else '', insumo.etiqueta_url),
                ('Hoja de seguridad', 'Ver hoja' if insumo.hoja_seguridad_url else '', insumo.hoja_seguridad_url),
                ('Vigente desde', dia(insumo.vigencia_desde)),
                ('Vigente hasta', (dia(insumo.vigencia_hasta) + (' · vencida' if vencido else '')) if insumo.vigencia_hasta else ''),
                ('En el catálogo', 'Vigente' if insumo.vigente else 'Retirado'),
            ],
        ),
        bloque_datos(
            'Dosis',
            [
                ('Dosis por hectárea', _cantidad(insumo.dosis_hectarea, insumo.unidad_dosis)),
                ('Dosis máxima', _cantidad(insumo.dosis_maxima_hectarea, insumo.unidad_dosis_maxima)),
                ('Dosis verificada con fuente', 'Sí' if insumo.dosis_verificada else 'No'),
                ('Fuente de la dosis', insumo.dosis_fuente),
                ('Para usarse en las calculadoras', _falta_para_calcular(insumo)),
            ],
        ),
    ]
    opcionales = [
        _bloque_opcional(
            'Semilla',
            [
                ('Variedad', insumo.variedad_semilla),
                ('Tipo de semilla', insumo.tipo_semilla),
                ('Plantas objetivo por m²', _cantidad(insumo.plantas_objetivo_m2, decimales=3)),
                ('Peso de mil semillas', _cantidad(insumo.peso_mil_semillas_g, 'g')),
                ('Germinación', _porcentaje(insumo.germinacion_pct)),
                ('Pureza', _porcentaje(insumo.pureza_pct)),
            ],
        ),
        _bloque_opcional(
            'Fertilizante',
            [
                ('Nitrógeno (N)', _porcentaje(insumo.nitrogeno_pct, 3)),
                ('Fósforo (P₂O₅)', _porcentaje(insumo.fosforo_p2o5_pct, 3)),
                ('Potasio (K₂O)', _porcentaje(insumo.potasio_k2o_pct, 3)),
                ('Composición', insumo.composicion_nutricional),
            ],
        ),
        _bloque_opcional(
            'Plaguicida',
            [
                ('Ingrediente activo', insumo.ingrediente_activo),
                ('Concentración', insumo.concentracion),
                ('Formulación', insumo.formulacion),
                ('N° de autorización SAG', insumo.numero_autorizacion_sag),
                ('Cultivos autorizados', _lista(insumo.cultivos_autorizados)),
                ('Objetivos de control', _lista(insumo.objetivos_control)),
                ('Período de carencia', insumo.periodo_carencia),
                ('Tiempo de reingreso', insumo.tiempo_reingreso),
                ('Modo de aplicación', insumo.modo_aplicacion),
                ('Restricciones', insumo.restricciones),
                ('Precauciones ambientales', insumo.precauciones_ambientales),
                ('Advertencia para polinizadores', insumo.advertencia_polinizadores),
            ],
        ),
    ]
    bloques.extend(bloque for bloque in opcionales if bloque)
    return bloques


@administrador_requerido
def admin_insumo_ficha(request, pk):
    insumo = get_object_or_404(Insumo.objects.select_related('tipo', 'cultivo', 'zona', *CON_REGISTROS_SAG), pk=pk)
    estado = estados(insumo)
    hoy = timezone.localdate()
    es_semilla = insumo.tipo.nombre.casefold() == 'semilla'
    volver = request.get_full_path()
    usos = ActividadAgricola.objects.filter(insumo=insumo)

    filas_act, enc_act, vacio_act = _tabla_actividades(
        usos.select_related('potrero').order_by('-fecha_programada', '-pk')[:LIMITE_FILAS],
        'Ninguna actividad usa este producto todavía.',
    )
    bloques = _bloques_insumo(insumo, hoy, estado)
    bloques.append(bloque_tabla('Actividades que lo usan', enc_act, filas_act, vacio_act))

    origenes = []
    if estado['procedencia'] == 'sag_organica':
        origenes.append(f'Lista de fertilizantes orgánicos del SAG ({dia(insumo.registro_sag.fecha_lista)})')
    if estado['procedencia'] == 'sag_plaguicidas':
        origenes.append(
            f'Planilla de plaguicidas del SAG, N° {insumo.registro_plaguicida.numero_sag} '
            f'({dia(insumo.registro_plaguicida.fecha_planilla)})'
        )
    if origenes:
        bloques.append(bloque_datos('Origen oficial', [('Importado desde', ' · '.join(origenes))]))

    editar = reverse('admin_semilla_editar' if es_semilla else 'admin_insumo_editar', args=[insumo.pk])
    return ficha(
        request,
        'semillas' if es_semilla else 'insumos',
        reverse('admin_semillas' if es_semilla else 'admin_insumos'),
        {
            'titulo': insumo.nombre,
            'subtitulo': ' · '.join(parte for parte in (insumo.tipo.nombre, insumo.fabricante) if parte),
            'insignias': [
                insignia('Vigente' if insumo.vigente else 'Retirado', 'ok' if insumo.vigente else 'apagado'),
                *(
                    [insignia(f"SAG {estado['sag_texto'].lower()}", insignia_estado(estado['sag']))]
                    if estado['procedencia'] != 'manual'
                    else []
                ),
                insignia(estado['ficha_texto'], insignia_estado(estado['ficha'])),
            ],
            'aviso': '' if insumo.vigente else 'Está retirado: ya no se ofrece a los agricultores, pero las actividades y cálculos que lo usaron lo siguen mostrando.',
            'botones': [boton('Editar', editar, 'btn-secondary-agro', 'pencil')],
            'acciones': menu_acciones('insumos', insumo.pk, ['retirar' if insumo.vigente else 'publicar'], volver),
            'cifras': [cifra(usos.count(), 'actividades lo usan')],
            'bloques': bloques,
        },
    )
