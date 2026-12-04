"""Acciones del panel de administración sobre cuentas, predios, potreros e insumos.

Cada tipo de registro (``TIPOS``) dice qué acciones admite y cómo se muestra. Archivar, desactivar y retirar no
borran nada y se pueden revertir.

«Eliminar» (cuentas, predios y potreros) es definitivo y solo existe aquí, para el administrador: borra el registro
con todo lo que depende de él (potreros, temporadas de cultivo, actividades y cálculos guardados). Esos datos están
protegidos a propósito en el resto de la plataforma (el agricultor solo puede archivar), por eso este borrado no usa
``delete()`` de los modelos protegidos sino el del ``QuerySet`` base, y solo se ofrece después de mostrar al
administrador exactamente qué se perdería. Lo único que no se borra es el rastro de auditoría: queda una línea en el
historial de predios (que nunca se modifica ni se elimina) con quién lo hizo y cuánto se borró.

Los insumos no se eliminan: las actividades y los cálculos guardados los mencionan. Se retiran del catálogo.
"""

from dataclasses import dataclass
from typing import Callable

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import ProtectedError, Q

from . import registros
from .formato import numero_chileno
from .models import (
    ActividadAgricola,
    CalculoAgricola,
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    TemporadaCultivo,
)
from .registros import NoSePuedeEliminar

User = get_user_model()

# clave: (texto del botón, participio, complemento del mensaje, clase del botón)
ACCIONES = {
    'archivar': ('Archivar', 'archivado', '', 'btn-primary-agro'),
    'restaurar': ('Restaurar', 'restaurado', '', 'btn-primary-agro'),
    'desactivar': ('Desactivar', 'desactivado', '', 'btn-primary-agro'),
    'activar': ('Activar', 'activado', '', 'btn-primary-agro'),
    'retirar': ('Retirar del catálogo', 'retirado', ' del catálogo', 'btn-primary-agro'),
    'publicar': ('Volver a publicar', 'publicado', ' en el catálogo', 'btn-primary-agro'),
    'eliminar': ('Eliminar definitivamente', 'eliminado', ' de forma definitiva', 'btn-danger-agro'),
}

# Acciones que devuelven algo a su lugar: se aplican con un solo clic, sin pantalla de confirmación.
SIN_CONFIRMAR = frozenset({'restaurar', 'activar', 'publicar'})

# Texto que se escribe para confirmar cuando se eliminan varios registros a la vez.
PALABRA_CONFIRMACION = 'ELIMINAR'

_ETIQUETAS = {
    'predios': ('predio', 'predios'),
    'potreros': ('potrero', 'potreros'),
    'temporadas': ('temporada de cultivo', 'temporadas de cultivo'),
    'actividades': ('actividad registrada', 'actividades registradas'),
    'calculos': ('cálculo guardado', 'cálculos guardados'),
}


def describir(conteos):
    """«3 potreros», «5 temporadas de cultivo»… a partir de los conteos (omite los que son cero)."""
    partes = []
    for clave, cantidad in conteos.items():
        if cantidad:
            singular, plural = _ETIQUETAS[clave]
            partes.append(f'{cantidad} {singular if cantidad == 1 else plural}')
    return partes


def impacto(tipo, pks):
    """Cuánto se borraría junto con los registros ``pks`` de ese tipo (todas las claves, con ceros incluidos)."""
    pks = list(pks)
    if tipo == 'usuarios':
        return {
            'predios': Predio.todos.filter(propietario_id__in=pks).count(),
            'potreros': Potrero.todos.filter(predio__propietario_id__in=pks).count(),
            'temporadas': TemporadaCultivo.objects.filter(potrero__predio__propietario_id__in=pks).count(),
            # Las que hizo la cuenta y las que haya en sus potreros: lo mismo que borra ``eliminar_cuenta``.
            'actividades': ActividadAgricola.objects.filter(
                Q(usuario_id__in=pks) | Q(potrero__predio__propietario_id__in=pks)
            ).count(),
            'calculos': CalculoAgricola.objects.filter(
                Q(usuario_id__in=pks) | Q(potrero__predio__propietario_id__in=pks)
            ).count(),
        }
    if tipo == 'predios':
        return {
            'potreros': Potrero.todos.filter(predio_id__in=pks).count(),
            'temporadas': TemporadaCultivo.objects.filter(potrero__predio_id__in=pks).count(),
            'actividades': ActividadAgricola.objects.filter(potrero__predio_id__in=pks).count(),
            'calculos': CalculoAgricola.objects.filter(potrero__predio_id__in=pks).count(),
        }
    if tipo == 'potreros':
        return {
            'temporadas': TemporadaCultivo.objects.filter(potrero_id__in=pks).count(),
            'actividades': ActividadAgricola.objects.filter(potrero_id__in=pks).count(),
            'calculos': CalculoAgricola.objects.filter(potrero_id__in=pks).count(),
        }
    return {}


