"""Panel de administración: listas, fichas de detalle, altas, cambios y acciones (archivar, desactivar, eliminar…).

Comprueba que solo el administrador entra, que eliminar de verdad pide ver qué se pierde y escribir el nombre, que
nada se borra con un GET ni sin confirmar, que el rastro de auditoría queda, que lo protegido en el resto de la
plataforma sigue protegido y que las reglas de seguridad de los insumos siguen vigentes.
"""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from core import registros
from core.forms.administracion import ListaTextoField
from core.gestion_admin import (
    TIPOS,
    confirmacion_correcta,
    describir,
    eliminar_cuenta,
    eliminar_potrero,
    eliminar_predio,
    impacto,
    texto_a_escribir,
)
from core.models import (
    EventoVinculoGoogle,
    AceptacionPoliticas,
    ActividadAgricola,
    Agricultor,
    CalculoAgricola,
    Cultivo,
    IdentidadGoogle,
    Insumo,
    Potrero,
    Predio,
    PredioHistorial,
    RegistroListaSAG,
    TemporadaCultivo,
    TipoInsumo,
)
from core.registros import NoSePuedeEliminar
from core.views.admin_comun import orden, volver_seguro

User = get_user_model()
PASSWORD = 'Clave-segura-123'


class PanelBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', 'admin@example.com', PASSWORD, is_staff=True)
        self.ana = User.objects.create_user(
            'ana@example.com', 'ana@example.com', PASSWORD, first_name='Ana', last_name='Pérez'
        )
        Agricultor.objects.create(user=self.ana, telefono='+56912345678', comuna='Melipilla')
        self.beto = User.objects.create_user(
            'beto@example.com', 'beto@example.com', PASSWORD, first_name='Beto', last_name='Soto'
        )
        self.semilla = TipoInsumo.objects.create(nombre='Semilla')
        self.fertilizante = TipoInsumo.objects.create(nombre='Fertilizante')
        self.trigo = Cultivo.objects.create(nombre='Trigo')
        self.predio = Predio.objects.create(
            propietario=self.ana, nombre='Fundo Ana', ubicacion='Camino 1', superficie_ha=Decimal('10')
        )
        self.client.force_login(self.admin)

    def mensajes(self, respuesta):
        return ' '.join(str(m) for m in respuesta.context['messages'])

    def cargar_datos(self, predio=None, nombre='Lote 1'):
        """Un potrero con todo lo que puede tener colgando: temporada, actividad y cálculo guardado."""
        predio = predio or self.predio
        potrero = Potrero.objects.create(predio=predio, nombre=nombre, superficie_ha=Decimal('2'), cultivo=self.trigo)
        temporada = TemporadaCultivo.objects.create(potrero=potrero, cultivo=self.trigo, temporada_agricola='2026-2027')
        actividad = ActividadAgricola.objects.create(
            usuario=predio.propietario,
            potrero=potrero,
            nombre='Riego 1',
            tipo='riego',
            fecha_programada=timezone.localdate() + timedelta(days=2),
        )
        calculo = CalculoAgricola.objects.create(
            usuario=predio.propietario, potrero=potrero, operacion='dose', entrada={}, resultado={}
        )
        return potrero, temporada, actividad, calculo

    def url_accion(self, tipo, accion, *pks, **extra):
        consulta = '&'.join([f'ids={pk}' for pk in pks] + [f'accion={accion}'] + [f'{k}={v}' for k, v in extra.items()])
        return f"{reverse('admin_accion', args=[tipo])}?{consulta}"

    def post_accion(self, tipo, accion, pks, confirmado=True, follow=True, **extra):
        """Lo que envía el formulario de confirmación (o el botón de un clic de «Restaurar»)."""
        datos = {'ids': [str(pk) for pk in pks], 'accion': accion}
        if confirmado:
            datos['confirmado'] = '1'
        datos.update(extra)
        return self.client.post(reverse('admin_accion', args=[tipo]), datos, follow=follow)


# ------------------------------------------------------------------ acceso


class AccesoTests(PanelBase):
    def pantallas(self):
        insumo = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        potrero, *_ = self.cargar_datos()
        return [
            reverse('admin_panel'),
            reverse('admin_usuarios'),
            reverse('admin_usuario_ficha', args=[self.ana.pk]),
            reverse('admin_usuario_editar', args=[self.ana.pk]),
            reverse('admin_predios'),
            reverse('admin_predio_nuevo'),
            reverse('admin_predio_ficha', args=[self.predio.pk]),
            reverse('admin_predio_editar', args=[self.predio.pk]),
            reverse('admin_potreros'),
            reverse('admin_potrero_nuevo'),
            reverse('admin_potrero_ficha', args=[potrero.pk]),
            reverse('admin_potrero_editar', args=[potrero.pk]),
            reverse('admin_semillas'),
            reverse('admin_semilla_nueva'),
            reverse('admin_insumos'),
            reverse('admin_insumo_nuevo'),
            reverse('admin_insumo_ficha', args=[insumo.pk]),
            reverse('admin_insumo_editar', args=[insumo.pk]),
            self.url_accion('usuarios', 'eliminar', self.ana.pk),
            self.url_accion('predios', 'eliminar', self.predio.pk),
            self.url_accion('potreros', 'eliminar', potrero.pk),
            self.url_accion('insumos', 'retirar', insumo.pk),
        ]

    def test_el_administrador_ve_todas_las_pantallas(self):
        for url in self.pantallas():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_un_agricultor_recibe_403_en_todo_y_no_se_cambia_nada(self):
        urls = self.pantallas()
        self.client.force_login(self.ana)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        for tipo, pks in (('predios', [self.predio.pk]), ('usuarios', [self.beto.pk])):
            respuesta = self.client.post(
                reverse('admin_accion', args=[tipo]),
                {'ids': [str(pk) for pk in pks], 'accion': 'eliminar', 'confirmado': '1', 'confirmacion': 'x'},
            )
            self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.beto.pk).exists())

    def test_sin_sesion_va_al_login(self):
        urls = self.pantallas()
        self.client.logout()
        for url in urls:
            with self.subTest(url=url):
                respuesta = self.client.get(url)
                self.assertEqual(respuesta.status_code, 302)
                self.assertIn('/login/', respuesta['Location'])

    def test_un_get_nunca_cambia_nada(self):
        potrero, *_ = self.cargar_datos()
        for tipo, pk in (('predios', self.predio.pk), ('potreros', potrero.pk), ('usuarios', self.ana.pk)):
            respuesta = self.client.get(
                self.url_accion(tipo, 'eliminar', pk, confirmado=1, confirmacion='Fundo Ana')
            )
            self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.ana.pk).exists())

    def test_la_barra_trae_todas_las_pestanas(self):
        respuesta = self.client.get(reverse('admin_panel'))
        self.assertContains(respuesta, 'class="adm-tabs"')
        for texto in ('Resumen', 'Usuarios', 'Predios', 'Potreros', 'Semillas', 'Insumos'):
            self.assertContains(respuesta, f'>{texto}</a>')


# ----------------------------------------------------------------- resumen


