"""Formularios del panel de administración: insumos (semillas y otros), predios, potreros y cuentas de agricultores.

Reutilizan las reglas que ya existen: las validaciones del modelo ``Insumo`` (verificación con fuente, dosis máxima,
vigencia), las de ``Predio`` y ``Potrero`` (superficie y coordenadas) y el formulario de perfil de la cuenta.
"""

import re

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError

from ..models import Insumo, Potrero, Predio, TipoInsumo, Zona
from .cuentas import PerfilForm

User = get_user_model()


class ListaTextoField(forms.Field):
    """Lista de textos escrita en una caja: uno por línea o separados por comas. Guarda una lista sin repetidos."""

    widget = forms.Textarea(attrs={'rows': 3})

    def prepare_value(self, value):
        if isinstance(value, (list, tuple)):
            return '\n'.join(str(item) for item in value)
        return value

    def to_python(self, value):
        if value in (None, ''):
            return []
        if isinstance(value, (list, tuple)):
            partes = [str(item) for item in value]
        else:
            partes = re.split(r'[\n,;]+', str(value))
        resultado, vistos = [], set()
        for parte in partes:
            texto = ' '.join(parte.split())
            if texto and texto.casefold() not in vistos:
                vistos.add(texto.casefold())
                resultado.append(texto)
        return resultado


def _fecha(**extra):
    return forms.DateInput(attrs={'type': 'date', **extra}, format='%Y-%m-%d')


class _ErroresSinCampo:
    """Los errores del modelo sobre campos que el formulario no muestra (perímetro, cultivo…) salen arriba, sin romper.

    Django lanza ``ValueError`` si ``Model.clean()`` marca un campo que no está en el formulario.
    """

    def _update_errors(self, errors):
        if hasattr(errors, 'error_dict'):
            ajustados = {}
            for campo, lista in errors.error_dict.items():
                destino = campo if campo in self.fields else NON_FIELD_ERRORS
                ajustados.setdefault(destino, []).extend(lista)
            errors = ValidationError(ajustados)
        super()._update_errors(errors)


# Grupos del formulario de insumos: (clave, título, campos, abierto por defecto).
GRUPOS_INSUMO = (
    ('general', 'Datos generales', ('nombre', 'tipo', 'cultivo', 'zona', 'fabricante', 'descripcion', 'vigente'), True),
    (
        'dosis',
        'Dosis por hectárea',
        ('dosis_hectarea', 'unidad_dosis', 'dosis_maxima_hectarea', 'unidad_dosis_maxima'),
        False,
    ),
    (
        'verificacion',
        'Verificación y fuente',
        (
            'estado_verificacion',
            'fuente_nombre',
            'fuente_url',
            'fecha_verificacion',
            'dosis_verificada',
            'dosis_fuente',
        ),
        False,
    ),
    (
        'semillas',
        'Semillas',
        (
            'variedad_semilla',
            'tipo_semilla',
            'plantas_objetivo_m2',
            'peso_mil_semillas_g',
            'germinacion_pct',
            'pureza_pct',
        ),
        False,
    ),
    (
        'fertilizantes',
        'Fertilizantes',
        (
            'composicion_nutricional',
            'nitrogeno_pct',
            'fosforo_p2o5_pct',
            'potasio_k2o_pct',
            'presentacion_cantidad',
            'presentacion_unidad',
        ),
        False,
    ),
    (
        'plaguicidas',
        'Plaguicidas y documentación',
        (
            'numero_autorizacion_sag',
            'ingrediente_activo',
            'concentracion',
            'formulacion',
            'cultivos_autorizados',
            'objetivos_control',
            'etiqueta_url',
            'hoja_seguridad_url',
            'periodo_carencia',
            'tiempo_reingreso',
            'modo_aplicacion',
            'restricciones',
            'precauciones_ambientales',
            'advertencia_polinizadores',
        ),
        False,
    ),
    ('vigencia', 'Vigencia', ('vigencia_desde', 'vigencia_hasta'), False),
)


# Una semilla no es un fertilizante ni un plaguicida: su formulario deja fuera esos dos grupos y el tipo (siempre «Semilla»).
GRUPOS_FUERA_DE_SEMILLA = frozenset({'fertilizantes', 'plaguicidas'})
ORDEN_GRUPOS_SEMILLA = ('general', 'semillas', 'dosis', 'verificacion', 'vigencia')
TIPO_SEMILLA = 'Semilla'


