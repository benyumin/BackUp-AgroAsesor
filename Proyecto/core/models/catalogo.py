"""Catálogo agronómico: zonas, cultivos, referencias, tipos de insumo e insumos."""
from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from decimal import Decimal
from datetime import date


class Zona(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class Cultivo(models.Model):
    nombre = models.CharField(max_length=150, unique=True)
    descripcion = models.TextField(blank=True)
    rendimiento_ton_ha = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    densidad_siembra = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    unidad_siembra = models.CharField(max_length=20, default='kg')
    rendimiento_fuente = models.CharField(max_length=255, blank=True)
    rendimiento_url = models.URLField(blank=True)
    rendimiento_verificado = models.DateField(null=True, blank=True)
    densidad_fuente = models.CharField(max_length=255, blank=True)
    densidad_url = models.URLField(blank=True)
    densidad_verificada = models.DateField(null=True, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre


class ReferenciaAgronomica(models.Model):
    class Estado(models.TextChoices):
        BORRADOR = 'draft', 'Borrador'
        VERIFICADA = 'verified', 'Verificada con fuente'
        RETIRADA = 'retired', 'Retirada'

    cultivo = models.ForeignKey(
        Cultivo,
        on_delete=models.PROTECT,
        related_name='referencias_agronomicas',
    )
    zona = models.ForeignKey(
        Zona,
        on_delete=models.PROTECT,
        related_name='referencias_agronomicas',
    )
    anio_referencia = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1900), MaxValueValidator(2100)],
        help_text='Déjalo vacío para una ventana recurrente anual.',
    )
    variedad = models.CharField(max_length=150, blank=True)
    nombre_cientifico = models.CharField(max_length=180, blank=True)
    familia_botanica = models.CharField(max_length=150, blank=True)
    tipo_cultivo = models.CharField(max_length=100, blank=True)
    condicion_siembra = models.TextField(blank=True)
    requerimientos = models.TextField(blank=True)
    profundidad_siembra = models.CharField(max_length=100, blank=True)
    etapas_fenologicas = models.TextField(blank=True)
    condiciones_crecimiento = models.TextField(blank=True)
    manejo_general = models.TextField(blank=True)
    indicadores_madurez = models.TextField(blank=True)
    consideraciones_cosecha = models.TextField(blank=True)
    plagas = models.TextField(blank=True)
    enfermedades = models.TextField(blank=True)
    malezas = models.TextField(blank=True)
    manejo_integrado = models.TextField(blank=True)
    siembra_inicio_mes = models.PositiveSmallIntegerField(null=True, blank=True)
    siembra_inicio_dia = models.PositiveSmallIntegerField(null=True, blank=True)
    siembra_fin_mes = models.PositiveSmallIntegerField(null=True, blank=True)
    siembra_fin_dia = models.PositiveSmallIntegerField(null=True, blank=True)
    cosecha_inicio_mes = models.PositiveSmallIntegerField(null=True, blank=True)
    cosecha_inicio_dia = models.PositiveSmallIntegerField(null=True, blank=True)
    cosecha_fin_mes = models.PositiveSmallIntegerField(null=True, blank=True)
    cosecha_fin_dia = models.PositiveSmallIntegerField(null=True, blank=True)
    duracion_ciclo_dias = models.PositiveSmallIntegerField(null=True, blank=True)
    rendimiento_ton_ha = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    institucion_fuente = models.CharField(max_length=255, blank=True)
    documento_fuente = models.CharField(max_length=255, blank=True)
    url_fuente = models.URLField(blank=True)
    fecha_consulta_fuente = models.DateField(null=True, blank=True)
    estado = models.CharField(
        max_length=12,
        choices=Estado.choices,
        default=Estado.BORRADOR,
    )
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['cultivo__nombre', 'zona__nombre', 'variedad', 'pk']
        constraints = [
            models.UniqueConstraint(
                'cultivo',
                'zona',
                'anio_referencia',
                models.functions.Lower('variedad'),
                name='uniq_agro_ref_crop_zone_variety',
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for prefix, label in (
            ('siembra', 'siembra'),
            ('cosecha', 'cosecha'),
        ):
            start_month = getattr(self, f'{prefix}_inicio_mes')
            start_day = getattr(self, f'{prefix}_inicio_dia')
            end_month = getattr(self, f'{prefix}_fin_mes')
            end_day = getattr(self, f'{prefix}_fin_dia')
            values = (start_month, start_day, end_month, end_day)
            if any(value is not None for value in values) and not all(value is not None for value in values):
                errors[f'{prefix}_inicio_mes'] = f'Completa las fechas de inicio y término de la ventana de {label}.'
                continue
            if all(value is not None for value in values):
                try:
                    date(2000, start_month, start_day)
                    date(2000, end_month, end_day)
                except ValueError:
                    errors[f'{prefix}_inicio_mes'] = f'La ventana de {label} contiene una fecha inválida.'

        duplicates = (
            type(self)
            .objects.filter(
                cultivo_id=self.cultivo_id,
                zona_id=self.zona_id,
                anio_referencia=self.anio_referencia,
                variedad__iexact=self.variedad.strip(),
            )
            .exclude(pk=self.pk)
        )
        if self.cultivo_id and self.zona_id and duplicates.exists():
            errors['variedad'] = 'Ya existe una referencia para este cultivo, zona y variedad.'
        if self.duracion_ciclo_dias == 0:
            errors['duracion_ciclo_dias'] = 'La duración del ciclo debe ser mayor que cero.'
        if self.rendimiento_ton_ha is not None and self.rendimiento_ton_ha <= 0:
            errors['rendimiento_ton_ha'] = 'El rendimiento debe ser mayor que cero.'
        if self.estado == self.Estado.VERIFICADA and not all(
            (
                self.institucion_fuente,
                self.documento_fuente,
                self.url_fuente,
                self.fecha_consulta_fuente,
            )
        ):
            errors['estado'] = (
                'Para verificar esta referencia registra institución, documento, ' 'URL y fecha de consulta.'
            )
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.variedad = self.variedad.strip()
        return super().save(*args, **kwargs)

    @property
    def tiene_fuente_verificada(self):
        return self.estado == self.Estado.VERIFICADA and all(
            (
                self.institucion_fuente,
                self.documento_fuente,
                self.url_fuente,
                self.fecha_consulta_fuente,
            )
        )

    def __str__(self):
        context = f' · {self.variedad}' if self.variedad else ''
        return f'{self.cultivo} · {self.zona}{context}'


class TipoInsumo(models.Model):
    nombre = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.nombre


class Insumo(models.Model):
    ESTADO_VERIFICACION = [
        ('unverified', 'Información no verificada'),
        ('verified', 'Verificado con fuente'),
        ('restricted', 'Restringido'),
        ('cancelled', 'Registro cancelado'),
    ]
    tipo = models.ForeignKey(TipoInsumo, on_delete=models.PROTECT, related_name='insumos')
    cultivo = models.ForeignKey(Cultivo, on_delete=models.SET_NULL, null=True, blank=True, related_name='insumos')
    zona = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True, related_name='insumos')
    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    dosis_hectarea = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    unidad_dosis = models.CharField(max_length=50, blank=True)
    dosis_maxima_hectarea = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    unidad_dosis_maxima = models.CharField(max_length=50, blank=True)
    vigente = models.BooleanField(default=True)
    vigencia_desde = models.DateField(null=True, blank=True)
    vigencia_hasta = models.DateField(null=True, blank=True)
    fabricante = models.CharField(max_length=150, blank=True)
    estado_verificacion = models.CharField(max_length=12, choices=ESTADO_VERIFICACION, default='unverified')
    fuente_nombre = models.CharField(max_length=255, blank=True)
    fuente_url = models.URLField(blank=True)
    fecha_verificacion = models.DateField(null=True, blank=True)
    dosis_verificada = models.BooleanField(default=False)
    dosis_fuente = models.CharField(max_length=255, blank=True)
    etiqueta_url = models.URLField(blank=True)
    hoja_seguridad_url = models.URLField(blank=True)
    ingrediente_activo = models.CharField(max_length=255, blank=True)
    concentracion = models.CharField(max_length=100, blank=True)
    formulacion = models.CharField(max_length=100, blank=True)
    numero_autorizacion_sag = models.CharField(max_length=100, blank=True)
    cultivos_autorizados = models.JSONField(default=list, blank=True)
    objetivos_control = models.JSONField(default=list, blank=True)
    restricciones = models.TextField(blank=True)
    modo_aplicacion = models.TextField(blank=True)
    periodo_carencia = models.CharField(max_length=100, blank=True)
    tiempo_reingreso = models.CharField(max_length=100, blank=True)
    precauciones_ambientales = models.TextField(blank=True)
    advertencia_polinizadores = models.TextField(blank=True)
    presentacion_cantidad = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(Decimal('0.001'))]
    )
    presentacion_unidad = models.CharField(max_length=50, blank=True)
    composicion_nutricional = models.CharField(max_length=255, blank=True)
    nitrogeno_pct = models.DecimalField(
        max_digits=6,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
    )
    fosforo_p2o5_pct = models.DecimalField(
        max_digits=6,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
    )
    potasio_k2o_pct = models.DecimalField(
        max_digits=6,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
    )
    variedad_semilla = models.CharField(max_length=150, blank=True)
    tipo_semilla = models.CharField(max_length=100, blank=True)
    plantas_objetivo_m2 = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(Decimal('0.001'))]
    )
    peso_mil_semillas_g = models.DecimalField(
        max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(Decimal('0.001'))]
    )
    germinacion_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01')), MaxValueValidator(Decimal('100'))],
    )
    pureza_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01')), MaxValueValidator(Decimal('100'))],
    )

    def clean(self):
        super().clean()
        errors = {}
        if self.dosis_hectarea is not None and self.dosis_hectarea <= 0:
            errors['dosis_hectarea'] = 'La dosis debe ser mayor que cero.'
        if self.dosis_maxima_hectarea is not None:
            if not self.unidad_dosis_maxima:
                errors['unidad_dosis_maxima'] = 'Indica la unidad de la dosis máxima.'
            if self.unidad_dosis and self.unidad_dosis_maxima != self.unidad_dosis:
                errors['unidad_dosis_maxima'] = 'La unidad de la dosis máxima debe coincidir con la dosis registrada.'
            if self.dosis_hectarea is not None and self.dosis_hectarea > self.dosis_maxima_hectarea:
                errors['dosis_maxima_hectarea'] = 'La dosis máxima no puede ser menor que la dosis registrada.'
            if not (self.dosis_verificada and self.dosis_fuente and self.fuente_url and self.fecha_verificacion):
                errors['dosis_maxima_hectarea'] = (
                    'Verifica la dosis máxima con una fuente, URL y fecha antes de registrarla.'
                )
        if self.vigencia_desde and self.vigencia_hasta and self.vigencia_hasta < self.vigencia_desde:
            errors['vigencia_hasta'] = 'La fecha final de vigencia no puede ser anterior a la inicial.'
        if self.estado_verificacion == 'verified':
            if not self.fuente_nombre or not self.fuente_url or not self.fecha_verificacion:
                errors['estado_verificacion'] = (
                    'Registra una fuente y fecha de verificación antes de marcar el producto como verificado.'
                )
            if self.es_fitosanitario and (
                not self.numero_autorizacion_sag
                or not self.etiqueta_url
                or not isinstance(self.cultivos_autorizados, list)
                or not self.cultivos_autorizados
                or not isinstance(self.objetivos_control, list)
                or not self.objetivos_control
            ):
                errors['estado_verificacion'] = (
                    'Para verificar un plaguicida registra autorización, etiqueta, cultivo y objetivo de control.'
                )
        if self.dosis_verificada:
            if not self.dosis_hectarea or self.dosis_hectarea <= 0 or not self.unidad_dosis:
                errors['dosis_verificada'] = 'Registra una dosis positiva y su unidad antes de verificarla.'
            if not self.dosis_fuente or not self.fuente_url or not self.fecha_verificacion:
                errors['dosis_verificada'] = 'Registra la fuente y fecha de verificación de la dosis.'
            if self.es_fitosanitario and self.unidad_dosis not in {'kg/ha', 'g/ha', 'L/ha', 'mL/ha'}:
                errors['unidad_dosis'] = 'La dosis fitosanitaria debe expresarse por hectárea en kg, g, L o mL.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.nombre

    @property
    def es_fitosanitario(self):
        if not self.tipo_id:  # producto aún sin tipo (formulario del admin incompleto): no es fitosanitario
            return False
        return self.tipo.nombre.casefold() in {'herbicida', 'fungicida', 'insecticida', 'acaricida', 'plaguicida'}

    @property
    def dosis_con_fuente(self):
        return (
            self.vigente_en
            and self.estado_verificacion == 'verified'
            and self.dosis_verificada
            and self.dosis_hectarea is not None
            and self.dosis_hectarea > 0
            and bool(self.dosis_fuente)
            and bool(self.fuente_url)
            and bool(self.fecha_verificacion)
        )

    @property
    def uso_verificado(self):
        return (
            self.es_fitosanitario
            and self.dosis_con_fuente
            and bool(self.etiqueta_url)
            and bool(self.numero_autorizacion_sag)
            and bool(self.cultivo_id)
            and isinstance(self.cultivos_autorizados, list)
            and self.cultivo.nombre in self.cultivos_autorizados
            and isinstance(self.objetivos_control, list)
            and bool(self.objetivos_control)
            and self.unidad_dosis in {'kg/ha', 'g/ha', 'L/ha', 'mL/ha'}
        )

    @property
    def vigente_en(self):
        today = timezone.localdate()
        return (
            self.vigente
            and (self.vigencia_desde is None or self.vigencia_desde <= today)
            and (self.vigencia_hasta is None or self.vigencia_hasta >= today)
        )
