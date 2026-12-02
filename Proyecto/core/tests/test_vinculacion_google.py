"""Vinculación segura de cuentas Google por ``sub`` (fase B de AUDITORIA_SEGURIDAD_VINCULACION_GOOGLE.md).

Se comprueba que nunca se vincula solo porque coincida el correo o porque la cuenta no tenga contraseña: entra por
``sub``, por un registro nuevo o por la lista cerrada de cuentas Google antiguas (una vez); todo lo demás pide
confirmar con la contraseña o recuperar la cuenta por correo. Google no se contacta (se simula su endpoint de tokens).
"""

import importlib
import unittest
import io
import re
from datetime import date
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings

from core import vinculacion_google
from core.models import (
    AceptacionPoliticas,
    ActividadAgricola,
    Agricultor,
    CalculoAgricola,
    EventoVinculoGoogle,
    IdentidadGoogle,
    Potrero,
    Predio,
    ReclamoGoogleAntiguo,
)
from core.tests.test_google_auth import GOOGLE, id_token

User = get_user_model()
migracion_0028 = importlib.import_module('core.migrations.0028_reconocer_cuentas_google_antiguas')
LOCMEM = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
REMITENTE = 'AgroAsesor <no-responder@agroasesor.example>'
CLAVE = 'Campo-Seguro-2026!'
NUEVA = 'Otra-Clave-Segura-77'
SUB_A = 'google-sub-aaa'
SUB_B = 'google-sub-bbb'
DATOS_AGRICULTOR = {'nombre_completo': 'Camila Rojas', 'telefono': '+56 9 1111 2222', 'comuna': 'Melipilla'}


def volver(client, correo, sub, **token):
    """Inicia el flujo y simula que Google devuelve un código válido para ``correo`` y ``sub``."""
    params = parse_qs(urlparse(client.post('/cuenta/google/')['Location']).query)
    datos = {'id_token': id_token(nonce=params['nonce'][0], email=correo, sub=sub, **token)}
    with mock.patch('core.google_auth.canjear_codigo', return_value=datos):
        return client.get('/cuenta/google/retorno/', {'code': 'codigo-123', 'state': params['state'][0]})


def con_ficha(user, aceptacion=True):
    Agricultor.objects.create(user=user, telefono='+56911112222', comuna='Melipilla')
    if aceptacion:
        AceptacionPoliticas.objects.create(usuario=user, version=AceptacionPoliticas.VERSION_ACTUAL)
    return user


def cuenta_tradicional(correo, password=CLAVE, username=None, **campos):
    return con_ficha(User.objects.create_user(username or correo, email=correo, password=password, **campos))


def cuenta_google_antigua(correo, **campos):
    """Como las creaba ``google_completar`` antes de guardar el ``sub``: sin contraseña, con ficha y aceptación."""
    user = User(username=correo, email=correo, **campos)
    user.set_unusable_password()
    user.save()
    return con_ficha(user)


def crear_lista():
    """Ejecuta la migración 0028 (lista cerrada) sobre los datos actuales."""
    migracion_0028.crear_lista(apps, None)


def datos_agricolas(user):
    predio = Predio.objects.create(propietario=user, nombre='Fundo Uno', ubicacion='Melipilla', superficie_ha='12.5')
    potrero = Potrero.objects.create(predio=predio, nombre='Norte', superficie_ha='3.2', perimetro=[])
    ActividadAgricola.objects.create(
        usuario=user, potrero=potrero, nombre='Riego', tipo='riego', fecha_programada=date(2026, 12, 1)
    )
    CalculoAgricola.objects.create(
        usuario=user, potrero=potrero, operacion='dose', entrada={'crop': 'Trigo'}, resultado={}
    )


def recuento(user):
    return {
        'ficha': Agricultor.objects.filter(user=user).count(),
        'aceptaciones': AceptacionPoliticas.objects.filter(usuario=user).count(),
        'predios': Predio.todos.filter(propietario=user).count(),
        'potreros': Potrero.objects.filter(predio__propietario=user).count(),
        'actividades': ActividadAgricola.objects.filter(usuario=user).count(),
        'calculos': CalculoAgricola.objects.filter(usuario=user).count(),
    }


