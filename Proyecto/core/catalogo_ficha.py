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

SEGUN_ETIQUETA = 'Según la etiqueta autorizada del producto'
SECCIONES = (
    ('identificacion', 'Identificación'),
    ('uso', 'Uso documentado'),
    ('dosis', 'Dosis y aplicación'),
    ('seguridad', 'Seguridad y medio ambiente'),
    ('fuentes', 'Fuentes y vigencia'),
)
NOTA_SEGURIDAD = 'Usa equipo de protección y respeta la carencia y el reingreso de la etiqueta.'
PIE = 'Información orientativa.'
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
        self.en_etiqueta = []  # datos que la fuente no trae y están en la etiqueta del producto
        if insumo.dosis_con_fuente:
            self.dosis = 'verificada'
        elif insumo.dosis_hectarea:
            self.dosis = 'sin_verificar'
        else:
            self.dosis = 'sin_dosis'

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
        }.get(self.dosis)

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
    def __init__(self, clave, titulo):
        self.clave, self.titulo = clave, titulo
        self.campos, self.nota, self.nota_seguridad = [], '', ''

    def campo(self, etiqueta, valor, ancho=False, tono='', nota='', url='', lineas=None, solo_pdf=False):
        """Agrega un dato solo si tiene contenido. ``lineas`` (varias líneas) se dibuja como lista.

        ``solo_pdf``: la página ya lo dice en su encabezado o en sus estados; el PDF sí lo imprime.
        """
        partes = [_texto(parte) for parte in (lineas or []) if _texto(parte)]
        valor = '; '.join(partes) if partes else _texto(valor)
        if valor:
            self.campos.append({'etiqueta': etiqueta, 'valor': valor, 'ancho': ancho, 'tono': tono, 'nota': nota,
                                'url': url, 'lineas': partes if len(partes) > 1 else [], 'solo_pdf': solo_pdf})
        return bool(valor)

    def como_dict(self, procedencia=None):
        return {'clave': self.clave, 'titulo': self.titulo, 'campos': self.campos,
                'visibles': sum(1 for campo in self.campos if not campo['solo_pdf']),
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
    """Solo cuando el producto no se puede usar (cancelado, restringido o no vigente). Lo que la fuente no trae no se
    anuncia como problema: la ficha muestra lo que hay y remite a la etiqueta."""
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
    return None


def _identificacion(v, s):
    p = v.p
    # Nombre, categoría y titular ya están en el encabezado de la página: ahí no se repiten (el PDF sí los imprime).
    s.campo('Nombre comercial', p.nombre, solo_pdf=True)
    s.campo('Categoría', p.tipo.nombre, solo_pdf=True)
    if v.plag:
        s.campo('Titular de la autorización', v.plag.titular or p.fabricante, solo_pdf=True)
        s.campo('Ingrediente activo', '', ancho=True, lineas=_partes(v.plag.sustancias_activas or p.ingrediente_activo))
    elif v.lista:
        s.campo('Fabricante / distribuidor', v.lista.fabricante or p.fabricante, solo_pdf=True)
        s.campo('Sustancia activa', '', ancho=True, lineas=_partes(v.lista.sustancia_activa or p.composicion_nutricional))
    else:
        s.campo('Fabricante', p.fabricante, solo_pdf=True)
        s.campo('Ingrediente activo', '', ancho=True, lineas=_partes(p.ingrediente_activo))
        if not v.fito:
            s.campo('Composición', '', ancho=True, lineas=_partes(p.composicion_nutricional))
    if v.fito:
        s.campo('Concentración', (v.plag.concentracion if v.plag else '') or p.concentracion)
        s.campo('Formulación', (v.plag.formulacion if v.plag else '') or p.formulacion)
        # Con registro de la planilla, el número ya está en el estado «Registro SAG vigente · N° …».
        s.campo('Autorización SAG (N°)', (v.plag.numero_sag if v.plag else '') or p.numero_autorizacion_sag,
                solo_pdf=bool(v.plag))
    if v.semilla:
        s.campo('Variedad', p.variedad_semilla)
        s.campo('Tipo de semilla', p.tipo_semilla)
    s.campo('Presentación', _cantidad(p.presentacion_cantidad, p.presentacion_unidad, 2))


def _uso(v, s):
    p = v.p
    if v.lista:
        s.campo('Función', v.lista.funcion)
        # «Observaciones» de la lista es texto libre: se muestra tal cual y con su nombre real.
        s.campo('Observaciones del SAG', v.lista.observaciones, ancho=True)
    if v.plag:
        s.campo('Aptitud', v.plag.aptitud)
    if v.semilla and p.cultivo_id:
        s.campo('Cultivo', p.cultivo.nombre)
    cultivos = ', '.join(_lista_de_texto(p.cultivos_autorizados))
    objetivos = ', '.join(_lista_de_texto(p.objetivos_control))
    s.campo('Cultivos autorizados', cultivos, ancho=True)
    s.campo('Objetivos de control (plagas, malezas, enfermedades)', objetivos, ancho=True)
    if v.fito and not (cultivos or objetivos):
        v.en_etiqueta.append('cultivos')
    if not (v.lista or v.plag):
        s.campo('Descripción', p.descripcion, ancho=True)


def _dosis(v, s):
    p = v.p
    if p.dosis_hectarea:
        s.campo('Dosis de etiqueta (por hectárea)' if v.fito else 'Dosis (por hectárea)',
                _cantidad(p.dosis_hectarea, p.unidad_dosis))
        if v.dosis == 'verificada':
            s.campo('Fuente de la dosis', p.dosis_fuente, ancho=True, url=p.fuente_url)
        if p.dosis_maxima_hectarea:
            s.campo('Dosis máxima (por hectárea)', _cantidad(p.dosis_maxima_hectarea, p.unidad_dosis_maxima))
        s.campo('Modo de aplicación', p.modo_aplicacion, ancho=True)
    elif p.modo_aplicacion:
        s.campo('Modo de aplicación', p.modo_aplicacion, ancho=True)
        v.en_etiqueta.append('dosis')
    elif not v.semilla:
        v.en_etiqueta.append('dosis')
    if v.categoria == 'fertilizer':
        for nombre, valor in (('Nitrógeno (N)', p.nitrogeno_pct), ('Fósforo (P₂O₅)', p.fosforo_p2o5_pct),
                              ('Potasio (K₂O)', p.potasio_k2o_pct)):
            if valor is not None:
                s.campo(nombre, f'{formato_cl(valor, 2)} %')
    if v.semilla:
        s.campo('Plantas objetivo (por m²)', formato_cl(p.plantas_objetivo_m2, 2) if p.plantas_objetivo_m2 else '')
        s.campo('Peso de mil semillas (g)', formato_cl(p.peso_mil_semillas_g, 2) if p.peso_mil_semillas_g else '')
        s.campo('Germinación', f'{formato_cl(p.germinacion_pct, 2)} %' if p.germinacion_pct else '')
        s.campo('Pureza', f'{formato_cl(p.pureza_pct, 2)} %' if p.pureza_pct else '')


def _seguridad(v, s):
    p = v.p
    if v.fito:
        carencia = s.campo('Período de carencia', p.periodo_carencia)
        reingreso = s.campo('Tiempo de reingreso', p.tiempo_reingreso)
        if not (carencia or reingreso):
            v.en_etiqueta.append('carencia')
    s.campo('Restricciones de uso', p.restricciones, ancho=True)
    s.campo('Precauciones ambientales', p.precauciones_ambientales, ancho=True)
    if v.fito:
        s.campo('Riesgo para polinizadores', p.advertencia_polinizadores, ancho=True)
        s.nota_seguridad = NOTA_SEGURIDAD


def _vigencia(v):
    p = v.p
    if v.lista:
        if v.lista.en_lista_vigente:
            return f'Vigente · lista SAG del {fecha_cl(v.lista.fecha_lista)}'
        return 'No vigente · ya no figura en la lista SAG'
    if v.plag:
        if not v.plag.en_planilla_vigente:
            return 'No vigente · ya no figura en la planilla SAG'
        desde, hasta = v.plag.anio_primera_autorizacion, v.plag.anio_vencimiento
        if desde and hasta:
            return f'Vigente · autorizado {desde}–{hasta}'
        return f'Vigente · vence en {hasta}' if hasta else 'Vigente'
    if not p.vigente or not p.vigente_en:
        return 'No vigente'
    if p.vigencia_hasta:
        return f'Vigente hasta {fecha_cl(p.vigencia_hasta)}'
    return ''


def _fuentes(v, s):
    p = v.p
    s.campo('Vigencia', _vigencia(v))
    if v.lista and v.lista.fecha_autorizacion:
        s.campo('Autorizado', fecha_cl(v.lista.fecha_autorizacion))
    if not (v.lista or v.plag):
        if v.estado == 'verified':
            s.campo('Verificación', f'Verificado · {fecha_cl(p.fecha_verificacion)}'.rstrip(' ·'), tono='ok')
        elif v.estado in ('cancelled', 'restricted'):
            s.campo('Verificación', ESTADOS_DE_VERIFICACION[v.estado], tono='alerta')
    s.campo('Hoja de seguridad', 'Ver documento' if p.hoja_seguridad_url else '', url=p.hoja_seguridad_url)


def _fuente_corta(v):
    if v.plag:
        return f'SAG · planilla del {fecha_cl(v.plag.fecha_planilla)}'
    if v.lista:
        return f'SAG · lista orgánica del {fecha_cl(v.lista.fecha_lista)}'
    return _fuente_propia(v.p) or 'Catálogo de AgroAsesor'


def _etiqueta(v):
    """Una sola línea para todo lo que está en la etiqueta y no en la fuente (dosis, cultivos, carencia)."""
    p = v.p
    url = p.etiqueta_url or ((v.plag.url_fuente if v.plag else '') or (URL_SAG_PLAGUICIDAS if v.fito else ''))
    if not v.en_etiqueta and not p.etiqueta_url:
        return None
    nombres = {'dosis': 'Dosis', 'cultivos': 'cultivos', 'carencia': 'carencia'}
    partes = [nombres[clave] for clave in ('dosis', 'cultivos', 'carencia') if clave in v.en_etiqueta]
    if partes:
        partes[0] = partes[0].capitalize()
    titulo = (', '.join(partes[:-1]) + ' y ' + partes[-1]) if len(partes) > 1 else (partes[0] if partes else 'Etiqueta')
    return {'titulo': titulo, 'texto': SEGUN_ETIQUETA, 'url': url,
            'enlace': 'Ver etiqueta' if p.etiqueta_url else ('Ver en el SAG' if url else '')}


def ficha_producto(insumo, hoy=None):
    """Todo lo que muestran la ficha web y el PDF de un producto (ver las cinco secciones en ``SECCIONES``)."""
    v = _Producto(insumo)
    secciones = []
    for clave, titulo in SECCIONES:
        seccion = _Seccion(clave, titulo)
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
        'etiqueta': _etiqueta(v),
        'secciones': secciones,
        'fuente': _fuente_corta(v),
        'procedencia': _procedencia(v),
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