class InsumoAdminForm(_ErroresSinCampo, forms.ModelForm):
    """Crea o edita un insumo del catálogo (semilla, fertilizante, plaguicida…). Conserva las reglas de seguridad.

    Con ``semilla=True`` muestra solo lo que importa para una semilla y le pone el tipo «Semilla» al guardar.
    """

    cultivos_autorizados = ListaTextoField(
        required=False,
        label='Cultivos autorizados',
        help_text='Uno por línea o separados por comas. Obligatorio para verificar un plaguicida.',
    )
    objetivos_control = ListaTextoField(
        required=False,
        label='Objetivos de control',
        help_text='Plagas, enfermedades o malezas; uno por línea o separados por comas.',
    )

    class Meta:
        model = Insumo
        fields = [campo for _clave, _titulo, campos, _abierto in GRUPOS_INSUMO for campo in campos]
        labels = {
            'nombre': 'Nombre',
            'tipo': 'Tipo',
            'cultivo': 'Cultivo asociado',
            'zona': 'Zona',
            'vigente': 'Vigente en el catálogo',
            'dosis_hectarea': 'Dosis por hectárea',
            'unidad_dosis': 'Unidad de la dosis',
            'dosis_maxima_hectarea': 'Dosis máxima por hectárea',
            'unidad_dosis_maxima': 'Unidad de la dosis máxima',
            'estado_verificacion': 'Estado de verificación',
            'fuente_nombre': 'Fuente',
            'fuente_url': 'Enlace de la fuente',
            'fecha_verificacion': 'Fecha de verificación',
            'dosis_verificada': 'Dosis verificada con la fuente',
            'dosis_fuente': 'Fuente de la dosis',
            'variedad_semilla': 'Variedad',
            'tipo_semilla': 'Tipo de semilla',
            'plantas_objetivo_m2': 'Plantas objetivo por m²',
            'peso_mil_semillas_g': 'Peso de mil semillas (g)',
            'germinacion_pct': 'Germinación (%)',
            'pureza_pct': 'Pureza (%)',
            'composicion_nutricional': 'Composición nutricional',
            'nitrogeno_pct': 'Nitrógeno N (%)',
            'fosforo_p2o5_pct': 'Fósforo P₂O₅ (%)',
            'potasio_k2o_pct': 'Potasio K₂O (%)',
            'presentacion_cantidad': 'Cantidad por envase',
            'presentacion_unidad': 'Unidad del envase',
            'numero_autorizacion_sag': 'N.º de autorización SAG',
            'ingrediente_activo': 'Ingrediente activo',
            'concentracion': 'Concentración',
            'formulacion': 'Formulación',
            'etiqueta_url': 'Enlace de la etiqueta',
            'hoja_seguridad_url': 'Enlace de la hoja de seguridad',
            'periodo_carencia': 'Período de carencia',
            'tiempo_reingreso': 'Tiempo de reingreso',
            'modo_aplicacion': 'Modo de aplicación',
            'restricciones': 'Restricciones',
            'precauciones_ambientales': 'Precauciones ambientales',
            'advertencia_polinizadores': 'Advertencia para polinizadores',
            'vigencia_desde': 'Vigente desde',
            'vigencia_hasta': 'Vigente hasta',
        }
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 3}),
            'modo_aplicacion': forms.Textarea(attrs={'rows': 3}),
            'restricciones': forms.Textarea(attrs={'rows': 3}),
            'precauciones_ambientales': forms.Textarea(attrs={'rows': 3}),
            'advertencia_polinizadores': forms.Textarea(attrs={'rows': 3}),
            'fecha_verificacion': _fecha(),
            'vigencia_desde': _fecha(),
            'vigencia_hasta': _fecha(),
        }

    def __init__(self, *args, semilla=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.semilla = semilla
        self.tipo_semilla = None
        self.fields['cultivo'].empty_label = 'Sin cultivo asociado'
        self.fields['zona'].empty_label = 'Sin zona'
        if semilla:
            for clave, _titulo, campos, _abierto in GRUPOS_INSUMO:
                if clave in GRUPOS_FUERA_DE_SEMILLA:
                    for nombre in campos:
                        self.fields.pop(nombre, None)
            self.fields.pop('tipo', None)
            self.tipo_semilla = TipoInsumo.objects.filter(nombre__iexact=TIPO_SEMILLA).first()
            if self.tipo_semilla and not self.instance.pk:
                self.instance.tipo = self.tipo_semilla
        else:
            self.fields['tipo'].queryset = TipoInsumo.objects.order_by('nombre')
            self.fields['tipo'].empty_label = 'Elige un tipo'

    def clean_nombre(self):
        return ' '.join((self.cleaned_data.get('nombre') or '').split())

    def save(self, commit=True):
        if self.semilla:
            if self.tipo_semilla is None:
                self.tipo_semilla = TipoInsumo.objects.get_or_create(nombre=TIPO_SEMILLA)[0]
            self.instance.tipo = self.tipo_semilla
        return super().save(commit=commit)

    def clean(self):
        datos = super().clean()
        nombre = datos.get('nombre')
        tipo = self.tipo_semilla if self.semilla else datos.get('tipo')
        if nombre and tipo:
            repetidos = Insumo.objects.filter(nombre__iexact=nombre, tipo=tipo)
            if self.instance.pk:
                repetidos = repetidos.exclude(pk=self.instance.pk)
            if repetidos.exists():
                self.add_error('nombre', 'Ya existe un producto con ese nombre y ese tipo.')
        return datos

    def grupos(self, abrir=()):
        """Campos agrupados para mostrarlos en secciones plegables. ``abrir`` son las secciones que deben verse abiertas."""
        abiertas = {abrir} if isinstance(abrir, str) else set(abrir)
        grupos = []
        for clave, titulo, campos, abierto in GRUPOS_INSUMO:
            visibles = [self[nombre] for nombre in campos if nombre in self.fields]
            if not visibles:
                continue
            hay_error = any(campo.errors for campo in visibles)
            grupos.append(
                {
                    'clave': clave,
                    'titulo': titulo,
                    'campos': visibles,
                    'abierto': abierto or hay_error or clave in abiertas,
                }
            )
        if self.semilla:
            grupos.sort(key=lambda grupo: ORDEN_GRUPOS_SEMILLA.index(grupo['clave']))
            for grupo in grupos:
                grupo['abierto'] = grupo['abierto'] or grupo['clave'] == 'semillas'
        return grupos


class _NombreConCorreo(forms.ModelChoiceField):
    def label_from_instance(self, usuario):
        return f'{usuario.get_full_name() or usuario.get_username()} ({usuario.email or usuario.get_username()})'


class _PredioConPropietario(forms.ModelChoiceField):
    def label_from_instance(self, predio):
        propietario = predio.propietario
        return f'{predio.nombre} · {propietario.get_full_name() or propietario.get_username()}'


class PredioAdminForm(_ErroresSinCampo, forms.ModelForm):
    """Crea o edita un predio de un agricultor, con la superficie escrita a mano (sin dibujar el perímetro)."""

    propietario = _NombreConCorreo(queryset=User.objects.none(), label='Propietario')

    class Meta:
        model = Predio
        fields = [
            'propietario',
            'nombre',
            'ubicacion',
            'superficie_ha',
            'zona',
            'latitud',
            'longitud',
            'descripcion',
            'observaciones',
        ]
        labels = {
            'nombre': 'Nombre del predio',
            'ubicacion': 'Referencia de ubicación',
            'superficie_ha': 'Superficie total (ha)',
            'latitud': 'Latitud',
            'longitud': 'Longitud',
            'descripcion': 'Descripción (opcional)',
            'observaciones': 'Observaciones (opcional)',
        }
        widgets = {
            'superficie_ha': forms.NumberInput(attrs={'min': '0.0001', 'step': '0.0001'}),
            'latitud': forms.NumberInput(attrs={'min': -85, 'max': 85, 'step': 'any'}),
            'longitud': forms.NumberInput(attrs={'min': -180, 'max': 180, 'step': 'any'}),
            'descripcion': forms.Textarea(attrs={'rows': 3}),
            'observaciones': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['zona'].queryset = Zona.objects.filter(activo=True).order_by('nombre')
        self.fields['zona'].empty_label = 'Sin zona'
        propietario = self.fields['propietario']
        if self.instance.pk:
            # Un predio no cambia de dueño desde el panel: así su historial y sus cálculos siguen siendo de esa cuenta.
            propietario.queryset = User.objects.filter(pk=self.instance.propietario_id)
            propietario.disabled = True
        else:
            propietario.queryset = User.objects.filter(is_active=True, is_staff=False).order_by(
                'first_name', 'last_name', 'username'
            )
            propietario.empty_label = 'Elige una cuenta de agricultor'


class PotreroAdminForm(_ErroresSinCampo, forms.ModelForm):
    """Crea o edita un potrero con la superficie escrita a mano. El cultivo se asigna desde la planificación."""

    predio = _PredioConPropietario(queryset=Predio.objects.none(), label='Predio')

    class Meta:
        model = Potrero
        fields = ['predio', 'nombre', 'superficie_ha']
        labels = {'nombre': 'Nombre del potrero', 'superficie_ha': 'Superficie (ha)'}
        widgets = {'superficie_ha': forms.NumberInput(attrs={'min': '0.0001', 'step': '0.0001'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        predio = self.fields['predio']
        if self.instance.pk:
            predio.queryset = Predio.todos.select_related('propietario').filter(pk=self.instance.predio_id)
            predio.disabled = True
        else:
            predio.queryset = Predio.objects.select_related('propietario').order_by('nombre', 'pk')
            predio.empty_label = 'Elige un predio'
        if self.instance.pk and self.instance.perimetro:
            # Con perímetro dibujado, el modelo calcula la superficie a partir de él: escribirla aquí no serviría.
            superficie = self.fields['superficie_ha']
            superficie.disabled = True
            superficie.help_text = 'Sale del perímetro que dibujó el agricultor y no se cambia desde aquí.'


class UsuarioAdminForm(PerfilForm):
    """Datos de una cuenta de agricultor. No toca contraseña, correo ni permisos."""

    activo = forms.BooleanField(
        required=False,
        label='Cuenta activa',
        help_text='Si la desactivas, esa persona no puede entrar. Sus predios y datos se conservan.',
    )
    field_order = ['nombre_completo', 'telefono', 'comuna', 'activo']

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields['activo'].initial = user.is_active

    def save(self):
        ficha = super().save()
        self.user.is_active = self.cleaned_data['activo']
        self.user.save(update_fields=['is_active'])
        return ficha
