"""Vista «Mi perfil»: datos personales, seguridad y acceso (con datos reales) e información de cuenta."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.models import IdentidadGoogle

User = get_user_model()


class PerfilSeguridadTests(TestCase):
    def html(self, user):
        self.client.force_login(user)
        return self.client.get('/cuenta/perfil/').content.decode()

    def test_cuenta_con_contrasena_muestra_correo_y_contrasena_y_permite_cambiarla(self):
        user = User.objects.create_user('ana', email='ana@example.com', password='Clave-segura-123')
        html = self.html(user)
        self.assertIn('Seguridad y acceso', html)
        self.assertIn('Correo y contraseña', html)
        self.assertNotIn('class="perfil-g"', html)  # sin Google vinculado
        self.assertIn('href="/cuenta/recuperar/"', html)  # reutiliza la recuperación existente
        self.assertIn('>Cambiar<', html)

    def test_cuenta_de_google_sin_contrasena_lo_dice_y_ofrece_crearla(self):
        user = User.objects.create_user('gina', email='gina@example.com')
        user.set_unusable_password()
        user.save()
        IdentidadGoogle.objects.create(usuario=user, sub='sub-123', correo=user.email, metodo='registro')
        html = self.html(user)
        self.assertIn('class="perfil-g"', html)
        self.assertNotIn('Correo y contraseña', html)
        self.assertIn('Sin contraseña', html)
        self.assertIn('Crear contraseña', html)

    def test_cuenta_con_google_y_contrasena_muestra_los_dos_metodos(self):
        user = User.objects.create_user('beto', email='beto@example.com', password='Clave-segura-123')
        IdentidadGoogle.objects.create(usuario=user, sub='sub-456', correo=user.email, metodo='clave')
        html = self.html(user)
        self.assertIn('class="perfil-g"', html)
        self.assertIn('Correo y contraseña', html)

    def test_informacion_de_cuenta_es_la_del_usuario_y_sin_estadisticas(self):
        user = User.objects.create_user('ana', email='ana@example.com', password='Clave-segura-123')
        html = self.html(user)
        self.assertIn('Información de cuenta', html)
        self.assertIn('Agricultor', html)
        self.assertIn('Activa', html)
        self.assertIn(f'{timezone.localtime(user.date_joined).day} de ', html)  # fecha en hora de Chile
        for estadistica in ('Predios', 'Potreros', 'Hectáreas'):
            self.assertNotIn(f'<dt>{estadistica}', html)

    def test_los_consejos_quedan_como_linea_secundaria(self):
        user = User.objects.create_user('ana', email='ana@example.com', password='Clave-segura-123')
        html = self.html(user)
        self.assertIn('class="perfil-ayudas"', html)
        self.assertIn('data-ayudas-estado', html)
        self.assertNotIn('<dt>Consejos de ayuda</dt>', html)

    def test_guardar_datos_sigue_funcionando(self):
        user = User.objects.create_user('ana', email='ana@example.com', password='Clave-segura-123')
        self.client.force_login(user)
        r = self.client.post(
            '/cuenta/perfil/',
            {'nombre_completo': 'Ana Pérez', 'telefono': '+56 9 1234 5678', 'comuna': 'Melipilla'},
        )
        self.assertRedirects(r, '/cuenta/perfil/', fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertEqual(user.get_full_name(), 'Ana Pérez')
