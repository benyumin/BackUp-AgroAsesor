"""Gestión desde el panel de administración: listas, altas, cambios y acciones (archivar, desactivar, eliminar…)
sobre usuarios, predios, potreros, semillas e insumos. Las fichas de detalle están en ``admin_fichas``.

Las acciones se aplican siempre con ``core.gestion_admin``: ahí están las reglas de qué se puede hacer con cada
registro y cómo se elimina de verdad (solo el administrador, con vista previa y confirmación escrita).
"""

import re
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from ..auth import administrador_requerido
from ..estado_insumo import CON_REGISTROS_SAG, ESTADOS_SAG, FILTRO_ESTADO_SAG, estados
from ..estado_insumo import insignia as insignia_estado
from ..gestion_admin import (
    ACCIONES,
    SIN_CONFIRMAR,
    TIPOS,
    aplicar,
    confirmacion_correcta,
    describir,
    impacto,
    texto_a_escribir,
)
from ..forms.administracion import InsumoAdminForm, PotreroAdminForm, PredioAdminForm, UsuarioAdminForm
from ..models import Cultivo, Insumo, Potrero, Predio, PredioHistorial, TipoInsumo
from ..validators import formatear_telefono
from .admin_comun import (
    DIAS_POR_VENCER,
    ESTADOS_REGISTRO,
    POR_PAGINA,
    boton,
    celda,
    chip,
    columnas,
    dia,
    filtro,
    formulario,
    ha,
    lista,
    menu_fila,
    nombre_cuenta,
    numero,
    orden,
    tabs_admin,
    volver_seguro,
)
from .base import render_page

User = get_user_model()

MAXIMO_EN_LOTE = 500
MAXIMO_VISIBLE = 15
FICHA_ELIMINADA = re.compile(r'^/panel-admin/(usuarios|predios|potreros|insumos)/\d+/')


def _pagina(request, consulta):
    return Paginator(consulta, POR_PAGINA).get_page(request.GET.get('pagina'))


def _entero(valor):
    return int(valor) if re.fullmatch(r'[0-9]{1,18}', valor or '') else None


def _porcentaje(valor):
    return f'{numero(valor, 2)} %' if valor is not None else '—'


# ---------------------------------------------------------------- usuarios

ORDEN_USUARIOS = {
    'cuenta': ('first_name', 'last_name', 'username'),
    'tipo': ('is_staff',),
    'comuna': ('agricultor__comuna',),
    'predios': ('n_predios',),
    'registro': ('date_joined',),
    'ultimo': ('last_login',),
    'estado': ('is_active',),
}
COLUMNAS_USUARIOS = [
    ('Cuenta', 'cuenta'),
    ('Tipo', 'tipo'),
    ('Comuna y teléfono', 'comuna'),
    ('Predios', 'predios'),
    ('Registro', 'registro'),
    ('Último ingreso', 'ultimo'),
    ('Estado', 'estado'),
]


