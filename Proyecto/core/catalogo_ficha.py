"""Presentación del catálogo de productos: tarjetas de categoría, tarjetas de producto, ficha técnica y paginación.

Aquí se decide QUÉ se muestra y CON QUÉ palabras, para que la página, el PDF y las pruebas cuenten lo mismo.
No se consulta la base de datos ni se dibuja HTML. Regla de oro: un dato que no existe se explica (y de dónde
debería venir), no se inventa ni se rellena con «--» o «No registrado».
"""

from django.core.exceptions import ObjectDoesNotExist

from .catalog import CATEGORY_LABELS, category_key
from .sag import NOMBRE_LISTA_SAG
from .sag_plaguicidas import NOMBRE_PLANILLA
from .templatetags.agro_assets import cifra as formato_cl

# ---------------------------------------------------------------------------------------------------------------
# Las cinco categorías del catálogo
# ---------------------------------------------------------------------------------------------------------------

GRUPOS = (
    {'clave': 'fertilizantes', 'nombre': 'Fertilizantes', 'icono': 'flask-conical',
     'nota': 'Incluye enmiendas de suelo', 'categorias': ('fertilizer',)},
    {'clave': 'bioestimulantes', 'nombre': 'Bioestimulantes', 'icono': 'sparkles',
     'nota': '', 'categorias': ('biostimulant',)},
    {'clave': 'fitosanitarios', 'nombre': 'Fitosanitarios', 'icono': 'spray-can',
     'nota': 'Herbicidas, fungicidas e insecticidas', 'categorias': ('herbicide', 'fungicide', 'insecticide')},
    {'clave': 'semillas', 'nombre': 'Semillas', 'icono': 'sprout', 'nota': '', 'categorias': ('seed',)},
    {'clave': 'otros', 'nombre': 'Otros insumos', 'icono': 'package',
     'nota': 'Otros usos declarados', 'categorias': ('other',)},
)
GRUPO_POR_CATEGORIA = {cat: grupo['clave'] for grupo in GRUPOS for cat in grupo['categorias']}
CLAVES_DE_GRUPO = [grupo['clave'] for grupo in GRUPOS]
SUBTIPOS = ('herbicide', 'fungicide', 'insecticide')


def normalizar_categoria(valor):
    """``(grupo, subtipo)`` de lo que llega en ``?categoria=``: acepta también las claves antiguas (herbicide, seed…)."""
    if valor in CLAVES_DE_GRUPO:
        return valor, ''
    if valor in GRUPO_POR_CATEGORIA:
        return GRUPO_POR_CATEGORIA[valor], (valor if valor in SUBTIPOS else '')
    return '', ''


# ---------------------------------------------------------------------------------------------------------------
# Textos que se dicen siempre igual
# ---------------------------------------------------------------------------------------------------------------

FRASE_LISTA_VIGENTE = 'Producto incluido en la lista SAG orgánica vigente.'
FRASE_SIN_DOSIS = 'La fuente consultada no documenta una dosis de aplicación.'
FRASE_ETIQUETA = 'Consulte la etiqueta o ficha técnica autorizada antes de utilizarlo.'
FRASE_HISTORICA_LISTA = 'Este producto conserva su registro histórico, pero ya no figura en la lista SAG vigente.'
FRASE_HISTORICA_PLANILLA = 'Este producto conserva su registro histórico, pero ya no figura en la planilla SAG vigente.'

MOTIVOS = {
    'no_informado_sag': 'No informado por el SAG',
    'no_disponible_fuente': 'No disponible en la fuente consultada',
    'no_aplica': 'No aplica',
    'pendiente': 'Pendiente de verificación',
}
LEYENDA = (
    (MOTIVOS['no_informado_sag'], 'La lista o planilla oficial del SAG no trae este dato.'),
    (MOTIVOS['no_disponible_fuente'],
     'La fuente registrada para este producto (etiqueta, fabricante, INIA…) no lo documenta.'),
    (MOTIVOS['no_aplica'], 'Este dato no corresponde a este tipo de producto.'),
    (MOTIVOS['pendiente'], 'Falta registrarlo o verificarlo con una fuente confiable, como la etiqueta autorizada.'),
)
SECCIONES = (
    ('identificacion', 'Identificación'),
    ('uso', 'Uso documentado'),
    ('dosis', 'Dosis y aplicación'),
    ('seguridad', 'Seguridad y medio ambiente'),
    ('fuentes', 'Fuentes y vigencia'),
)
NOTA_LISTA = ('La lista SAG orgánica indica que el insumo figura entre los aceptados para producción orgánica. '
              'No fija una dosis ni autoriza una aplicación en particular.')
