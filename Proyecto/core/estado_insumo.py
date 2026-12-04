"""Estados de un producto del catálogo, separados en cuatro conceptos independientes.

- Procedencia: de dónde viene el registro (lista orgánica SAG, planilla de plaguicidas SAG o carga manual).
- Estado SAG: si sigue en la última lista oficial importada (``en_lista_vigente`` / ``en_planilla_vigente``).
- Ficha técnica: si alguien comprobó los antecedentes (``estado_verificacion``) y si los campos básicos están.
- Dosis: documentada con fuente (``Insumo.dosis_con_fuente``) o no.

Estar en una lista SAG no verifica la ficha técnica ni la dosis. ``Insumo.vigente`` (vigencia en AgroAsesor) no se
mezcla con la vigencia en el SAG. Para evitar consultas por fila, cargar con ``CON_REGISTROS_SAG``.
"""

from django.db.models import Q

CON_REGISTROS_SAG = ('registro_sag', 'registro_plaguicida')

PROCEDENCIAS = {
    'sag_organica': 'SAG (lista orgánica)',
    'sag_plaguicidas': 'SAG (plaguicidas)',
    'manual': 'Manual / otras fuentes',
}
ESTADOS_SAG = {'vigente': 'Vigente', 'historico': 'Histórico', 'sin_registro': 'Sin registro SAG'}
ESTADOS_FICHA = {
    'verificada': 'Verificada',
    'pendiente': 'Pendiente de verificación',
    'incompleta': 'Información incompleta',
    'restringida': 'Restringida',
    'cancelada': 'Cancelada',
}
ESTADOS_DOSIS = {'documentada': 'Documentada con fuente', 'no_documentada': 'No documentada'}
# Insignia discreta por estado (clases que ya usa el panel: ok, aviso, apagado, peligro).
INSIGNIAS = {
    'vigente': 'ok', 'historico': 'apagado', 'sin_registro': 'apagado',
    'verificada': 'ok', 'pendiente': 'aviso', 'incompleta': 'aviso', 'restringida': 'aviso', 'cancelada': 'aviso',
    'documentada': 'ok', 'no_documentada': 'apagado',
}

FILTRO_ESTADO_SAG = {
    'vigente': Q(registro_sag__en_lista_vigente=True) | Q(registro_plaguicida__en_planilla_vigente=True),
    'historico': Q(registro_sag__en_lista_vigente=False) | Q(registro_plaguicida__en_planilla_vigente=False),
    'sin_registro': Q(registro_sag__isnull=True, registro_plaguicida__isnull=True),
}


def _registro(insumo, nombre):
    try:
        return getattr(insumo, nombre)
    except AttributeError:  # RelatedObjectDoesNotExist hereda de AttributeError
        return None


def _faltantes(insumo):
    """Antecedentes básicos que el producto no tiene, según su tipo (solo campos que existen en el modelo)."""
    faltan = []
    if not (insumo.fuente_url or insumo.fuente_nombre):
        faltan.append('fuente')
    if insumo.tipo_id and insumo.tipo.nombre.casefold() == 'semilla':
        campos = [('germinacion_pct', 'germinación'), ('pureza_pct', 'pureza'), ('peso_mil_semillas_g', 'peso de mil semillas')]
    elif insumo.es_fitosanitario:
        campos = [('fabricante', 'titular'), ('ingrediente_activo', 'ingrediente activo'),
                  ('numero_autorizacion_sag', 'N° de autorización SAG')]
    else:
        campos = [('fabricante', 'fabricante'), ('composicion_nutricional', 'composición')]
    faltan += [texto for campo, texto in campos if getattr(insumo, campo) in (None, '')]
    return faltan


def estados(insumo):
    organica = _registro(insumo, 'registro_sag')
    plaguicida = _registro(insumo, 'registro_plaguicida')
    if organica:
        procedencia, en_lista = 'sag_organica', organica.en_lista_vigente
    elif plaguicida:
        procedencia, en_lista = 'sag_plaguicidas', plaguicida.en_planilla_vigente
    else:
        procedencia, en_lista = 'manual', None
    estado_sag = 'sin_registro' if en_lista is None else ('vigente' if en_lista else 'historico')

    faltan = _faltantes(insumo)
    if insumo.estado_verificacion == 'restricted':
        ficha = 'restringida'
    elif insumo.estado_verificacion == 'cancelled':
        ficha = 'cancelada'
    elif insumo.estado_verificacion == 'verified':
        ficha = 'verificada'
    else:
        ficha = 'incompleta' if faltan else 'pendiente'
    dosis = 'documentada' if insumo.dosis_con_fuente else 'no_documentada'
    return {
        'procedencia': procedencia,
        'procedencia_texto': PROCEDENCIAS[procedencia],
        'sag': estado_sag,
        'sag_texto': ESTADOS_SAG[estado_sag],
        'ficha': ficha,
        'ficha_texto': ESTADOS_FICHA[ficha],
        'faltan': faltan,
        'dosis': dosis,
        'dosis_texto': ESTADOS_DOSIS[dosis],
    }


def insignia(clave):
    return INSIGNIAS.get(clave, '')
