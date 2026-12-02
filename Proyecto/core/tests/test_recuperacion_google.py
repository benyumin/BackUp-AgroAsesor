"""Crear contraseña para cuentas registradas con Google (y que la recuperación tradicional siga igual).

Las cuentas de Google nacen sin contraseña utilizable y Django las excluía de la recuperación: pedían el enlace, veían
«solicitud recibida» y el correo nunca salía. Ahora reciben un enlace para CREAR su contraseña y quedan con dos
accesos: Google y correo + contraseña. Google no se contacta (se simula su endpoint de tokens, como en
``test_google_auth``) y los correos van a ``locmem``.
"""

import io
import re
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings

from core import recuperacion
from core.models import AceptacionPoliticas, Agricultor
from core.tests.test_google_auth import GOOGLE, id_token

User = get_user_model()
LOCMEM = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
SIN_CONEXION = {'default': {'BACKEND': 'core.tests.test_recuperacion_correo.SinConexion'}}
REMITENTE = 'AgroAsesor <no-responder@agroasesor.example>'
CLAVE = 'Campo-Seguro-2026!'
NUEVA = 'Otra-Clave-Segura-77'
CORREO_GOOGLE = 'nueva@gmail.com'
DESCONOCIDA = 'nadie@example.com'
DATOS_AGRICULTOR = {'nombre_completo': 'Camila Rojas', 'telefono': '+56 9 1111 2222', 'comuna': 'Melipilla'}


def entrar_con_google(client, correo=CORREO_GOOGLE, **token):
    """Inicia el flujo y simula que Google devuelve un código válido para ``correo``."""
    params = parse_qs(urlparse(client.post('/cuenta/google/')['Location']).query)
    datos = {'id_token': id_token(nonce=params['nonce'][0], email=correo, **token)}
    with mock.patch('core.google_auth.canjear_codigo', return_value=datos):
        return client.get('/cuenta/google/retorno/', {'code': 'codigo-123', 'state': params['state'][0]})


def registrar_con_google(correo=CORREO_GOOGLE):
    """Recorre el registro real con Google (retorno + completar datos) y devuelve la cuenta creada."""
    c = Client()
    assert entrar_con_google(c, correo)['Location'] == '/cuenta/google/completar/'
    c.post('/cuenta/google/completar/', {**DATOS_AGRICULTOR, 'acepta_politicas': 'on'})
    return User.objects.get(email=correo)