NOTA_PLANILLA = ('El registro SAG autoriza el producto, pero la planilla no informa cultivos, dosis ni carencia: '
                 'esos datos están en la etiqueta autorizada.')
NOTA_SEGURIDAD = ('Usa el equipo de protección indicado en la etiqueta, respeta carencia y reingreso, y realiza triple '
                  'lavado de envases. Este resumen no reemplaza la etiqueta autorizada.')
NOTA_VERIFICACION_SAG = ('Los datos vienen del registro oficial del SAG; AgroAsesor no ha verificado datos técnicos '
                         'adicionales.')
NOTA_VERIFICACION_PROPIA = 'AgroAsesor aún no ha verificado este producto con una fuente confiable.'
PIE = 'Información orientativa; verifica la etiqueta vigente y consulta a un profesional.'
URL_SAG_PLAGUICIDAS = 'https://www.sag.gob.cl/plaguicidas'
ESTADOS_DE_VERIFICACION = {
    'unverified': 'Información no verificada',
    'verified': 'Verificado con fuente',
    'restricted': 'Restringido',
    'cancelled': 'Registro cancelado',
}


# ---------------------------------------------------------------------------------------------------------------
# Pequeñas ayudas
# ---------------------------------------------------------------------------------------------------------------


def fecha_cl(fecha):
    return fecha.strftime('%d/%m/%Y') if fecha else ''


def _texto(valor):
    return ' '.join(str(valor).split()) if valor not in (None, '') else ''


def _lineas(valor, separador='; '):
    """Texto de varias líneas en una sola: «A\\nB» → «A; B»."""
    partes = [parte.strip() for parte in str(valor or '').replace('\r', '').split('\n')]
    return separador.join(parte for parte in partes if parte)


def _partes(valor):
    """Líneas de un texto de varias líneas, sin vacías: «A\\nB» → ['A', 'B']."""
    return [parte.strip() for parte in str(valor or '').replace('\r', '').split('\n') if parte.strip()]


def _unir_ni(partes):
    partes = list(partes)
    if len(partes) > 1:
        return ', '.join(partes[:-1]) + ' ni ' + partes[-1]
    return partes[0] if partes else ''


def _registro(insumo, relacion):
    try:
        return getattr(insumo, relacion)
    except ObjectDoesNotExist:
        return None


def _lista_de_texto(valor):
    return [_texto(item) for item in valor if _texto(item)] if isinstance(valor, (list, tuple)) else []


def _cantidad(valor, unidad, decimales=3):
    if valor is None:
        return ''
    return f'{formato_cl(valor, decimales)} {unidad}'.strip()


