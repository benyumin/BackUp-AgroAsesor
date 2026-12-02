import time

from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse

from core.models import Insumo, PredioHistorial, TipoInsumo


class InsumoSinTipoTests(TestCase):
    def test_clean_sin_tipo_verificado_lanza_validation_error(self):
        insumo = Insumo(nombre='Sin tipo', estado_verificacion='verified')
        with self.assertRaises(ValidationError):
            insumo.clean()

    def test_es_fitosanitario_sin_tipo_es_falso(self):
        self.assertFalse(Insumo(nombre='Sin tipo').es_fitosanitario)

    def test_es_fitosanitario_con_tipo(self):
        tipo = TipoInsumo.objects.create(nombre='Herbicida')
        self.assertTrue(Insumo(nombre='X', tipo=tipo).es_fitosanitario)


class PredioHistorialAdminTests(TestCase):
    def test_no_se_puede_modificar(self):
        admin_modelo = site._registry[PredioHistorial]
        request = RequestFactory().get('/')
        request.user = get_user_model().objects.create_superuser('adm', 'adm@example.com', 'x')
        self.assertFalse(admin_modelo.has_change_permission(request))
        self.assertFalse(admin_modelo.has_add_permission(request))
        self.assertFalse(admin_modelo.has_delete_permission(request))


class GoogleVincularLimiteTests(TestCase):
    """Los fallos de contraseña al vincular ya cuentan: EmailBackend.authenticate registra el fallo y bloquea."""

    def test_muchos_fallos_quedan_limitados(self):
        correo = 'vinculo@example.com'
        get_user_model().objects.create_user('vinculo', correo, 'ClaveCorrecta-123')
        sesion = self.client.session
        sesion['google_vinculo'] = {'correo': correo, 'sub': 'sub-1', 'motivo': 'correo_existente', 'creado': time.time()}
        sesion.save()
        url = reverse('google_vincular')
        estados = [self.client.post(url, {'password': 'mala'}).status_code for _ in range(10)]
        self.assertEqual(estados[0], 200)
        self.assertEqual(estados[-1], 429)
        # Bloqueado: ni la contraseña correcta entra.
        respuesta = self.client.post(url, {'password': 'ClaveCorrecta-123'})
        self.assertEqual(respuesta.status_code, 429)
        self.assertFalse(respuesta.wsgi_request.user.is_authenticated)