@override_settings(MAILERS=LOCMEM, DEFAULT_FROM_EMAIL=REMITENTE, **GOOGLE)
class CrearContrasenaGoogleTests(TestCase):
    def pedir(self, correo):
        return Client().post('/cuenta/recuperar/', {'email': correo})

    def enlace(self, indice=0):
        return re.search(r'https?://[^/\s]+(/cuenta/restablecer/\S+)', mail.outbox[indice].body).group(1)

    def abrir_enlace(self, client, enlace):
        """El enlace del correo redirige a la pantalla del formulario (Django saca el token de la URL)."""
        paso = client.get(enlace)
        self.assertEqual(paso.status_code, 302)
        return paso['Location'], client.get(paso['Location'])

    def crear_contrasena_por_correo(self, correo=CORREO_GOOGLE):
        self.pedir(correo)
        c = Client()
        formulario, _ = self.abrir_enlace(c, self.enlace())
        r = c.post(formulario, {'new_password1': NUEVA, 'new_password2': NUEVA})
        self.assertRedirects(r, '/cuenta/restablecida/', fetch_redirect_response=False)

    # 1. Registro tradicional
    def test_01_registro_tradicional_guarda_la_clave_con_hash(self):
        r = self.client.post(
            '/login/',
            {'mode': 'register', 'email': 'ana@example.com', 'password1': CLAVE, 'password2': CLAVE,
             'acepta_politicas': 'on', **DATOS_AGRICULTOR},
        )
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        user = User.objects.get(email='ana@example.com')
        self.assertTrue(user.has_usable_password())
        self.assertNotIn(CLAVE, user.password)  # nunca en texto plano
        self.assertTrue(user.check_password(CLAVE))
        self.assertTrue(Agricultor.objects.filter(user=user).exists())

    # 2. Registro con Google
    def test_02_registro_con_google_crea_la_cuenta_sin_contrasena(self):
        user = registrar_con_google()
        self.assertFalse(user.has_usable_password())
        self.assertTrue(Agricultor.objects.filter(user=user).exists())
        self.assertTrue(AceptacionPoliticas.objects.filter(usuario=user).exists())
        self.assertFalse(user.is_staff or user.is_superuser)

    # 3. Inicio de sesión con Google
    def test_03_inicio_de_sesion_con_google_entra_a_la_misma_cuenta(self):
        user = registrar_con_google()
        c = Client()
        r = entrar_con_google(c)
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        self.assertEqual(int(c.session['_auth_user_id']), user.pk)
        self.assertEqual(User.objects.filter(email__iexact=CORREO_GOOGLE).count(), 1)

    # 4. Recuperación tradicional (sin cambios)
    def test_04_recuperacion_tradicional_sigue_igual(self):
        User.objects.create_user('ana@example.com', email='ana@example.com', password=CLAVE)
        self.assertRedirects(self.pedir('ana@example.com'), '/cuenta/enviado/', fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        mensaje = mail.outbox[0]
        self.assertEqual(mensaje.subject, 'Restablecer contraseña de AgroAsesor')
        self.assertIn('Solicitaste restablecer tu contraseña de AgroAsesor.', mensaje.body)
        self.assertIn('Restablece tu contraseña', mensaje.alternatives[0].content)
        c = Client()
        formulario, pagina = self.abrir_enlace(c, self.enlace())
        self.assertContains(pagina, '<h1>Restablecer Contraseña</h1>')
        self.assertContains(pagina, 'Guardar nueva contraseña')
        self.assertNotContains(pagina, 'Crear Contraseña')
        c.post(formulario, {'new_password1': NUEVA, 'new_password2': NUEVA})
        self.assertRedirects(
            Client().post('/login/', {'mode': 'login', 'username': 'ana@example.com', 'password': NUEVA}),
            '/', fetch_redirect_response=False,
        )
        r = Client().post('/login/', {'mode': 'login', 'username': 'ana@example.com', 'password': CLAVE})
        self.assertEqual(r.status_code, 200)  # la clave anterior ya no sirve

    # 5. Crear contraseña para una cuenta Google
    def test_05_cuenta_google_recibe_el_enlace_para_crear_su_contrasena(self):
        user = registrar_con_google()
        r = self.pedir('Nueva@Gmail.com')  # sin distinguir mayúsculas, como el resto del acceso
        self.assertRedirects(r, '/cuenta/enviado/', fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        mensaje = mail.outbox[0]
        self.assertEqual(mensaje.to, [CORREO_GOOGLE])
        self.assertEqual(mensaje.subject, 'Crea tu contraseña de AgroAsesor')
        self.assertIn('Solicitaste crear una contraseña para tu cuenta de AgroAsesor.', mensaje.body)
        self.assertIn('Google seguirá funcionando igual.', mensaje.body)
        html = mensaje.alternatives[0].content
        self.assertIn('Crea tu contraseña', html)
        self.assertIn('>Crear contraseña</a>', html)
        self.assertNotIn('Restablece tu contraseña', html)
        c = Client()
        formulario, pagina = self.abrir_enlace(c, self.enlace())
        self.assertContains(pagina, '<title>Crear contraseña · AgroAsesor</title>')
        self.assertContains(pagina, '<h1>Crear Contraseña</h1>')
        self.assertContains(pagina, 'Podrás seguir entrando con Google')
        self.assertContains(pagina, '<span>Contraseña</span>')
        self.assertNotContains(pagina, 'Restablecer Contraseña')
        corta = c.post(formulario, {'new_password1': '123', 'new_password2': '123'})
        self.assertContains(corta, 'errorlist')  # los validadores de Django siguen aplicándose
        self.assertContains(corta, '<h1>Crear Contraseña</h1>')
        r = c.post(formulario, {'new_password1': NUEVA, 'new_password2': NUEVA})
        self.assertRedirects(r, '/cuenta/restablecida/', fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertNotIn(NUEVA, user.password)
        self.assertTrue(user.check_password(NUEVA))

    def test_05b_la_pantalla_de_recuperar_explica_el_caso_google_a_todos(self):
        r = self.client.get('/cuenta/recuperar/')
        self.assertContains(r, '¿Entras con Google? Escribe ese mismo correo')

    # 6. Entrar con correo y contraseña después de crearla
    def test_06_despues_entra_con_correo_y_contrasena(self):
        user = registrar_con_google()
        self.crear_contrasena_por_correo()
        c = Client()
        r = c.post('/login/', {'mode': 'login', 'username': CORREO_GOOGLE, 'password': NUEVA})
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        self.assertEqual(int(c.session['_auth_user_id']), user.pk)

    # 7. Seguir entrando con Google después del cambio
    def test_07_despues_sigue_entrando_con_google_a_la_misma_cuenta(self):
        user = registrar_con_google()
        self.crear_contrasena_por_correo()
        c = Client()
        self.assertRedirects(entrar_con_google(c), '/', fetch_redirect_response=False)
        self.assertEqual(int(c.session['_auth_user_id']), user.pk)
        self.assertEqual(User.objects.filter(email__iexact=CORREO_GOOGLE).count(), 1)
        user.refresh_from_db()
        self.assertTrue(user.check_password(NUEVA))  # entrar con Google no toca la contraseña creada
        self.assertTrue(Agricultor.objects.filter(user=user).exists())

    # 8. Token vencido
    def test_08_enlace_vencido_no_sirve(self):
        user = registrar_con_google()
        self.pedir(CORREO_GOOGLE)
        enlace = self.enlace()
        futuro = datetime.now() + timedelta(days=4)  # PASSWORD_RESET_TIMEOUT por defecto: 3 días
        with mock.patch.object(type(default_token_generator), '_now', return_value=futuro):
            r = Client().get(enlace, follow=True)
        self.assertContains(r, '<h1>Enlace No Disponible</h1>')
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())

    # 9. Token inválido o reutilizado
    def test_09_enlace_manipulado_o_reutilizado_no_sirve(self):
        user = registrar_con_google()
        self.pedir(CORREO_GOOGLE)
        enlace = self.enlace()
        manipulado = re.sub(r'/[^/]+/$', '/abc-123/', enlace)
        self.assertContains(Client().get(manipulado, follow=True), '<h1>Enlace No Disponible</h1>')
        c = Client()
        formulario, _ = self.abrir_enlace(c, enlace)
        c.post(formulario, {'new_password1': NUEVA, 'new_password2': NUEVA})
        # Un solo uso: al fijar la contraseña cambia el hash y el mismo enlace deja de servir.
        self.assertContains(Client().get(enlace, follow=True), '<h1>Enlace No Disponible</h1>')
        user.refresh_from_db()
        self.assertTrue(user.check_password(NUEVA))

    # 10. Correo no verificado y cuentas sin contraseña que NO deben poder crearla por correo
    def test_10_correo_no_verificado_y_cuentas_no_elegibles_no_reciben_enlace(self):
        r = entrar_con_google(Client(), 'sin-verificar@gmail.com', email_verified=False)
        self.assertRedirects(r, '/login/', fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(email='sin-verificar@gmail.com').exists())
        self.assertRedirects(self.pedir('sin-verificar@gmail.com'), '/cuenta/enviado/', fetch_redirect_response=False)

        def sin_clave(correo, ficha=True, **campos):
            user = User(username=correo, email=correo, **campos)
            user.set_unusable_password()
            user.save()
            if ficha:
                Agricultor.objects.create(user=user, telefono='+56911112222', comuna='Melipilla')

        # Creadas desde el servidor sin contraseña (sin ficha, como «createsuperuser --noinput») o desactivadas.
        sin_clave('staff@example.com', ficha=False, is_staff=True)
        sin_clave('super@example.com', ficha=False, is_staff=True, is_superuser=True)
        sin_clave('sin-ficha@example.com', ficha=False)
        sin_clave('baja@example.com', is_active=False)
        excluidas = ('staff@example.com', 'super@example.com', 'sin-ficha@example.com', 'baja@example.com')
        for correo in excluidas:
            with self.subTest(correo):
                self.assertRedirects(self.pedir(correo), '/cuenta/enviado/', fetch_redirect_response=False)
                self.assertEqual(recuperacion.cuentas_sin_contrasena(correo), [])
        self.assertEqual(len(mail.outbox), 0)

    # 13. Cuenta de Google ascendida a administradora: también puede crear su contraseña
    def test_13_cuenta_google_ascendida_a_administradora_puede_crear_su_contrasena(self):
        user = registrar_con_google()
        call_command('administradores', '--asignar', CORREO_GOOGLE, '--aplicar', stdout=io.StringIO())
        user.refresh_from_db()
        self.assertTrue(user.is_staff and user.is_superuser)
        self.assertFalse(user.has_usable_password())  # el comando no toca contraseñas
        self.crear_contrasena_por_correo()
        self.assertEqual(mail.outbox[0].subject, 'Crea tu contraseña de AgroAsesor')
        c = Client()
        r = c.post('/login/', {'mode': 'login', 'username': CORREO_GOOGLE, 'password': NUEVA})
        self.assertRedirects(r, '/panel-admin/', fetch_redirect_response=False)  # su rol no cambia
        c2 = Client()
        self.assertRedirects(entrar_con_google(c2), '/panel-admin/', fetch_redirect_response=False)
        self.assertEqual(int(c2.session['_auth_user_id']), user.pk)

    # 11. Correo inexistente: misma respuesta que una cuenta Google existente
    def test_11_correo_inexistente_responde_igual_que_una_cuenta_google(self):
        registrar_con_google()
        existente = self.pedir(CORREO_GOOGLE)
        inexistente = self.pedir(DESCONOCIDA)
        self.assertEqual(existente.status_code, inexistente.status_code)
        self.assertEqual(existente['Location'], inexistente['Location'])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [CORREO_GOOGLE])

    # 12. Error SMTP: el mismo aviso para cualquier dirección, sin datos en el log
    @override_settings(MAILERS=SIN_CONEXION)
    def test_12_error_smtp_da_el_mismo_aviso_a_google_tradicional_e_inexistente(self):
        registrar_con_google()
        User.objects.create_user('ana@example.com', email='ana@example.com', password=CLAVE)
        for correo in (CORREO_GOOGLE, 'ana@example.com', DESCONOCIDA):
            with self.subTest(correo), self.assertLogs('core.recuperacion', 'ERROR') as registro:
                r = self.pedir(correo)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, recuperacion.MENSAJE_SIN_CORREO)
            self.assertNotIn(correo, ' '.join(registro.output))
        self.assertEqual(len(mail.outbox), 0)

    def test_cuenta_con_contrasena_no_se_envia_dos_veces(self):
        user = registrar_con_google()
        user.set_password(CLAVE)
        user.save()
        self.pedir(CORREO_GOOGLE)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, 'Restablecer contraseña de AgroAsesor')


