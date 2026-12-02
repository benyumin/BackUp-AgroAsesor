"""Reglas para vincular una cuenta de Google (por su ``sub``) con una cuenta de AgroAsesor."""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import EventoVinculoGoogle, IdentidadGoogle, ReclamoGoogleAntiguo
from .recuperacion import mismo_correo

Evento = EventoVinculoGoogle.Tipo
Metodo = IdentidadGoogle.Metodo


@dataclass(frozen=True)
class Decision:
    """Qué hacer con un retorno válido de Google."""

    accion: str
    usuario: object = None
    motivo: str = ''


def registrar_evento(tipo, usuario=None, detalle='', sub=''):
    EventoVinculoGoogle.objects.create(
        usuario=usuario, usuario_ref=getattr(usuario, 'pk', None), tipo=tipo, detalle=detalle, sub=sub
    )


def _tiene_identidad(user):
    return IdentidadGoogle.objects.filter(usuario=user).exists()


def candidatos_por_correo(correo):
    """Cuentas cuyo correo (o nombre de usuario) es ese correo, con la comparación Unicode de Django."""
    candidatas = get_user_model()._default_manager.filter(
        Q(email__iexact=correo) | Q(username__iexact=correo)
    ).order_by('pk')[:10]
    return [u for u in candidatas if mismo_correo(u.email or '', correo) or mismo_correo(u.username, correo)]


def reclamo_utilizable(user, correo):
    """El reclamo de la lista cerrada, si esta persona puede usarlo ahora; si no, ``None``."""
    reclamo = ReclamoGoogleAntiguo.objects.filter(usuario=user, usado_en__isnull=True).first()
    if reclamo is None or _tiene_identidad(user):
        return None
    if not user.is_active or user.is_staff or user.is_superuser:
        return None  # una cuenta con privilegios nunca se vincula sin confirmación
    if not (mismo_correo(reclamo.correo, correo) and mismo_correo(user.email or '', correo)):
        return None  # el correo de la cuenta cambió desde que se creó la lista
    return reclamo


def decidir(sub, correo):
    identidad = IdentidadGoogle.objects.select_related('usuario').filter(sub=sub).first()
    if identidad is not None:
        usuario = identidad.usuario
        return Decision('entrar' if usuario.is_active else 'desactivada', usuario)
    candidatos = candidatos_por_correo(correo)
    if not candidatos:
        return Decision('registro')
    if len(candidatos) > 1:
        return Decision('confirmar', motivo='duplicado')
    user = candidatos[0]
    if not user.is_active:
        return Decision('desactivada', user)
    if reclamo_utilizable(user, correo):
        return Decision('reclamar', user)
    if _tiene_identidad(user):
        motivo = 'otra_identidad'
    elif user.is_staff or user.is_superuser:
        motivo = 'privilegiada'
    elif user.has_usable_password():
        motivo = 'con_clave'
    else:
        motivo = 'sin_reclamo'
    return Decision('confirmar', user, motivo)


def vincular(user, sub, correo, metodo):
    """Crea la identidad (la base rechaza un ``sub`` o una cuenta repetidos con ``IntegrityError``)."""
    with transaction.atomic():
        identidad = IdentidadGoogle.objects.create(
            usuario=user, sub=sub, correo=correo, metodo=metodo, ultimo_acceso=timezone.now()
        )
        registrar_evento(Evento.VINCULADA, user, metodo, sub)
    return identidad


def reclamar(user, sub, correo):
    """Usa el reclamo UNA vez (la actualización condicionada impide dos reclamaciones simultáneas)."""
    with transaction.atomic():
        usados = ReclamoGoogleAntiguo.objects.filter(usuario=user, usado_en__isnull=True).update(
            usado_en=timezone.now(), usado_sub=sub
        )
        if usados != 1:
            return None
        return vincular(user, sub, correo, Metodo.LEGADO)


def registrar_acceso(sub, correo):
    """Acceso por ``sub``: actualiza el correo informado por Google; ``user.email`` no se toca."""
    IdentidadGoogle.objects.filter(sub=sub).update(correo=correo, ultimo_acceso=timezone.now())
