"""Predios y potreros del agricultor, con su historial."""
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db.models import Sum
from decimal import Decimal
import math
from ..geometry import (
    polygon_area,
    polygon_perimeter,
    polygon_geojson,
    coordinates_from_geojson,
    polygon_contains,
    polygons_overlap,
)
from .catalogo import Zona, Cultivo


class PrediosVigentes(models.Manager):
    """Predios en uso: deja fuera los archivados (siguen en la base con todo su historial)."""

    def get_queryset(self):
        return super().get_queryset().filter(archivado_en__isnull=True)


class PotrerosVigentes(models.Manager):
    """Potreros en uso: deja fuera los archivados y los de un predio archivado."""

    def get_queryset(self):
        return super().get_queryset().filter(archivado_en__isnull=True, predio__archivado_en__isnull=True)


class Predio(models.Model):
    propietario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='predios')
    nombre = models.CharField(max_length=150)
    ubicacion = models.CharField(max_length=255)
    descripcion = models.TextField(blank=True)
    observaciones = models.TextField(blank=True)
    superficie_ha = models.DecimalField(
        max_digits=12, decimal_places=4, validators=[MinValueValidator(Decimal('0.0001'))]
    )
    latitud = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-85), MaxValueValidator(85)])
    longitud = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-180), MaxValueValidator(180)])
    geojson = models.JSONField(null=True, blank=True)
    zona = models.ForeignKey(Zona, on_delete=models.PROTECT, null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    # Archivado: deja de mostrarse en la plataforma sin borrar potreros, actividades, cálculos ni historial.
    archivado_en = models.DateTimeField(null=True, blank=True)

    objects = PrediosVigentes()  # lo que usa toda la plataforma
    todos = models.Manager()  # incluye archivados (restaurar, administración)

    class Meta:
        ordering = ['nombre', 'pk']
        base_manager_name = 'todos'
        constraints = [
            models.CheckConstraint(condition=models.Q(superficie_ha__gt=0), name='predio_superficie_positiva')
        ]

    def clean(self):
        super().clean()
        if (self.latitud is None) != (self.longitud is None):
            raise ValidationError({'latitud': 'Completa ambas coordenadas o deja las dos vacías.'})
        if self.geojson:
            try:
                polygon_area(coordinates_from_geojson(self.geojson))
            except ValidationError as exc:
                raise ValidationError({'geojson': exc.messages})
        if self.pk and self.superficie_ha is not None:
            total = self.potreros.aggregate(total=Sum('superficie_ha'))['total'] or 0
            if self.superficie_ha < total:
                raise ValidationError({'superficie_ha': 'No puede ser menor que la superficie total de sus potreros.'})

    @property
    def superficie_m2(self):
        if not self.geojson:
            return None
        return polygon_area(coordinates_from_geojson(self.geojson))

    @property
    def perimetro_m(self):
        if not self.geojson:
            return None
        return polygon_perimeter(coordinates_from_geojson(self.geojson))

    def __str__(self):
        return self.nombre


class PredioHistorialQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Los registros históricos no se pueden modificar.')

    def delete(self):
        raise ValidationError('Los registros históricos no se pueden eliminar.')


class PredioHistorial(models.Model):
    class Accion(models.TextChoices):
        CREADO = 'created', 'Predio creado'
        ACTUALIZADO = 'updated', 'Datos del predio modificados'
        PERIMETRO = 'perimeter_updated', 'Perímetro modificado'
        SUPERFICIE = 'area_updated', 'Superficie modificada'
        POTRERO_CREADO = 'plot_created', 'Potrero creado'
        POTRERO_ACTUALIZADO = 'plot_updated', 'Potrero modificado'
        CULTIVO_ASIGNADO = 'crop_assigned', 'Cultivo asignado por temporada'
        ARCHIVADO = 'archived', 'Predio archivado'
        RESTAURADO = 'restored', 'Predio restaurado'
        ELIMINADO = 'deleted', 'Predio eliminado'
        POTRERO_ARCHIVADO = 'plot_archived', 'Potrero archivado'
        POTRERO_RESTAURADO = 'plot_restored', 'Potrero restaurado'
        POTRERO_ELIMINADO = 'plot_deleted', 'Potrero eliminado'

    # Si el predio o el potrero se eliminan, el historial se conserva (queda sin enlace, con su resumen).
    predio = models.ForeignKey(
        Predio,
        on_delete=models.SET_NULL,
        null=True,
        related_name='historial',
    )
    potrero = models.ForeignKey(
        'Potrero',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='historial',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='historial_predios',
    )
    accion = models.CharField(max_length=32, choices=Accion.choices)
    resumen = models.TextField()
    creado = models.DateTimeField(auto_now_add=True)
    superficie_anterior_ha = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    superficie_nueva_ha = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    objects = PredioHistorialQuerySet.as_manager()

    class Meta:
        ordering = ['-creado', '-pk']
        indexes = [
            models.Index(fields=['predio', '-creado'], name='predio_historial_fecha'),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('Los registros históricos no se pueden modificar.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los registros históricos no se pueden eliminar.')

    def __str__(self):
        return f'{self.get_accion_display()} · {self.predio}'


class Potrero(models.Model):
    predio = models.ForeignKey(Predio, on_delete=models.PROTECT, related_name='potreros')
    nombre = models.CharField(max_length=150)
    cultivo = models.ForeignKey(Cultivo, on_delete=models.PROTECT, null=True, blank=True, related_name='potreros')
    variedad = models.CharField(max_length=150, blank=True)
    fecha_siembra = models.DateField(null=True, blank=True)
    fecha_cosecha = models.DateField(null=True, blank=True)
    superficie_ha = models.DecimalField(
        max_digits=12, decimal_places=4, validators=[MinValueValidator(Decimal('0.0001'))]
    )
    perimetro = models.JSONField(default=list, blank=True)
    geojson = models.JSONField(null=True, blank=True)
    latitud = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-85), MaxValueValidator(85)])
    longitud = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-180), MaxValueValidator(180)])
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    archivado_en = models.DateTimeField(null=True, blank=True)

    objects = PotrerosVigentes()
    todos = models.Manager()

    class Meta:
        ordering = ['nombre', 'pk']
        base_manager_name = 'todos'
        constraints = [
            models.CheckConstraint(condition=models.Q(superficie_ha__gt=0), name='potrero_superficie_positiva')
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.perimetro:
            try:
                self.superficie_ha = (polygon_area(self.perimetro) / Decimal('10000')).quantize(Decimal('0.0001'))
            except ValidationError as exc:
                errors['perimetro'] = exc.messages
        elif self.perimetro != []:
            errors['perimetro'] = 'Usa una lista vacía cuando no haya perímetro.'
        if (self.latitud is None) != (self.longitud is None):
            errors['latitud'] = 'Completa ambas coordenadas o deja las dos vacías.'
        if any(v is not None and not math.isfinite(v) for v in (self.latitud, self.longitud)):
            errors['latitud'] = 'Las coordenadas deben ser finitas.'
        if self.fecha_siembra and self.fecha_cosecha and self.fecha_cosecha < self.fecha_siembra:
            errors['fecha_cosecha'] = 'La cosecha no puede ser anterior a la siembra.'
        if self.cultivo_id and not self.cultivo.activo:
            errors['cultivo'] = 'Selecciona un cultivo activo.'
        if self.predio_id and self.superficie_ha is not None:
            total = self.predio.potreros.exclude(pk=self.pk).aggregate(total=Sum('superficie_ha'))['total'] or 0
            if self.superficie_ha + total > self.predio.superficie_ha:
                errors['superficie_ha'] = 'Los potreros no pueden superar la superficie del predio.'
        if self.perimetro and self.predio_id:
            predio = self.predio
            if predio.geojson:
                try:
                    boundary = coordinates_from_geojson(predio.geojson)
                    if not polygon_contains(boundary, self.perimetro):
                        errors['perimetro'] = 'El perímetro del potrero debe quedar dentro del predio.'
                except ValidationError as exc:
                    errors['perimetro'] = exc.messages
            if not errors.get('perimetro'):
                for sibling in Potrero.objects.filter(predio=predio).exclude(pk=self.pk).exclude(perimetro=[]):
                    if polygons_overlap(self.perimetro, sibling.perimetro):
                        errors['perimetro'] = 'El potrero se superpone con otro potrero de este predio.'
                        break
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.geojson = polygon_geojson(self.perimetro)
        super().save(*args, **kwargs)

    @property
    def perimetro_m(self):
        return polygon_perimeter(self.perimetro) if self.perimetro else None

    @property
    def superficie_m2(self):
        return self.superficie_ha * Decimal('10000')

    def __str__(self):
        return f'{self.predio} · {self.nombre}'
