"""Temporadas de cultivo y actividades agrícolas (labores) de cada potrero."""
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta
from .catalogo import Cultivo, Insumo
from .predios import Potrero


class TemporadaCultivoQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError('Las temporadas de cultivo no se pueden eliminar.')


class TemporadaCultivo(models.Model):
    class Estado(models.TextChoices):
        PLANIFICADA = 'planned', 'Planificada'
        SEMBRADA = 'sown', 'Sembrada'
        COSECHADA = 'harvested', 'Cosechada'
        CERRADA = 'closed', 'Cerrada'

    potrero = models.ForeignKey(
        Potrero,
        on_delete=models.PROTECT,
        related_name='temporadas',
    )
    cultivo = models.ForeignKey(
        Cultivo,
        on_delete=models.PROTECT,
        related_name='temporadas',
    )
    variedad = models.CharField(max_length=150, blank=True)
    temporada_agricola = models.CharField(
        max_length=9,
        blank=True,
        help_text='Formato AAAA-AAAA, por ejemplo 2026-2027.',
    )
    fecha_siembra = models.DateField(null=True, blank=True)
    fecha_cosecha = models.DateField(null=True, blank=True)
    estado = models.CharField(
        max_length=12,
        choices=Estado.choices,
        default=Estado.PLANIFICADA,
    )
    observaciones = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    objects = TemporadaCultivoQuerySet.as_manager()

    class Meta:
        ordering = ['-fecha_siembra', '-creado', '-pk']
        indexes = [
            models.Index(fields=['potrero', '-fecha_siembra'], name='temporada_potrero_fecha'),
        ]

    def clean(self):
        super().clean()
        if self.fecha_siembra and self.fecha_cosecha and self.fecha_cosecha < self.fecha_siembra:
            raise ValidationError(
                {
                    'fecha_cosecha': 'La cosecha no puede ser anterior a la siembra.',
                }
            )
        if self.temporada_agricola:
            parts = self.temporada_agricola.split('-')
            if (
                len(parts) != 2
                or not all(part.isdigit() and len(part) == 4 for part in parts)
                or int(parts[1]) not in {int(parts[0]), int(parts[0]) + 1}
            ):
                raise ValidationError(
                    {
                        'temporada_agricola': 'Usa el formato AAAA-AAAA con años consecutivos, por ejemplo 2026-2027.',
                    }
                )
        if self.cultivo_id and not self.cultivo.activo and not self.pk:
            raise ValidationError({'cultivo': 'Selecciona un cultivo activo del catálogo.'})
        if self.estado == self.Estado.SEMBRADA and not self.fecha_siembra:
            raise ValidationError(
                {
                    'fecha_siembra': 'Registra la fecha de siembra para marcar la temporada como sembrada.',
                }
            )
        if self.estado == self.Estado.COSECHADA and not self.fecha_cosecha:
            raise ValidationError(
                {
                    'fecha_cosecha': 'Registra la fecha de cosecha para cerrar la temporada como cosechada.',
                }
            )

    def save(self, *args, **kwargs):
        self.variedad = self.variedad.strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Las temporadas de cultivo no se pueden eliminar.')

    def __str__(self):
        variety = f' · {self.variedad}' if self.variedad else ''
        return f'{self.cultivo}{variety} · {self.potrero}'


