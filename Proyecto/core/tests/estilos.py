"""Hojas de estilo leídas por las pruebas.

``predios.css`` se dividió en seis archivos (``predios-01-base.css`` … ``predios-06-compacto-registro.css``) que la
página carga en ese orden; las pruebas los leen juntos como si fueran el archivo original.
"""

from pathlib import Path

CSS_DIR = Path(__file__).resolve().parent.parent / 'static' / 'css'


def css_predios():
    return '\n'.join(hoja.read_text(encoding='utf-8') for hoja in sorted(CSS_DIR.glob('predios-0*.css')))