class _Producto:
    """Lo que cualquier vista necesita saber de un insumo, calculado una sola vez."""

    def __init__(self, insumo):
        self.p = insumo
        self.lista = _registro(insumo, 'registro_sag')
        self.plag = _registro(insumo, 'registro_plaguicida')
        self.categoria = category_key(insumo.tipo.nombre)
        self.etiqueta_categoria = CATEGORY_LABELS[self.categoria]
        self.fito = insumo.es_fitosanitario
        self.semilla = self.categoria == 'seed'
        self.estado = insumo.estado_verificacion
        self.vigente = insumo.vigente_en
        if insumo.dosis_con_fuente:
            self.dosis = 'verificada'
        elif insumo.dosis_hectarea:
            self.dosis = 'sin_verificar'
        else:
            self.dosis = 'sin_dosis'
        # ¿De dónde debería venir un dato que falta? Define con qué palabras se dice que no está.
        if self.lista or self.plag:
            self.motivo = 'no_informado_sag'
        elif insumo.fuente_nombre or insumo.dosis_fuente or self.estado == 'verified':
            self.motivo = 'no_disponible_fuente'
        else:
            self.motivo = 'pendiente'

    @property
    def historico(self):
        return bool(
            (self.lista and not self.lista.en_lista_vigente) or (self.plag and not self.plag.en_planilla_vigente)
        )

    @property
    def bloqueado(self):
        return self.estado in ('cancelled', 'restricted')

    def chip_sag(self):
        if self.lista:
            if self.lista.en_lista_vigente:
                return ('ok', 'Lista SAG orgánica vigente')
            return ('aviso', 'Ya no figura en la lista SAG')
        if self.plag:
            numero = self.plag.numero_sag
            if self.plag.en_planilla_vigente:
                return ('ok', f'Registro SAG vigente · N° {numero}')
            return ('aviso', f'Ya no figura en la planilla SAG · N° {numero}')
        return None

    def chip_dosis(self):
        return {
            'verificada': ('ok', 'Dosis verificada'),
            'sin_verificar': ('aviso', 'Dosis pendiente de verificación'),
            'sin_dosis': ('aviso', 'Sin dosis documentada'),
        }[self.dosis]

    def chips(self, completo=False):
        """Estados que lleva el producto, en orden: lista o planilla del SAG, dosis y, si corresponde, alertas."""
        chips = [chip for chip in (self.chip_sag(), self.chip_dosis()) if chip]
        if completo and self.estado == 'verified':
            chips.append(('ok', ESTADOS_DE_VERIFICACION['verified']))
        if self.estado == 'cancelled':
            chips.append(('alerta', ESTADOS_DE_VERIFICACION['cancelled']))
        elif self.estado == 'restricted':
            chips.append(('alerta', 'Uso restringido'))
        if not self.vigente and not self.historico:
            chips.append(('alerta', 'No vigente'))
        return chips


# ---------------------------------------------------------------------------------------------------------------
# Tarjeta de producto (lista del catálogo)
# ---------------------------------------------------------------------------------------------------------------


def tarjeta_producto(insumo):
    """Lo que dice la tarjeta: categoría, datos (solo los que existen) y estados. Nunca inventa ni rellena."""
    v = _Producto(insumo)
    p = insumo
    datos = []
    if v.plag:
        datos.append(('Titular de la autorización', _texto(v.plag.titular or p.fabricante)))
        datos.append(('Ingrediente activo', _lineas(v.plag.sustancias_activas or p.ingrediente_activo)))
    elif v.lista:
        datos.append(('Fabricante / distribuidor', _texto(v.lista.fabricante or p.fabricante)))
        datos.append(('Sustancia activa', _lineas(v.lista.sustancia_activa or p.composicion_nutricional)))
    elif v.semilla:
        datos.append(('Variedad', _texto(p.variedad_semilla)))
    else:
        datos.append(('Fabricante', _texto(p.fabricante)))
        if p.ingrediente_activo:
            datos.append(('Ingrediente activo', _lineas(p.ingrediente_activo)))
        if p.composicion_nutricional:
            datos.append(('Composición', _lineas(p.composicion_nutricional)))
    return {
        'categoria': v.etiqueta_categoria,
        'datos': [(etiqueta, valor) for etiqueta, valor in datos if valor],
        'estados': [{'tono': tono, 'texto': texto} for tono, texto in v.chips()],
    }


# ---------------------------------------------------------------------------------------------------------------
# Ficha técnica
# ---------------------------------------------------------------------------------------------------------------