class ResumenTests(PanelBase):
    def hallazgos(self, respuesta):
        return {h['titulo']: h for h in respuesta.context['pendientes']['hallazgos']}

    def test_producto_vigente_vencido_es_error_y_el_retirado_no(self):
        hoy = timezone.localdate()
        Insumo.objects.create(nombre='Vencido', tipo=self.fertilizante, vigencia_hasta=hoy - timedelta(days=3))
        Insumo.objects.create(nombre='Viejo', tipo=self.fertilizante, vigente=False, vigencia_hasta=date(2020, 1, 1))
        respuesta = self.client.get(reverse('admin_panel'))
        vencidos = self.hallazgos(respuesta)['Productos vigentes con la vigencia vencida']
        self.assertEqual((vencidos['nivel'], vencidos['cantidad']), ('error', 1))
        self.assertIn('Vencido', vencidos['ejemplos'][0][0])
        self.assertContains(respuesta, 'Requiere atención', count=0)

    def test_potreros_que_superan_el_predio_y_fechas_invertidas(self):
        potrero = Potrero.objects.create(
            predio=self.predio, nombre='Grande', superficie_ha=self.predio.superficie_ha + 5, cultivo=self.trigo
        )
        TemporadaCultivo.objects.create(
            potrero=potrero, cultivo=self.trigo, fecha_siembra=date(2026, 5, 1), fecha_cosecha=date(2026, 1, 1)
        )
        hallazgos = self.hallazgos(self.client.get(reverse('admin_panel')))
        self.assertEqual(hallazgos['Potreros que suman más que su predio']['cantidad'], 1)
        self.assertEqual(hallazgos['Temporadas con la cosecha antes que la siembra']['cantidad'], 1)

    def test_productos_del_sag_no_cuentan_como_sin_verificar(self):
        manual = Insumo.objects.create(nombre='Manual', tipo=self.fertilizante)
        sag = Insumo.objects.create(nombre='Del SAG', tipo=self.fertilizante)
        RegistroListaSAG.objects.create(
            insumo=sag, clave='x1', nombre_comercial='Del SAG', clasificacion='fertilizante',
            fecha_lista=date(2026, 1, 1), archivo_fuente='lista.xlsx', en_lista_vigente=True,
        )
        hallazgos = self.hallazgos(self.client.get(reverse('admin_panel')))
        sin_fuente = hallazgos['Productos cargados a mano sin fuente verificada']
        self.assertEqual([t for t, _url in sin_fuente['ejemplos']], [manual.nombre])
        sin_dosis = hallazgos['Productos SAG sin dosis en la lista oficial']
        self.assertEqual(sin_dosis['nivel'], 'no_documentado')

    def test_actividad_reciente_y_atajos(self):
        PredioHistorial.objects.create(
            predio=self.predio, usuario=self.ana, accion=PredioHistorial.Accion.CREADO, resumen='Predio creado de prueba.'
        )
        respuesta = self.client.get(reverse('admin_panel'))
        self.assertContains(respuesta, 'Predio creado de prueba.')
        self.assertContains(respuesta, 'Creó un predio')
        self.assertContains(respuesta, reverse('admin_predio_ficha', args=[self.predio.pk]))
        self.assertContains(respuesta, 'Se registró')
        self.assertContains(respuesta, reverse('admin_actividad'))
        for nombre in ('admin_semilla_nueva', 'admin_insumo_nuevo', 'admin_predio_nuevo', 'admin_potrero_nuevo'):
            self.assertContains(respuesta, reverse(nombre))
        self.assertNotContains(respuesta, 'Herramientas técnicas')

    def test_actividad_muestra_cinco_sin_ingresos_y_filtra_por_get(self):
        self.ana.last_login = timezone.now()
        self.ana.save(update_fields=['last_login'])
        for n in range(7):
            PredioHistorial.objects.create(predio=self.predio, usuario=self.ana, accion='updated', resumen=f'Cambio {n}')
        respuesta = self.client.get(reverse('admin_panel'))
        self.assertEqual(len(respuesta.context['actividad']), 5)
        self.assertNotContains(respuesta, 'Ingresó')
        self.assertEqual(
            [c for c, _t in respuesta.context['actividad_categorias']], ['usuarios', 'predios']
        )  # sin potreros ni seguridad: no tienen registros
        usuarios = self.client.get(reverse('admin_panel'), {'actividad': 'usuarios'})
        self.assertEqual({e['categoria'] for e in usuarios.context['actividad']}, {'usuarios'})
        self.assertEqual(self.client.get(reverse('admin_panel'), {'actividad': 'nada'}).context['actividad_tipo'], '')

    def test_registro_con_google_es_un_solo_movimiento_y_cuenta_eliminada_va_a_usuarios(self):
        EventoVinculoGoogle.objects.create(usuario=self.ana, usuario_ref=self.ana.pk, tipo='vinculada')
        eliminar_cuenta(self.beto, self.admin)
        filas = self.client.get(reverse('admin_actividad')).context['filas']
        acciones = [(e['accion'], e['categoria']) for e in filas]
        self.assertIn(('Se registró con Google', 'usuarios'), acciones)
        self.assertIn(('Eliminó una cuenta', 'usuarios'), acciones)
        self.assertNotIn('Vinculó Google', [a for a, _c in acciones])
        self.assertNotIn('Eliminó un predio', [a for a, _c in acciones])

    def test_historial_pagina_filtra_y_busca(self):
        for n in range(30):
            PredioHistorial.objects.create(predio=self.predio, usuario=self.ana, accion='updated', resumen=f'Cambio {n}')
        url = reverse('admin_actividad')
        primera = self.client.get(url)
        self.assertEqual((len(primera.context['filas']), primera.context['paginas']), (25, 2))
        segunda = self.client.get(url, {'pagina': 2})
        self.assertEqual(len(segunda.context['filas']), primera.context['total'] - 25)
        self.assertEqual(self.client.get(url, {'q': 'Cambio 7'}).context['total'], 1)
        self.assertEqual(self.client.get(url, {'tipo': 'predios', 'usuario': self.beto.pk}).context['total'], 0)
        mañana = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertEqual(self.client.get(url, {'desde': mañana}).context['total'], 0)
        filtrada = self.client.get(url, {'tipo': 'predios', 'pagina': 'x'})
        self.assertContains(filtrada, 'tipo=predios&amp;pagina=2')
        self.assertEqual(filtrada.context['pagina'], 1)

    def test_historial_sin_n_mas_1(self):
        for n in range(10):
            PredioHistorial.objects.create(predio=self.predio, usuario=self.ana, accion='updated', resumen=f'Cambio {n}')
        from core import panel_resumen

        with self.assertNumQueries(10):  # 5 conteos + 5 lecturas, sin importar cuántas filas
            panel_resumen.movimientos({}, 1)

    def test_historial_solo_administradores(self):
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(reverse('admin_actividad')).status_code, 403)

    def test_ficha_de_insumo_dice_que_falta_para_verificar_la_dosis(self):
        insumo = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        respuesta = self.client.get(reverse('admin_insumo_ficha', args=[insumo.pk]))
        self.assertContains(respuesta, 'Falta: marcar el estado como Verificado con fuente, el enlace de la fuente')

    def test_comprobar_sistema_guarda_el_resultado_sin_secretos(self):
        from unittest import mock

        with mock.patch('core.panel_resumen._api_flask'), mock.patch('core.panel_resumen._clima', side_effect=OSError):
            respuesta = self.client.post(reverse('admin_comprobar_sistema'), follow=True)
        servicios = {s['nombre']: s for s in respuesta.context['salud']['servicios']}
        self.assertEqual(servicios['Base de datos']['estado'], 'ok')
        self.assertEqual(servicios['Clima (Open-Meteo)']['estado'], 'error')
        self.assertContains(respuesta, 'No responde (OSError)')
        self.assertEqual(self.client.get(reverse('admin_comprobar_sistema')).status_code, 405)


# ------------------------------------------------------------------ listas


class ListasTests(PanelBase):
    def test_se_ordena_por_columna_y_un_orden_invalido_se_ignora(self):
        Predio.objects.create(propietario=self.beto, nombre='Alfa', ubicacion='X', superficie_ha=Decimal('1'))
        Predio.objects.create(propietario=self.beto, nombre='Zeta', ubicacion='X', superficie_ha=Decimal('2'))
        lista = reverse('admin_predios')
        nombres = lambda respuesta: [fila['titulo'] for fila in respuesta.context['filas']]  # noqa: E731
        self.assertEqual(nombres(self.client.get(lista, {'orden': 'nombre'})), ['Alfa', 'Fundo Ana', 'Zeta'])
        self.assertEqual(nombres(self.client.get(lista, {'orden': '-nombre'})), ['Zeta', 'Fundo Ana', 'Alfa'])
        self.assertEqual(nombres(self.client.get(lista, {'orden': '-superficie'})), ['Fundo Ana', 'Zeta', 'Alfa'])
        for malo in ('foo', '-foo', 'nombre;drop', '__class__', '-', ''):
            with self.subTest(orden=malo):
                self.assertEqual(self.client.get(lista, {'orden': malo}).status_code, 200)
        self.assertContains(self.client.get(lista, {'orden': 'nombre'}), 'aria-sort="ascending"')
        self.assertContains(self.client.get(lista, {'orden': '-nombre'}), 'aria-sort="descending"')

    def test_el_orden_sobrevive_a_la_paginacion(self):
        for numero in range(25):
            Insumo.objects.create(nombre=f'Producto {numero:02d}', tipo=self.fertilizante)
        primera = self.client.get(reverse('admin_insumos'), {'orden': '-nombre'})
        self.assertContains(primera, 'Página 1 de 2')
        self.assertContains(primera, 'orden=-nombre&amp;pagina=2')
        self.assertNotContains(primera, 'Producto 00')
        segunda = self.client.get(reverse('admin_insumos'), {'orden': '-nombre', 'pagina': 2})
        self.assertContains(segunda, 'Producto 00')

    def test_filtrar_por_usuario_muestra_la_etiqueta_para_quitar_el_filtro(self):
        Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))
        respuesta = self.client.get(reverse('admin_predios'), {'usuario': self.beto.pk})
        self.assertContains(respuesta, 'Parcela Beto')
        self.assertNotContains(respuesta, 'Fundo Ana')
        self.assertContains(respuesta, 'Predios de Beto Soto')
        self.assertEqual(self.client.get(reverse('admin_predios'), {'usuario': 'abc'}).status_code, 200)
        self.assertContains(self.client.get(reverse('admin_predios'), {'usuario': 'abc'}), 'Fundo Ana')

    def test_las_casillas_solo_estan_en_lo_que_se_puede_gestionar(self):
        respuesta = self.client.get(reverse('admin_usuarios'))
        self.assertContains(respuesta, 'data-adm-lote')
        # ana y beto tienen casilla; el administrador, no.
        self.assertEqual(respuesta.content.decode().count('data-lote-casilla'), 2)
        self.assertContains(respuesta, 'Se gestiona desde el servidor')

    def test_sin_registros_no_hay_barra_de_acciones_en_lote(self):
        respuesta = self.client.get(reverse('admin_predios'), {'q': 'no existe ninguno así'})
        self.assertNotContains(respuesta, 'data-adm-lote')
        self.assertContains(respuesta, 'No hay predios con esos filtros.')


# ---------------------------------------------------------------- usuarios