@administrador_requerido
def admin_usuarios(request):
    q = request.GET.get('q', '').strip()
    filtros = [
        filtro(
            request,
            'rol',
            'Tipo de cuenta',
            [('', 'Todas'), ('agricultor', 'Agricultores'), ('administrador', 'Administradores')],
        ),
        filtro(request, 'estado', 'Estado', [('', 'Todos'), ('activos', 'Activos'), ('inactivos', 'Desactivados')]),
        filtro(request, 'predios', 'Predios', [('', 'Todos'), ('con', 'Con predios'), ('sin', 'Sin predios')]),
    ]
    cuentas = User.objects.select_related('agricultor').annotate(
        n_predios=Count('predios', filter=Q(predios__archivado_en__isnull=True), distinct=True)
    )
    if q:
        cuentas = cuentas.filter(
            Q(username__icontains=q)
            | Q(email__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(agricultor__comuna__icontains=q)
            | Q(agricultor__telefono__icontains=q)
        )
    rol, estado, con_predios = (f['actual'] for f in filtros)
    if rol:
        cuentas = cuentas.filter(is_staff=(rol == 'administrador'))
    if estado:
        cuentas = cuentas.filter(is_active=(estado == 'activos'))
    if con_predios == 'con':
        cuentas = cuentas.filter(n_predios__gt=0)
    elif con_predios == 'sin':
        cuentas = cuentas.filter(n_predios=0)
    ordenado = orden(request, ORDEN_USUARIOS, '-registro')
    pagina = _pagina(request, cuentas.order_by(*ordenado['expresiones']))

    volver = request.get_full_path()
    filas = []
    for cuenta in pagina:
        ficha_url = reverse('admin_usuario_ficha', args=[cuenta.pk])
        ficha = getattr(cuenta, 'agricultor', None)
        es_admin = cuenta.is_staff
        if es_admin:
            editar, acciones = None, []
        else:
            editar = reverse('admin_usuario_editar', args=[cuenta.pk])
            acciones = ['desactivar' if cuenta.is_active else 'activar', 'eliminar']
        predios_url = f"{reverse('admin_predios')}?{urlencode({'usuario': cuenta.pk, 'estado': 'todos'})}"
        filas.append(
            {
                'id': None if es_admin else cuenta.pk,
                'titulo': nombre_cuenta(cuenta),
                'celdas': [
                    celda(nombre_cuenta(cuenta), cuenta.email, url=ficha_url),
                    celda('Administrador' if es_admin else 'Agricultor', insignia='aviso' if es_admin else ''),
                    celda(
                        ficha.comuna if ficha and ficha.comuna else '—',
                        formatear_telefono(ficha.telefono) if ficha else '',
                    ),
                    celda(str(cuenta.n_predios), url=predios_url if cuenta.n_predios else ''),
                    celda(dia(cuenta.date_joined)),
                    celda(dia(cuenta.last_login), timezone.localtime(cuenta.last_login).strftime('%H:%M')) if cuenta.last_login else celda('Nunca'),
                    celda(
                        'Activa' if cuenta.is_active else 'Desactivada',
                        insignia='ok' if cuenta.is_active else 'apagado',
                    ),
                ],
                'menu': menu_fila('usuarios', cuenta.pk, ficha_url, editar, acciones, volver),
                'apagada': not cuenta.is_active,
                'nota': 'Se gestiona desde el servidor' if es_admin else '',
            }
        )
    return lista(
        request,
        'usuarios',
        'Usuarios',
        'Todas las cuentas. Abre una ficha para ver todo lo que tiene la persona, corrige sus datos, desactívala '
        'o elimínala con todo lo que registró. Las contraseñas y los permisos no se tocan desde aquí.',
        columnas(request, COLUMNAS_USUARIOS, ordenado),
        filas,
        pagina,
        filtros,
        [],
        'No hay cuentas con esos filtros.',
        tipo='usuarios',
    )


# ----------------------------------------------------------------- predios

ORDEN_PREDIOS = {
    'nombre': ('nombre',),
    'propietario': ('propietario__first_name', 'propietario__last_name', 'propietario__username'),
    'superficie': ('superficie_ha',),
    'potreros': ('n_potreros',),
    'zona': ('zona__nombre',),
    'creado': ('creado',),
    'estado': ('archivado_en',),
}
COLUMNAS_PREDIOS = [
    ('Predio', 'nombre'),
    ('Propietario', 'propietario'),
    ('Superficie', 'superficie'),
    ('Potreros', 'potreros'),
    ('Zona', 'zona'),
    ('Creado', 'creado'),
    ('Estado', 'estado'),
]


def _filtro_estado_registro(request):
    return filtro(request, 'estado', 'Estado', ESTADOS_REGISTRO, defecto='vigentes')


def _cuenta_del_filtro(request):
    """La cuenta indicada con ``?usuario=`` (para ver solo sus predios o potreros), si existe."""
    clave = _entero(request.GET.get('usuario'))
    return User.objects.filter(pk=clave).first() if clave else None


@administrador_requerido
def admin_predios(request):
    q = request.GET.get('q', '').strip()
    filtros = [_filtro_estado_registro(request)]
    predios = Predio.todos.select_related('propietario', 'zona').annotate(
        n_potreros=Count('potreros', filter=Q(potreros__archivado_en__isnull=True), distinct=True)
    )
    if q:
        predios = predios.filter(
            Q(nombre__icontains=q)
            | Q(ubicacion__icontains=q)
            | Q(propietario__username__icontains=q)
            | Q(propietario__email__icontains=q)
            | Q(propietario__first_name__icontains=q)
            | Q(propietario__last_name__icontains=q)
        )
    dueno_filtrado = _cuenta_del_filtro(request)
    ocultos, chips = [], []
    if dueno_filtrado:
        predios = predios.filter(propietario=dueno_filtrado)
        ocultos.append(('usuario', dueno_filtrado.pk))
        chips.append(chip(request, 'usuario', f'Predios de {nombre_cuenta(dueno_filtrado)}'))
    estado = filtros[0]['actual']
    if estado == 'vigentes':
        predios = predios.filter(archivado_en__isnull=True)
    elif estado == 'archivados':
        predios = predios.filter(archivado_en__isnull=False)
    ordenado = orden(request, ORDEN_PREDIOS, '-creado')
    pagina = _pagina(request, predios.order_by(*ordenado['expresiones']))

    volver = request.get_full_path()
    filas = []
    for predio in pagina:
        dueno = predio.propietario
        archivado = predio.archivado_en is not None
        ficha_url = reverse('admin_predio_ficha', args=[predio.pk])
        potreros_url = f"{reverse('admin_potreros')}?{urlencode({'predio': predio.pk, 'estado': 'todos'})}"
        nuevo_potrero = f"{reverse('admin_potrero_nuevo')}?{urlencode({'predio': predio.pk})}"
        filas.append(
            {
                'id': predio.pk,
                'titulo': predio.nombre,
                'celdas': [
                    celda(predio.nombre, predio.ubicacion, url=ficha_url),
                    celda(
                        nombre_cuenta(dueno),
                        dueno.email,
                        url=reverse('admin_usuario_ficha', args=[dueno.pk]),
                    ),
                    celda(ha(predio.superficie_ha)),
                    celda(str(predio.n_potreros), url=potreros_url if predio.n_potreros else ''),
                    celda(predio.zona.nombre if predio.zona_id else '—'),
                    celda(dia(predio.creado)),
                    celda('Archivado' if archivado else 'Vigente', insignia='apagado' if archivado else 'ok'),
                ],
                'menu': menu_fila(
                    'predios',
                    predio.pk,
                    ficha_url,
                    reverse('admin_predio_editar', args=[predio.pk]),
                    ['restaurar' if archivado else 'archivar', 'eliminar'],
                    volver,
                    extras=[('Agregar potrero', nuevo_potrero, 'plus'), ('Ver potreros', potreros_url, 'layers')],
                ),
                'apagada': archivado,
                'nota': '',
            }
        )
    return lista(
        request,
        'predios',
        'Predios',
        'Todos los predios de los agricultores. Archivar un predio lo oculta sin perder nada; eliminarlo lo borra '
        'con sus potreros, actividades y cálculos, después de mostrarte exactamente qué se va.',
        columnas(request, COLUMNAS_PREDIOS, ordenado),
        filas,
        pagina,
        filtros,
        [],
        'No hay predios con esos filtros.',
        tipo='predios',
        ocultos=ocultos,
        chips=chips,
    )


@administrador_requerido
@transaction.atomic
def admin_predio_form(request, pk=None):
    instance = get_object_or_404(Predio.todos, pk=pk) if pk else None
    superficie_anterior = instance.superficie_ha if instance else None  # el formulario modifica la instancia al validar
    initial = {}
    if instance is None:
        propietario = _entero(request.GET.get('propietario'))
        if propietario:
            initial['propietario'] = propietario
    form = PredioAdminForm(request.POST or None, instance=instance, initial=initial)
    if request.method == 'POST' and form.is_valid():
        predio = form.save()
        if instance is None:
            PredioHistorial.objects.create(
                predio=predio,
                usuario=request.user,
                accion=PredioHistorial.Accion.CREADO,
                resumen=f'Predio creado desde el panel de administración con una superficie de {predio.superficie_ha} ha.',
                superficie_nueva_ha=predio.superficie_ha,
            )
            messages.success(request, f'Predio «{predio.nombre}» creado.')
        else:
            cambiados = [str(form.fields[nombre].label or nombre) for nombre in form.changed_data]
            if cambiados:
                cambio_superficie = 'superficie_ha' in form.changed_data
                PredioHistorial.objects.create(
                    predio=predio,
                    usuario=request.user,
                    accion=PredioHistorial.Accion.ACTUALIZADO,
                    resumen='Datos modificados desde el panel de administración: ' + ', '.join(cambiados) + '.',
                    superficie_anterior_ha=superficie_anterior if cambio_superficie else None,
                    superficie_nueva_ha=predio.superficie_ha if cambio_superficie else None,
                )
            messages.success(request, f'Predio «{predio.nombre}» guardado.')
        return redirect('admin_predio_ficha', pk=predio.pk)
    return formulario(
        request,
        'predios',
        'Editar predio' if pk else 'Agregar predio',
        form,
        reverse('admin_predio_ficha', args=[pk]) if pk else reverse('admin_predios'),
        intro='La superficie se escribe a mano. El perímetro en el mapa lo dibuja el agricultor desde su cuenta.',
    )


# ---------------------------------------------------------------- potreros

ORDEN_POTREROS = {
    'nombre': ('nombre',),
    'predio': ('predio__nombre',),
    'superficie': ('superficie_ha',),
    'cultivo': ('cultivo__nombre',),
    'creado': ('creado',),
    'estado': ('archivado_en',),
}
COLUMNAS_POTREROS = [
    ('Potrero', 'nombre'),
    ('Predio y propietario', 'predio'),
    ('Superficie', 'superficie'),
    ('Cultivo', 'cultivo'),
    ('Creado', 'creado'),
    ('Estado', 'estado'),
]


@administrador_requerido
def admin_potreros(request):
    q = request.GET.get('q', '').strip()
    filtros = [_filtro_estado_registro(request)]
    potreros = Potrero.todos.select_related('predio', 'predio__propietario', 'cultivo')
    if q:
        potreros = potreros.filter(
            Q(nombre__icontains=q)
            | Q(predio__nombre__icontains=q)
            | Q(predio__propietario__username__icontains=q)
            | Q(predio__propietario__email__icontains=q)
            | Q(predio__propietario__first_name__icontains=q)
            | Q(predio__propietario__last_name__icontains=q)
            | Q(cultivo__nombre__icontains=q)
        )
    ocultos, chips = [], []
    predio_id = _entero(request.GET.get('predio'))
    predio_filtrado = Predio.todos.filter(pk=predio_id).first() if predio_id else None
    if predio_filtrado:
        potreros = potreros.filter(predio=predio_filtrado)
        ocultos.append(('predio', predio_filtrado.pk))
        chips.append(chip(request, 'predio', f'Potreros de «{predio_filtrado.nombre}»'))
    dueno_filtrado = _cuenta_del_filtro(request)
    if dueno_filtrado:
        potreros = potreros.filter(predio__propietario=dueno_filtrado)
        ocultos.append(('usuario', dueno_filtrado.pk))
        chips.append(chip(request, 'usuario', f'Potreros de {nombre_cuenta(dueno_filtrado)}'))
    estado = filtros[0]['actual']
    if estado == 'vigentes':
        potreros = potreros.filter(archivado_en__isnull=True, predio__archivado_en__isnull=True)
    elif estado == 'archivados':
        potreros = potreros.filter(Q(archivado_en__isnull=False) | Q(predio__archivado_en__isnull=False))
    ordenado = orden(request, ORDEN_POTREROS, '-creado')
    pagina = _pagina(request, potreros.order_by(*ordenado['expresiones']))

    volver = request.get_full_path()
    filas = []
    for potrero in pagina:
        predio = potrero.predio
        dueno = predio.propietario
        archivado = potrero.archivado_en is not None or predio.archivado_en is not None
        ficha_url = reverse('admin_potrero_ficha', args=[potrero.pk])
        filas.append(
            {
                'id': potrero.pk,
                'titulo': potrero.nombre,
                'celdas': [
                    celda(potrero.nombre, potrero.variedad, url=ficha_url),
                    celda(
                        predio.nombre,
                        nombre_cuenta(dueno),
                        url=reverse('admin_predio_ficha', args=[predio.pk]),
                    ),
                    celda(ha(potrero.superficie_ha)),
                    celda(potrero.cultivo.nombre if potrero.cultivo_id else 'Sin cultivo'),
                    celda(dia(potrero.creado)),
                    celda('Archivado' if archivado else 'Vigente', insignia='apagado' if archivado else 'ok'),
                ],
                'menu': menu_fila(
                    'potreros',
                    potrero.pk,
                    ficha_url,
                    reverse('admin_potrero_editar', args=[potrero.pk]),
                    ['restaurar' if potrero.archivado_en else 'archivar', 'eliminar'],
                    volver,
                ),
                'apagada': archivado,
                'nota': '',
            }
        )
    intro = (
        'Todos los potreros de todos los predios. El cultivo y la planificación los asigna cada agricultor desde su '
        'cuenta; aquí ves lo que tiene cada potrero y puedes corregirlo, archivarlo o eliminarlo.'
    )
    nuevo = reverse('admin_potrero_nuevo')
    if predio_filtrado:
        nuevo += '?' + urlencode({'predio': predio_filtrado.pk})
    return lista(
        request,
        'potreros',
        'Potreros',
        intro,
        columnas(request, COLUMNAS_POTREROS, ordenado),
        filas,
        pagina,
        filtros,
        [boton('Agregar potrero', nuevo, 'btn-primary-agro')],
        'No hay potreros con esos filtros.',
        tipo='potreros',
        ocultos=ocultos,
        chips=chips,
    )


@administrador_requerido
@transaction.atomic
def admin_potrero_form(request, pk=None):
    instance = get_object_or_404(Potrero.todos.select_related('predio'), pk=pk) if pk else None
    anterior = (instance.nombre, instance.superficie_ha) if instance else None  # el formulario modifica la instancia
    initial = {}
    if instance is None:
        predio = _entero(request.GET.get('predio'))
        if predio:
            initial['predio'] = predio
    form = PotreroAdminForm(request.POST or None, instance=instance, initial=initial)
    if request.method == 'POST' and form.is_valid():
        potrero = form.save()
        predio = Predio.todos.get(pk=potrero.predio_id)
        if instance is None:
            PredioHistorial.objects.create(
                predio=predio,
                potrero=potrero,
                usuario=request.user,
                accion=PredioHistorial.Accion.POTRERO_CREADO,
                resumen=f'Se creó el potrero «{potrero.nombre}» con {potrero.superficie_ha} ha desde el panel de administración.',
                superficie_nueva_ha=potrero.superficie_ha,
            )
            messages.success(request, f'Potrero «{potrero.nombre}» creado.')
        else:
            if (potrero.nombre, potrero.superficie_ha) != anterior:
                PredioHistorial.objects.create(
                    predio=predio,
                    potrero=potrero,
                    usuario=request.user,
                    accion=PredioHistorial.Accion.POTRERO_ACTUALIZADO,
                    resumen=(
                        f'Se modificó el potrero «{anterior[0]}» desde el panel de administración: '
                        f'nombre «{anterior[0]}» → «{potrero.nombre}»; superficie {anterior[1]} ha → {potrero.superficie_ha} ha.'
                    ),
                    superficie_anterior_ha=anterior[1],
                    superficie_nueva_ha=potrero.superficie_ha,
                )
            messages.success(request, f'Potrero «{potrero.nombre}» guardado.')
        return redirect('admin_potrero_ficha', pk=potrero.pk)
    return formulario(
        request,
        'potreros',
        'Editar potrero' if pk else 'Agregar potrero',
        form,
        reverse('admin_potrero_ficha', args=[pk]) if pk else reverse('admin_potreros'),
        intro='La suma de los potreros no puede superar la superficie del predio.',
    )


# ---------------------------------------------------------- editar una cuenta


@administrador_requerido
def admin_usuario_editar(request, pk):
    cuenta = get_object_or_404(User, pk=pk, is_staff=False)
    form = UsuarioAdminForm(request.POST or None, user=cuenta)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Los datos de la cuenta quedaron guardados.')
        return redirect('admin_usuario_ficha', pk=cuenta.pk)
    return formulario(
        request,
        'usuarios',
        'Editar cuenta',
        form,
        reverse('admin_usuario_ficha', args=[cuenta.pk]),
        intro=f'{cuenta.email or cuenta.get_username()}. El correo y la contraseña no se cambian desde aquí.',
    )


# ----------------------------------------------------------------- insumos

ORDEN_INSUMOS = {
    'nombre': ('nombre',),
    'tipo': ('tipo__nombre', 'nombre'),
    'cultivo': ('cultivo__nombre',),
    'verificacion': ('estado_verificacion',),
    'vigencia': ('vigencia_hasta',),
    'estado': ('vigente',),
}
COLUMNAS_INSUMOS = [
    ('Producto', 'nombre'),
    ('Tipo', 'tipo'),
    ('Cultivo', 'cultivo'),
    ('Estado SAG', None),
    ('Ficha técnica', 'verificacion'),
    ('Vigencia hasta', 'vigencia'),
    ('Catálogo', 'estado'),
]

ORDEN_SEMILLAS = {
    'nombre': ('nombre',),
    'cultivo': ('cultivo__nombre',),
    'germinacion': ('germinacion_pct',),
    'pureza': ('pureza_pct',),
    'peso': ('peso_mil_semillas_g',),
    'verificacion': ('estado_verificacion',),
    'estado': ('vigente',),
}
COLUMNAS_SEMILLAS = [
    ('Semilla', 'nombre'),
    ('Cultivo', 'cultivo'),
    ('Germinación', 'germinacion'),
    ('Pureza', 'pureza'),
    ('Peso de mil semillas', 'peso'),
    ('Ficha técnica', 'verificacion'),
    ('Catálogo', 'estado'),
]


def _opciones_tipo():
    tipos = TipoInsumo.objects.order_by('nombre').values_list('pk', 'nombre')
    return [('', 'Todos los tipos')] + [(str(pk), nombre) for pk, nombre in tipos]


def _filtrar_insumos(request, insumos, filtros, hoy):
    """Búsqueda y filtros comunes de las listas de insumos y de semillas."""
    q = request.GET.get('q', '').strip()
    if q:
        insumos = insumos.filter(
            Q(nombre__icontains=q)
            | Q(fabricante__icontains=q)
            | Q(ingrediente_activo__icontains=q)
            | Q(numero_autorizacion_sag__icontains=q)
            | Q(variedad_semilla__icontains=q)
            | Q(cultivo__nombre__icontains=q)
        )
    valores = {f['nombre']: f['actual'] for f in filtros}
    estado = valores.get('estado')
    if estado == 'vigentes':
        insumos = insumos.filter(vigente=True)
    elif estado == 'retirados':
        insumos = insumos.filter(vigente=False)
    if valores.get('tipo', '').isdigit():
        insumos = insumos.filter(tipo_id=int(valores['tipo']))
    if valores.get('cultivo', '').isdigit():
        insumos = insumos.filter(cultivo_id=int(valores['cultivo']))
    if valores.get('verificacion'):
        insumos = insumos.filter(estado_verificacion=valores['verificacion'])
    if valores.get('sag') in FILTRO_ESTADO_SAG:
        insumos = insumos.filter(FILTRO_ESTADO_SAG[valores['sag']])
    vigencia = valores.get('vigencia')
    if vigencia == 'vencida':
        insumos = insumos.filter(vigencia_hasta__lt=hoy)
    elif vigencia == 'por_vencer':
        insumos = insumos.filter(vigencia_hasta__gte=hoy, vigencia_hasta__lte=hoy + timedelta(days=DIAS_POR_VENCER))
    return insumos


_ESTADOS_CATALOGO = [('vigentes', 'Vigentes'), ('retirados', 'Retirados'), ('todos', 'Todos')]


LIMITE_INSUMOS = 50  # 5 páginas de 10: el resto se encuentra con la búsqueda o los filtros
POR_PAGINA_INSUMOS = 10


def _muestra_insumos(consulta, mezclar):
    """Hasta LIMITE_INSUMOS productos. Con ``mezclar`` se alternan los tipos para que la lista no sea de uno solo."""
    if not mezclar:
        return list(consulta[:LIMITE_INSUMOS])
    tipos = consulta.order_by().values_list('tipo_id', flat=True).distinct()
    grupos = [list(consulta.filter(tipo_id=tipo)[:LIMITE_INSUMOS]) for tipo in tipos]
    muestra = []
    while len(muestra) < LIMITE_INSUMOS and any(grupos):
        for grupo in grupos:
            if grupo and len(muestra) < LIMITE_INSUMOS:
                muestra.append(grupo.pop(0))
    return muestra


@administrador_requerido
def admin_insumos(request):
    hoy = timezone.localdate()
    filtros = [
        filtro(request, 'estado', 'En el catálogo', _ESTADOS_CATALOGO, defecto='vigentes'),
        filtro(request, 'tipo', 'Tipo', _opciones_tipo()),
        filtro(request, 'sag', 'Estado SAG', [('', 'Todos')] + list(ESTADOS_SAG.items())),
        filtro(request, 'verificacion', 'Verificación', [('', 'Todas')] + list(Insumo.ESTADO_VERIFICACION)),
        filtro(
            request,
            'vigencia',
            'Vigencia',
            [('', 'Todas'), ('vencida', 'Ya vencida'), ('por_vencer', f'Vence en {DIAS_POR_VENCER} días')],
        ),
    ]
    insumos = _filtrar_insumos(
        request, Insumo.objects.select_related('tipo', 'cultivo', *CON_REGISTROS_SAG), filtros, hoy
    )
    ordenado = orden(request, ORDEN_INSUMOS, 'tipo')
    insumos = insumos.order_by(*ordenado['expresiones'])
    total = insumos.count()
    # Sin tipo ni orden elegidos, la muestra mezcla categorías (una de cada tipo por turno).
    mezclar = not request.GET.get('tipo') and not request.GET.get('orden')
    pagina = Paginator(_muestra_insumos(insumos, mezclar), POR_PAGINA_INSUMOS).get_page(request.GET.get('pagina'))

    volver = request.get_full_path()
    filas = []
    for insumo in pagina:
        vencido = insumo.vigencia_hasta is not None and insumo.vigencia_hasta < hoy
        ficha_url = reverse('admin_insumo_ficha', args=[insumo.pk])
        estado = estados(insumo)
        filas.append(
            {
                'id': insumo.pk,
                'titulo': insumo.nombre,
                'celdas': [
                    celda(insumo.nombre, insumo.fabricante, url=ficha_url),
                    celda(insumo.tipo.nombre),
                    celda(insumo.cultivo.nombre if insumo.cultivo_id else '—'),
                    celda(estado['sag_texto'], insignia=insignia_estado(estado['sag'])),
                    celda(estado['ficha_texto'], insignia=insignia_estado(estado['ficha'])),
                    celda(dia(insumo.vigencia_hasta) or 'Sin fecha', 'Vencida' if vencido else '', 'aviso' if vencido else ''),
                    celda('Vigente' if insumo.vigente else 'Retirado', insignia='ok' if insumo.vigente else 'apagado'),
                ],
                'menu': menu_fila(
                    'insumos',
                    insumo.pk,
                    ficha_url,
                    reverse('admin_insumo_editar', args=[insumo.pk]),
                    ['retirar' if insumo.vigente else 'publicar'],
                    volver,
                ),
                'apagada': not insumo.vigente,
                'nota': '',
            }
        )
    return lista(
        request,
        'insumos',
        'Insumos',
        f'Se muestran {min(total, LIMITE_INSUMOS)} de {total} productos, de distintas categorías. Usa la búsqueda o '
        'los filtros para encontrar el resto. Retirar un producto lo oculta sin borrarlo.',
        columnas(request, COLUMNAS_INSUMOS, ordenado),
        filas,
        pagina,
        filtros,
        [
            boton('Agregar semilla', reverse('admin_semilla_nueva'), 'btn-primary-agro'),
            boton('Agregar insumo', reverse('admin_insumo_nuevo'), 'btn-secondary-agro'),
        ],
        'No hay productos con esos filtros.',
        tipo='insumos',
    )


@administrador_requerido
def admin_semillas(request):
    hoy = timezone.localdate()
    cultivos = Cultivo.objects.filter(activo=True).order_by('nombre').values_list('pk', 'nombre')
    filtros = [
        filtro(request, 'estado', 'En el catálogo', _ESTADOS_CATALOGO, defecto='vigentes'),
        filtro(request, 'cultivo', 'Cultivo', [('', 'Todos los cultivos')] + [(str(pk), nombre) for pk, nombre in cultivos]),
        filtro(request, 'verificacion', 'Verificación', [('', 'Todas')] + list(Insumo.ESTADO_VERIFICACION)),
    ]
    semillas = _filtrar_insumos(
        request, Insumo.objects.filter(tipo__nombre__iexact='semilla').select_related('tipo', 'cultivo', *CON_REGISTROS_SAG), filtros,
        hoy,
    )
    ordenado = orden(request, ORDEN_SEMILLAS, 'nombre')
    pagina = _pagina(request, semillas.order_by(*ordenado['expresiones']))

    volver = request.get_full_path()
    filas = []
    for semilla in pagina:
        ficha_url = reverse('admin_insumo_ficha', args=[semilla.pk])
        estado = estados(semilla)
        filas.append(
            {
                'id': semilla.pk,
                'titulo': semilla.nombre,
                'celdas': [
                    celda(semilla.nombre, semilla.variedad_semilla or semilla.fabricante, url=ficha_url),
                    celda(semilla.cultivo.nombre if semilla.cultivo_id else '—'),
                    celda(_porcentaje(semilla.germinacion_pct)),
                    celda(_porcentaje(semilla.pureza_pct)),
                    celda(f'{numero(semilla.peso_mil_semillas_g, 3)} g' if semilla.peso_mil_semillas_g is not None else '—'),
                    celda(estado['ficha_texto'], insignia=insignia_estado(estado['ficha'])),
                    celda('Vigente' if semilla.vigente else 'Retirada', insignia='ok' if semilla.vigente else 'apagado'),
                ],
                'menu': menu_fila(
                    'insumos',
                    semilla.pk,
                    ficha_url,
                    reverse('admin_semilla_editar', args=[semilla.pk]),
                    ['retirar' if semilla.vigente else 'publicar'],
                    volver,
                ),
                'apagada': not semilla.vigente,
                'nota': '',
            }
        )
    return lista(
        request,
        'semillas',
        'Semillas',
        'Las semillas del catálogo con los datos que usan las calculadoras: germinación, pureza y peso de mil '
        'semillas. Agrega una nueva con el botón de arriba.',
        columnas(request, COLUMNAS_SEMILLAS, ordenado),
        filas,
        pagina,
        filtros,
        [
            boton('Agregar semilla', reverse('admin_semilla_nueva'), 'btn-primary-agro'),
            boton('Ver todos los insumos', reverse('admin_insumos'), 'btn-secondary-agro'),
        ],
        'No hay semillas con esos filtros. Agrega la primera con «Agregar semilla».',
        tipo='insumos',
    )


def _guardar_insumo(request, form, instance, semilla):
    insumo = form.save()
    sustantivo, terminacion = ('Semilla', 'a') if semilla else ('Producto', 'o')
    if instance:
        messages.success(request, f'{sustantivo} «{insumo.nombre}» guardad{terminacion}.')
    else:
        messages.success(request, f'{sustantivo} «{insumo.nombre}» agregad{terminacion} al catálogo.')
    return redirect('admin_insumo_ficha', pk=insumo.pk)


@administrador_requerido
def admin_insumo_form(request, pk=None):
    instance = get_object_or_404(Insumo, pk=pk) if pk else None
    form = InsumoAdminForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        return _guardar_insumo(request, form, instance, semilla=False)
    return formulario(
        request,
        'insumos',
        'Editar insumo' if pk else 'Agregar insumo',
        form,
        reverse('admin_insumo_ficha', args=[pk]) if pk else reverse('admin_insumos'),
        intro='Los datos de dosis y verificación siguen las mismas reglas de seguridad del catálogo: un producto solo '
        'se marca como verificado si tiene fuente y fecha.',
        grupos=form.grupos(),
        sin_tipos=not TipoInsumo.objects.exists(),
    )


@administrador_requerido
def admin_semilla_form(request, pk=None):
    instance = get_object_or_404(Insumo, pk=pk, tipo__nombre__iexact='semilla') if pk else None
    form = InsumoAdminForm(request.POST or None, instance=instance, semilla=True)
    if request.method == 'POST' and form.is_valid():
        return _guardar_insumo(request, form, instance, semilla=True)
    return formulario(
        request,
        'semillas',
        'Editar semilla' if pk else 'Agregar semilla',
        form,
        reverse('admin_insumo_ficha', args=[pk]) if pk else reverse('admin_semillas'),
        intro='Completa lo que sepas: solo el nombre es obligatorio. Los datos de germinación, pureza y peso de mil '
        'semillas alimentan las calculadoras, así que anótalos solo si tienes la fuente. Un producto solo se marca '
        'como verificado si tiene fuente y fecha.',
        grupos=form.grupos(abrir='semillas'),
        sin_tipos=False,
    )


# ------------------------------------------------- acciones sobre uno o varios


def _enteros(valores):
    pks = []
    for valor in valores:
        numero_ = _entero(str(valor))
        if numero_ is not None and numero_ not in pks:
            pks.append(numero_)
    return pks[:MAXIMO_EN_LOTE]


def _mensaje_ok(definicion, accion, nombres):
    _boton, participio, complemento, _clase = ACCIONES[accion]
    cantidad = len(nombres)
    if cantidad == 1:
        return f'{definicion.singular.capitalize()} «{nombres[0]}» {definicion.concordar(participio, 1)}{complemento}.'
    return f'{cantidad} {definicion.plural} {definicion.concordar(participio, cantidad)}{complemento}.'


def _titulo_confirmacion(definicion, accion, objetos):
    texto = ACCIONES[accion][0]
    if len(objetos) == 1:
        articulo = 'la' if definicion.femenino else 'el'
        return f'¿{texto} {articulo} {definicion.singular} «{definicion.nombre(objetos[0])}»?'
    articulo = 'las' if definicion.femenino else 'los'
    return f'¿{texto} {articulo} {len(objetos)} {definicion.plural}?'


# Lo que se ofrece en lugar de eliminar: no borra nada y se puede revertir.
ALTERNATIVAS = {
    'predios': ('archivar', 'Archivar en su lugar'),
    'potreros': ('archivar', 'Archivar en su lugar'),
    'usuarios': ('desactivar', 'Desactivar en su lugar'),
}


def _pantalla_confirmacion(request, definicion, accion, objetos, omitidos, volver, error=''):
    es_eliminar = accion == 'eliminar'
    conteos = impacto(definicion.clave, [objeto.pk for objeto in objetos]) if es_eliminar else {}
    alternativa = None
    if es_eliminar and definicion.clave in ALTERNATIVAS:
        clave, texto = ALTERNATIVAS[definicion.clave]
        alternativa = {'accion': clave, 'texto': texto}
    return render_page(
        request,
        'admin_confirmar.html',
        'admin_panel',
        {
            'tabs': tabs_admin(definicion.clave),
            'tipo': definicion,
            'accion': accion,
            'boton_texto': ACCIONES[accion][0],
            'boton_clase': ACCIONES[accion][3],
            'titulo': _titulo_confirmacion(definicion, accion, objetos),
            'objetos': [
                {
                    'nombre': definicion.nombre(objeto),
                    'detalle': definicion.detalle(objeto),
                    'estado': definicion.estado(objeto),
                    'url': reverse(definicion.ficha, args=[objeto.pk]),
                }
                for objeto in objetos[:MAXIMO_VISIBLE]
            ],
            'restantes': max(0, len(objetos) - MAXIMO_VISIBLE),
            'total': len(objetos),
            'ids': [objeto.pk for objeto in objetos],
            'es_eliminar': es_eliminar,
            'impacto': describir(conteos),
            'escribir': texto_a_escribir(definicion.clave, objetos) if es_eliminar else '',
            'alternativa': alternativa,
            'omitidos': omitidos,
            'error': error,
            'volver_url': volver,
            'accion_url': reverse('admin_accion', args=[definicion.clave]),
        },
    )


@administrador_requerido
def admin_accion(request, tipo):
    """Confirma y aplica una acción sobre uno o varios registros (``ids``). Eliminar pide escribir el nombre."""
    definicion = TIPOS.get(tipo)
    if definicion is None:
        raise Http404
    datos = request.POST if request.method == 'POST' else request.GET
    accion = datos.get('accion', '')
    pks = _enteros(datos.getlist('ids'))
    volver = volver_seguro(request, reverse(definicion.lista))
    if request.method == 'POST' and (not accion or not pks):
        messages.error(request, 'Marca al menos un registro y elige qué hacer con ellos.')
        return redirect(volver)
    if accion not in definicion.acciones:
        raise Http404
    objetos = definicion.obtener(pks) if pks else []
    omitidos = len(pks) - len(objetos)
    if not objetos:
        messages.error(request, 'No se encontró nada para esa acción. Puede que ya no exista.')
        return redirect(volver)

    confirmado = request.method == 'POST' and (bool(request.POST.get('confirmado')) or accion in SIN_CONFIRMAR)
    if not confirmado:
        return _pantalla_confirmacion(request, definicion, accion, objetos, omitidos, volver)
    if accion == 'eliminar' and not confirmacion_correcta(
        request.POST.get('confirmacion'), texto_a_escribir(definicion.clave, objetos)
    ):
        return _pantalla_confirmacion(
            request,
            definicion,
            accion,
            objetos,
            omitidos,
            volver,
            error='Lo que escribiste no coincide. No se eliminó nada.',
        )

    cambiados, sin_cambio, errores = [], 0, []
    for objeto in objetos:
        nombre = definicion.nombre(objeto)
        try:
            with transaction.atomic():
                if aplicar(definicion.clave, accion, objeto, request.user):
                    cambiados.append(nombre)
                else:
                    sin_cambio += 1
        except ValidationError as error:
            errores.append(f'«{nombre}»: {" ".join(error.messages)}')
    if cambiados:
        messages.success(request, _mensaje_ok(definicion, accion, cambiados))
    elif sin_cambio and not errores:
        messages.info(request, 'No había nada que cambiar: ya estaban así.')
    for texto in errores:
        messages.error(request, texto)
    if omitidos:
        cuantos = '1 registro no se tocó' if omitidos == 1 else f'{omitidos} registros no se tocaron'
        messages.info(request, f'{cuantos}: ya no existe o no se gestiona desde el panel.')
    if accion == 'eliminar' and FICHA_ELIMINADA.match(volver):
        volver = reverse(definicion.lista)
    return redirect(volver)
