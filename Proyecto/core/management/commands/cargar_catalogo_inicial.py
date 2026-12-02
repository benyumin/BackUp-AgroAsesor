"""Carga INICIAL del catálogo desde data/*.csv (cultivos, zona, insumos de referencia…)."""

from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.management.commands.importar_catalogo import CSV_SECTIONS
from core.models import Cultivo


def archivos_catalogo(carpeta):
    return sorted(p for p in Path(carpeta).glob('*.csv') if p.stem.casefold() in CSV_SECTIONS)


class Command(BaseCommand):
    help = 'Carga el catálogo inicial (data/*.csv) solo si la base aún no tiene cultivos.'

    def add_arguments(self, parser):
        parser.add_argument('carpeta', nargs='?', default=str(Path(settings.BASE_DIR) / 'data'))
        parser.add_argument('--forzar', action='store_true', help='Vuelve a importar aunque la base ya tenga cultivos.')
        parser.add_argument('--simular', action='store_true', help='Valida y muestra el resultado sin guardar nada.')

    def handle(self, *args, **options):
        carpeta = Path(options['carpeta'])
        if not carpeta.is_dir():
            raise CommandError(f'No existe la carpeta {carpeta}.')
        if not archivos_catalogo(carpeta):
            raise CommandError(f'La carpeta {carpeta} no contiene CSV reconocidos.')
        if Cultivo.objects.exists() and not options['forzar']:
            self.stdout.write('El catálogo ya tiene datos: no se importa nada (usa --forzar para revisar los CSV de nuevo).')
            return

        salida = StringIO()
        argumentos = [str(carpeta)] + ([] if options['simular'] else ['--aplicar'])
        with transaction.atomic():
            call_command('importar_catalogo', *argumentos, stdout=salida)
        self.stdout.write(salida.getvalue().rstrip())
        if options['simular']:
            self.stdout.write(self.style.WARNING('Simulación: no se guardó nada.'))
        else:
            self.stdout.write(self.style.SUCCESS('Catálogo inicial cargado.'))