class ActividadAgricola(models.Model):
    class Tipo(models.TextChoices):
        PREPARACION = 'preparacion', 'Preparación'
        SIEMBRA = 'siembra', 'Siembra'
        FERTILIZACION = 'fertilizacion', 'Fertilización'
        RIEGO = 'riego', 'Riego'
        MONITOREO = 'monitoreo', 'Monitoreo'
        CONTROL_FITOSANITARIO = 'control_fitosanitario', 'Control fitosanitario'
        COSECHA = 'cosecha', 'Cosecha'
        OTRA = 'otra', 'Otra'

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        COMPLETADA = 'completada', 'Completada'
        CANCELADA = 'cancelada', 'Cancelada'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='actividades_agricolas',
    )
    # PROTECT: eliminar un potrero nunca borra sus actividades (core/registros.py lo revisa antes).
    potrero = models.ForeignKey(
        Potrero,
        on_delete=models.PROTECT,
        related_name='actividades',
    )

    class Prioridad(models.TextChoices):
        ALTA = 'alta', 'Alta'
        MEDIA = 'media', 'Media'
        BAJA = 'baja', 'Baja'

    TIPOS_CON_INSUMO = {'siembra', 'fertilizacion', 'control_fitosanitario'}

    nombre = models.CharField(max_length=180)
    tipo = models.CharField(max_length=32, choices=Tipo.choices)
    fecha_programada = models.DateField()
    estado = models.CharField(
        max_length=12,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
    )
    prioridad = models.CharField(max_length=8, choices=Prioridad.choices, default=Prioridad.MEDIA)
    temporada = models.ForeignKey(
        'TemporadaCultivo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='actividades',
    )
    # Registro de aplicación (cuaderno de campo): qué se aplicó, cuánto, dónde y quién.
    insumo = models.ForeignKey(Insumo, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades')
    insumo_otro = models.CharField(max_length=150, blank=True)
    dosis = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(Decimal('0.001'))]
    )
    unidad_dosis = models.CharField(max_length=20, blank=True)
    superficie_ha = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True, validators=[MinValueValidator(Decimal('0.0001'))]
    )
    objetivo = models.CharField(max_length=150, blank=True)
    responsable = models.CharField(max_length=150, blank=True)
    fecha_realizada = models.DateField(null=True, blank=True)
    condiciones_clima = models.CharField(max_length=255, blank=True)
    observaciones = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['fecha_programada', 'pk']
        indexes = [
            models.Index(
                fields=['usuario', 'estado', 'fecha_programada'],
                name='actividad_usuario_estado_fecha',
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.usuario_id and self.potrero_id:
            if self.potrero.predio.propietario_id != self.usuario_id:
                errors['potrero'] = 'Selecciona un potrero de tu cuenta.'
        if self.temporada_id and self.potrero_id and self.temporada.potrero_id != self.potrero_id:
            errors['temporada'] = 'La temporada no corresponde al potrero seleccionado.'
        if self.superficie_ha is not None and self.potrero_id and self.superficie_ha > self.potrero.superficie_ha:
            errors['superficie_ha'] = f'La superficie no puede superar las {self.potrero.superficie_ha} ha del potrero.'
        if (self.dosis is None) != (not self.unidad_dosis):
            errors['unidad_dosis'] = 'Registra la dosis junto con su unidad.'
        if self.insumo_id and self.insumo_otro:
            errors['insumo_otro'] = 'Elige un producto del catálogo o escribe otro, no ambos.'
        if self.estado == self.Estado.COMPLETADA and self.fecha_realizada is None:
            errors['fecha_realizada'] = 'Indica la fecha en que se realizó la labor.'
        if self.fecha_realizada and self.fecha_realizada > timezone.localdate():
            errors['fecha_realizada'] = 'La fecha de realización no puede ser futura.'
        if (
            self.tipo == self.Tipo.CONTROL_FITOSANITARIO
            and self.estado == self.Estado.COMPLETADA
            and not ((self.insumo_id or self.insumo_otro) and self.dosis and self.responsable)
        ):
            errors['responsable'] = (
                'Para registrar una aplicación fitosanitaria realizada indica producto, dosis y responsable.'
            )
        if errors:
            raise ValidationError(errors)

    @property
    def producto_nombre(self):
        return self.insumo.nombre if self.insumo_id else self.insumo_otro

    @property
    def cantidad_total(self):
        if self.dosis is None or self.superficie_ha is None or not self.unidad_dosis.endswith('/ha'):
            return None
        return (self.dosis * self.superficie_ha).quantize(Decimal('0.001'))

    @property
    def unidad_total(self):
        return self.unidad_dosis.removesuffix('/ha') if self.unidad_dosis else ''

    @property
    def dias_carencia(self):
        if not self.insumo_id or not self.insumo.periodo_carencia:
            return None
        digits = ''
        for char in self.insumo.periodo_carencia.strip():
            if char.isdigit():
                digits += char
            elif digits:
                break
        return int(digits) if digits else None

    @property
    def fecha_fin_carencia(self):
        days = self.dias_carencia
        base = self.fecha_realizada or self.fecha_programada
        return base + timedelta(days=days) if days is not None and base else None

    @property
    def conflicto_carencia(self):
        """Cosecha registrada antes de que termine el período de carencia de la etiqueta."""
        end = self.fecha_fin_carencia
        harvest = (self.temporada.fecha_cosecha if self.temporada_id else None) or self.potrero.fecha_cosecha
        return bool(end and harvest and harvest < end)

    @property
    def vencida(self):
        return self.estado == self.Estado.PENDIENTE and self.fecha_programada < timezone.localdate()

    def __str__(self):
        return f'{self.nombre} · {self.potrero}'
