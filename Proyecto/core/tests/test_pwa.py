"""La página ya no es instalable: sin manifest, sin pwa.js y un service worker que solo limpia el antiguo."""

from django.test import TestCase


class SinPWATests(TestCase):
    def test_las_paginas_no_cargan_pwa(self):
        html = self.client.get('/login/').content.decode()
        self.assertNotIn('pwa.js', html)
        self.assertNotIn('rel="manifest"', html)
        self.assertIn('favicon-32.png', html)

    def test_manifest_y_sin_conexion_ya_no_existen(self):
        self.assertEqual(self.client.get('/manifest.json').status_code, 404)
        self.assertEqual(self.client.get('/sin-conexion/').status_code, 404)

    def test_service_worker_antiguo_se_borra_solo(self):
        respuesta = self.client.get('/service-worker.js')
        self.assertEqual(respuesta.status_code, 200)
        cuerpo = respuesta.content.decode()
        self.assertIn('unregister()', cuerpo)
        self.assertIn('caches.delete', cuerpo)
        self.assertNotIn('fetch', cuerpo)
