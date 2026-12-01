"""Contenido de cada informe PDF de AgroAsesor.

Cada función recibe datos reales ya guardados (un ``CalculoAgricola``, una ``ReferenciaAgronomica``, un ``Insumo``
o las filas de un reporte) y devuelve los ``bytes`` del PDF. No calcula nada nuevo: muestra lo que se guardó.
No se inventan fuentes ni recomendaciones: si un dato no tiene fuente verificada, el informe lo dice.
"""

from .informes_calculo import informe_calculo
from .informes_calendario import informe_calendario
from .informes_producto import informe_producto
from .informes_reporte import informe_reporte

__all__ = ['informe_calculo', 'informe_calendario', 'informe_producto', 'informe_reporte']
