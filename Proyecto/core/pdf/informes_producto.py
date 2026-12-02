"""Informe PDF de la ficha técnica de un producto del catálogo."""

from .base import ESTILOS, InformePDF, Paragraph


# ---------------------------------------------------------------------------------------------------------------
# Ficha de producto
# ---------------------------------------------------------------------------------------------------------------


def _valor_de_campo(campo):
    """Texto de un dato de la ficha para el PDF (el enlace se imprime, porque en papel no se puede tocar)."""
    valor, url, nota = campo['valor'], campo.get('url') or '', campo.get('nota') or ''
    if url:
        valor = url if valor == 'Ver documento' else f'{valor} · {url}'
    return f'{valor} ({nota})' if nota else valor


def informe_producto(producto, ficha, autor=''):
    """PDF de la ficha de un insumo del catálogo: las mismas cinco secciones, avisos y estados que la ficha web."""
    informe = InformePDF(
        f'Ficha técnica · {producto.nombre}',
        ficha['subtitulo'],
        referencia=f'Producto N.º {producto.pk} del catálogo de AgroAsesor',
        autor=autor,
    )
    aviso = ficha['aviso']
    if aviso:
        informe.estado(aviso['titulo'], aviso['nivel'], aviso['mensaje'])
    elif ficha['estados']:
        informe.estado(' · '.join(estado['texto'] for estado in ficha['estados']), 'ok')

    secciones = [seccion for seccion in ficha['secciones'] if seccion['campos'] or seccion['procedencia']]
    for numero_seccion, seccion in enumerate(secciones, start=1):
        contenido = [
            informe.datos(
                [(campo['etiqueta'], _valor_de_campo(campo)) for campo in seccion['campos']],
                columnas=1 if seccion['clave'] in {'seguridad', 'fuentes'} else 2,
            )
        ]
        if seccion['procedencia']:
            contenido.append(Paragraph('<b>Procedencia de los datos</b>', ESTILOS['subseccion']))
            contenido.append(
                informe.observaciones(
                    [
                        (
                            fuente['titulo'],
                            '\n'.join(
                                parte for parte in (fuente['detalle'], f"Datos: {fuente['datos']}", fuente['url']) if parte
                            ),
                            'neutro',
                        )
                        for fuente in seccion['procedencia']
                    ]
                )
            )
        if seccion['clave'] == 'fuentes' and ficha['etiqueta']:
            contenido.insert(0, informe.parrafo(f"{ficha['etiqueta']['titulo']}: {ficha['etiqueta']['texto'].lower()}."))
        for nota in (seccion['nota'], seccion['nota_seguridad']):
            if nota:
                contenido.append(informe.parrafo(nota, 'chico'))
        informe.seccion(seccion['titulo'], *contenido, numero_seccion=numero_seccion)
    return informe.generar()
