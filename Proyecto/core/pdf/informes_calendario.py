"""Informe PDF del calendario de siembra y cosecha de un cultivo."""

from .base import (
    ESTILOS,
    LINEA,
    VERDE,
    VERDE_SUAVE,
    InformePDF,
    Paragraph,
    Table,
    TableStyle,
    fecha,
    numero,
    texto,
)


MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
MESES_LARGOS = [
    'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
    'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
]


# ---------------------------------------------------------------------------------------------------------------
# Calendario de siembra
# ---------------------------------------------------------------------------------------------------------------


def _rango(mes_inicio, dia_inicio, mes_fin, dia_fin):
    if not mes_inicio or not mes_fin:
        return 'Sin ventana registrada'

    def punto(mes, dia):
        return f'{dia} de {MESES_LARGOS[mes - 1]}' if dia else MESES_LARGOS[mes - 1]

    return f'{punto(mes_inicio, dia_inicio)} – {punto(mes_fin, dia_fin)}'.capitalize()


def _meses(inicio, fin):
    if not inicio or not fin:
        return set()
    if inicio <= fin:
        return set(range(inicio, fin + 1))
    return set(range(inicio, 13)) | set(range(1, fin + 1))


def _barra_meses(informe, referencia):
    """Tabla de 12 meses con las ventanas de siembra (verde) y cosecha (verde claro)."""
    siembra = _meses(referencia.siembra_inicio_mes, referencia.siembra_fin_mes)
    cosecha = _meses(referencia.cosecha_inicio_mes, referencia.cosecha_fin_mes)
    ancho_rotulo = 22 * 2.834645669
    ancho_mes = (informe.ancho_util - ancho_rotulo) / 12
    filas = [
        [''] + [Paragraph(f'<para alignment="center">{m}</para>', ESTILOS['etiqueta']) for m in MESES],
        [Paragraph('<b>Siembra</b>', ESTILOS['celda'])] + [''] * 12,
        [Paragraph('<b>Cosecha</b>', ESTILOS['celda'])] + [''] * 12,
    ]
    tabla = Table(filas, colWidths=[ancho_rotulo] + [ancho_mes] * 12, rowHeights=[14, 16, 16])
    estilo = [
        ('GRID', (1, 1), (-1, -1), 0.5, LINEA),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
    ]
    estilo += [('BACKGROUND', (m, 1), (m, 1), VERDE) for m in siembra]
    estilo += [('BACKGROUND', (m, 2), (m, 2), VERDE_SUAVE) for m in cosecha]
    estilo += [('LINEBELOW', (m, 2), (m, 2), 2, VERDE) for m in cosecha]
    tabla.setStyle(TableStyle(estilo))
    return tabla


def informe_calendario(referencia, anio, autor=''):
    """PDF de una referencia del calendario de siembra (cultivo + zona)."""
    verificada = referencia.tiene_fuente_verificada
    informe = InformePDF(
        f'Calendario de siembra · {referencia.cultivo.nombre}',
        f'{referencia.zona.nombre} · temporada {anio}',
        referencia=f'Referencia agronómica N.º {referencia.pk}',
        autor=autor,
    )
    if verificada:
        informe.estado('Referencia verificada con fuente', 'ok')
    else:
        informe.estado(
            'Referencia de demostración, sin fuente verificada',
            'aviso',
            'Las fechas y textos de esta referencia no tienen una fuente oficial registrada. Úsalos solo como guía.',
        )
    informe.seccion(
        'Cultivo y zona',
        informe.datos(
            [
                ('Cultivo', referencia.cultivo.nombre),
                ('Variedad', referencia.variedad or 'Referencia general'),
                ('Zona', referencia.zona.nombre),
                ('Año de la referencia', referencia.anio_referencia or 'General (todos los años)'),
                ('Nombre científico', referencia.nombre_cientifico or None),
                ('Familia botánica', referencia.familia_botanica or None),
                ('Tipo de cultivo', referencia.tipo_cultivo or None),
                ('Profundidad de siembra', referencia.profundidad_siembra or None),
            ]
        ),
        numero_seccion=1,
    )
    informe.seccion(
        'Ventanas de siembra y cosecha',
        _barra_meses(informe, referencia),
        informe.datos(
            [
                (
                    'Siembra',
                    _rango(
                        referencia.siembra_inicio_mes,
                        referencia.siembra_inicio_dia,
                        referencia.siembra_fin_mes,
                        referencia.siembra_fin_dia,
                    ),
                ),
                (
                    'Cosecha',
                    _rango(
                        referencia.cosecha_inicio_mes,
                        referencia.cosecha_inicio_dia,
                        referencia.cosecha_fin_mes,
                        referencia.cosecha_fin_dia,
                    ),
                ),
                (
                    'Duración del ciclo',
                    f'{referencia.duracion_ciclo_dias} días' if referencia.duracion_ciclo_dias else None,
                ),
                (
                    'Rendimiento de referencia',
                    f'{numero(referencia.rendimiento_ton_ha, 2)} ton/ha'
                    if referencia.rendimiento_ton_ha is not None
                    else None,
                ),
            ]
        ),
        numero_seccion=2,
    )
    agronomia = [
        ('Condiciones de siembra', referencia.condicion_siembra),
        ('Requerimientos', referencia.requerimientos),
        ('Etapas fenológicas', referencia.etapas_fenologicas),
        ('Condiciones de crecimiento', referencia.condiciones_crecimiento),
        ('Manejo general', referencia.manejo_general),
        ('Indicadores de madurez', referencia.indicadores_madurez),
        ('Consideraciones de cosecha', referencia.consideraciones_cosecha),
        ('Plagas', referencia.plagas),
        ('Enfermedades', referencia.enfermedades),
        ('Malezas', referencia.malezas),
        ('Manejo integrado', referencia.manejo_integrado),
    ]
    agronomia = [(t, v) for t, v in agronomia if v]
    if agronomia:
        informe.seccion(
            'Información agronómica',
            *[
                bloque
                for titulo, valor in agronomia
                for bloque in (Paragraph(texto(titulo), ESTILOS['subseccion']), informe.parrafo(valor))
            ],
            numero_seccion=3,
            dividir=True,
        )
    fuente = (
        [
            ('Institución', referencia.institucion_fuente),
            ('Documento', referencia.documento_fuente),
            ('Enlace', referencia.url_fuente),
            ('Fecha de consulta', fecha(referencia.fecha_consulta_fuente)),
        ]
        if verificada
        else [('Fuente', 'Sin fuente verificada registrada')]
    )
    informe.seccion('Fuente de la información', informe.datos(fuente, columnas=1), numero_seccion=4 if agronomia else 3)
    return informe.generar()
