"""Utilidades comunes a los informes PDF: cantidades, fechas y procedencia del dato."""

from decimal import Decimal, InvalidOperation

from .base import fecha, numero


def _decimal(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _cantidad(valor):
    cifra = _decimal(valor)
    return numero(valor, 3 if cifra is not None and abs(cifra) < 1 else 2)


def _procedencia(r):
    """Estado del dato y explicación de dónde sale la dosis, según el origen guardado con el cálculo."""
    origen = r.get('origin') or ('documented' if r.get('verified') else 'simulation')
    if origen == 'documented':
        fuente = r.get('source') or 'catálogo de AgroAsesor'
        verificada = f" (verificada el {fecha(_iso(r.get('source_date')))})" if r.get('source_date') else ''
        return (
            'ok',
            'Cálculo respaldado por información verificada',
            f'La dosis coincide con un valor documentado del catálogo. Fuente: {fuente}{verificada}.',
        )
    if origen == 'catalog':
        return (
            'aviso',
            'Dato de catálogo sin respaldo completo',
            'La dosis coincide con el catálogo, pero ese valor no tiene fuente, enlace y fecha de verificación '
            'completos. Úsalo como referencia, no como recomendación técnica.',
        )
    if origen == 'adjusted':
        return (
            'aviso',
            'Simulación: dosis ajustada por la persona',
            f"El catálogo indica {numero(r.get('catalog_dose'), 3)} {r.get('catalog_unit', '')}; el cálculo usó "
            f"{numero(r.get('dose'), 3)} {r.get('dose_unit', '')}, ingresado por la persona. "
            'No es una recomendación técnica.',
        )
    return (
        'aviso',
        'Simulación con datos ingresados por la persona',
        'El catálogo no tiene una dosis documentada para este cálculo; la dosis la ingresó la persona. '
        'El resultado es una simulación y no una recomendación agronómica.',
    )


def _iso(valor):
    from datetime import date

    try:
        return date.fromisoformat(str(valor)[:10])
    except ValueError:
        return None
