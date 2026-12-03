"""Mis predios: cada mensaje e indicador lleva a una acción o pantalla real (con el predio elegido)."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.models import ActividadAgricola, Cultivo, Potrero, Predio
from core.views import farm_payload

User = get_user_model()


class PrediosAccionesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ana', email='ana@example.com', password='Campo-Seguro-2026!')
        palto = Cultivo.objects.create(nombre='Palto')
        self.uno = Predio.objects.create(propietario=self.user, nombre='Uno', ubicacion='X', superficie_ha=10)
        self.dos = Predio.objects.create(propietario=self.user, nombre='Dos', ubicacion='Y', superficie_ha=5)
        self.vacio = Predio.objects.create(propietario=self.user, nombre='Vacío', ubicacion='Z', superficie_ha=3)
        self.p1 = Potrero.objects.create(predio=self.uno, nombre='Norte', superficie_ha=3, perimetro=[], cultivo=palto)
        self.p2 = Potrero.objects.create(predio=self.dos, nombre='Sur', superficie_ha=2, perimetro=[], cultivo=palto)
        manana = timezone.localdate() + timedelta(days=1)
        for plot, nombre in ((self.p1, 'Riego uno'), (self.p2, 'Riego dos')):
            ActividadAgricola.objects.create(
                usuario=self.user, potrero=plot, nombre=nombre, tipo=ActividadAgricola.Tipo.RIEGO, fecha_programada=manana
            )
        self.client.force_login(self.user)

    def farm(self, predio):
        return next(item for item in farm_payload(self.user)['predios'] if item['id'] == str(predio.pk))

    def test_labores_pendientes_lleva_a_actividades_filtradas_por_predio(self):
        self.assertEqual(self.farm(self.uno)['tasksUrl'], f'/actividades/?predio={self.uno.pk}&estado=pendiente')
        # Sin labores pendientes igual se puede consultar todo lo del predio.
        self.assertEqual(self.farm(self.vacio)['tasksUrl'], f'/actividades/?predio={self.vacio.pk}')

    def test_actividades_filtra_por_predio(self):
        response = self.client.get(f'/actividades/?predio={self.uno.pk}')
        self.assertEqual([a.nombre for a in response.context['activities']], ['Riego uno'])
        self.assertEqual(response.context['activity_filters']['predio'], str(self.uno.pk))
        self.assertRegex(response.content.decode(), rf'<option value="{self.uno.pk}"\s+selected>Uno</option>')

    def test_predio_sin_potreros_ofrece_agregar_uno(self):
        paso = self.farm(self.vacio)['nextStep']
        self.assertEqual(paso['title'], 'Este predio aún no tiene potreros')
        self.assertEqual(paso['url'], f'/predios/{self.vacio.pk}/potreros/nuevo/')

    def test_predio_sin_planificacion_lo_dice_y_lleva_al_formulario_con_volver(self):
        paso = self.farm(self.uno)['nextStep']
        self.assertEqual(paso['title'], 'Este predio aún no tiene una planificación agrícola')
        self.assertEqual(paso['cta'], 'Completar planificación')
        self.assertIn(f'/predios/{self.uno.pk}/potreros/{self.p1.pk}/temporadas/', paso['url'])
        self.assertTrue(paso['url'].endswith('volver=predios'))
        tarjeta = self.client.get('/predios/').content.decode()
        self.assertIn('Este predio aún no tiene una planificación agrícola', tarjeta)

    def test_todos_los_enlaces_de_la_pagina_responden(self):
        farm = self.farm(self.uno)
        for url in (farm['tasksUrl'], farm['nextStep']['url'], farm['detailUrl'], f'/predios/?predio={self.uno.pk}'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_la_ayuda_tiene_acceso_directo_al_registro(self):
        html = self.client.get('/predios/').content.decode()
        self.assertIn('href="/predios/nuevo/"><i data-lucide="plus" aria-hidden="true"></i>Registrar predio</a>', html)
