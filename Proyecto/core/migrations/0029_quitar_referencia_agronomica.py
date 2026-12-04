"""Quita la tabla ``core_referenciaagronomica``: nunca tuvo datos y la página ya no la usa.

Las ventanas de siembra del catálogo y el evaluador de fechas dependían de ella, pero los CSV con que se
llenaba (``calendario.csv`` y ``rendimientos.csv``) traían solo los encabezados. Para no perder datos por
accidente, la migración se detiene si encuentra filas.
"""

from django.db import migrations


def exigir_tabla_vacia(apps, schema_editor):
    referencia = apps.get_model('core', 'ReferenciaAgronomica')
    filas = referencia.objects.using(schema_editor.connection.alias).count()
    if filas:
        raise RuntimeError(
            f'core_referenciaagronomica tiene {filas} fila(s): no se elimina para no perder datos. '
            'Respáldalas y vacía la tabla antes de aplicar esta migración.'
        )


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0028_reconocer_cuentas_google_antiguas'),
    ]

    operations = [
        migrations.RunPython(exigir_tabla_vacia, migrations.RunPython.noop),
        migrations.DeleteModel(name='ReferenciaAgronomica'),
    ]
