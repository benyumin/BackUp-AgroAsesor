"""Formularios de terreno: predios y potreros."""
import json
import unicodedata
from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.db import models
from ..models import Predio, Potrero, Cultivo, Zona
from ..catalog import default_zone, grouped_crop_choices
from ..geometry import polygon_area, coordinates_from_geojson


def superficie_ha_desde_poligono(coordenadas):
    """Superficie en hectáreas (4 decimales) de un polígono dado por sus coordenadas."""
    return (polygon_area(coordenadas) / 10000).quantize(Decimal('0.0001'))


class PredioForm(forms.ModelForm):
    geojson = forms.JSONField(required=False, widget=forms.HiddenInput())
    perimetro_aceptado = forms.BooleanField(required=False, widget=forms.HiddenInput())
    fecha_creacion = forms.CharField(
        label='Fecha de creación',
        required=False,
        disabled=True,
        initial='Se asignará automáticamente al guardar',
    )

    class Meta:
        model = Predio
        fields = [
            'nombre',
            'descripcion',
            'ubicacion',
            'observaciones',
            'superficie_ha',
            'zona',
            'latitud',
            'longitud',
            'geojson',
        ]
        labels = {
            'nombre': 'Nombre del predio',
            'superficie_ha': 'Superficie total (ha)',
            'ubicacion': 'Referencia de ubicación',
            'descripcion': 'Descripción (opcional)',
            'observaciones': 'Observaciones (opcional)',
        }
        # Superficie, latitud y longitud las calcula el mapa: viajan como campos ocultos, no se editan a mano.
        widgets = {
            'nombre': forms.TextInput(attrs={'placeholder': 'Ej: Fundo Santa Rosa'}),
            'ubicacion': forms.TextInput(attrs={'placeholder': 'Ej: Camino a Bollenar, parcela 12'}),
            'descripcion': forms.Textarea(attrs={'rows': 3}),
            'observaciones': forms.Textarea(attrs={'rows': 3}),
            'superficie_ha': forms.HiddenInput(),
            'latitud': forms.HiddenInput(),
            'longitud': forms.HiddenInput(),
        }

    # Descripción y observaciones se muestran como un solo campo; ambas columnas se conservan en la base.
    notas = forms.CharField(
        label='Notas del predio (opcional)',
        required=False,
        widget=forms.Textarea(
            attrs={'rows': 3, 'placeholder': 'Ej: Sector destinado a hortalizas, acceso por camino interior.'}
        ),
    )

    def __init__(self, *args, **kwargs):
        instance = kwargs.get('instance')
        if instance and instance.pk:
            bound_data = args[0] if args else kwargs.get('data')
            if bound_data is not None and 'geojson' not in bound_data:
                bound_data = bound_data.copy()
                bound_data['geojson'] = json.dumps(instance.geojson) if instance.geojson else ''
                if args:
                    args = (bound_data, *args[1:])
                else:
                    kwargs['data'] = bound_data
        super().__init__(*args, **kwargs)
        # Notas ya guardadas: si el formulario llega sin ningún campo de notas no se vacían (ver _post_clean).
        self._notas_guardadas = (instance.descripcion, instance.observaciones) if instance and instance.pk else None
        self.fields['superficie_ha'].required = False
        # Melipilla va primero y queda preseleccionada en un predio nuevo: es la zona de trabajo del proyecto.
        self.fields['zona'].queryset = (
            Zona.objects.filter(activo=True)
            .annotate(
                _orden=models.Case(
                    models.When(nombre__icontains='melipilla', then=models.Value(0)),
                    default=models.Value(1),
                    output_field=models.IntegerField(),
                ),
            )
            .order_by('_orden', 'nombre')
        )
        self.fields['zona'].label = 'Zona agrícola'
        self.fields['zona'].empty_label = 'Selecciona una zona'
        # La zona es obligatoria solo cuando el catálogo ya tiene zonas: así nunca se bloquea el registro.
        has_zones = self.fields['zona'].queryset.exists()
        legacy_without_zone = bool(instance and instance.pk and not instance.zona_id)
        self.fields['zona'].required = has_zones and not legacy_without_zone
        preferred = default_zone()
        if not (instance and instance.pk) and preferred:
            self.initial['zona'] = preferred.pk  # el valor inicial del modelo (vacío) pisaría al del campo
        if has_zones:
            self.fields['zona'].help_text = (
                'Define las ventanas de siembra y las referencias que se usan para tu predio'
                + (f'. Por defecto: {preferred.nombre}.' if preferred and not (instance and instance.pk) else '.')
            )
        else:
            self.fields['zona'].help_text = 'Aún no hay zonas cargadas; puedes guardar el predio sin zona.'
        if instance and instance.pk:
            self.initial['notas'] = '\n\n'.join(
                text.strip() for text in (instance.descripcion, instance.observaciones) if text and text.strip()
            )
        if instance and instance.pk:
            self.fields['fecha_creacion'].initial = timezone.localtime(instance.creado).strftime('%d/%m/%Y %H:%M')

    def _post_clean(self):
        super()._post_clean()
        # Si llegan las notas unificadas, se guardan en «descripcion» y «observaciones» queda vacía
        # (el texto antiguo ya se mostró dentro de las notas, así que no se pierde nada).
        if 'notas' in self.data:
            self.instance.descripcion = self.cleaned_data.get('notas', '')
            self.instance.observaciones = ''
        elif self._notas_guardadas is not None and 'descripcion' not in self.data and 'observaciones' not in self.data:
            # ModelForm pondría en blanco lo que no llega en el POST: se conservan las notas guardadas.
            self.instance.descripcion, self.instance.observaciones = self._notas_guardadas

    def clean(self):
        data = super().clean()
        geometry = data.get('geojson')
        if geometry:
            try:
                coordinates = coordinates_from_geojson(geometry)
                data['superficie_ha'] = superficie_ha_desde_poligono(coordinates)
            except ValidationError as exc:
                self.add_error('geojson', exc)
        elif data.get('superficie_ha') is None:
            self.add_error('superficie_ha', 'Ingresa la superficie o dibuja el perímetro.')
        return data