class UsuariosTests(PanelBase):
    def test_lista_con_busqueda_y_filtros(self):
        respuesta = self.client.get(reverse('admin_usuarios'))
        self.assertContains(respuesta, 'ana@example.com')
        self.assertContains(respuesta, 'beto@example.com')
        respuesta = self.client.get(reverse('admin_usuarios'), {'q': 'melipilla'})
        self.assertContains(respuesta, 'ana@example.com')
        self.assertNotContains(respuesta, 'beto@example.com')
        respuesta = self.client.get(reverse('admin_usuarios'), {'rol': 'administrador'})
        self.assertContains(respuesta, 'admin@example.com')
        self.assertNotContains(respuesta, 'ana@example.com')
        respuesta = self.client.get(reverse('admin_usuarios'), {'predios': 'sin'})
        self.assertContains(respuesta, 'beto@example.com')
        self.assertNotContains(respuesta, 'ana@example.com')

    def test_filtro_de_cuentas_desactivadas(self):
        User.objects.filter(pk=self.beto.pk).update(is_active=False)
        respuesta = self.client.get(reverse('admin_usuarios'), {'estado': 'inactivos'})
        self.assertContains(respuesta, 'beto@example.com')
        self.assertNotContains(respuesta, 'ana@example.com')

    def test_las_cuentas_de_administrador_no_se_editan_ni_se_tocan_desde_el_panel(self):
        respuesta = self.client.get(reverse('admin_usuarios'), {'rol': 'administrador'})
        self.assertNotContains(respuesta, reverse('admin_usuario_editar', args=[self.admin.pk]))
        self.assertEqual(self.client.get(reverse('admin_usuario_editar', args=[self.admin.pk])).status_code, 404)
        ficha = self.client.get(reverse('admin_usuario_ficha', args=[self.admin.pk]))
        self.assertEqual(ficha.status_code, 200)  # se puede mirar
        self.assertContains(ficha, 'se gestiona desde el servidor')
        self.assertEqual(ficha.context['acciones'], [])  # pero no hay nada que hacerle
        for accion in ('desactivar', 'eliminar'):
            self.post_accion('usuarios', accion, [self.admin.pk], confirmacion='admin@example.com')
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_editar_los_datos_de_una_cuenta_no_toca_contrasena_ni_permisos(self):
        clave = self.ana.password
        respuesta = self.client.post(
            reverse('admin_usuario_editar', args=[self.ana.pk]),
            {
                'nombre_completo': 'Ana María Pérez Rojas',
                'telefono': '+56 9 8765 4321',
                'comuna': 'Curacaví',
                'activo': 'on',
                'is_staff': 'on',  # no debe tener efecto
                'password': 'otra',
            },
        )
        self.assertRedirects(respuesta, reverse('admin_usuario_ficha', args=[self.ana.pk]))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.get_full_name(), 'Ana María Pérez Rojas')
        self.assertEqual(Agricultor.objects.get(user=self.ana).telefono, '+56987654321')
        self.assertEqual(Agricultor.objects.get(user=self.ana).comuna, 'Curacaví')
        self.assertEqual(self.ana.password, clave)
        self.assertFalse(self.ana.is_staff)
        self.assertTrue(self.ana.is_active)

    def test_desactivar_desde_el_formulario_de_edicion(self):
        self.client.post(
            reverse('admin_usuario_editar', args=[self.ana.pk]),
            {'nombre_completo': 'Ana Pérez', 'telefono': '+56 9 1234 5678', 'comuna': 'Melipilla'},
        )
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.is_active)

    def test_cuenta_sin_ficha_se_puede_completar(self):
        respuesta = self.client.get(reverse('admin_usuario_editar', args=[self.beto.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.client.post(
            reverse('admin_usuario_editar', args=[self.beto.pk]),
            {'nombre_completo': 'Beto Soto', 'telefono': '+56 9 1111 2222', 'comuna': 'Talagante', 'activo': 'on'},
        )
        self.assertEqual(Agricultor.objects.get(user=self.beto).comuna, 'Talagante')

    def test_datos_invalidos_no_se_guardan(self):
        respuesta = self.client.post(
            reverse('admin_usuario_editar', args=[self.ana.pk]),
            {'nombre_completo': 'Ana', 'telefono': '123', 'comuna': 'Melipilla', 'activo': 'on'},
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['form'].errors)
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.get_full_name(), 'Ana Pérez')

    def test_desactivar_pide_confirmar_y_activar_se_hace_con_un_clic(self):
        pendiente = self.post_accion('usuarios', 'desactivar', [self.ana.pk], confirmado=False)
        self.assertEqual(pendiente.status_code, 200)
        self.assertContains(pendiente, 'Desactivar')
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)  # todavía no se hizo nada
        hecho = self.post_accion('usuarios', 'desactivar', [self.ana.pk])
        self.assertIn('Cuenta «Ana Pérez» desactivada.', self.mensajes(hecho))
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.is_active)
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())  # sus datos se conservan
        activada = self.post_accion('usuarios', 'activar', [self.ana.pk], confirmado=False)
        self.assertIn('Cuenta «Ana Pérez» activada.', self.mensajes(activada))
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)


# ------------------------------------------------------------------ fichas


