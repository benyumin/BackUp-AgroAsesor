"""Revisa cuántas cuentas entrarían en la lista cerrada de cuentas Google antiguas (migración 0028). NUNCA escribe.

Usa exactamente los criterios de la migración y solo muestra recuentos (sin correos ni nombres). En PostgreSQL la
consulta corre en una transacción de solo lectura. Sirve antes de migrar (aunque la 0027 aún no exista) y después.

Uso:
    python manage.py cuentas_google_antiguas
"""

import importlib

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction

migracion = importlib.import_module('core.migrations.0028_reconocer_cuentas_google_antiguas')

MOTIVOS = {
    'tiene_contrasena': 'tiene contraseña (cuenta tradicional o ya creó una)',
    'desactivada': 'desactivada',
    'privilegiada': 'administradora (se vincula con confirmación)',
    'anterior_a_google': 'creada antes de que existiera el registro con Google',
    'sin_correo': 'sin correo',
    'correo_repetido': 'correo repetido en otra cuenta',
    'sin_ficha': 'sin ficha de agricultor',
    'sin_aceptacion': 'sin aceptación de la política',
    'ya_vinculada': 'ya vinculada con Google',
}


class Command(BaseCommand):
    help = 'Muestra (sin escribir nada) cuántas cuentas reconocería la lista de cuentas Google antiguas.'

    def handle(self, *args, **options):
        tablas = set(connection.introspection.table_names())
        nuevas = {'core_identidadgoogle', 'core_reclamogoogleantiguo'} <= tablas
        with transaction.atomic():
            if connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION READ ONLY')
            elegibles, excluidas = migracion.clasificar(apps, con_tablas_nuevas=nuevas)
            reclamos = apps.get_model('core', 'ReclamoGoogleAntiguo')
            en_lista = reclamos.objects.count() if nuevas else None
            usados = reclamos.objects.filter(usado_en__isnull=False).count() if nuevas else None
            transaction.set_rollback(True)
        self.stdout.write(f'Cuentas revisadas: {len(elegibles) + sum(excluidas.values())}')
        self.stdout.write(self.style.SUCCESS(f'Entrarían en la lista: {len(elegibles)}'))
        for clave, texto in MOTIVOS.items():
            if excluidas[clave]:
                self.stdout.write(f'  fuera de la lista: {excluidas[clave]:>4}  {texto}')
        if nuevas:
            self.stdout.write(f'Ya en la lista (migración aplicada): {en_lista} · reclamadas: {usados}')
        else:
            self.stdout.write('La migración 0027 aún no está aplicada en esta base.')
