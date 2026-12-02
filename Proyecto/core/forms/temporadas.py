"""Formularios de temporadas de cultivo y actividades agrícolas (labores)."""
from django import forms
from django.core.exceptions import ValidationError
from django.db import models
from ..models import ActividadAgricola, Potrero, Cultivo, TemporadaCultivo
from ..calculos import productos_vigentes
from ..catalog import crop_group_name, grouped_crop_choices, importados_de_lista_sag


def sowing_date_label(crop_name):
    """«Fecha de plantación» para frutales, «siembra o trasplante» para hortalizas y «siembra» para el resto."""
    group = crop_group_name(crop_name) if crop_name else ''
    if group == 'Frutales':
        return 'Fecha de plantación'
    if group == 'Hortalizas':
        return 'Fecha de siembra o trasplante'
    return 'Fecha de siembra'


class TemporadaCultivoForm(forms.ModelForm):
    class Meta:
        model = TemporadaCultivo
        fields = [
            'cultivo',
            'variedad',
            'temporada_agricola',
            'fecha_siembra',
            'fecha_cosecha',
            'estado',
            'observaciones',
        ]
        labels = {
            'cultivo': 'Cultivo',
            'variedad': 'Variedad',
            'temporada_agricola': 'Temporada agrícola',
            'fecha_siembra': 'Fecha de siembra',
            'fecha_cosecha': 'Fecha de cosecha',
            'estado': 'Estado de la temporada',
            'observaciones': 'Observaciones',
        }
        widgets = {
            'fecha_siembra': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'fecha_cosecha': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'observaciones': forms.Textarea(attrs={'rows': 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        crops = Cultivo.objects.filter(activo=True).order_by('nombre')
        self.fields['cultivo'].queryset = crops
        self.fields['cultivo'].choices = grouped_crop_choices(crops, 'Selecciona un cultivo')
        self.fields['temporada_agricola'].widget.attrs.update(
            {'placeholder': '2026-2027', 'pattern': '[0-9]{4}-[0-9]{4}'}
        )
        # Variedad: sugerencias del catálogo (registro SAG, referencias e insumos) en temporada_form.html; también se
        # puede escribir una que no esté.
        self.fields['variedad'].widget.attrs.update(
            {'list': 'variedad-opciones', 'autocomplete': 'off', 'placeholder': 'Elige una sugerida o escríbela'}
        )
        self.fields['variedad'].help_text = 'Opcional. Por ejemplo, la que indica el saco o el vivero.'
        self.fields['fecha_siembra'].required = False
        self.fields['fecha_cosecha'].required = False
        # El nombre de la primera fecha depende del cultivo: un frutal se planta, una hortaliza se siembra o trasplanta.
        self.fields['fecha_siembra'].label = sowing_date_label(self._crop_name())

    def _crop_name(self):
        crop_id = self.data.get('cultivo') if self.is_bound else (self.initial.get('cultivo') or self.instance.cultivo_id)
        crop_id = getattr(crop_id, 'pk', crop_id)
        if not (str(crop_id or '').isascii() and str(crop_id or '').isdigit()):
            return ''
        return Cultivo.objects.filter(pk=crop_id).values_list('nombre', flat=True).first() or ''


UNIDADES_DOSIS = [
    ('', 'Unidad'),
    ('kg/ha', 'kg/ha'),
    ('g/ha', 'g/ha'),
    ('L/ha', 'L/ha'),
    ('mL/ha', 'mL/ha'),
    ('unidades/ha', 'unidades/ha'),
]


class ActividadAgricolaForm(forms.ModelForm):
    unidad_dosis = forms.ChoiceField(choices=UNIDADES_DOSIS, required=False, label='Unidad')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['potrero'].queryset = (
            Potrero.objects.filter(predio__propietario=user)
            .select_related('predio', 'cultivo')
            .order_by('predio__nombre', 'nombre')
        )
        self.fields['potrero'].empty_label = 'Selecciona un potrero'
        self.fields['potrero'].label_from_instance = lambda plot: f'{plot.predio.nombre} · {plot.nombre}'
        self.fields['temporada'].queryset = TemporadaCultivo.objects.filter(
            potrero__predio__propietario=user
        ).select_related('cultivo', 'potrero')
        self.fields['temporada'].empty_label = 'Sin temporada asociada'
        self.fields['temporada'].label_from_instance = lambda season: (
            f'{season.temporada_agricola + " · " if season.temporada_agricola else ""}'
            f'{season.cultivo.nombre}{" · " + season.variedad if season.variedad else ""} · {season.get_estado_display()}'
        )
        # Los productos importados de la lista SAG (cientos) no se listan todos: solo el que viene elegido
        # (desde su ficha con ?insumo=, el formulario enviado o la actividad guardada).
        elegido = str(
            (self.data.get(self.add_prefix('insumo')) if self.is_bound else self.initial.get('insumo'))
            or self.instance.insumo_id
            or ''
        )
        visibles = ~importados_de_lista_sag()
        if elegido.isascii() and elegido.isdigit():
            visibles |= models.Q(pk=elegido)
        self.fields['insumo'].queryset = (
            productos_vigentes()
            .filter(visibles)
            .exclude(estado_verificacion__in=['restricted', 'cancelled'])
            .select_related('tipo', 'cultivo')
            .order_by('tipo__nombre', 'nombre')
        )
        self.fields['insumo'].empty_label = 'Sin producto del catálogo'
        self.fields['insumo'].label_from_instance = lambda item: f'{item.tipo.nombre} · {item.nombre}'
        self.fields['prioridad'].required = False
        self.fields['tipo'].choices = [
            ('', 'Selecciona un tipo de actividad'),
            *[choice for choice in self.fields['tipo'].choices if choice[0]],
        ]

    class Meta:
        model = ActividadAgricola
        fields = [
            'tipo',
            'nombre',
            'potrero',
            'temporada',
            'prioridad',
            'fecha_programada',
            'estado',
            'fecha_realizada',
            'responsable',
            'insumo',
            'insumo_otro',
            'objetivo',
            'dosis',
            'unidad_dosis',
            'superficie_ha',
            'condiciones_clima',
            'observaciones',
        ]
        labels = {
            'nombre': 'Nombre de la actividad',
            'tipo': 'Tipo de labor',
            'potrero': 'Potrero',
            'temporada': 'Temporada de cultivo',
            'prioridad': 'Prioridad',
            'fecha_programada': 'Fecha programada',
            'estado': 'Estado',
            'fecha_realizada': 'Fecha en que se realizó',
            'responsable': 'Responsable / aplicador',
            'insumo': 'Producto del catálogo',
            'insumo_otro': 'Otro producto (no catalogado)',
            'objetivo': 'Objetivo (plaga, maleza, nutriente…)',
            'dosis': 'Dosis',
            'superficie_ha': 'Superficie tratada (ha)',
            'condiciones_clima': 'Condiciones al momento de la labor',
            'observaciones': 'Observaciones (opcional)',
        }
        widgets = {
            'fecha_programada': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'fecha_realizada': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'observaciones': forms.Textarea(attrs={'rows': 4}),
            'dosis': forms.NumberInput(attrs={'min': '0.001', 'step': 'any'}),
            'superficie_ha': forms.NumberInput(attrs={'min': '0.0001', 'step': 'any'}),
            'condiciones_clima': forms.TextInput(attrs={'placeholder': 'Ej.: despejado, viento suave, suelo húmedo'}),
            'responsable': forms.TextInput(attrs={'placeholder': 'Nombre de quien ejecuta la labor'}),
        }

    def clean_potrero(self):
        potrero = self.cleaned_data['potrero']
        if potrero.predio.propietario_id != self.user.pk:
            raise ValidationError('Selecciona un potrero de tu cuenta.')
        return potrero

    def clean(self):
        data = super().clean()
        if self.instance.pk and self.instance.usuario_id != self.user.pk:
            raise ValidationError('No puedes modificar actividades de otra cuenta.')
        plot = data.get('potrero')
        season = data.get('temporada')
        product = data.get('insumo')
        crop = season.cultivo if season else (plot.cultivo if plot else None)
        if product and product.cultivo_id and crop and product.cultivo_id != crop.pk:
            self.add_error('insumo', f'El producto está asociado a {product.cultivo.nombre}, no a {crop.nombre}.')
        if (
            product
            and data.get('unidad_dosis')
            and product.unidad_dosis
            and data['unidad_dosis'] != product.unidad_dosis
        ):
            self.add_error('unidad_dosis', f'La unidad registrada del producto es {product.unidad_dosis}.')
        if (
            product
            and product.dosis_maxima_hectarea is not None
            and data.get('dosis')
            and data['dosis'] > product.dosis_maxima_hectarea
        ):
            self.add_error(
                'dosis',
                f'Supera la dosis máxima registrada ({product.dosis_maxima_hectarea} {product.unidad_dosis_maxima}).',
            )
        if not data.get('prioridad'):
            data['prioridad'] = ActividadAgricola.Prioridad.MEDIA
        if data.get('tipo') not in ActividadAgricola.TIPOS_CON_INSUMO:
            for field in ('insumo', 'insumo_otro', 'dosis', 'unidad_dosis'):
                if data.get(field):
                    data[field] = None if field in ('insumo', 'dosis') else ''
        return data