# ------------------------------------------------------------------ borrado definitivo


def _sumar(total, parcial):
    for clave, cantidad in parcial.items():
        total[clave] = total.get(clave, 0) + cantidad


def _borrar_potrero(potrero):
    """Borra un potrero y lo que depende de él. Devuelve cuántas actividades, cálculos y temporadas se fueron."""
    actividades = ActividadAgricola.objects.filter(potrero=potrero)
    # ``_base_manager`` es un QuerySet común: el ``delete()`` de CalculoAgricola y TemporadaCultivo (que lo prohíbe)
    # está en su manager propio, no aquí.
    calculos = CalculoAgricola._base_manager.filter(potrero=potrero)
    temporadas = TemporadaCultivo._base_manager.filter(potrero=potrero)
    conteos = {
        'temporadas': temporadas.count(),
        'actividades': actividades.count(),
        'calculos': calculos.count(),
    }
    actividades.delete()
    calculos.delete()
    temporadas.delete()
    potrero.delete()
    return conteos


def _borrar_predio(predio):
    """Borra un predio con sus potreros (también los archivados) y todo lo que depende de ellos."""
    conteos = {'potreros': 0, 'temporadas': 0, 'actividades': 0, 'calculos': 0}
    for potrero in Potrero.todos.filter(predio=predio):
        _sumar(conteos, _borrar_potrero(potrero))
        conteos['potreros'] += 1
    predio.delete()
    return conteos


def _borrar_cuenta(cuenta):
    """Borra una cuenta con sus predios y datos. La ficha, las políticas y los vínculos con Google se van con ella."""
    conteos = {'predios': 0, 'potreros': 0, 'temporadas': 0, 'actividades': 0, 'calculos': 0}
    for predio in Predio.todos.filter(propietario=cuenta):
        _sumar(conteos, _borrar_predio(predio))
        conteos['predios'] += 1
    # Actividades y cálculos que la cuenta tenga fuera de sus propios predios (no debería haberlos).
    conteos['actividades'] += ActividadAgricola.objects.filter(usuario=cuenta).count()
    conteos['calculos'] += CalculoAgricola.objects.filter(usuario=cuenta).count()
    cuenta.delete()
    return conteos


def _auditar(actor, accion, resumen, predio=None):
    PredioHistorial.objects.create(predio=predio, usuario=actor, accion=accion, resumen=resumen)


def _cierre(conteos):
    partes = describir(conteos)
    return f' Se borraron {", ".join(partes)}.' if partes else ' No tenía información asociada.'


def _ha(valor):
    return f'{numero_chileno(valor, 4)} ha'


@transaction.atomic
def eliminar_cuenta(cuenta, actor):
    """Elimina una cuenta de agricultor con todo lo suyo. Las cuentas de administrador nunca se eliminan."""
    if cuenta.is_staff or cuenta.is_superuser:
        raise NoSePuedeEliminar('Las cuentas de administrador no se eliminan desde el panel.')
    if actor is not None and cuenta.pk == actor.pk:
        raise NoSePuedeEliminar('No puedes eliminar tu propia cuenta.')
    pk = cuenta.pk
    try:
        conteos = _borrar_cuenta(cuenta)
    except ProtectedError as error:
        raise NoSePuedeEliminar('Otro registro necesita esta cuenta y no se pudo eliminar. No se borró nada.') from error
    # Solo el número de la cuenta: el historial no guarda nombres ni correos.
    _auditar(
        actor,
        PredioHistorial.Accion.ELIMINADO,
        f'Cuenta #{pk} eliminada desde el panel de administración.{_cierre(conteos)}',
    )
    return conteos