def _sin_tildes(texto):
    """Clave para comparar nombres: sin tildes, sin mayúsculas y con un solo espacio entre palabras."""
    texto = unicodedata.normalize('NFKD', ' '.join(str(texto or '').split()))
    return ''.join(c for c in texto if not unicodedata.combining(c)).casefold()


class PotreroForm(forms.ModelForm):
    # Cultivo escrito a mano cuando no está en la lista. Si ya existe (aunque cambien tildes o mayúsculas) se usa ese;
    # si no, se agrega al catálogo al guardar, sin dosis ni densidad hasta que el administrador las complete.
    cultivo_otro = forms.CharField(
        required=False,
        max_length=150,
        label='Escribe el cultivo',
        widget=forms.TextInput(attrs={'placeholder': 'Ej.: Quinoa', 'autocomplete': 'off'}),
    )

    class Meta:
        model = Potrero
        fields = [
            'nombre',
            'cultivo',
            # La variedad y las fechas de siembra y cosecha se registran en la planificación (TemporadaCultivoForm).
            # Los campos del modelo se conservan: este formulario simplemente ya no los edita ni los borra.
            'superficie_ha',
            'latitud',
            'longitud',
            'perimetro',
        ]
        labels = {
            'superficie_ha': 'Superficie (ha)',
            'perimetro': 'Perímetro',
            'latitud': 'Latitud',
            'longitud': 'Longitud',
        }
        widgets = {
            'perimetro': forms.HiddenInput(),
            'superficie_ha': forms.NumberInput(attrs={'min': '0.0001', 'step': '0.0001'}),
            'latitud': forms.NumberInput(attrs={'min': -85, 'max': 85, 'step': 'any'}),
            'longitud': forms.NumberInput(attrs={'min': -180, 'max': 180, 'step': 'any'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        crops = Cultivo.objects.filter(activo=True)
        self.fields['cultivo'].queryset = crops
        self.fields['cultivo'].choices = grouped_crop_choices(crops, 'Sin cultivo por ahora')
        self.fields['cultivo'].label = 'Cultivo'
        self.fields['cultivo'].help_text = 'Opcional. Puedes dejarlo vacío y asignarlo después.'
        self.fields['superficie_ha'].required = False
        self._cultivo_nuevo = ''

    def clean_cultivo_otro(self):
        nombre = ' '.join((self.cleaned_data.get('cultivo_otro') or '').split())
        if nombre and len(nombre) < 2:
            raise ValidationError('Escribe el nombre completo del cultivo.')
        return nombre[:1].upper() + nombre[1:]

    def clean(self):
        data = super().clean()
        escrito = data.get('cultivo_otro')
        if escrito:
            # Lo escrito a mano manda sobre lo elegido en la lista.
            clave = _sin_tildes(escrito)
            existente = next((c for c in Cultivo.objects.all() if _sin_tildes(c.nombre) == clave), None)
            if existente is not None:
                data['cultivo'] = existente
            else:
                data['cultivo'] = None
                self._cultivo_nuevo = escrito
        perimeter = data.get('perimetro') or []
        data['perimetro'] = perimeter
        if perimeter:
            try:
                data['superficie_ha'] = superficie_ha_desde_poligono(perimeter)
            except ValidationError as exc:
                self.add_error('perimetro', exc)
        elif data.get('superficie_ha') is None:
            self.add_error('superficie_ha', 'Ingresa la superficie o dibuja el perímetro.')
        return data

    def save(self, commit=True):
        if self._cultivo_nuevo:
            cultivo, _ = Cultivo.objects.get_or_create(nombre=self._cultivo_nuevo)
            self.instance.cultivo = cultivo
        return super().save(commit=commit)