class _Seccion:
    def __init__(self, clave, titulo, motivo):
        self.clave, self.titulo, self.motivo = clave, titulo, motivo
        self.campos, self.nota, self.nota_seguridad = [], '', ''
        self._faltantes = {}  # motivo -> {'datos': [...], 'nota': '', 'enlace': None}

    def campo(self, etiqueta, valor, ancho=False, tono='', nota='', url='', lineas=None):
        """Agrega un dato solo si tiene contenido. ``lineas`` (varias líneas) se dibuja como lista."""
        partes = [_texto(parte) for parte in (lineas or []) if _texto(parte)]
        valor = '; '.join(partes) if partes else _texto(valor)
        if valor:
            self.campos.append({'etiqueta': etiqueta, 'valor': valor, 'ancho': ancho, 'tono': tono, 'nota': nota,
                                'url': url, 'lineas': partes if len(partes) > 1 else []})
        return bool(valor)

    def falta(self, *etiquetas, motivo=None, nota='', enlace=None):
        grupo = self._faltantes.setdefault(motivo or self.motivo, {'datos': [], 'nota': '', 'enlace': None})
        grupo['datos'].extend(etiquetas)
        grupo['nota'] = grupo['nota'] or nota
        grupo['enlace'] = grupo['enlace'] or enlace

    @property
    def sin_nada(self):
        return not self.campos and not self._faltantes

    def como_dict(self, procedencia=None):
        faltantes = [
            {'estado': motivo, 'mensaje': MOTIVOS[motivo], 'datos': ' · '.join(grupo['datos']) + '.',
             'nota': grupo['nota'], 'enlace': grupo['enlace']}
            for motivo, grupo in self._faltantes.items()
        ]
        return {'clave': self.clave, 'titulo': self.titulo, 'campos': self.campos, 'faltantes': faltantes,
                'nota': self.nota, 'nota_seguridad': self.nota_seguridad, 'procedencia': procedencia or []}


def _fuente_propia(p):
    """La fuente que registró el administrador para el producto; la que puso la importación del SAG no cuenta (se
    cita aparte, con su fecha y su archivo)."""
    nombre = str(p.fuente_nombre or '')
    if nombre.startswith((NOMBRE_LISTA_SAG, NOMBRE_PLANILLA)):
        nombre = ''
    return nombre or str(p.dosis_fuente or '')


def _procedencia(v):
    p = v.p
    fuentes = []
    if v.lista:
        datos = ['nombre comercial', 'fabricante o distribuidor', 'sustancia activa', 'función declarada']
        if v.lista.fecha_autorizacion:
            datos.append('fecha de autorización')
        if _texto(v.lista.observaciones):
            datos.append('observaciones del SAG')
        fuentes.append({
            'titulo': NOMBRE_LISTA_SAG, 'url': v.lista.url_fuente,
            'detalle': f'Actualización del {fecha_cl(v.lista.fecha_lista)} · archivo {v.lista.archivo_fuente}',
            'datos': ', '.join(datos),
        })
    if v.plag:
        datos = ['nombre comercial', 'titular de la autorización', 'ingrediente activo', 'concentración',
                 'número de autorización', 'años de autorización y vencimiento']
        fuentes.append({
            'titulo': NOMBRE_PLANILLA, 'url': v.plag.url_fuente,
            'detalle': f'Planilla del {fecha_cl(v.plag.fecha_planilla)} · archivo {v.plag.archivo_fuente}',
            'datos': ', '.join(datos),
        })
        fuentes.append({
            'titulo': 'SAG · Planilla resumida de plaguicidas autorizados', 'url': v.plag.url_fuente,
            'detalle': 'Se cruza con la planilla general por el número SAG', 'datos': 'aptitud, formulación',
        })
    propia = _fuente_propia(p)
    if not (v.lista or v.plag) or propia:
        datos = ['nombre comercial']
        if p.fabricante:
            datos.append('fabricante')
        if p.dosis_hectarea:
            datos.append('dosis')
        if p.presentacion_cantidad:
            datos.append('presentación')
        if any(x is not None for x in (p.nitrogeno_pct, p.fosforo_p2o5_pct, p.potasio_k2o_pct)):
            datos.append('contenido de nutrientes')
        if p.ingrediente_activo:
            datos.append('ingrediente activo')
        if propia:
            fuentes.append({
                'titulo': propia, 'url': p.fuente_url,
                'detalle': 'Fuente registrada en el catálogo para estos datos', 'datos': ', '.join(datos),
            })
        else:
            fuentes.append({
                'titulo': 'Catálogo de AgroAsesor', 'url': '',
                'detalle': 'Registro del administrador, sin una fuente externa registrada', 'datos': ', '.join(datos),
            })
    return fuentes


