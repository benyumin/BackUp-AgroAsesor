"""Lista cerrada de cuentas creadas con Google antes de guardar el ``sub`` (``ReclamoGoogleAntiguo``).

Solo AGREGA filas en la tabla nueva: no modifica ni borra cuentas, fichas, predios ni ningún otro dato. Una cuenta entra
en la lista únicamente si cumple TODOS los criterios de ``motivo_de_exclusion`` (sección 11.3 de
AUDITORIA_SEGURIDAD_VINCULACION_GOOGLE.md). La lista se toma una sola vez, aquí: una cuenta que después quede sin
contraseña o cambie de correo no entra. El comando ``manage.py cuentas_google_antiguas`` usa estas mismas funciones
para mostrar los recuentos sin escribir nada.

Reversión: borra las filas de ``ReclamoGoogleAntiguo`` (no toca nada más).
"""

import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.db import migrations

# Commit 912156e (2026-11-11 18:38 -03:00) introdujo el registro con Google; antes no podía existir una cuenta Google.
# Se toma el comienzo de ese día en Chile para no dejar fuera cuentas de ese mismo día.
INICIO_REGISTRO_GOOGLE = datetime(2026, 11, 11, tzinfo=timezone(timedelta(hours=-3)))
PREFIJO_SIN_CONTRASENA = '!'  # django.contrib.auth.hashers.UNUSABLE_PASSWORD_PREFIX (fijo aquí a propósito)


def _correo(valor):
    """Misma comparación que ``core.recuperacion.mismo_correo`` (copiada: una migración no depende del código vivo)."""
    return unicodedata.normalize('NFKC', valor or '').casefold()


def motivo_de_exclusion(user, ocupacion, con_ficha, con_aceptacion, con_identidad):
    """Primer criterio que la cuenta NO cumple, o ``''`` si entra en la lista."""
    if not (user.password or '').startswith(PREFIJO_SIN_CONTRASENA):
        return 'tiene_contrasena'
    if not user.is_active:
        return 'desactivada'
    if user.is_staff or user.is_superuser:
        return 'privilegiada'
    if user.date_joined < INICIO_REGISTRO_GOOGLE:
        return 'anterior_a_google'
    correo = _correo(user.email)
    if not correo:
        return 'sin_correo'
    if ocupacion[correo] != 1:
        return 'correo_repetido'
    if user.pk not in con_ficha:
        return 'sin_ficha'
    if user.pk not in con_aceptacion:
        return 'sin_aceptacion'
    if user.pk in con_identidad:
        return 'ya_vinculada'
    return ''


def clasificar(apps, con_tablas_nuevas=True):
    """``(elegibles, recuento_de_exclusiones)`` con los modelos de ``apps`` (históricos o los del proyecto).

    ``con_tablas_nuevas=False`` permite revisarlo antes de aplicar la 0027 (aún no hay identidades).
    """
    Usuario = apps.get_model(settings.AUTH_USER_MODEL)
    Agricultor = apps.get_model('core', 'Agricultor')
    AceptacionPoliticas = apps.get_model('core', 'AceptacionPoliticas')
    usuarios = list(Usuario.objects.order_by('pk'))
    # Cuántas cuentas usan cada dirección como correo o como nombre de usuario (cada cuenta cuenta una vez por dirección).
    ocupacion = Counter()
    for u in usuarios:
        ocupacion.update({_correo(u.email), _correo(u.username)} - {''})
    con_ficha = set(Agricultor.objects.values_list('user_id', flat=True))
    con_aceptacion = set(AceptacionPoliticas.objects.values_list('usuario_id', flat=True))
    con_identidad = set()
    if con_tablas_nuevas:
        con_identidad = set(apps.get_model('core', 'IdentidadGoogle').objects.values_list('usuario_id', flat=True))
    elegibles, excluidas = [], Counter()
    for u in usuarios:
        motivo = motivo_de_exclusion(u, ocupacion, con_ficha, con_aceptacion, con_identidad)
        if motivo:
            excluidas[motivo] += 1
        else:
            elegibles.append(u)
    return elegibles, excluidas


def crear_lista(apps, schema_editor):
    ReclamoGoogleAntiguo = apps.get_model('core', 'ReclamoGoogleAntiguo')
    elegibles, _ = clasificar(apps)
    for u in elegibles:
        ReclamoGoogleAntiguo.objects.get_or_create(usuario_id=u.pk, defaults={'correo': u.email})


def borrar_lista(apps, schema_editor):
    apps.get_model('core', 'ReclamoGoogleAntiguo').objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0027_identidadgoogle_reclamogoogleantiguo'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(crear_lista, borrar_lista),
    ]