class FichasTests(PanelBase):
    def test_ficha_de_cuenta_con_todo_lo_suyo(self):
        potrero, *_ = self.cargar_datos()
        AceptacionPoliticas.objects.create(usuario=self.ana, version='1.0')
        IdentidadGoogle.objects.create(usuario=self.ana, sub='sub-123', correo='ana@gmail.com', metodo='registro')
        respuesta = self.client.get(reverse('admin_usuario_ficha', args=[self.ana.pk]))
        self.assertEqual(respuesta.status_code, 200)
        for texto in (
            'Ana Pérez',
            'ana@example.com',
            'Melipilla',
            '+56 9 1234 5678',
            'Fundo Ana',
            'Riego 1',
            'Versión 1.0',
            'Registro con Google',
            'Lote 1',
        ):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, 'ana@gmail.com')  # el correo de Google es solo informativo y no se muestra
        self.assertNotContains(respuesta, 'sub-123')
        cifras = {c['etiqueta']: c['valor'] for c in respuesta.context['cifras']}
        self.assertEqual(cifras['predios vigentes'], 1)
        self.assertEqual(cifras['potreros'], 1)
        self.assertEqual(cifras['actividades'], 1)
        self.assertEqual(cifras['cálculos guardados'], 1)
        self.assertContains(respuesta, reverse('admin_potrero_ficha', args=[potrero.pk]))

    def test_ficha_de_cuenta_sin_perfil_de_agricultor(self):
        respuesta = self.client.get(reverse('admin_usuario_ficha', args=[self.beto.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Nunca ha ingresado')
        self.assertContains(respuesta, 'Sin registro')
        self.assertContains(respuesta, 'No vinculada')
        self.assertContains(respuesta, 'Todavía no tiene predios.')

    def test_ficha_de_predio(self):
        potrero, *_ = self.cargar_datos()
        PredioHistorial.objects.create(
            predio=self.predio,
            usuario=self.ana,
            accion=PredioHistorial.Accion.POTRERO_CREADO,
            resumen='Se creó el potrero Lote 1.',
        )
        respuesta = self.client.get(reverse('admin_predio_ficha', args=[self.predio.pk]))
        self.assertEqual(respuesta.status_code, 200)
        for texto in ('Fundo Ana', 'Camino 1', 'Lote 1', 'Ana Pérez', 'Se creó el potrero Lote 1.', 'Trigo'):
            self.assertContains(respuesta, texto)
        self.assertContains(respuesta, reverse('admin_usuario_ficha', args=[self.ana.pk]))
        self.assertContains(respuesta, reverse('admin_potrero_ficha', args=[potrero.pk]))
        cifras = {c['etiqueta']: c['valor'] for c in respuesta.context['cifras']}
        self.assertEqual(cifras['potreros vigentes'], 1)
        self.assertEqual(cifras['temporadas de cultivo'], 1)
        self.assertEqual(cifras['actividades'], 1)
        self.assertEqual(cifras['cálculos guardados'], 1)

    def test_ficha_de_predio_archivado_lo_dice_y_ofrece_restaurar(self):
        registros.archivar(self.predio, self.admin)
        respuesta = self.client.get(reverse('admin_predio_ficha', args=[self.predio.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Está archivado')
        self.assertEqual([a['accion'] for a in respuesta.context['acciones'] if a.get('accion')], ['restaurar'])

    def test_ficha_de_potrero(self):
        potrero, *_ = self.cargar_datos()
        respuesta = self.client.get(reverse('admin_potrero_ficha', args=[potrero.pk]))
        self.assertEqual(respuesta.status_code, 200)
        for texto in ('Lote 1', 'Fundo Ana', 'Ana Pérez', 'Trigo', 'Riego 1', '2026-2027'):
            self.assertContains(respuesta, texto)
        cifras = {c['etiqueta']: c['valor'] for c in respuesta.context['cifras']}
        self.assertEqual(cifras['pendientes'], 1)
        self.assertEqual(cifras['temporadas de cultivo'], 1)

    def test_un_perimetro_danado_no_rompe_la_ficha(self):
        potrero, *_ = self.cargar_datos()
        Potrero.todos.filter(pk=potrero.pk).update(perimetro='basura')
        respuesta = self.client.get(reverse('admin_potrero_ficha', args=[potrero.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'no se pudo medir')

    def test_ficha_de_semilla_muestra_sus_datos_y_oculta_lo_que_no_aplica(self):
        semilla = Insumo.objects.create(
            nombre='Trigo Pandora',
            tipo=self.semilla,
            cultivo=self.trigo,
            fabricante='Semillas Sur',
            variedad_semilla='Pandora',
            germinacion_pct=Decimal('92.5'),
            pureza_pct=Decimal('98'),
            peso_mil_semillas_g=Decimal('42'),
        )
        respuesta = self.client.get(reverse('admin_insumo_ficha', args=[semilla.pk]))
        self.assertEqual(respuesta.status_code, 200)
        for texto in ('Trigo Pandora', 'Semillas Sur', 'Pandora', '92,5 %', '98 %', '42 g'):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, 'Nitrógeno (N)')
        self.assertNotContains(respuesta, 'N° de autorización SAG')
        self.assertEqual(respuesta.context['seccion'], 'semillas')
        self.assertContains(respuesta, reverse('admin_semilla_editar', args=[semilla.pk]))

    def test_ficha_de_fertilizante_y_de_sus_usos(self):
        urea = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante, nitrogeno_pct=Decimal('46'))
        vacia = self.client.get(reverse('admin_insumo_ficha', args=[urea.pk]))
        self.assertContains(vacia, 'Nitrógeno (N)')
        self.assertContains(vacia, '46 %')
        self.assertContains(vacia, 'Ninguna actividad usa este producto todavía.')
        self.assertContains(vacia, reverse('admin_insumo_editar', args=[urea.pk]))
        potrero, _temporada, actividad, _calculo = self.cargar_datos()
        ActividadAgricola.objects.filter(pk=actividad.pk).update(insumo=urea)
        usada = self.client.get(reverse('admin_insumo_ficha', args=[urea.pk]))
        self.assertContains(usada, 'Riego 1')
        self.assertEqual(usada.context['cifras'][0]['valor'], 1)

    def test_ficha_inexistente_es_404(self):
        for nombre in ('admin_usuario_ficha', 'admin_predio_ficha', 'admin_potrero_ficha', 'admin_insumo_ficha'):
            self.assertEqual(self.client.get(reverse(nombre, args=[999999])).status_code, 404)


# ------------------------------------------------------------------ predios


class PrediosTests(PanelBase):
    def datos(self, **extra):
        datos = {
            'propietario': str(self.beto.pk),
            'nombre': 'Parcela Beto',
            'ubicacion': 'Ruta 78 km 5',
            'superficie_ha': '5.5',
            'zona': '',
            'latitud': '',
            'longitud': '',
            'descripcion': '',
            'observaciones': '',
        }
        datos.update(extra)
        return datos

    def test_lista_con_estado_y_busqueda_por_propietario(self):
        archivado = Predio.objects.create(
            propietario=self.beto, nombre='Viejo', ubicacion='X', superficie_ha=Decimal('1')
        )
        Predio.todos.filter(pk=archivado.pk).update(archivado_en=timezone.now())
        respuesta = self.client.get(reverse('admin_predios'))
        self.assertContains(respuesta, 'Fundo Ana')
        self.assertNotContains(respuesta, 'Viejo')
        respuesta = self.client.get(reverse('admin_predios'), {'estado': 'archivados'})
        self.assertContains(respuesta, 'Viejo')
        self.assertNotContains(respuesta, 'Fundo Ana')
        respuesta = self.client.get(reverse('admin_predios'), {'estado': 'todos', 'q': 'ana@example'})
        self.assertContains(respuesta, 'Fundo Ana')
        self.assertNotContains(respuesta, 'Viejo')

    def test_crear_un_predio_para_un_agricultor_deja_historial(self):
        respuesta = self.client.post(reverse('admin_predio_nuevo'), self.datos())
        predio = Predio.objects.get(nombre='Parcela Beto')
        self.assertRedirects(respuesta, reverse('admin_predio_ficha', args=[predio.pk]))
        self.assertEqual(predio.propietario, self.beto)
        self.assertEqual(predio.superficie_ha, Decimal('5.5'))
        historial = PredioHistorial.objects.get(predio=predio)
        self.assertEqual(historial.accion, PredioHistorial.Accion.CREADO)
        self.assertEqual(historial.usuario, self.admin)

    def test_el_formulario_llega_con_el_propietario_elegido(self):
        respuesta = self.client.get(reverse('admin_predio_nuevo'), {'propietario': self.beto.pk})
        self.assertEqual(respuesta.context['form'].initial['propietario'], self.beto.pk)

    def test_no_se_puede_poner_un_predio_a_nombre_de_un_administrador(self):
        respuesta = self.client.post(reverse('admin_predio_nuevo'), self.datos(propietario=str(self.admin.pk)))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('propietario', respuesta.context['form'].errors)
        self.assertFalse(Predio.objects.filter(nombre='Parcela Beto').exists())

    def test_editar_cambia_los_datos_pero_no_el_propietario(self):
        respuesta = self.client.post(
            reverse('admin_predio_editar', args=[self.predio.pk]),
            self.datos(propietario=str(self.beto.pk), nombre='Fundo Ana Norte', superficie_ha='12'),
        )
        self.assertRedirects(respuesta, reverse('admin_predio_ficha', args=[self.predio.pk]))
        self.predio.refresh_from_db()
        self.assertEqual(self.predio.nombre, 'Fundo Ana Norte')
        self.assertEqual(self.predio.superficie_ha, Decimal('12'))
        self.assertEqual(self.predio.propietario, self.ana)
        historial = PredioHistorial.objects.get(predio=self.predio, accion=PredioHistorial.Accion.ACTUALIZADO)
        self.assertEqual(historial.superficie_anterior_ha, Decimal('10'))
        self.assertEqual(historial.superficie_nueva_ha, Decimal('12'))

    def test_la_superficie_no_puede_quedar_bajo_la_de_sus_potreros(self):
        Potrero.objects.create(predio=self.predio, nombre='Lote 1', superficie_ha=Decimal('6'))
        respuesta = self.client.post(
            reverse('admin_predio_editar', args=[self.predio.pk]), self.datos(nombre='Fundo Ana', superficie_ha='4')
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('superficie_ha', respuesta.context['form'].errors)
        self.predio.refresh_from_db()
        self.assertEqual(self.predio.superficie_ha, Decimal('10'))

    def test_un_predio_archivado_tambien_se_puede_editar(self):
        registros.archivar(self.predio, self.admin)
        respuesta = self.client.post(
            reverse('admin_predio_editar', args=[self.predio.pk]),
            self.datos(nombre='Fundo Ana archivado', superficie_ha='10'),
        )
        self.assertRedirects(respuesta, reverse('admin_predio_ficha', args=[self.predio.pk]))
        self.assertEqual(Predio.todos.get(pk=self.predio.pk).nombre, 'Fundo Ana archivado')

    def test_un_error_del_modelo_sobre_un_campo_ausente_no_rompe_el_formulario(self):
        # «geojson» no está en el formulario: Django lanzaría ValueError si el error no se mostrara arriba.
        Predio.todos.filter(pk=self.predio.pk).update(geojson={'type': 'basura'})
        respuesta = self.client.post(
            reverse('admin_predio_editar', args=[self.predio.pk]), self.datos(nombre='Fundo Ana', superficie_ha='10')
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['form'].non_field_errors())


# ----------------------------------------------------------------- potreros


class PotrerosTests(PanelBase):
    def test_crear_un_potrero_deja_historial_y_respeta_la_superficie(self):
        respuesta = self.client.post(
            reverse('admin_potrero_nuevo'),
            {'predio': str(self.predio.pk), 'nombre': 'Lote Norte', 'superficie_ha': '4'},
        )
        potrero = Potrero.objects.get(nombre='Lote Norte')
        self.assertRedirects(respuesta, reverse('admin_potrero_ficha', args=[potrero.pk]))
        self.assertEqual(potrero.predio, self.predio)
        self.assertTrue(
            PredioHistorial.objects.filter(potrero=potrero, accion=PredioHistorial.Accion.POTRERO_CREADO).exists()
        )
        exceso = self.client.post(
            reverse('admin_potrero_nuevo'),
            {'predio': str(self.predio.pk), 'nombre': 'Lote Sur', 'superficie_ha': '7'},
        )
        self.assertEqual(exceso.status_code, 200)
        self.assertIn('superficie_ha', exceso.context['form'].errors)
        self.assertFalse(Potrero.objects.filter(nombre='Lote Sur').exists())

    def test_el_formulario_llega_con_el_predio_elegido(self):
        respuesta = self.client.get(reverse('admin_potrero_nuevo'), {'predio': self.predio.pk})
        self.assertEqual(respuesta.context['form'].initial['predio'], self.predio.pk)

    def test_editar_un_potrero_no_lo_cambia_de_predio_ni_toca_su_cultivo(self):
        otro = Predio.objects.create(
            propietario=self.beto, nombre='Otro', ubicacion='Y', superficie_ha=Decimal('20')
        )
        potrero = Potrero.objects.create(
            predio=self.predio, nombre='Lote 1', superficie_ha=Decimal('2'), cultivo=self.trigo
        )
        respuesta = self.client.post(
            reverse('admin_potrero_editar', args=[potrero.pk]),
            {'predio': str(otro.pk), 'nombre': 'Lote 1 renombrado', 'superficie_ha': '3', 'cultivo': ''},
        )
        self.assertRedirects(respuesta, reverse('admin_potrero_ficha', args=[potrero.pk]))
        potrero.refresh_from_db()
        self.assertEqual(potrero.nombre, 'Lote 1 renombrado')
        self.assertEqual(potrero.superficie_ha, Decimal('3'))
        self.assertEqual(potrero.predio, self.predio)
        self.assertEqual(potrero.cultivo, self.trigo)
        self.assertTrue(
            PredioHistorial.objects.filter(potrero=potrero, accion=PredioHistorial.Accion.POTRERO_ACTUALIZADO).exists()
        )

    def test_con_perimetro_dibujado_la_superficie_no_se_escribe_a_mano(self):
        cuadro = [[-71.0, -33.0], [-70.999, -33.0], [-70.999, -32.999], [-71.0, -32.999]]
        potrero = Potrero.objects.create(
            predio=self.predio, nombre='Lote dibujado', superficie_ha=Decimal('1'), perimetro=cuadro
        )
        respuesta = self.client.get(reverse('admin_potrero_editar', args=[potrero.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['form'].fields['superficie_ha'].disabled)

    def test_un_error_del_modelo_sobre_un_campo_ausente_se_muestra_arriba(self):
        # El cultivo no está en el formulario: Potrero.clean() marca «cultivo» y Django lanzaría ValueError.
        antiguo = Cultivo.objects.create(nombre='Antiguo', activo=False)
        potrero = Potrero.objects.create(
            predio=self.predio, nombre='Lote 1', superficie_ha=Decimal('2'), cultivo=antiguo
        )
        respuesta = self.client.post(
            reverse('admin_potrero_editar', args=[potrero.pk]),
            {'predio': str(self.predio.pk), 'nombre': 'Lote 1 b', 'superficie_ha': '2'},
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Selecciona un cultivo activo.')

    def test_lista_filtrada_por_predio_y_busqueda(self):
        otro = Predio.objects.create(propietario=self.beto, nombre='Otro', ubicacion='Y', superficie_ha=Decimal('9'))
        Potrero.objects.create(predio=self.predio, nombre='Lote Ana', superficie_ha=Decimal('1'), cultivo=self.trigo)
        Potrero.objects.create(predio=otro, nombre='Lote Beto', superficie_ha=Decimal('1'))
        respuesta = self.client.get(reverse('admin_potreros'), {'predio': self.predio.pk})
        self.assertContains(respuesta, 'Lote Ana')
        self.assertContains(respuesta, 'Trigo')
        self.assertNotContains(respuesta, 'Lote Beto')
        self.assertContains(respuesta, 'Potreros de «Fundo Ana»')
        respuesta = self.client.get(reverse('admin_potreros'), {'q': 'beto@example'})
        self.assertContains(respuesta, 'Lote Beto')
        self.assertNotContains(respuesta, 'Lote Ana')
        respuesta = self.client.get(reverse('admin_potreros'), {'usuario': self.beto.pk})
        self.assertContains(respuesta, 'Lote Beto')
        self.assertNotContains(respuesta, 'Lote Ana')

    def test_los_potreros_de_un_predio_archivado_cuentan_como_archivados(self):
        Potrero.objects.create(predio=self.predio, nombre='Lote Ana', superficie_ha=Decimal('1'))
        registros.archivar(self.predio, self.admin)
        self.assertNotContains(self.client.get(reverse('admin_potreros')), 'Lote Ana')
        self.assertContains(self.client.get(reverse('admin_potreros'), {'estado': 'archivados'}), 'Lote Ana')


# ------------------------------------------------- archivar y restaurar


class ArchivarTests(PanelBase):
    def test_archivar_y_restaurar_un_predio_con_potreros(self):
        self.cargar_datos()
        pendiente = self.client.get(self.url_accion('predios', 'archivar', self.predio.pk))
        self.assertContains(pendiente, 'No se borra nada')
        hecho = self.post_accion('predios', 'archivar', [self.predio.pk])
        self.assertIn('Predio «Fundo Ana» archivado.', self.mensajes(hecho))
        self.assertIsNotNone(Predio.todos.get(pk=self.predio.pk).archivado_en)
        self.assertTrue(
            PredioHistorial.objects.filter(predio=self.predio, accion=PredioHistorial.Accion.ARCHIVADO).exists()
        )
        devuelto = self.post_accion('predios', 'restaurar', [self.predio.pk], confirmado=False)
        self.assertIn('Predio «Fundo Ana» restaurado.', self.mensajes(devuelto))
        self.assertIsNone(Predio.todos.get(pk=self.predio.pk).archivado_en)

    def test_archivar_lo_que_ya_esta_archivado_no_hace_nada(self):
        self.post_accion('predios', 'archivar', [self.predio.pk])
        otra_vez = self.post_accion('predios', 'archivar', [self.predio.pk])
        self.assertIn('No había nada que cambiar', self.mensajes(otra_vez))

    def test_archivar_y_restaurar_un_potrero(self):
        potrero, *_ = self.cargar_datos()
        self.post_accion('potreros', 'archivar', [potrero.pk])
        self.assertIsNotNone(Potrero.todos.get(pk=potrero.pk).archivado_en)
        self.assertNotContains(self.client.get(reverse('admin_potreros')), 'Lote 1')
        self.assertContains(self.client.get(reverse('admin_potreros'), {'estado': 'archivados'}), 'Lote 1')
        self.post_accion('potreros', 'restaurar', [potrero.pk], confirmado=False)
        self.assertIsNone(Potrero.todos.get(pk=potrero.pk).archivado_en)

    def test_un_potrero_no_se_restaura_si_su_predio_sigue_archivado(self):
        potrero, *_ = self.cargar_datos()
        self.post_accion('potreros', 'archivar', [potrero.pk])
        self.post_accion('predios', 'archivar', [self.predio.pk])
        respuesta = self.post_accion('potreros', 'restaurar', [potrero.pk], confirmado=False)
        self.assertIn('Primero restaura el predio', self.mensajes(respuesta))
        self.assertIsNotNone(Potrero.todos.get(pk=potrero.pk).archivado_en)

    def test_acciones_en_lote_piden_confirmar_una_sola_vez_y_afectan_a_todos(self):
        otro = Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))
        pendiente = self.post_accion('predios', 'archivar', [self.predio.pk, otro.pk], confirmado=False)
        self.assertEqual(pendiente.status_code, 200)
        self.assertContains(pendiente, 'Fundo Ana')
        self.assertContains(pendiente, 'Parcela Beto')
        self.assertIsNone(Predio.todos.get(pk=self.predio.pk).archivado_en)
        hecho = self.post_accion('predios', 'archivar', [self.predio.pk, otro.pk])
        self.assertIn('2 predios archivados.', self.mensajes(hecho))
        self.assertEqual(Predio.todos.filter(archivado_en__isnull=False).count(), 2)
        devuelto = self.post_accion('predios', 'restaurar', [self.predio.pk, otro.pk], confirmado=False)
        self.assertIn('2 predios restaurados.', self.mensajes(devuelto))
        self.assertEqual(Predio.todos.filter(archivado_en__isnull=False).count(), 0)

    def test_sin_marcar_nada_se_avisa(self):
        respuesta = self.client.post(reverse('admin_accion', args=['predios']), {'accion': 'archivar'}, follow=True)
        self.assertIn('Marca al menos un registro', self.mensajes(respuesta))
        respuesta = self.client.post(
            reverse('admin_accion', args=['predios']), {'ids': [str(self.predio.pk)]}, follow=True
        )
        self.assertIn('Marca al menos un registro', self.mensajes(respuesta))
        self.assertIsNone(Predio.todos.get(pk=self.predio.pk).archivado_en)

    def test_acciones_o_tipos_desconocidos_son_404(self):
        self.assertEqual(
            self.client.post(
                reverse('admin_accion', args=['predios']), {'ids': [str(self.predio.pk)], 'accion': 'borrar'}
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get(reverse('admin_accion', args=['cultivos']) + '?ids=1&accion=archivar').status_code, 404)
        self.assertEqual(self.client.get(reverse('admin_accion', args=['predios'])).status_code, 404)
        urea = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        # Los insumos no se eliminan: se retiran del catálogo.
        self.assertEqual(
            self.client.post(
                reverse('admin_accion', args=['insumos']),
                {'ids': [str(urea.pk)], 'accion': 'eliminar', 'confirmado': '1', 'confirmacion': 'Urea'},
            ).status_code,
            404,
        )
        self.assertTrue(Insumo.objects.filter(pk=urea.pk).exists())

    def test_ids_que_no_existen_o_no_son_numeros_se_ignoran(self):
        respuesta = self.client.post(
            reverse('admin_accion', args=['predios']),
            {'ids': ['abc', '999999', '-1', ''], 'accion': 'archivar', 'confirmado': '1'},
            follow=True,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNone(Predio.todos.get(pk=self.predio.pk).archivado_en)

    def test_se_avisa_de_lo_que_no_se_incluyo_porque_no_se_gestiona_desde_el_panel(self):
        pendiente = self.post_accion('usuarios', 'desactivar', [self.ana.pk, self.admin.pk], confirmado=False)
        self.assertContains(pendiente, 'no se incluye')
        hecho = self.post_accion('usuarios', 'desactivar', [self.ana.pk, self.admin.pk])
        self.assertIn('1 registro no se tocó', self.mensajes(hecho))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_retirar_y_volver_a_publicar_un_insumo_sin_borrarlo(self):
        urea = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        pendiente = self.client.get(self.url_accion('insumos', 'retirar', urea.pk))
        self.assertContains(pendiente, 'Deja de ofrecerse a los agricultores')
        hecho = self.post_accion('insumos', 'retirar', [urea.pk])
        self.assertIn('Producto «Urea» retirado del catálogo.', self.mensajes(hecho))
        urea.refresh_from_db()
        self.assertFalse(urea.vigente)
        self.assertNotContains(self.client.get(reverse('admin_insumos')), 'Urea')
        self.assertContains(self.client.get(reverse('admin_insumos'), {'estado': 'retirados'}), 'Urea')
        devuelto = self.post_accion('insumos', 'publicar', [urea.pk], confirmado=False)
        self.assertIn('Producto «Urea» publicado en el catálogo.', self.mensajes(devuelto))
        urea.refresh_from_db()
        self.assertTrue(urea.vigente)

    def test_hacia_donde_se_vuelve_despues_de_una_accion(self):
        # Solo a pantallas del panel: un enlace externo se ignora.
        lista = reverse('admin_predios')
        for volver in ('https://evil.example/robar', '//evil.example/robar', 'javascript:alert(1)', '/login/'):
            with self.subTest(volver=volver):
                respuesta = self.post_accion('predios', 'archivar', [self.predio.pk], follow=False, volver=volver)
                self.assertEqual(respuesta['Location'], lista)
                self.post_accion('predios', 'restaurar', [self.predio.pk], confirmado=False)
        propio = f'{lista}?estado=todos'
        respuesta = self.post_accion('predios', 'archivar', [self.predio.pk], follow=False, volver=propio)
        self.assertEqual(respuesta['Location'], propio)

    def test_archivar_desde_la_ficha_vuelve_a_la_ficha(self):
        ficha = reverse('admin_predio_ficha', args=[self.predio.pk])
        respuesta = self.post_accion('predios', 'archivar', [self.predio.pk], follow=False, volver=ficha)
        self.assertEqual(respuesta['Location'], ficha)

    def test_la_confirmacion_de_cada_accion_se_muestra(self):
        potrero, *_ = self.cargar_datos()
        urea = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        casos = [
            ('usuarios', 'desactivar', self.ana.pk),
            ('usuarios', 'eliminar', self.ana.pk),
            ('predios', 'archivar', self.predio.pk),
            ('predios', 'eliminar', self.predio.pk),
            ('potreros', 'archivar', potrero.pk),
            ('potreros', 'eliminar', potrero.pk),
            ('insumos', 'retirar', urea.pk),
        ]
        for tipo, accion, pk in casos:
            with self.subTest(tipo=tipo, accion=accion):
                respuesta = self.client.get(self.url_accion(tipo, accion, pk))
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, 'adm-confirmar')


# ----------------------------------------------------------------- eliminar


class EliminarTests(PanelBase):
    def eliminar(self, tipo, pks, escrito, **extra):
        return self.post_accion(tipo, 'eliminar', pks, confirmacion=escrito, **extra)

    def test_la_confirmacion_muestra_que_se_pierde_y_que_hay_que_escribir(self):
        self.cargar_datos()
        respuesta = self.client.get(self.url_accion('predios', 'eliminar', self.predio.pk))
        self.assertEqual(respuesta.status_code, 200)
        for texto in (
            '«Fundo Ana»',
            'Esto no se puede deshacer',
            '1 potrero',
            '1 temporada de cultivo',
            '1 actividad registrada',
            '1 cálculo guardado',
            'Para confirmar, escribe',
            'Archivar en su lugar',
        ):
            self.assertContains(respuesta, texto)
        self.assertEqual(respuesta.context['escribir'], 'Fundo Ana')
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())

    def test_un_predio_sin_nada_dice_que_no_tiene_informacion(self):
        vacio = Predio.objects.create(propietario=self.beto, nombre='Vacío', ubicacion='X', superficie_ha=Decimal('1'))
        respuesta = self.client.get(self.url_accion('predios', 'eliminar', vacio.pk))
        self.assertContains(respuesta, 'No tiene información asociada')

    def test_sin_confirmar_o_con_otro_texto_no_se_elimina_nada(self):
        self.cargar_datos()
        sin_confirmar = self.post_accion('predios', 'eliminar', [self.predio.pk], confirmado=False)
        self.assertEqual(sin_confirmar.status_code, 200)
        self.assertContains(sin_confirmar, 'Para confirmar, escribe')
        sin_texto = self.post_accion('predios', 'eliminar', [self.predio.pk])
        self.assertContains(sin_texto, 'Lo que escribiste no coincide')
        otro_texto = self.eliminar('predios', [self.predio.pk], 'Fundo Beto')
        self.assertContains(otro_texto, 'Lo que escribiste no coincide')
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertEqual(Potrero.todos.filter(predio=self.predio).count(), 1)

    def test_eliminar_un_predio_se_lleva_todo_lo_suyo_y_deja_rastro(self):
        potrero, temporada, actividad, calculo = self.cargar_datos()
        PredioHistorial.objects.create(
            predio=self.predio,
            potrero=potrero,
            usuario=self.ana,
            accion=PredioHistorial.Accion.POTRERO_CREADO,
            resumen='Se creó el potrero Lote 1.',
        )
        ajeno = Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))
        otro_potrero, otra_temporada, otra_actividad, otro_calculo = self.cargar_datos(ajeno, nombre='Lote B')
        previsto = impacto('predios', [self.predio.pk])

        respuesta = self.eliminar('predios', [self.predio.pk], ' fundo   ANA ')

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('Predio «Fundo Ana» eliminado de forma definitiva.', self.mensajes(respuesta))
        self.assertFalse(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertFalse(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertFalse(TemporadaCultivo.objects.filter(pk=temporada.pk).exists())
        self.assertFalse(ActividadAgricola.objects.filter(pk=actividad.pk).exists())
        self.assertFalse(CalculoAgricola.objects.filter(pk=calculo.pk).exists())
        # La cuenta de la dueña y lo de otros agricultores no se tocan.
        self.assertTrue(User.objects.filter(pk=self.ana.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=otro_potrero.pk).exists())
        self.assertTrue(TemporadaCultivo.objects.filter(pk=otra_temporada.pk).exists())
        self.assertTrue(ActividadAgricola.objects.filter(pk=otra_actividad.pk).exists())
        self.assertTrue(CalculoAgricola.objects.filter(pk=otro_calculo.pk).exists())
        # El historial no se borra: lo anterior queda sin enlace y hay una línea nueva con quién y cuánto.
        self.assertTrue(PredioHistorial.objects.filter(resumen='Se creó el potrero Lote 1.', predio__isnull=True).exists())
        rastro = PredioHistorial.objects.get(accion=PredioHistorial.Accion.ELIMINADO)
        self.assertEqual(rastro.usuario, self.admin)
        self.assertIn('Fundo Ana · 10 ha', rastro.resumen)
        for texto in ('1 potrero', '1 temporada de cultivo', '1 actividad registrada', '1 cálculo guardado'):
            self.assertIn(texto, rastro.resumen)
        self.assertEqual(previsto, {'potreros': 1, 'temporadas': 1, 'actividades': 1, 'calculos': 1})

    def test_la_vista_previa_coincide_con_lo_que_se_borra(self):
        self.cargar_datos()
        self.cargar_datos(nombre='Lote 2')
        Potrero.todos.filter(nombre='Lote 2').update(archivado_en=timezone.now())  # un potrero archivado también cuenta
        previsto = impacto('predios', [self.predio.pk])
        borrado = eliminar_predio(Predio.todos.get(pk=self.predio.pk), self.admin)
        self.assertEqual(previsto, borrado)
        self.assertEqual(borrado['potreros'], 2)

        self.cargar_datos(Predio.objects.create(propietario=self.beto, nombre='B', ubicacion='X', superficie_ha=Decimal('5')))
        previsto = impacto('usuarios', [self.beto.pk])
        borrado = eliminar_cuenta(User.objects.get(pk=self.beto.pk), self.admin)
        self.assertEqual(previsto, borrado)

    def test_eliminar_un_potrero_deja_los_demas_y_anota_en_su_predio(self):
        potrero, temporada, actividad, calculo = self.cargar_datos()
        otro, otra_temporada, *_ = self.cargar_datos(nombre='Lote 2')
        self.eliminar('potreros', [potrero.pk], 'lote 1')
        self.assertFalse(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertFalse(TemporadaCultivo.objects.filter(pk=temporada.pk).exists())
        self.assertFalse(ActividadAgricola.objects.filter(pk=actividad.pk).exists())
        self.assertFalse(CalculoAgricola.objects.filter(pk=calculo.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=otro.pk).exists())
        self.assertTrue(TemporadaCultivo.objects.filter(pk=otra_temporada.pk).exists())
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        rastro = PredioHistorial.objects.get(accion=PredioHistorial.Accion.POTRERO_ELIMINADO)
        self.assertEqual(rastro.predio, self.predio)
        self.assertEqual(rastro.usuario, self.admin)
        self.assertIn('Lote 1', rastro.resumen)
        self.assertIn('1 actividad registrada', rastro.resumen)

    def test_eliminar_una_cuenta_se_lleva_sus_datos_sin_dejar_su_nombre_ni_correo(self):
        potrero, temporada, actividad, calculo = self.cargar_datos()
        AceptacionPoliticas.objects.create(usuario=self.ana, version='1.0')
        PredioHistorial.objects.create(
            predio=self.predio, usuario=self.ana, accion=PredioHistorial.Accion.CREADO, resumen='Predio creado.'
        )
        archivado = Predio.objects.create(propietario=self.ana, nombre='Viejo', ubicacion='X', superficie_ha=Decimal('1'))
        Predio.todos.filter(pk=archivado.pk).update(archivado_en=timezone.now())
        pk = self.ana.pk
        ajeno = Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))

        respuesta = self.eliminar('usuarios', [pk], 'ana@example.com')

        self.assertIn('Cuenta «Ana Pérez» eliminada de forma definitiva.', self.mensajes(respuesta))
        self.assertFalse(User.objects.filter(pk=pk).exists())
        self.assertFalse(Agricultor.objects.filter(user_id=pk).exists())
        self.assertFalse(AceptacionPoliticas.objects.filter(usuario_id=pk).exists())
        self.assertFalse(Predio.todos.filter(pk__in=[self.predio.pk, archivado.pk]).exists())
        self.assertFalse(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertFalse(TemporadaCultivo.objects.filter(pk=temporada.pk).exists())
        self.assertFalse(ActividadAgricola.objects.filter(pk=actividad.pk).exists())
        self.assertFalse(CalculoAgricola.objects.filter(pk=calculo.pk).exists())
        self.assertTrue(Predio.todos.filter(pk=ajeno.pk).exists())  # lo de otras cuentas se queda
        self.assertTrue(User.objects.filter(pk=self.beto.pk).exists())
        rastro = PredioHistorial.objects.get(accion=PredioHistorial.Accion.ELIMINADO)
        self.assertEqual(rastro.usuario, self.admin)
        self.assertIn(f'Cuenta #{pk} eliminada', rastro.resumen)
        self.assertIn('2 predios', rastro.resumen)
        for dato in ('ana@example.com', 'Ana', 'Pérez', 'Fundo'):
            self.assertNotIn(dato, rastro.resumen)
        # Lo que hizo esa cuenta en el historial se conserva, sin enlace a ella.
        self.assertTrue(PredioHistorial.objects.filter(resumen='Predio creado.', usuario__isnull=True).exists())

    def test_las_cuentas_de_administrador_y_la_propia_nunca_se_eliminan(self):
        respuesta = self.eliminar('usuarios', [self.admin.pk], 'admin@example.com')
        self.assertIn('No se encontró nada', self.mensajes(respuesta))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())
        with self.assertRaises(NoSePuedeEliminar):
            eliminar_cuenta(self.admin, self.admin)
        with self.assertRaises(NoSePuedeEliminar):
            eliminar_cuenta(self.ana, self.ana)  # nadie se elimina a sí mismo
        otro_admin = User.objects.create_user('otro', 'otro@example.com', PASSWORD, is_superuser=True)
        with self.assertRaises(NoSePuedeEliminar):
            eliminar_cuenta(otro_admin, self.admin)
        self.assertTrue(User.objects.filter(pk__in=[self.ana.pk, otro_admin.pk]).count() == 2)

    def test_eliminar_varios_pide_escribir_la_palabra_clave(self):
        otro = Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))
        pendiente = self.post_accion('predios', 'eliminar', [self.predio.pk, otro.pk], confirmado=False)
        self.assertEqual(pendiente.context['escribir'], 'ELIMINAR')
        self.assertContains(pendiente, 'ELIMINAR')
        mal = self.eliminar('predios', [self.predio.pk, otro.pk], 'Fundo Ana')
        self.assertContains(mal, 'Lo que escribiste no coincide')
        self.assertEqual(Predio.todos.count(), 2)
        bien = self.eliminar('predios', [self.predio.pk, otro.pk], 'eliminar')
        self.assertIn('2 predios eliminados de forma definitiva.', self.mensajes(bien))
        self.assertEqual(Predio.todos.count(), 0)

    def test_en_lugar_de_eliminar_se_puede_archivar(self):
        self.cargar_datos()
        for tipo, pk, accion in (('predios', self.predio.pk, 'archivar'), ('usuarios', self.ana.pk, 'desactivar')):
            respuesta = self.client.get(self.url_accion(tipo, 'eliminar', pk))
            self.assertContains(respuesta, 'Prefieres no borrar nada')
            self.assertEqual(respuesta.context['alternativa']['accion'], accion)
        self.post_accion('predios', 'archivar', [self.predio.pk])
        self.assertIsNotNone(Predio.todos.get(pk=self.predio.pk).archivado_en)
        potrero = Potrero.todos.get(predio=self.predio)
        self.assertTrue(Potrero.todos.filter(pk=potrero.pk).exists())

    def test_eliminar_desde_la_ficha_vuelve_a_la_lista_porque_la_ficha_ya_no_existe(self):
        ficha = reverse('admin_predio_ficha', args=[self.predio.pk])
        respuesta = self.eliminar('predios', [self.predio.pk], 'Fundo Ana', follow=False, volver=ficha)
        self.assertEqual(respuesta['Location'], reverse('admin_predios'))
        self.assertEqual(self.client.get(ficha).status_code, 404)

    def test_si_algo_falla_a_mitad_no_se_borra_nada(self):
        potrero, temporada, actividad, calculo = self.cargar_datos()
        with mock.patch('core.gestion_admin._auditar', side_effect=RuntimeError('falla el registro de auditoría')):
            with self.assertRaises(RuntimeError):
                eliminar_predio(Predio.todos.get(pk=self.predio.pk), self.admin)
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertTrue(TemporadaCultivo.objects.filter(pk=temporada.pk).exists())
        self.assertTrue(ActividadAgricola.objects.filter(pk=actividad.pk).exists())
        self.assertTrue(CalculoAgricola.objects.filter(pk=calculo.pk).exists())

    def test_un_registro_que_otro_necesita_no_se_borra_y_se_explica(self):
        potrero, *_ = self.cargar_datos()
        with mock.patch('core.gestion_admin._borrar_predio', side_effect=ProtectedError('protegido', set())):
            with self.assertRaises(NoSePuedeEliminar):
                eliminar_predio(Predio.todos.get(pk=self.predio.pk), self.admin)
            respuesta = self.eliminar('predios', [self.predio.pk], 'Fundo Ana')
        self.assertIn('No se borró nada', self.mensajes(respuesta))
        self.assertTrue(Predio.todos.filter(pk=self.predio.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=potrero.pk).exists())
        self.assertFalse(PredioHistorial.objects.filter(accion=PredioHistorial.Accion.ELIMINADO).exists())

    def test_lo_que_el_resto_de_la_plataforma_protege_sigue_protegido(self):
        potrero, temporada, actividad, calculo = self.cargar_datos()
        ajeno = Predio.objects.create(propietario=self.beto, nombre='Parcela Beto', ubicacion='Y', superficie_ha=Decimal('3'))
        otro, *_ = self.cargar_datos(ajeno, nombre='Lote B')
        eliminar_potrero(Potrero.todos.get(pk=otro.pk), self.admin)  # el panel sí puede, con su confirmación
        with self.assertRaises(ValidationError):
            temporada.delete()
        with self.assertRaises(ValidationError):
            TemporadaCultivo.objects.filter(pk=temporada.pk).delete()
        with self.assertRaises(ValidationError):
            calculo.delete()
        with self.assertRaises(ValidationError):
            CalculoAgricola.objects.filter(pk=calculo.pk).delete()
        with self.assertRaises(NoSePuedeEliminar):
            registros.eliminar(potrero, self.ana)
        with self.assertRaises(ValidationError):
            PredioHistorial.objects.all().delete()
        self.assertTrue(TemporadaCultivo.objects.filter(pk=temporada.pk).exists())
        self.assertTrue(CalculoAgricola.objects.filter(pk=calculo.pk).exists())
        self.assertTrue(Potrero.todos.filter(pk=potrero.pk).exists())


# ------------------------------------------------------------------ semillas


class SemillasTests(PanelBase):
    def datos(self, **extra):
        datos = {'nombre': 'Trigo Pandora', 'estado_verificacion': 'unverified', 'vigente': 'on'}
        datos.update(extra)
        return datos

    def test_la_lista_solo_muestra_semillas(self):
        Insumo.objects.create(nombre='Trigo Pandora', tipo=self.semilla, germinacion_pct=Decimal('92.5'))
        Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        respuesta = self.client.get(reverse('admin_semillas'))
        self.assertContains(respuesta, 'Trigo Pandora')
        self.assertContains(respuesta, '92,5 %')
        self.assertNotContains(respuesta, 'Urea')

    def test_el_formulario_de_semilla_solo_trae_lo_de_una_semilla(self):
        respuesta = self.client.get(reverse('admin_semilla_nueva'))
        self.assertEqual(respuesta.status_code, 200)
        campos = set(respuesta.context['form'].fields)
        for nombre in ('nombre', 'cultivo', 'germinacion_pct', 'pureza_pct', 'peso_mil_semillas_g', 'variedad_semilla'):
            self.assertIn(nombre, campos)
        for nombre in ('tipo', 'nitrogeno_pct', 'numero_autorizacion_sag', 'ingrediente_activo'):
            self.assertNotIn(nombre, campos)
        abiertos = {grupo['clave'] for grupo in respuesta.context['grupos'] if grupo['abierto']}
        self.assertIn('semillas', abiertos)

    def test_agregar_una_semilla_le_pone_el_tipo_semilla(self):
        respuesta = self.client.post(
            reverse('admin_semilla_nueva'),
            self.datos(
                variedad_semilla='Pandora',
                germinacion_pct='92.5',
                pureza_pct='98',
                peso_mil_semillas_g='42',
                cultivo=str(self.trigo.pk),
            ),
        )
        semilla = Insumo.objects.get(nombre='Trigo Pandora')
        self.assertRedirects(respuesta, reverse('admin_insumo_ficha', args=[semilla.pk]))
        self.assertEqual(semilla.tipo, self.semilla)
        self.assertEqual(semilla.germinacion_pct, Decimal('92.5'))
        self.assertEqual(semilla.cultivo, self.trigo)
        self.assertTrue(semilla.vigente)
        self.assertEqual(semilla.estado_verificacion, 'unverified')

    def test_si_aun_no_existe_el_tipo_semilla_se_crea(self):
        TipoInsumo.objects.filter(nombre='Semilla').delete()
        self.client.post(reverse('admin_semilla_nueva'), self.datos())
        self.assertEqual(Insumo.objects.get(nombre='Trigo Pandora').tipo.nombre, 'Semilla')
        self.assertEqual(TipoInsumo.objects.filter(nombre='Semilla').count(), 1)

    def test_solo_el_nombre_es_obligatorio(self):
        vacio = self.client.post(reverse('admin_semilla_nueva'), self.datos(nombre=''))
        self.assertEqual(vacio.status_code, 200)
        self.assertIn('nombre', vacio.context['form'].errors)
        self.assertFalse(Insumo.objects.exists())

    def test_las_reglas_de_seguridad_valen_tambien_para_las_semillas(self):
        sin_fuente = self.client.post(reverse('admin_semilla_nueva'), self.datos(estado_verificacion='verified'))
        self.assertEqual(sin_fuente.status_code, 200)
        self.assertIn('estado_verificacion', sin_fuente.context['form'].errors)
        self.assertFalse(Insumo.objects.exists())
        con_fuente = self.client.post(
            reverse('admin_semilla_nueva'),
            self.datos(
                estado_verificacion='verified',
                fuente_nombre='Ficha del fabricante',
                fuente_url='https://example.com/ficha',
                fecha_verificacion='2026-11-01',
            ),
        )
        self.assertEqual(con_fuente.status_code, 302)
        self.assertEqual(Insumo.objects.get(nombre='Trigo Pandora').estado_verificacion, 'verified')

    def test_no_se_repite_el_nombre_entre_semillas_pero_si_con_otro_tipo(self):
        Insumo.objects.create(nombre='Trigo Pandora', tipo=self.semilla)
        repetida = self.client.post(reverse('admin_semilla_nueva'), self.datos(nombre='  trigo   pandora '))
        self.assertEqual(repetida.status_code, 200)
        self.assertIn('nombre', repetida.context['form'].errors)
        Insumo.objects.create(nombre='Salitre', tipo=self.fertilizante)
        igual_que_un_fertilizante = self.client.post(reverse('admin_semilla_nueva'), self.datos(nombre='Salitre'))
        self.assertEqual(igual_que_un_fertilizante.status_code, 302)

    def test_editar_una_semilla_y_no_poder_editar_con_este_formulario_lo_que_no_lo_es(self):
        semilla = Insumo.objects.create(nombre='Trigo Pandora', tipo=self.semilla)
        urea = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        respuesta = self.client.post(
            reverse('admin_semilla_editar', args=[semilla.pk]),
            self.datos(nombre='Trigo Pandora INIA', germinacion_pct='95'),
        )
        self.assertRedirects(respuesta, reverse('admin_insumo_ficha', args=[semilla.pk]))
        semilla.refresh_from_db()
        self.assertEqual(semilla.nombre, 'Trigo Pandora INIA')
        self.assertEqual(semilla.germinacion_pct, Decimal('95'))
        self.assertEqual(semilla.tipo, self.semilla)
        self.assertEqual(self.client.get(reverse('admin_semilla_editar', args=[urea.pk])).status_code, 404)

    def test_filtros_de_la_lista_de_semillas(self):
        cebada = Cultivo.objects.create(nombre='Cebada')
        Insumo.objects.create(nombre='Trigo A', tipo=self.semilla, cultivo=self.trigo)
        Insumo.objects.create(nombre='Cebada B', tipo=self.semilla, cultivo=cebada, estado_verificacion='verified')
        Insumo.objects.create(nombre='Trigo C', tipo=self.semilla, vigente=False)
        lista = reverse('admin_semillas')
        self.assertContains(self.client.get(lista, {'cultivo': self.trigo.pk}), 'Trigo A')
        self.assertNotContains(self.client.get(lista, {'cultivo': self.trigo.pk}), 'Cebada B')
        self.assertContains(self.client.get(lista, {'verificacion': 'verified'}), 'Cebada B')
        self.assertNotContains(self.client.get(lista), 'Trigo C')
        self.assertContains(self.client.get(lista, {'estado': 'retirados'}), 'Trigo C')


# ------------------------------------------------------------------ insumos


class InsumosTests(PanelBase):
    def datos(self, **extra):
        datos = {
            'nombre': 'Trigo Pandora',
            'tipo': str(self.semilla.pk),
            'estado_verificacion': 'unverified',
            'vigente': 'on',
        }
        datos.update(extra)
        return datos

    def test_crear_un_insumo_con_sus_datos(self):
        respuesta = self.client.post(
            reverse('admin_insumo_nuevo'),
            self.datos(nombre='Urea', tipo=str(self.fertilizante.pk), nitrogeno_pct='46', fabricante='SQM'),
        )
        urea = Insumo.objects.get(nombre='Urea')
        self.assertRedirects(respuesta, reverse('admin_insumo_ficha', args=[urea.pk]))
        self.assertEqual(urea.nitrogeno_pct, Decimal('46'))
        self.assertEqual(urea.tipo, self.fertilizante)

    def test_la_regla_de_seguridad_de_verificacion_sigue_vigente(self):
        respuesta = self.client.post(reverse('admin_insumo_nuevo'), self.datos(estado_verificacion='verified'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('estado_verificacion', respuesta.context['form'].errors)
        self.assertFalse(Insumo.objects.filter(nombre='Trigo Pandora').exists())
        verificado = self.client.post(
            reverse('admin_insumo_nuevo'),
            self.datos(
                estado_verificacion='verified',
                fuente_nombre='Ficha del fabricante',
                fuente_url='https://example.com/ficha',
                fecha_verificacion='2026-11-01',
            ),
        )
        self.assertEqual(verificado.status_code, 302)
        self.assertEqual(Insumo.objects.get(nombre='Trigo Pandora').estado_verificacion, 'verified')

    def test_una_dosis_maxima_sin_verificar_se_rechaza(self):
        respuesta = self.client.post(
            reverse('admin_insumo_nuevo'),
            self.datos(
                dosis_hectarea='100',
                unidad_dosis='kg/ha',
                dosis_maxima_hectarea='150',
                unidad_dosis_maxima='kg/ha',
            ),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('dosis_maxima_hectarea', respuesta.context['form'].errors)

    def test_no_se_repite_nombre_y_tipo_pero_si_en_otro_tipo(self):
        Insumo.objects.create(nombre='Trigo Pandora', tipo=self.semilla)
        repetido = self.client.post(reverse('admin_insumo_nuevo'), self.datos(nombre='  trigo   pandora '))
        self.assertEqual(repetido.status_code, 200)
        self.assertIn('nombre', repetido.context['form'].errors)
        otro_tipo = self.client.post(reverse('admin_insumo_nuevo'), self.datos(tipo=str(self.fertilizante.pk)))
        self.assertEqual(otro_tipo.status_code, 302)

    def test_listas_de_cultivos_y_objetivos_se_guardan_como_lista(self):
        self.client.post(
            reverse('admin_insumo_nuevo'),
            self.datos(
                tipo=str(self.fertilizante.pk),
                cultivos_autorizados='Trigo, Maíz\nTrigo',
                objetivos_control='Pulgón; Oídio',
            ),
        )
        insumo = Insumo.objects.get(nombre='Trigo Pandora')
        self.assertEqual(insumo.cultivos_autorizados, ['Trigo', 'Maíz'])
        self.assertEqual(insumo.objetivos_control, ['Pulgón', 'Oídio'])
        editar = self.client.get(reverse('admin_insumo_editar', args=[insumo.pk]))
        self.assertContains(editar, 'Trigo\nMaíz')

    def test_editar_un_insumo(self):
        insumo = Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        total = Insumo.objects.count()
        respuesta = self.client.post(
            reverse('admin_insumo_editar', args=[insumo.pk]),
            self.datos(nombre='Urea granulada', tipo=str(self.fertilizante.pk), nitrogeno_pct='46'),
        )
        self.assertRedirects(respuesta, reverse('admin_insumo_ficha', args=[insumo.pk]))
        insumo.refresh_from_db()
        self.assertEqual(insumo.nombre, 'Urea granulada')
        self.assertEqual(insumo.nitrogeno_pct, Decimal('46'))
        self.assertEqual(Insumo.objects.count(), total)

    def test_filtros_de_la_lista(self):
        hoy = timezone.localdate()
        Insumo.objects.create(nombre='Urea vieja', tipo=self.fertilizante, vigencia_hasta=hoy - timedelta(days=3))
        Insumo.objects.create(
            nombre='Salitre', tipo=self.fertilizante, estado_verificacion='verified', fabricante='SQM'
        )
        Insumo.objects.create(nombre='Semilla X', tipo=self.semilla)
        lista = reverse('admin_insumos')
        self.assertContains(self.client.get(lista, {'vigencia': 'vencida'}), 'Urea vieja')
        self.assertNotContains(self.client.get(lista, {'vigencia': 'vencida'}), 'Salitre')
        self.assertContains(self.client.get(lista, {'verificacion': 'verified'}), 'Salitre')
        self.assertNotContains(self.client.get(lista, {'verificacion': 'verified'}), 'Semilla X')
        self.assertContains(self.client.get(lista, {'tipo': self.semilla.pk}), 'Semilla X')
        self.assertNotContains(self.client.get(lista, {'tipo': self.semilla.pk}), 'Salitre')
        self.assertContains(self.client.get(lista, {'q': 'sqm'}), 'Salitre')

    def test_valores_de_filtro_desconocidos_se_ignoran(self):
        Insumo.objects.create(nombre='Urea', tipo=self.fertilizante)
        respuesta = self.client.get(reverse('admin_insumos'), {'estado': 'x', 'verificacion': 'x', 'tipo': 'abc'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Urea')

    def test_sin_tipos_se_avisa_donde_crearlos(self):
        TipoInsumo.objects.all().delete()
        respuesta = self.client.get(reverse('admin_insumo_nuevo'))
        self.assertContains(respuesta, 'Todavía no hay tipos de insumo')

    def test_la_lista_se_pagina(self):
        for numero in range(25):
            Insumo.objects.create(nombre=f'Producto {numero:02d}', tipo=self.fertilizante)
        primera = self.client.get(reverse('admin_insumos'), {'orden': 'nombre'})
        self.assertContains(primera, 'Página 1 de 2')
        self.assertNotContains(primera, 'Producto 24')
        segunda = self.client.get(reverse('admin_insumos'), {'orden': 'nombre', 'pagina': 2})
        self.assertContains(segunda, 'Producto 24')


# --------------------------------------------------------- piezas sueltas


class PiezasSueltasTests(TestCase):
    def peticion(self, **consulta):
        return RequestFactory().get('/panel-admin/predios/', consulta)

    def test_confirmacion_escrita_sin_importar_mayusculas_ni_espacios(self):
        self.assertTrue(confirmacion_correcta('  fundo   ANA ', 'Fundo Ana'))
        self.assertFalse(confirmacion_correcta('Fundo Anas', 'Fundo Ana'))
        self.assertFalse(confirmacion_correcta('', 'Fundo Ana'))
        self.assertFalse(confirmacion_correcta(None, 'Fundo Ana'))
        self.assertFalse(confirmacion_correcta('', ''))  # sin texto esperado nunca se confirma

    def test_que_se_escribe_segun_cuantos_se_eliminan(self):
        ana = User(username='ana@example.com', email='ana@example.com')
        self.assertEqual(texto_a_escribir('usuarios', [ana]), 'ana@example.com')
        self.assertEqual(texto_a_escribir('usuarios', [ana, ana]), 'ELIMINAR')

    def test_describir_omite_los_ceros_y_usa_singular_y_plural(self):
        self.assertEqual(
            describir({'predios': 0, 'potreros': 2, 'temporadas': 1, 'actividades': 0, 'calculos': 3}),
            ['2 potreros', '1 temporada de cultivo', '3 cálculos guardados'],
        )
        self.assertEqual(describir({'potreros': 0}), [])

    def test_concordancia_de_los_mensajes(self):
        self.assertEqual(TIPOS['usuarios'].concordar('archivado', 1), 'archivada')
        self.assertEqual(TIPOS['usuarios'].concordar('archivado', 2), 'archivadas')
        self.assertEqual(TIPOS['predios'].concordar('archivado', 1), 'archivado')
        self.assertEqual(TIPOS['predios'].concordar('archivado', 2), 'archivados')

    def test_solo_se_ordena_por_las_columnas_que_la_vista_declara(self):
        opciones = {'nombre': ('nombre',), 'creado': ('creado',)}
        pedido = orden(self.peticion(orden='-nombre'), opciones, 'creado')
        self.assertEqual((pedido['clave'], pedido['descendente']), ('nombre', True))
        for malo in ('contrasena', '-password', 'nombre,pk', '--nombre', '__class__'):
            pedido = orden(self.peticion(orden=malo), opciones, 'creado')
            self.assertEqual(pedido['clave'], 'creado', malo)

    def test_volver_solo_a_pantallas_del_panel(self):
        defecto = '/panel-admin/predios/'
        propio = '/panel-admin/usuarios/?estado=inactivos'
        self.assertEqual(volver_seguro(self.peticion(volver=propio), defecto), propio)
        for malo in ('https://evil.example/', '//evil.example/', 'javascript:alert(1)', '/login/', 'panel-admin/x', ''):
            self.assertEqual(volver_seguro(self.peticion(volver=malo), defecto), defecto, malo)


class ListaTextoFieldTests(TestCase):
    def test_separa_por_lineas_comas_y_punto_y_coma_sin_repetidos(self):
        campo = ListaTextoField(required=False)
        self.assertEqual(campo.clean('Trigo, Maíz\n  maíz ;Avena'), ['Trigo', 'Maíz', 'Avena'])
        self.assertEqual(campo.clean(''), [])
        self.assertEqual(campo.prepare_value(['A', 'B']), 'A\nB')