def _aviso(v):
    """Como máximo un aviso por ficha: rojo si el producto no se puede usar, amarillo si falta un dato real."""
    p = v.p
    if v.estado == 'cancelled':
        return {'nivel': 'alerta', 'titulo': 'Registro cancelado',
                'mensaje': 'El estado del registro es «Registro cancelado»: no se usa en los cálculos de AgroAsesor.'}
    if v.estado == 'restricted':
        return {'nivel': 'alerta', 'titulo': 'Producto con uso restringido',
                'mensaje': 'El producto figura con uso restringido: no se usa en los cálculos de AgroAsesor. '
                           'Revisa las restricciones en la etiqueta autorizada.'}
    if not v.vigente:
        return {'nivel': 'alerta', 'titulo': 'Producto no vigente',
                'mensaje': 'Este producto está marcado como no vigente: no se usa en los cálculos de AgroAsesor.'}
    sin_dosis = v.dosis == 'sin_dosis'
    a_verificar = v.dosis == 'sin_verificar'
    if v.fito:
        faltan = []
        if sin_dosis:
            faltan.append('una dosis de aplicación')
        elif a_verificar:
            faltan.append('una dosis de aplicación verificada')
        if not _lista_de_texto(p.cultivos_autorizados):
            faltan.append('los cultivos autorizados')
        if not _lista_de_texto(p.objetivos_control):
            faltan.append('los objetivos de control')
        if not p.periodo_carencia:
            faltan.append('el período de carencia')
        if not p.tiempo_reingreso:
            faltan.append('el tiempo de reingreso')
        if not faltan:
            return None
        if v.plag:
            if v.plag.en_planilla_vigente:
                inicio = f'Plaguicida con registro SAG vigente (N° {v.plag.numero_sag}). '
            else:
                inicio = FRASE_HISTORICA_PLANILLA + ' '
            mensaje = f'{inicio}La fuente consultada no documenta {_unir_ni(faltan)}. {FRASE_ETIQUETA}'
        else:
            mensaje = f'Este producto no tiene registrados {_unir_ni(faltan)}. {FRASE_ETIQUETA}'
        return {'nivel': 'aviso', 'titulo': 'Información pendiente de verificar', 'mensaje': mensaje}
    if not (sin_dosis or a_verificar):
        return None
    if v.lista:
        if v.historico:
            inicio, titulo = FRASE_HISTORICA_LISTA + ' ', 'Registro histórico'
        else:
            inicio = FRASE_LISTA_VIGENTE + ' '
            titulo = 'Sin dosis de aplicación documentada' if sin_dosis else 'Dosis pendiente de verificación'
        cuerpo = FRASE_SIN_DOSIS if sin_dosis else 'La dosis registrada aún no está verificada con una fuente confiable.'
        return {'nivel': 'aviso', 'titulo': titulo, 'mensaje': f'{inicio}{cuerpo} {FRASE_ETIQUETA}'}
    if sin_dosis:
        return {'nivel': 'aviso', 'titulo': 'Sin dosis de aplicación documentada',
                'mensaje': f'Este producto no tiene una dosis de aplicación registrada. {FRASE_ETIQUETA}'}
    return {'nivel': 'aviso', 'titulo': 'Dosis pendiente de verificación',
            'mensaje': f'La dosis registrada aún no está verificada con una fuente confiable. {FRASE_ETIQUETA}'}


def _identificacion(v, s):
    p = v.p
    s.campo('Nombre comercial', p.nombre)
    s.campo('Categoría', p.tipo.nombre)
    if v.plag:
        etiqueta, valor = 'Titular de la autorización', v.plag.titular or p.fabricante
    elif v.lista:
        etiqueta, valor = 'Fabricante / distribuidor', v.lista.fabricante or p.fabricante
    else:
        etiqueta, valor = 'Fabricante', p.fabricante
    if not s.campo(etiqueta, valor) and not v.semilla:
        s.falta(etiqueta)
    if v.plag:
        s.campo('Ingrediente activo', '', ancho=True, lineas=_partes(v.plag.sustancias_activas or p.ingrediente_activo))
    elif v.lista:
        s.campo('Sustancia activa', '', ancho=True, lineas=_partes(v.lista.sustancia_activa or p.composicion_nutricional))
    elif v.fito:
        if not s.campo('Ingrediente activo', '', ancho=True, lineas=_partes(p.ingrediente_activo)):
            s.falta('Ingrediente activo')
    elif not v.semilla:
        tiene = s.campo('Composición', '', ancho=True, lineas=_partes(p.composicion_nutricional))
        tiene = s.campo('Ingrediente activo', '', ancho=True, lineas=_partes(p.ingrediente_activo)) or tiene
        if not tiene:
            s.falta('Composición')
    if v.fito:
        s.campo('Concentración', (v.plag.concentracion if v.plag else '') or p.concentracion)
        s.campo('Formulación', (v.plag.formulacion if v.plag else '') or p.formulacion)
        if not s.campo('Autorización SAG (N°)', (v.plag.numero_sag if v.plag else '') or p.numero_autorizacion_sag):
            s.falta('Autorización SAG (N°)')
    if v.semilla:
        s.campo('Variedad', p.variedad_semilla)
        s.campo('Tipo de semilla', p.tipo_semilla)
    s.campo('Presentación', _cantidad(p.presentacion_cantidad, p.presentacion_unidad, 2))