@transaction.atomic
def eliminar_predio(predio, actor):
    detalle = f'{predio.nombre} · {_ha(predio.superficie_ha)}'
    try:
        conteos = _borrar_predio(predio)
    except ProtectedError as error:
        raise NoSePuedeEliminar('Otro registro necesita este predio y no se pudo eliminar. No se borró nada.') from error
    # El historial del predio queda guardado sin enlace (SET_NULL) y con esta última línea.
    _auditar(
        actor,
        PredioHistorial.Accion.ELIMINADO,
        f'Predio eliminado desde el panel de administración: {detalle}.{_cierre(conteos)}',
    )
    return conteos


@transaction.atomic
def eliminar_potrero(potrero, actor):
    predio = Predio.todos.get(pk=potrero.predio_id)
    detalle = f'{potrero.nombre} · {_ha(potrero.superficie_ha)} · {predio.nombre}'
    try:
        conteos = _borrar_potrero(potrero)
    except ProtectedError as error:
        raise NoSePuedeEliminar('Otro registro necesita este potrero y no se pudo eliminar. No se borró nada.') from error
    _auditar(
        actor,
        PredioHistorial.Accion.POTRERO_ELIMINADO,
        f'Potrero eliminado desde el panel de administración: {detalle}.{_cierre(conteos)}',
        predio=predio,
    )
    return conteos


# ------------------------------------------------------------------- tipos y acciones


def _nombre_cuenta(cuenta):
    return cuenta.get_full_name() or cuenta.get_username()


def _correo_cuenta(cuenta):
    return cuenta.email or cuenta.get_username()


@dataclass(frozen=True)
class Tipo:
    clave: str
    singular: str
    plural: str
    femenino: bool
    lista: str  # nombre de la URL de su lista
    ficha: str  # nombre de la URL de su ficha
    acciones: tuple
    obtener: Callable  # (pks) -> registros, en orden
    nombre: Callable
    detalle: Callable
    estado: Callable
    texto_confirmacion: Callable  # lo que se escribe para eliminar un solo registro

    def concordar(self, participio, cantidad):
        """«archivado» → «archivada» o «archivadas» según el género del tipo y la cantidad."""
        texto = participio[:-1] + 'a' if self.femenino and participio.endswith('o') else participio
        return texto if cantidad == 1 else texto + 's'


def _obtener_cuentas(pks):
    # Las cuentas de administrador no se tocan desde el panel: quedan fuera aunque lleguen en la petición.
    return list(User.objects.filter(pk__in=pks, is_staff=False).order_by('first_name', 'last_name', 'username', 'pk'))


def _obtener_predios(pks):
    return list(Predio.todos.filter(pk__in=pks).select_related('propietario').order_by('nombre', 'pk'))


def _obtener_potreros(pks):
    return list(
        Potrero.todos.filter(pk__in=pks).select_related('predio', 'predio__propietario').order_by('nombre', 'pk')
    )


def _obtener_insumos(pks):
    return list(Insumo.objects.filter(pk__in=pks).select_related('tipo').order_by('nombre', 'pk'))


def _detalle_predio(predio):
    return f'{_ha(predio.superficie_ha)} · {_nombre_cuenta(predio.propietario)}'


def _detalle_potrero(potrero):
    return f'{potrero.predio.nombre} · {_ha(potrero.superficie_ha)}'