def eventos(tipo, **filtros):
    return EventoVinculoGoogle.objects.filter(tipo=tipo, **filtros)


@override_settings(MAILERS=LOCMEM, DEFAULT_FROM_EMAIL=REMITENTE, **GOOGLE)
class VinculacionGoogleTests(TestCase):
    def sesion(self, client):
        return int(client.session['_auth_user_id']) if '_auth_user_id' in client.session else None

    def confirmar(self, client, password):
        return client.post('/cuenta/google/vincular/', {'password': password})

    # 1. Google nuevo
    def test_google_nuevo_crea_cuenta_e_identidad_juntas(self):
        c = Client()
        self.assertRedirects(volver(c, 'nueva@gmail.com', SUB_A), '/cuenta/google/completar/', fetch_redirect_response=False)
        self.assertFalse(IdentidadGoogle.objects.exists())  # nada se crea hasta completar el registro
        r = c.post('/cuenta/google/completar/', {**DATOS_AGRICULTOR, 'acepta_politicas': 'on'})
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        user = User.objects.get(email='nueva@gmail.com')
        identidad = IdentidadGoogle.objects.get(usuario=user)
        self.assertEqual((identidad.sub, identidad.metodo), (SUB_A, 'registro'))
        self.assertTrue(eventos('vinculada', usuario=user, detalle='registro', sub=SUB_A).exists())
        self.assertEqual(recuento(user)['ficha'], 1)
        self.assertEqual(recuento(user)['aceptaciones'], 1)

    # 2. Google antiguo elegible
    def test_google_antiguo_elegible_se_vincula_por_la_lista_una_sola_vez(self):
        user = cuenta_google_antigua('antigua@gmail.com')
        crear_lista()
        self.assertEqual(ReclamoGoogleAntiguo.objects.filter(usuario=user, usado_en__isnull=True).count(), 1)
        c = Client()
        self.assertRedirects(volver(c, 'Antigua@Gmail.com', SUB_A), '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c), user.pk)
        reclamo = ReclamoGoogleAntiguo.objects.get(usuario=user)
        self.assertIsNotNone(reclamo.usado_en)  # queda marcado (auditable), no se borra
        self.assertEqual(reclamo.usado_sub, SUB_A)
        self.assertEqual(IdentidadGoogle.objects.get(usuario=user).metodo, 'legado')
        self.assertTrue(eventos('vinculada', usuario=user, detalle='legado').exists())
        self.assertFalse(user.__class__.objects.get(pk=user.pk).has_usable_password())  # la cuenta no cambia

    # 3. Google ya vinculado
    def test_google_ya_vinculado_entra_por_sub_aunque_cambie_el_correo(self):
        user = cuenta_tradicional('ana@example.com')
        IdentidadGoogle.objects.create(usuario=user, sub=SUB_A, correo='ana@example.com', metodo='clave')
        otra = cuenta_tradicional('nuevo-correo@gmail.com')  # otra cuenta tiene el correo nuevo de Google
        c = Client()
        self.assertRedirects(volver(c, 'nuevo-correo@gmail.com', SUB_A), '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c), user.pk)  # el sub manda, nunca el correo
        self.assertNotEqual(self.sesion(c), otra.pk)
        user.refresh_from_db()
        self.assertEqual(user.email, 'ana@example.com')  # el correo de la cuenta no se toca
        self.assertEqual(IdentidadGoogle.objects.get(usuario=user).correo, 'nuevo-correo@gmail.com')
        self.assertEqual(IdentidadGoogle.objects.count(), 1)

    # 4. Correo duplicado
    def test_correo_duplicado_nunca_elige_solo_y_vincula_la_de_la_contrasena(self):
        primera = cuenta_tradicional('dup@example.com', password='Primera-Clave-11', username='dup-1')
        segunda = cuenta_tradicional('dup@example.com', password='Segunda-Clave-22', username='dup-2')
        c = Client()
        self.assertRedirects(volver(c, 'dup@example.com', SUB_A), '/cuenta/google/vincular/', fetch_redirect_response=False)
        self.assertIsNone(self.sesion(c))
        self.assertTrue(eventos('confirmacion_pedida', detalle='duplicado', sub=SUB_A).exists())
        self.assertContains(c.get('/cuenta/google/vincular/'), 'Hay más de una cuenta con este correo')
        r = self.confirmar(c, 'Segunda-Clave-22')
        self.assertRedirects(r, '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c), segunda.pk)
        self.assertEqual(IdentidadGoogle.objects.get(sub=SUB_A).usuario, segunda)
        self.assertFalse(IdentidadGoogle.objects.filter(usuario=primera).exists())

    def test_correo_duplicado_queda_fuera_de_la_lista_de_cuentas_antiguas(self):
        cuenta_google_antigua('dup@gmail.com')
        cuenta_tradicional('DUP@gmail.com', username='dup-tradicional')
        crear_lista()
        self.assertFalse(ReclamoGoogleAntiguo.objects.exists())

    # 5. Cuenta tradicional (incluido el pre-secuestro)
    def test_cuenta_tradicional_confirma_con_su_contrasena_y_despues_entra_directo(self):
        user = cuenta_tradicional('ana@example.com')
        c = Client()
        self.assertRedirects(volver(c, 'ana@example.com', SUB_A), '/cuenta/google/vincular/', fetch_redirect_response=False)
        self.assertIsNone(self.sesion(c))
        pagina = c.get('/cuenta/google/vincular/')
        self.assertContains(pagina, 'Confirma que esta Cuenta es Tuya')
        self.assertContains(pagina, 'name="password"')
        self.assertContains(pagina, 'No creé esta cuenta o no recuerdo la contraseña')
        self.assertRedirects(self.confirmar(c, CLAVE), '/', fetch_redirect_response=False)
        self.assertEqual(IdentidadGoogle.objects.get(usuario=user).metodo, 'clave')
        self.assertTrue(eventos('vinculada', usuario=user, detalle='clave').exists())
        c2 = Client()
        self.assertRedirects(volver(c2, 'ana@example.com', SUB_A), '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c2), user.pk)
        self.assertTrue(User.objects.get(pk=user.pk).check_password(CLAVE))  # el acceso tradicional sigue igual

    def test_pre_secuestro_la_victima_recupera_la_cuenta_y_el_atacante_pierde_el_acceso(self):
        cuenta_tradicional('victima@gmail.com', password='Clave-Del-Atacante-9')
        atacante = Client()
        atacante.post('/login/', {'mode': 'login', 'username': 'victima@gmail.com', 'password': 'Clave-Del-Atacante-9'})
        self.assertIsNotNone(self.sesion(atacante))
        victima = Client()
        volver(victima, 'victima@gmail.com', SUB_A)
        self.assertIsNone(self.sesion(victima))  # antes entraba directo a la cuenta del atacante
        self.assertFalse(IdentidadGoogle.objects.exists())
        # «No creé esta cuenta»: recupera por correo (el enlace llega solo a su buzón).
        victima.post('/cuenta/recuperar/', {'email': 'victima@gmail.com'})
        enlace = re.search(r'https?://[^/\s]+(/cuenta/restablecer/\S+)', mail.outbox[0].body).group(1)
        formulario = victima.get(enlace)['Location']
        victima.post(formulario, {'new_password1': NUEVA, 'new_password2': NUEVA})
        self.assertRedirects(atacante.get('/'), '/login/?next=/', fetch_redirect_response=False)  # sesión cerrada
        r = Client().post('/login/', {'mode': 'login', 'username': 'victima@gmail.com', 'password': 'Clave-Del-Atacante-9'})
        self.assertEqual(r.status_code, 200)  # la contraseña del atacante ya no sirve
        volver(victima, 'victima@gmail.com', SUB_A)
        self.assertRedirects(self.confirmar(victima, NUEVA), '/', fetch_redirect_response=False)
        self.assertTrue(IdentidadGoogle.objects.filter(sub=SUB_A).exists())

    # 6. Contraseña incorrecta
    @override_settings(LIMITE_LOGIN_CUENTA=(3, 900))
    def test_contrasena_incorrecta_no_vincula_queda_registrada_y_cuenta_para_el_limite(self):
        user = cuenta_tradicional('ana@example.com')
        c = Client()
        volver(c, 'ana@example.com', SUB_A)
        r = self.confirmar(c, 'no-es-la-clave')
        self.assertContains(r, 'La contraseña no es correcta.')
        self.assertIsNone(self.sesion(c))
        self.assertFalse(IdentidadGoogle.objects.exists())
        self.assertTrue(eventos('clave_rechazada', sub=SUB_A).exists())
        for _ in range(3):
            r = self.confirmar(c, 'no-es-la-clave')
        self.assertEqual(r.status_code, 429)
        r = self.confirmar(c, CLAVE)  # bloqueado: ni la contraseña correcta vincula durante la espera
        self.assertEqual(r.status_code, 429)
        self.assertFalse(IdentidadGoogle.objects.filter(usuario=user).exists())

    # 7. Cuenta desactivada
    def test_cuenta_desactivada_no_entra_por_ninguna_via(self):
        vinculada = cuenta_tradicional('baja@example.com', is_active=False)
        IdentidadGoogle.objects.create(usuario=vinculada, sub=SUB_A, correo='baja@example.com', metodo='clave')
        cuenta_tradicional('baja2@example.com', is_active=False)
        antigua = cuenta_google_antigua('baja3@gmail.com', is_active=False)
        crear_lista()
        self.assertFalse(ReclamoGoogleAntiguo.objects.filter(usuario=antigua).exists())
        for correo, sub in (('baja@example.com', SUB_A), ('baja2@example.com', SUB_B), ('baja3@gmail.com', 'sub-c')):
            with self.subTest(correo):
                c = Client()
                r = volver(c, correo, sub)
                self.assertRedirects(r, '/login/', fetch_redirect_response=False)
                self.assertIsNone(self.sesion(c))
        self.assertEqual(IdentidadGoogle.objects.count(), 1)

    # 8. Cuenta administradora
    def test_administradora_nunca_se_vincula_sin_confirmacion(self):
        sin_clave = cuenta_google_antigua('admin1@gmail.com', is_staff=True, is_superuser=True)
        con_clave = cuenta_tradicional('admin2@example.com', is_staff=True)
        crear_lista()
        self.assertFalse(ReclamoGoogleAntiguo.objects.filter(usuario=sin_clave).exists())  # excluida de la lista
        c = Client()
        self.assertRedirects(volver(c, 'admin1@gmail.com', SUB_A), '/cuenta/google/vincular/', fetch_redirect_response=False)
        pagina = c.get('/cuenta/google/vincular/')
        self.assertContains(pagina, 'Crear una contraseña por correo')
        self.assertNotContains(pagina, 'name="password"')
        self.assertEqual(self.confirmar(c, 'lo-que-sea').status_code, 200)  # sin formulario no se procesa nada
        self.assertFalse(IdentidadGoogle.objects.exists())
        c2 = Client()
        volver(c2, 'admin2@example.com', SUB_B)
        self.assertRedirects(self.confirmar(c2, CLAVE), '/panel-admin/', fetch_redirect_response=False)  # rol intacto
        self.assertEqual(IdentidadGoogle.objects.get(usuario=con_clave).metodo, 'clave')

    def test_cuenta_antigua_ascendida_despues_de_la_lista_no_reclama_sola(self):
        user = cuenta_google_antigua('antigua@gmail.com')
        crear_lista()
        User.objects.filter(pk=user.pk).update(is_staff=True, is_superuser=True)
        c = Client()
        self.assertRedirects(volver(c, 'antigua@gmail.com', SUB_A), '/cuenta/google/vincular/', fetch_redirect_response=False)
        self.assertTrue(eventos('confirmacion_pedida', usuario=user, detalle='privilegiada').exists())
        self.assertIsNone(ReclamoGoogleAntiguo.objects.get(usuario=user).usado_en)

    # 9. Reclamación duplicada
    def test_el_reclamo_se_usa_una_sola_vez(self):
        user = cuenta_google_antigua('antigua@gmail.com')
        crear_lista()
        volver(Client(), 'antigua@gmail.com', SUB_A)
        self.assertEqual(IdentidadGoogle.objects.get(usuario=user).sub, SUB_A)
        intruso = Client()  # otra cuenta de Google con el mismo correo (p. ej. dirección reciclada)
        self.assertRedirects(volver(intruso, 'antigua@gmail.com', SUB_B), '/cuenta/google/vincular/', fetch_redirect_response=False)
        self.assertIsNone(self.sesion(intruso))
        pagina = intruso.get('/cuenta/google/vincular/')
        self.assertContains(pagina, 'ya está vinculada a otra cuenta de Google')
        self.assertNotContains(pagina, 'name="password"')
        self.assertIsNone(vinculacion_google.reclamar(user, SUB_B, 'antigua@gmail.com'))  # ni llamándolo directo
        self.assertEqual(ReclamoGoogleAntiguo.objects.get(usuario=user).usado_sub, SUB_A)
        self.assertFalse(IdentidadGoogle.objects.filter(sub=SUB_B).exists())
        c = Client()
        self.assertRedirects(volver(c, 'antigua@gmail.com', SUB_A), '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c), user.pk)

    # 10. Cambio de correo
    def test_cambio_de_correo_anula_el_reclamo(self):
        user = cuenta_google_antigua('antigua@gmail.com')
        crear_lista()
        User.objects.filter(pk=user.pk).update(email='corregido@gmail.com')  # p. ej. desde Django Admin
        for correo in ('antigua@gmail.com', 'corregido@gmail.com'):
            with self.subTest(correo):
                c = Client()
                r = volver(c, correo, SUB_A)
                self.assertRedirects(r, '/cuenta/google/vincular/', fetch_redirect_response=False)
                self.assertIsNone(self.sesion(c))
        self.assertIsNone(ReclamoGoogleAntiguo.objects.get(usuario=user).usado_en)
        self.assertFalse(IdentidadGoogle.objects.exists())

    def test_cuenta_sin_contrasena_fuera_de_la_lista_pide_crear_contrasena(self):
        user = cuenta_google_antigua('nueva-sin-lista@gmail.com')  # creada después de la migración: no está en la lista
        c = Client()
        self.assertRedirects(volver(c, 'nueva-sin-lista@gmail.com', SUB_A), '/cuenta/google/vincular/', fetch_redirect_response=False)
        self.assertTrue(eventos('confirmacion_pedida', usuario=user, detalle='sin_reclamo').exists())
        self.assertContains(c.get('/cuenta/google/vincular/'), 'Crear una contraseña por correo')

    # 11. Reutilización de un sub
    def test_un_sub_no_se_puede_reutilizar(self):
        a = cuenta_tradicional('a@example.com')
        b = cuenta_tradicional('b@example.com')
        IdentidadGoogle.objects.create(usuario=a, sub=SUB_A, correo='a@example.com', metodo='clave')
        with self.assertRaises(IntegrityError), transaction.atomic():
            IdentidadGoogle.objects.create(usuario=b, sub=SUB_A, correo='b@example.com', metodo='clave')
        with self.assertRaises(IntegrityError), transaction.atomic():
            IdentidadGoogle.objects.create(usuario=a, sub=SUB_B, correo='a@example.com', metodo='clave')
        c = Client()
        self.assertRedirects(volver(c, 'b@example.com', SUB_A), '/', fetch_redirect_response=False)
        self.assertEqual(self.sesion(c), a.pk)  # entra a la cuenta del sub, nunca a la del correo

    def test_registro_con_un_sub_vinculado_mientras_tanto_no_duplica(self):
        c = Client()
        volver(c, 'nueva@gmail.com', SUB_A)
        otra = cuenta_tradicional('otra@example.com')
        IdentidadGoogle.objects.create(usuario=otra, sub=SUB_A, correo='otra@example.com', metodo='clave')
        r = c.post('/cuenta/google/completar/', {**DATOS_AGRICULTOR, 'acepta_politicas': 'on'})
        self.assertContains(r, 'Este correo electrónico ya está registrado')
        self.assertFalse(User.objects.filter(email='nueva@gmail.com').exists())  # toda la transacción se deshace
        self.assertIsNone(self.sesion(c))

    def test_confirmar_una_cuenta_ya_vinculada_a_otro_sub_no_la_cambia(self):
        user = cuenta_tradicional('ana@example.com')
        IdentidadGoogle.objects.create(usuario=user, sub=SUB_A, correo='ana@example.com', metodo='clave')
        c = Client()
        volver(c, 'ana@example.com', SUB_B)
        self.assertEqual(self.confirmar(c, CLAVE).status_code, 200)  # sin formulario (otra_identidad)
        self.assertEqual(IdentidadGoogle.objects.get(usuario=user).sub, SUB_A)
        self.assertIsNone(self.sesion(c))

    # 12. Preservación de los datos agrícolas
    def test_vincular_no_mueve_ni_pierde_datos_agricolas(self):
        tradicional = cuenta_tradicional('ana@example.com')
        antigua = cuenta_google_antigua('antigua@gmail.com')
        for user in (tradicional, antigua):
            datos_agricolas(user)
        antes = {u.pk: recuento(u) for u in (tradicional, antigua)}
        crear_lista()
        c = Client()
        volver(c, 'ana@example.com', SUB_A)
        self.confirmar(c, CLAVE)
        volver(Client(), 'antigua@gmail.com', SUB_B)
        self.assertEqual(IdentidadGoogle.objects.count(), 2)
        for user in (tradicional, antigua):
            self.assertEqual(recuento(user), antes[user.pk], user.email)
        self.assertEqual(User.objects.count(), 2)  # ninguna cuenta nueva ni fusionada

    # Auditoría
    def test_los_eventos_no_guardan_correos(self):
        cuenta_tradicional('ana@example.com')
        c = Client()
        volver(c, 'ana@example.com', SUB_A)
        self.confirmar(c, 'mala')
        self.confirmar(c, CLAVE)
        self.assertEqual(
            set(EventoVinculoGoogle.objects.values_list('tipo', flat=True)),
            {'confirmacion_pedida', 'clave_rechazada', 'vinculada'},
        )
        for detalle, sub in EventoVinculoGoogle.objects.values_list('detalle', 'sub'):
            self.assertNotIn('@', detalle + sub)

    def test_confirmacion_sin_venir_de_google_vuelve_al_login(self):
        self.assertRedirects(self.client.get('/cuenta/google/vincular/'), '/login/', fetch_redirect_response=False)
        self.assertRedirects(self.confirmar(self.client, CLAVE), '/login/', fetch_redirect_response=False)


class ListaCuentasAntiguasTests(TestCase):
    """Criterios de la migración 0028 y el comando de revisión (que nunca escribe)."""

    def test_criterios_de_la_lista(self):
        elegible = cuenta_google_antigua('ok@gmail.com')
        cuenta_tradicional('trad@example.com')
        sin_aceptacion = User(username='sa@gmail.com', email='sa@gmail.com')
        sin_aceptacion.set_unusable_password()
        sin_aceptacion.save()
        con_ficha(sin_aceptacion, aceptacion=False)
        sin_ficha = User(username='sf@gmail.com', email='sf@gmail.com')
        sin_ficha.set_unusable_password()
        sin_ficha.save()
        anterior = cuenta_google_antigua('vieja@gmail.com')
        User.objects.filter(pk=anterior.pk).update(date_joined=migracion_0028.INICIO_REGISTRO_GOOGLE.replace(year=2025))
        elegibles, excluidas = migracion_0028.clasificar(apps)
        self.assertEqual([u.pk for u in elegibles], [elegible.pk])
        self.assertEqual(
            dict(excluidas),
            {'tiene_contrasena': 1, 'sin_aceptacion': 1, 'sin_ficha': 1, 'anterior_a_google': 1},
        )
        crear_lista()
        crear_lista()  # repetirla no duplica
        self.assertEqual(list(ReclamoGoogleAntiguo.objects.values_list('usuario_id', flat=True)), [elegible.pk])

    def test_comando_de_revision_solo_cuenta_y_no_muestra_correos(self):
        cuenta_google_antigua('ok@gmail.com')
        cuenta_tradicional('trad@example.com')
        salida = io.StringIO()
        call_command('cuentas_google_antiguas', stdout=salida)
        texto = salida.getvalue()
        self.assertIn('Entrarían en la lista: 1', texto)
        self.assertIn('fuera de la lista:    1  tiene contraseña', texto)
        self.assertNotIn('@', texto)
        self.assertFalse(ReclamoGoogleAntiguo.objects.exists())  # no escribe nada


@unittest.skipIf(
    connection.vendor == 'sqlite',
    'Ida y vuelta de migraciones: en SQLite choca con las claves foráneas al correr junto al resto; se prueba en PostgreSQL, '
    'igual que test_migraciones.',
)
class Migraciones0027y0028Tests(TransactionTestCase):
    """Ida y vuelta 0026 → 0028 → 0026 conservando cuentas, fichas y datos agrícolas."""

    ANTES = [('core', '0026_plaguicidas_y_variedades_sag')]
    DESPUES = [('core', '0028_reconocer_cuentas_google_antiguas')]

    def tearDown(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        super().tearDown()

    def migrar(self, destino):
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        ejecutor.migrate(destino)
        return ejecutor.loader.project_state(destino).apps

    def contar(self, historicas):
        modelos = ('Agricultor', 'AceptacionPoliticas', 'Predio', 'Potrero', 'ActividadAgricola', 'CalculoAgricola')
        datos = {m: historicas.get_model('core', m).objects.count() for m in modelos}
        datos['usuarios'] = historicas.get_model('auth', 'User').objects.count()
        datos['claves'] = sorted(historicas.get_model('auth', 'User').objects.values_list('password', flat=True))
        return datos

    def test_ida_y_vuelta_conserva_todo_y_solo_agrega_la_lista(self):
        h = self.migrar(self.ANTES)
        Usuario = h.get_model('auth', 'User')
        Agricultor_h, Aceptacion_h = h.get_model('core', 'Agricultor'), h.get_model('core', 'AceptacionPoliticas')
        Predio_h, Potrero_h = h.get_model('core', 'Predio'), h.get_model('core', 'Potrero')
        Actividad_h, Calculo_h = h.get_model('core', 'ActividadAgricola'), h.get_model('core', 'CalculoAgricola')
        cuentas = {
            'google': Usuario.objects.create(username='g@gmail.com', email='g@gmail.com', password='!sinclave'),
            'tradicional': Usuario.objects.create(username='t@example.com', email='t@example.com', password=make_password(CLAVE)),
            'admin': Usuario.objects.create(username='a@gmail.com', email='a@gmail.com', password='!sinclave2', is_staff=True),
        }
        for u in cuentas.values():
            Agricultor_h.objects.create(user_id=u.pk, telefono='+56911112222', comuna='Melipilla')
            Aceptacion_h.objects.create(usuario_id=u.pk, version='1.0')
            predio = Predio_h.objects.create(propietario_id=u.pk, nombre='Fundo', ubicacion='Melipilla', superficie_ha='5')
            potrero = Potrero_h.objects.create(predio_id=predio.pk, nombre='Norte', superficie_ha='1', perimetro=[])
            Actividad_h.objects.create(usuario_id=u.pk, potrero_id=potrero.pk, nombre='Riego', tipo='riego',
                                       fecha_programada=date(2026, 12, 1))
            Calculo_h.objects.create(usuario_id=u.pk, potrero_id=potrero.pk, operacion='dose', entrada={}, resultado={})
        antes = self.contar(h)

        h = self.migrar(self.DESPUES)
        self.assertEqual(self.contar(h), antes)
        reclamos = h.get_model('core', 'ReclamoGoogleAntiguo').objects
        self.assertEqual(list(reclamos.values_list('usuario_id', flat=True)), [cuentas['google'].pk])
        self.assertEqual(h.get_model('core', 'IdentidadGoogle').objects.count(), 0)

        h = self.migrar(self.ANTES)
        self.assertEqual(self.contar(h), antes)
        tablas = set(connection.introspection.table_names())
        self.assertFalse({'core_identidadgoogle', 'core_reclamogoogleantiguo', 'core_eventovinculogoogle'} & tablas)