def _uso(v, s):
    p = v.p
    if v.lista:
        s.campo('Función declarada (SAG)', v.lista.funcion)
        # La columna «Observaciones» de la lista es texto libre (a veces un nombre anterior, a veces una prohibición):
        # se muestra tal cual y con su nombre real, sin clasificarla como restricción.
        s.campo('Observaciones del SAG', v.lista.observaciones, ancho=True, nota='Texto tal como figura en la lista SAG.')
        s.nota = NOTA_LISTA
    if v.plag:
        s.campo('Aptitud declarada (SAG)', v.plag.aptitud)
    if v.semilla and p.cultivo_id:
        s.campo('Cultivo', p.cultivo.nombre)
    cultivos = _lista_de_texto(p.cultivos_autorizados)
    objetivos = _lista_de_texto(p.objetivos_control)
    if v.fito:
        if not s.campo('Cultivos autorizados (etiqueta)', ', '.join(cultivos), ancho=True):
            s.falta('Cultivos autorizados (etiqueta)')
        if not s.campo('Objetivos de control (plagas, malezas, enfermedades)', ', '.join(objetivos), ancho=True):
            s.falta('Objetivos de control (plagas, malezas, enfermedades)')
        if v.plag and not (cultivos and objetivos and p.periodo_carencia and p.dosis_hectarea):
            s.nota = NOTA_PLANILLA
    else:
        s.campo('Cultivos autorizados', ', '.join(cultivos), ancho=True)
    if not (v.lista or v.plag):
        s.campo('Descripción', p.descripcion, ancho=True)
    if s.sin_nada:
        s.falta('Usos y cultivos documentados')


def _dosis(v, s):
    p = v.p
    etiqueta = 'Dosis de etiqueta (por hectárea)' if v.fito else 'Dosis (por hectárea)'
    if p.dosis_hectarea:
        s.campo(etiqueta, _cantidad(p.dosis_hectarea, p.unidad_dosis))
        if v.dosis == 'verificada':
            s.campo('Estado de verificación de la dosis', 'Dosis verificada con fuente', tono='ok')
            s.campo('Fuente de la dosis', p.dosis_fuente, ancho=True, url=p.fuente_url)
        else:
            s.campo('Estado de verificación de la dosis', 'Dosis sin verificar con una fuente confiable', tono='aviso')
        if p.dosis_maxima_hectarea:
            s.campo('Dosis máxima (por hectárea)', _cantidad(p.dosis_maxima_hectarea, p.unidad_dosis_maxima))
    else:
        s.falta(etiqueta)
    if not s.campo('Modo de aplicación (etiqueta)', p.modo_aplicacion, ancho=True):
        s.falta('Modo de aplicación (etiqueta)')
    if v.categoria == 'fertilizer':
        nutrientes = (('Nitrógeno (N)', p.nitrogeno_pct), ('Fósforo (P₂O₅)', p.fosforo_p2o5_pct),
                      ('Potasio (K₂O)', p.potasio_k2o_pct))
        presentes = [(nombre, valor) for nombre, valor in nutrientes if valor is not None]
        for nombre, valor in presentes:
            s.campo(nombre, f'{formato_cl(valor, 2)} %')
        if not presentes:
            s.falta('Contenido de nutrientes (N · P₂O₅ · K₂O)')
        else:
            s.falta(*[nombre for nombre, valor in nutrientes if valor is None])
    if v.semilla:
        s.campo('Plantas objetivo (por m²)', formato_cl(p.plantas_objetivo_m2, 2) if p.plantas_objetivo_m2 else '')
        s.campo('Peso de mil semillas (g)', formato_cl(p.peso_mil_semillas_g, 2) if p.peso_mil_semillas_g else '')
        s.campo('Germinación', f'{formato_cl(p.germinacion_pct, 2)} %' if p.germinacion_pct else '')
        s.campo('Pureza', f'{formato_cl(p.pureza_pct, 2)} %' if p.pureza_pct else '')