TIPOS = {
    'usuarios': Tipo(
        clave='usuarios',
        singular='cuenta',
        plural='cuentas',
        femenino=True,
        lista='admin_usuarios',
        ficha='admin_usuario_ficha',
        acciones=('desactivar', 'activar', 'eliminar'),
        obtener=_obtener_cuentas,
        nombre=_nombre_cuenta,
        detalle=_correo_cuenta,
        estado=lambda cuenta: 'Activa' if cuenta.is_active else 'Desactivada',
        texto_confirmacion=_correo_cuenta,
    ),
    'predios': Tipo(
        clave='predios',
        singular='predio',
        plural='predios',
        femenino=False,
        lista='admin_predios',
        ficha='admin_predio_ficha',
        acciones=('archivar', 'restaurar', 'eliminar'),
        obtener=_obtener_predios,
        nombre=lambda predio: predio.nombre,
        detalle=_detalle_predio,
        estado=lambda predio: 'Archivado' if predio.archivado_en else 'Vigente',
        texto_confirmacion=lambda predio: predio.nombre,
    ),
    'potreros': Tipo(
        clave='potreros',
        singular='potrero',
        plural='potreros',
        femenino=False,
        lista='admin_potreros',
        ficha='admin_potrero_ficha',
        acciones=('archivar', 'restaurar', 'eliminar'),
        obtener=_obtener_potreros,
        nombre=lambda potrero: potrero.nombre,
        detalle=_detalle_potrero,
        estado=lambda potrero: 'Archivado' if potrero.archivado_en else 'Vigente',
        texto_confirmacion=lambda potrero: potrero.nombre,
    ),
    'insumos': Tipo(
        clave='insumos',
        singular='producto',
        plural='productos',
        femenino=False,
        lista='admin_insumos',
        ficha='admin_insumo_ficha',
        acciones=('retirar', 'publicar'),
        obtener=_obtener_insumos,
        nombre=lambda insumo: insumo.nombre,
        detalle=lambda insumo: insumo.tipo.nombre,
        estado=lambda insumo: 'Vigente' if insumo.vigente else 'Retirado',
        texto_confirmacion=lambda insumo: insumo.nombre,
    ),
}


def texto_a_escribir(tipo, objetos):
    """Lo que el administrador debe escribir para confirmar una eliminación: el nombre si es uno, o la palabra clave."""
    if len(objetos) == 1:
        return TIPOS[tipo].texto_confirmacion(objetos[0])
    return PALABRA_CONFIRMACION


def confirmacion_correcta(escrito, esperado):
    """Compara sin distinguir mayúsculas ni espacios de más."""
    normalizar = lambda texto: ' '.join((texto or '').split()).casefold()  # noqa: E731
    return bool(esperado) and normalizar(escrito) == normalizar(esperado)


def aplicar(tipo, accion, objeto, actor):
    """Aplica una acción a un registro. Devuelve True si cambió algo y False si ya estaba así.

    Puede lanzar ``ValidationError`` (por ejemplo, restaurar un potrero cuyo predio sigue archivado).
    """
    if accion not in TIPOS[tipo].acciones:
        raise ValidationError('Esa acción no existe para este tipo de registro.')
    if tipo == 'usuarios':
        return _aplicar_cuenta(accion, objeto, actor)
    if tipo == 'insumos':
        return _aplicar_insumo(accion, objeto)
    return _aplicar_registro(accion, objeto, actor)


def _aplicar_cuenta(accion, cuenta, actor):
    if cuenta.is_staff or cuenta.is_superuser:
        raise ValidationError('Las cuentas de administrador se gestionan desde el servidor, no desde el panel.')
    if accion == 'eliminar':
        eliminar_cuenta(cuenta, actor)
        return True
    activa = accion == 'activar'
    if cuenta.is_active == activa:
        return False
    cuenta.is_active = activa
    cuenta.save(update_fields=['is_active'])
    return True


def _aplicar_registro(accion, registro, actor):
    es_predio = isinstance(registro, Predio)
    if accion == 'eliminar':
        (eliminar_predio if es_predio else eliminar_potrero)(registro, actor)
        return True
    if accion == 'archivar':
        if registro.archivado_en:
            return False
        registros.archivar(registro, actor)
        return True
    if not registro.archivado_en:  # restaurar
        return False
    registros.restaurar(registro, actor)
    return True


def _aplicar_insumo(accion, insumo):
    vigente = accion == 'publicar'
    if insumo.vigente == vigente:
        return False
    insumo.vigente = vigente
    insumo.save(update_fields=['vigente'])
    return True
