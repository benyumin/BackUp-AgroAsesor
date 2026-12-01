"""Robustez de las vistas ante parámetros manipulados, JSON inválido y cambios de estado sin los datos exigidos."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import ActividadAgricola, Potrero, Predio

User = get_user_model()


class RobustezVistasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('robusta', email='robusta@example.com', password='Clave-segura-123')
        cls.predio = Predio.objects.create(
            propietario=cls.user, nombre='Fundo Robusto', ubicacion='Melipilla', superficie_ha=Decimal('10')
        )
        cls.potrero = Potrero.objects.create(predio=cls.predio, nombre='Lote R', superficie_ha=Decimal('2'))

    def setUp(self):
        self.client.force_login(self.user)

    def test_parametros_manipulados_no_dan_500(self):
        urls = [
            '/predios/?predio=abc',
            '/predios/?predio=%C2%B2',
            '/predios/?potrero=%C2%B2',
            f'/predios/{self.predio.pk}/?potrero=abc',
            '/actividades/?mes=0001-01',
            '/actividades/?mes=9999-12',
            '/actividades/?potrero=%C2%B2',
            '/calendario/?crop=%C2%B2',
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertLess(self.client.get(url).status_code, 500)

    def test_json_invalido_da_400(self):
        respuesta = self.client.post('/calculos/ejecutar/', data=b'\xff', content_type='application/json')
        self.assertEqual(respuesta.status_code, 400)

    def test_cambio_a_completada_exige_datos_fitosanitarios(self):
        actividad = ActividadAgricola.objects.create(
            usuario=self.user, potrero=self.potrero, nombre='Aplicación', tipo='control_fitosanitario',
            fecha_programada=date(2026, 1, 10),
        )
        respuesta = self.client.post(f'/actividades/{actividad.pk}/estado/', {'estado': 'completada'})
        self.assertEqual(respuesta.status_code, 302)
        actividad.refresh_from_db()
        self.assertEqual(actividad.estado, 'pendiente')
        self.assertIsNone(actividad.fecha_realizada)