def _seguridad(v, s):
    p = v.p
    if v.fito:
        if not s.campo('Período de carencia', p.periodo_carencia):
            s.falta('Período de carencia')
        if not s.campo('Tiempo de reingreso', p.tiempo_reingreso):
            s.falta('Tiempo de reingreso')
    if not s.campo('Restricciones de uso', p.restricciones, ancho=True):
        con_observacion = bool(v.lista and _texto(v.lista.observaciones))
        s.falta('Restricciones de uso',
                nota='Revisa las observaciones del SAG en «Uso documentado».' if con_observacion else '')
    if not s.campo('Precauciones ambientales', p.precauciones_ambientales, ancho=True):
        s.falta('Precauciones ambientales')
    if v.fito:
        if not s.campo('Riesgo para polinizadores', p.advertencia_polinizadores, ancho=True):
            s.falta('Riesgo para polinizadores')
        s.nota_seguridad = NOTA_SEGURIDAD
    else:
        s.falta('Carencia y reingreso', motivo='no_aplica')


def _vigencia(v):
    p = v.p
    if v.lista:
        fecha = fecha_cl(v.lista.fecha_lista)
        if v.lista.en_lista_vigente:
            return f'Vigente: figura en la lista SAG orgánica del {fecha}'
        return f'No vigente: ya no figura en la lista SAG; última lista en que figuró, la del {fecha}'
    if v.plag:
        fecha = fecha_cl(v.plag.fecha_planilla)
        if not v.plag.en_planilla_vigente:
            return f'No vigente: ya no figura en la planilla SAG; última planilla en que figuró, la del {fecha}'
        extra = []
        if v.plag.anio_primera_autorizacion:
            extra.append(f'autorizado desde {v.plag.anio_primera_autorizacion}')
        if v.plag.anio_vencimiento:
            extra.append(f'vence en {v.plag.anio_vencimiento}')
        return f'Vigente: figura en la planilla SAG de plaguicidas del {fecha}' + (
            f' ({"; ".join(extra)})' if extra else '')
    fechas = ''
    if p.vigencia_desde:
        fechas += f' desde {fecha_cl(p.vigencia_desde)}'
    if p.vigencia_hasta:
        fechas += f' hasta {fecha_cl(p.vigencia_hasta)}'
    if not p.vigente:
        return 'No vigente: marcado así por el administrador del catálogo'
    if not p.vigente_en:
        return f'No vigente:{fechas}' if fechas else 'No vigente'
    return f'Vigente{fechas}' if fechas else ''


def _fuentes(v, s):
    p = v.p
    if not s.campo('Vigencia', _vigencia(v), ancho=True):
        s.falta('Vigencia')
    if v.lista and v.lista.fecha_autorizacion:
        s.campo('Fecha de autorización (SAG)', fecha_cl(v.lista.fecha_autorizacion))
    nota = ''
    if v.estado == 'unverified':
        nota = NOTA_VERIFICACION_SAG if (v.lista or v.plag) else NOTA_VERIFICACION_PROPIA
    tono = {'verified': 'ok', 'unverified': 'aviso'}.get(v.estado, 'alerta')
    s.campo('Estado de verificación del producto', ESTADOS_DE_VERIFICACION[v.estado], ancho=bool(nota), tono=tono,
            nota=nota)
    s.campo('Fecha de verificación', fecha_cl(p.fecha_verificacion) if v.estado == 'verified' else '')
    if v.fito:
        pendientes = []
        for etiqueta, url in (('Etiqueta autorizada', p.etiqueta_url), ('Hoja de datos de seguridad', p.hoja_seguridad_url)):
            if url:
                s.campo(etiqueta, 'Ver documento', url=url)
            else:
                pendientes.append(etiqueta)
        if pendientes:
            enlace = None
            if v.plag or v.lista:
                enlace = {'texto': 'Ver fuente oficial del SAG',
                          'url': (v.plag.url_fuente if v.plag else '') or URL_SAG_PLAGUICIDAS}
            s.falta(*pendientes, motivo='pendiente', nota='Aún no hay un enlace registrado para este producto.',
                    enlace=enlace)
    if not (v.lista or v.plag) and not (p.fuente_nombre or p.dosis_fuente):
        s.falta('Fuente externa del producto')


