"""Cierra el acceso público (Supabase) a las tablas de la vinculación con Google creadas en 0027.

Igual que 0024, 0025 y 0026: RLS activado y REVOKE a anon/authenticated. Solo actúa en PostgreSQL; no cambia el
esquema de Django, por lo que no genera cambios de modelos.
"""

from django.db import migrations

TABLAS = ('core_identidadgoogle', 'core_reclamogoogleantiguo', 'core_eventovinculogoogle')


def cerrar_acceso_publico(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    for tabla in TABLAS:
        schema_editor.execute(f'ALTER TABLE {tabla} ENABLE ROW LEVEL SECURITY', params=None)
        schema_editor.execute(
            f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON TABLE {tabla} FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON TABLE {tabla} FROM authenticated';
    END IF;
END
$$
""",
            params=None,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0028_reconocer_cuentas_google_antiguas'),
    ]

    operations = [
        migrations.RunPython(cerrar_acceso_publico, migrations.RunPython.noop),
    ]
