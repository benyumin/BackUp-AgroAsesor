"""Cuentas de usuario: ficha del agricultor, políticas e identidad de Google."""
from django.db import models
from django.conf import settings


class Agricultor(models.Model):
    # El nombre no se guarda aquí: vive en la cuenta (first_name y last_name). Aquí solo van los datos que Django no tiene.
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agricultor')
    telefono = models.CharField(max_length=20)
    comuna = models.CharField(max_length=100)

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class AceptacionPoliticas(models.Model):
    VERSION_ACTUAL = '1.0'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='aceptaciones_politicas',
    )
    version = models.CharField(max_length=20)
    aceptada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-aceptada_en', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['usuario', 'version'],
                name='aceptacion_politicas_usuario_version_unica',
            ),
        ]

    def __str__(self):
        return f'{self.usuario} · políticas {self.version}'


class IdentidadGoogle(models.Model):
    """Vínculo permanente entre una cuenta de AgroAsesor y una cuenta de Google, por su ``sub`` (``core.google_auth``).

    ``sub`` es el identificador estable de Google: el vínculo no depende del correo. La base impide los duplicados:
    una cuenta de Google por cuenta de AgroAsesor (``OneToOne``) y una cuenta de AgroAsesor por cuenta de Google.
    """

    class Metodo(models.TextChoices):
        REGISTRO = 'registro', 'Registro con Google'
        LEGADO = 'legado', 'Cuenta Google antigua (lista cerrada)'
        CLAVE = 'clave', 'Confirmada con la contraseña de la cuenta'

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='identidad_google')
    sub = models.CharField(max_length=255, unique=True)
    correo = models.EmailField(max_length=254, help_text='Último correo informado por Google (solo informativo).')
    metodo = models.CharField(max_length=20, choices=Metodo.choices)
    vinculada_en = models.DateTimeField(auto_now_add=True)
    ultimo_acceso = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'identidad de Google'
        verbose_name_plural = 'identidades de Google'

    def __str__(self):
        return f'{self.usuario} · Google'


class ReclamoGoogleAntiguo(models.Model):
    """Cuenta creada con Google antes de guardar el ``sub`` (lista cerrada de la migración 0028).

    La reclama UNA vez quien entre con Google con el mismo correo verificado; al usarse queda marcada, no se borra, para
    que la reclamación sea auditable.
    """

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reclamo_google')
    correo = models.EmailField(max_length=254, help_text='Correo de la cuenta cuando se creó la lista.')
    registrado_en = models.DateTimeField(auto_now_add=True)
    usado_en = models.DateTimeField(null=True, blank=True)
    usado_sub = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = 'cuenta Google antigua'
        verbose_name_plural = 'cuentas Google antiguas'

    def __str__(self):
        return f'{self.usuario} · {"reclamada" if self.usado_en else "pendiente"}'


class EventoVinculoGoogle(models.Model):
    """Registro de auditoría de vinculaciones, reclamaciones y confirmaciones con Google. Nunca guarda correos."""

    class Tipo(models.TextChoices):
        VINCULADA = 'vinculada', 'Vinculada'
        CONFIRMACION_PEDIDA = 'confirmacion_pedida', 'Confirmación pedida'
        CLAVE_RECHAZADA = 'clave_rechazada', 'Contraseña rechazada al vincular'
        DESVINCULADA = 'desvinculada', 'Desvinculada (administración)'

    # SET_NULL + usuario_ref: el registro sobrevive aunque la cuenta se borre.
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='eventos_google'
    )
    usuario_ref = models.PositiveBigIntegerField(null=True, blank=True)
    tipo = models.CharField(max_length=30, choices=Tipo.choices)
    detalle = models.CharField(max_length=40, blank=True)
    sub = models.CharField(max_length=255, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado', '-pk']
        verbose_name = 'evento de vínculo con Google'
        verbose_name_plural = 'eventos de vínculo con Google'

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.detalle or "-"}'