def ficha_producto(insumo, hoy=None):
    """Todo lo que muestran la ficha web y el PDF de un producto (ver las cinco secciones en ``SECCIONES``)."""
    v = _Producto(insumo)
    secciones = []
    for clave, titulo in SECCIONES:
        seccion = _Seccion(clave, titulo, v.motivo)
        {'identificacion': _identificacion, 'uso': _uso, 'dosis': _dosis, 'seguridad': _seguridad,
         'fuentes': _fuentes}[clave](v, seccion)
        secciones.append(seccion.como_dict(_procedencia(v) if clave == 'fuentes' else None))
    if v.plag:
        fabricante = v.plag.titular or insumo.fabricante
    elif v.lista:
        fabricante = v.lista.fabricante or insumo.fabricante
    else:
        fabricante = insumo.fabricante
    cultivo = insumo.cultivo.nombre if insumo.cultivo_id else ''
    partes = [v.etiqueta_categoria]
    if v.fito:
        formulacion = (v.plag.formulacion if v.plag else '') or insumo.formulacion
        concentracion = (v.plag.concentracion if v.plag else '') or insumo.concentracion
        partes += [parte for parte in (_texto(formulacion), _texto(concentracion)) if parte]
    return {
        'subtitulo': ' · '.join(partes),
        'estados': [{'tono': tono, 'texto': texto} for tono, texto in v.chips(completo=True)],
        'aviso': _aviso(v),
        'secciones': secciones,
        'leyenda': [{'titulo': titulo, 'texto': texto} for titulo, texto in LEYENDA],
        'generada': fecha_cl(hoy) if hoy else '',
        'pie': PIE,
        'resumen': ' · '.join(parte for parte in (_texto(fabricante), _texto(cultivo)) if parte),
    }


# ---------------------------------------------------------------------------------------------------------------
# Paginación: cinco productos por página y, como máximo, seis páginas por lista
# ---------------------------------------------------------------------------------------------------------------


def paginador(total, pagina, por_pagina, maximo_paginas, url_de):
    """Paginador del catálogo: ``por_pagina`` productos por página y, como máximo, ``maximo_paginas`` páginas.

    ``total`` es el número de productos que coinciden con la búsqueda y los filtros (no solo los que se alcanzan a
    ver). Pasado el tope, el resto no se borra: se encuentra buscando por nombre o fabricante o filtrando.
    ``url_de(n)`` arma el enlace a la página ``n`` conservando los filtros.
    """
    total = max(int(total), 0)
    visibles = min(total, por_pagina * maximo_paginas)
    paginas = max(1, -(-visibles // por_pagina))
    try:
        pagina = int(pagina)
    except (TypeError, ValueError):
        pagina = 1
    pagina = min(max(pagina, 1), paginas)
    return {
        'pagina': pagina,
        'paginas': paginas,
        'total': total,
        'visibles': visibles,
        'recortado': total > visibles,
        'desde': (pagina - 1) * por_pagina + 1 if visibles else 0,
        'hasta': min(pagina * por_pagina, visibles),
        'anterior': url_de(pagina - 1) if pagina > 1 else '',
        'siguiente': url_de(pagina + 1) if pagina < paginas else '',
        'enlaces': [{'numero': n, 'actual': n == pagina, 'url': url_de(n)} for n in range(1, paginas + 1)],
    }
