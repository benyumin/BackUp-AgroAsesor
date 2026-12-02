"""Formato de números a la chilena: punto para los miles y coma para los decimales (1.234,56)."""

from decimal import Decimal, InvalidOperation


def a_separadores_chilenos(texto):
    """Cambia «1,234.56» (formato de Python) por «1.234,56»."""
    return texto.replace(',', 'X').replace('.', ',').replace('X', '.')


def sin_ceros_sobrantes(texto):
    """Quita los ceros finales de los decimales y la coma si queda sola: «1,500» → «1,5» y «2,000» → «2»."""
    return texto.rstrip('0').rstrip(',')


def numero_chileno(valor, decimales):
    """Número en formato chileno (1.234,56) con hasta ``decimales`` decimales y sin ceros sobrantes."""
    try:
        cifra = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return '—'
    if not cifra.is_finite():
        return '—'
    redondeado = round(cifra, decimales)
    cuerpo = f'{redondeado:,.{decimales}f}' if decimales else f'{redondeado:,.0f}'
    cuerpo = a_separadores_chilenos(cuerpo)
    if decimales:
        cuerpo = sin_ceros_sobrantes(cuerpo)
    return '0' if cuerpo in {'-0', ''} else cuerpo