class MismoCorreoTests(SimpleTestCase):
    """``mismo_correo`` reproduce la comparación de Django (NFKC + casefold) sin depender de funciones privadas."""

    def test_iguales_sin_distinguir_mayusculas_ni_formas_unicode(self):
        for a, b in (
            ('Nueva@Gmail.com', 'nueva@gmail.com'),
            ('STRASSE@campo.cl', 'straße@campo.cl'),  # casefold: ß → ss
            ('ｎｕｅｖａ@gmail.com', 'nueva@gmail.com'),  # NFKC: letras de ancho completo
            ('jose\u0301@campo.cl', 'jos\u00e9@campo.cl'),  # NFKC: é compuesta y descompuesta
            ('\u212aARINA@campo.cl', 'karina@campo.cl'),  # NFKC: signo Kelvin → K
        ):
            with self.subTest(a=a, b=b):
                self.assertTrue(recuperacion.mismo_correo(a, b))
                self.assertTrue(recuperacion.mismo_correo(b, a))

    def test_distintos_aunque_se_parezcan(self):
        for a, b in (
            ('\u0131sabel@campo.cl', 'isabel@campo.cl'),  # «ı» sin punto (turco) no es «i»
            ('\u0130sabel@campo.cl', 'isabel@campo.cl'),  # «İ» con punto tampoco
            ('nueva@gmai1.com', 'nueva@gmail.com'),
            ('nueva@gmail.com', 'nueva@gmail.co'),
            ('', 'nueva@gmail.com'),
        ):
            with self.subTest(a=a, b=b):
                self.assertFalse(recuperacion.mismo_correo(a, b))

    def test_recuperacion_no_importa_funciones_privadas_de_django(self):
        with open(recuperacion.__file__, encoding='utf-8') as archivo:
            self.assertNotIn('_unicode_ci_compare', archivo.read())
