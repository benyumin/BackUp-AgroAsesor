"""Caché compartida entre procesos."""
from django.db import models


class CacheCompartida(models.Model):
    """Caché compartida entre las instancias del servidor (en Vercel cada instancia tiene su propia memoria)."""

    clave = models.CharField(max_length=80, unique=True)
    carga = models.TextField()
    firma = models.CharField(max_length=64)
    obtenido_en = models.DateTimeField()
    vence_en = models.DateTimeField()

    class Meta:
        verbose_name = 'entrada de caché compartida'
        verbose_name_plural = 'caché compartida'

    def __str__(self):
        return self.clave
