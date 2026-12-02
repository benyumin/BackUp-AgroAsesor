"""Cierra el acceso público (Supabase) a TODAS las tablas de la base y deja cerradas las que se creen después.

Las migraciones 0024, 0025, 0026 y 0029 cerraron una por una las tablas nuevas, pero las 26 anteriores seguían
legibles y escribibles por la API pública (roles ``anon`` y ``authenticated``): usuarios y hashes de contraseña,
sesiones, fichas de agricultores, predios y potreros, catálogo, etc. Esta migración:

1. Activa RLS en todas las tablas de ``public`` que pertenecen al rol que migra.
2. Quita a ``anon`` y ``authenticated`` todos los permisos sobre tablas y secuencias de ``public``.
3. Cambia los permisos por defecto de ``public`` para que las tablas futuras ya nazcan cerradas.

Django y Flask se conectan con el rol dueño de las tablas, que no pasa por RLS (``postgres`` en Supabase), así que
no les afecta: las tablas SAG ya funcionan así desde la 0025. ``service_role`` conserva sus permisos.

Solo actúa en PostgreSQL y solo si existen los roles ``anon``/``authenticated`` (SQLite, usado en las pruebas, y un
PostgreSQL común no los tienen). No cambia el esquema de Django, por lo que no genera cambios de modelos. No se
revierte: volver a abrir el acceso público sería reintroducir el problema.
"""

from django.db import migrations

CERRAR_ACCESO_PUBLICO = """
DO $$
DECLARE
    tabla text;
    rol text;
BEGIN
    FOR tabla IN
        SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tableowner = current_user
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tabla);
    END LOOP;

    FOREACH rol IN ARRAY ARRAY['anon', 'authenticated']
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = rol) THEN
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', rol);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', rol);
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', rol);
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %I', rol);
        END IF;
    END LOOP;
END
$$
"""


def cerrar_acceso_publico(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(CERRAR_ACCESO_PUBLICO, params=None)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0029_rls_tablas_google'),
    ]

    operations = [
        migrations.RunPython(cerrar_acceso_publico, migrations.RunPython.noop),
    ]
