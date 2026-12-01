"""Formularios de cuenta: registro, registro con Google y perfil del agricultor."""
import hashlib
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError
from ..models import Agricultor
from ..validators import (
    formatear_telefono,
    normalizar_comuna,
    normalizar_nombre_completo,
    normalizar_telefono,
    partir_nombre,
)


class DatosAgricultorMixin(forms.Form):
    """Datos personales del agricultor que se piden en el registro y se editan en el perfil."""

    nombre_completo = forms.CharField(
        max_length=150,
        label='Nombre completo',
        widget=forms.TextInput(attrs={'autocomplete': 'name', 'placeholder': 'Nombre y apellido'}),
    )
    telefono = forms.CharField(
        max_length=20,
        label='Teléfono',
        help_text='Celular o fijo de Chile, por ejemplo +56 9 1234 5678.',
        widget=forms.TextInput(attrs={'autocomplete': 'tel', 'inputmode': 'tel', 'placeholder': '+56 9 1234 5678'}),
    )
    comuna = forms.CharField(
        max_length=100,
        label='Comuna',
        widget=forms.TextInput(attrs={'autocomplete': 'address-level2', 'placeholder': 'Por ejemplo: Melipilla'}),
    )

    def clean_nombre_completo(self):
        return normalizar_nombre_completo(self.cleaned_data.get('nombre_completo'))

    def clean_telefono(self):
        return normalizar_telefono(self.cleaned_data.get('telefono'))

    def clean_comuna(self):
        return normalizar_comuna(self.cleaned_data.get('comuna'))


def _nombre_de_usuario_desde_correo(correo):
    """Las cuentas nuevas entran con su correo; el nombre de usuario interno es el mismo correo."""
    if len(correo) <= 150:
        return correo
    return 'u' + hashlib.sha1(correo.encode('utf-8')).hexdigest()


class RegistroForm(DatosAgricultorMixin, UserCreationForm):
    """Registro público: solo crea agricultores (nunca administradores)."""

    error_messages = {
        **UserCreationForm.error_messages,
        'password_mismatch': 'Las contraseñas no coinciden.',
    }

    email = forms.EmailField(
        max_length=254,
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={'autocomplete': 'email', 'placeholder': 'tu@correo.com'}),
    )
    acepta_politicas = forms.BooleanField(
        required=True,
        error_messages={
            'required': 'Debes leer y aceptar la Política de privacidad, seguridad y cookies para crear tu cuenta.',
        },
    )

    class Meta:
        model = get_user_model()
        fields = ('email',)

    field_order = [
        'nombre_completo',
        'email',
        'telefono',
        'comuna',
        'password1',
        'password2',
        'acepta_politicas',
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].label = 'Contraseña'
        self.fields['password1'].widget.attrs.update({'autocomplete': 'new-password'})
        self.fields['password2'].label = 'Confirmar contraseña'
        self.fields['password2'].widget.attrs.update({'autocomplete': 'new-password'})
        self.fields['password1'].help_text = (
            'Usa al menos 8 caracteres; evita las contraseñas comunes, solo numéricas '
            'o que contengan tus datos personales.'
        )

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        users = get_user_model().objects
        if users.filter(email__iexact=email).exists() or users.filter(username__iexact=email).exists():
            raise ValidationError('Este correo electrónico ya está registrado.')
        return email

    def _post_clean(self):
        # La clave se compara con los datos personales, así que el usuario debe tenerlos antes de validarla.
        nombre = self.cleaned_data.get('nombre_completo')
        correo = self.cleaned_data.get('email')
        if nombre:
            self.instance.first_name, self.instance.last_name = partir_nombre(nombre)
        if correo:
            self.instance.username = _nombre_de_usuario_desde_correo(correo)
        super()._post_clean()

    def save(self, commit=True):
        """Crea el usuario y su ficha de agricultor juntos (el llamador debe envolverlo en una transacción)."""
        user = super().save(commit=False)
        user.username = _nombre_de_usuario_desde_correo(user.email)
        user.first_name, user.last_name = partir_nombre(self.cleaned_data['nombre_completo'])
        user.is_staff = False
        user.is_superuser = False
        if commit:
            user.save()
            crear_ficha_agricultor(user, self.cleaned_data)
        return user


def crear_ficha_agricultor(user, datos):
    """Ficha de agricultor de una cuenta nueva (registro normal o con Google).

    El nombre no se guarda aquí: vive en la cuenta (``first_name`` y ``last_name``), que el llamador ya completó.
    """
    return Agricultor.objects.create(
        user=user,
        telefono=datos['telefono'],
        comuna=datos['comuna'],
    )


class RegistroGoogleForm(DatosAgricultorMixin):
    """Completa el registro de quien entró con Google: los mismos datos obligatorios del agricultor.

    El correo ya lo verificó Google y no se pide contraseña (la cuenta entra con Google; si después quiere una
    contraseña puede crearla desde «¿Olvidaste tu contraseña?»).
    """

    acepta_politicas = RegistroForm.base_fields['acepta_politicas']

    field_order = ['nombre_completo', 'telefono', 'comuna', 'acepta_politicas']

    def __init__(self, *args, correo, **kwargs):
        self.correo = correo.strip().lower()
        super().__init__(*args, **kwargs)

    def clean(self):
        datos = super().clean()
        users = get_user_model().objects
        if users.filter(email__iexact=self.correo).exists() or users.filter(username__iexact=self.correo).exists():
            raise ValidationError('Este correo electrónico ya está registrado. Inicia sesión con tu cuenta.')
        return datos

    def save(self):
        """Crea la cuenta (sin contraseña utilizable) y su ficha; el llamador la envuelve en una transacción."""
        user = get_user_model()(
            username=_nombre_de_usuario_desde_correo(self.correo),
            email=self.correo,
            is_staff=False,
            is_superuser=False,
        )
        user.first_name, user.last_name = partir_nombre(self.cleaned_data['nombre_completo'])
        user.set_unusable_password()
        user.full_clean(exclude=['password'])
        user.save()
        crear_ficha_agricultor(user, self.cleaned_data)
        return user


class PerfilForm(DatosAgricultorMixin):
    """Edición de los datos personales de la cuenta (y alta de la ficha para cuentas antiguas)."""

    field_order = ['nombre_completo', 'telefono', 'comuna']

    def __init__(self, *args, user, **kwargs):
        self.user = user
        self.ficha = Agricultor.objects.filter(user=user).first()
        if 'initial' not in kwargs:
            # El nombre sale de la cuenta (first_name + last_name); teléfono y comuna, de la ficha si ya existe.
            kwargs['initial'] = {'nombre_completo': user.get_full_name()}
            if self.ficha is not None:
                kwargs['initial'].update(
                    telefono=formatear_telefono(self.ficha.telefono),
                    comuna=self.ficha.comuna,
                )
        super().__init__(*args, **kwargs)

    def save(self):
        datos = self.cleaned_data
        ficha = self.ficha or Agricultor(user=self.user)
        ficha.telefono = datos['telefono']
        ficha.comuna = datos['comuna']
        ficha.save()
        self.user.first_name, self.user.last_name = partir_nombre(datos['nombre_completo'])
        self.user.save(update_fields=['first_name', 'last_name'])
        self.ficha = ficha
        return ficha
