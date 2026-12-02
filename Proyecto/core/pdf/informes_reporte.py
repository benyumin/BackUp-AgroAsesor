"""Informe PDF de los reportes (resumen, cuaderno de campo, historial de cultivos y cálculos)."""

from .base import InformePDF


# ---------------------------------------------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------------------------------------------


def informe_reporte(titulo, descripcion, columnas, filas, filtros, autor='', indicadores=None):
    """PDF de un reporte (resumen, cuaderno de campo, historial de cultivos o cálculos) con sus filtros."""
    informe = InformePDF(titulo, descripcion, horizontal=len(columnas) > 8, autor=autor,
                         referencia=f'{len(filas)} registro(s)')
    informe.seccion('Filtros aplicados', informe.datos(filtros, columnas=4 if len(columnas) > 8 else 2), numero_seccion=1)
    numero_seccion = 2
    if indicadores:
        informe.seccion('Indicadores', informe.datos(indicadores, columnas=4), numero_seccion=numero_seccion)
        numero_seccion += 1
    informe.seccion('Detalle', informe.tabla(columnas, filas), numero_seccion=numero_seccion, dividir=True)
    return informe.generar()
