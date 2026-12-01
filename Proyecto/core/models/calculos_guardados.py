"""Cálculos agrícolas guardados por el agricultor."""
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from .predios import Potrero


class CalculoAgricolaQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError('El historial de cálculos no se puede eliminar.')


class CalculoAgricola(models.Model):
    class Operacion(models.TextChoices):
        DOSIS = 'dose', 'Dosis'
        COBERTURA = 'coverage', 'Cobertura'
        POBLACION_SEMILLA = 'seed_population', 'Población de semillas'
        NUTRICION = 'fertilizer_nutrition', 'Nutrición'
        RENDIMIENTO = 'yield', 'Rendimiento'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='calculos_agricolas',
    )
    potrero = models.ForeignKey(
        Potrero,
        on_delete=models.PROTECT,
        related_name='calculos',
    )
    operacion = models.CharField(max_length=24, choices=Operacion.choices)
    entrada = models.JSONField(default=dict)
    resultado = models.JSONField(default=dict)
    creado = models.DateTimeField(auto_now_add=True)
    objects = CalculoAgricolaQuerySet.as_manager()

    class Meta:
        ordering = ['-creado', '-pk']
        indexes = [
            models.Index(fields=['usuario', '-creado'], name='calculo_usuario_fecha'),
        ]

    def delete(self, *args, **kwargs):
        raise ValidationError('El historial de cálculos no se puede eliminar.')

    def __str__(self):
        return f'{self.get_operacion_display()} · {self.potrero} · {self.creado:%Y-%m-%d}'
