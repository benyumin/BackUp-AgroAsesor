"""Informe PDF de un cálculo guardado de la calculadora (dosis, cobertura, población, nutrientes)."""

from decimal import Decimal
from .base import InformePDF, fecha, numero, texto
from .comun import _cantidad, _decimal, _procedencia


# ---------------------------------------------------------------------------------------------------------------
# Cálculos
# ---------------------------------------------------------------------------------------------------------------

TITULOS_CALCULO = {
    'semillas': ('Informe de cálculo de semillas', 'Semilla necesaria'),
    'insumos': ('Informe de cálculo de insumos', 'Insumo necesario'),
    'proteccion': ('Informe de cálculo de producto fitosanitario', 'Producto necesario'),
}


def _encabezado_calculo(calculo, titulo):
    potrero = calculo.potrero
    return InformePDF(
        titulo,
        f'{potrero.nombre} · {potrero.predio.nombre}',
        referencia=f'Cálculo N.º {calculo.pk} · registrado el {fecha(calculo.creado, True)}',
        autor=calculo.usuario.get_full_name(),
    )


def _terreno(informe, calculo, superficie, cultivo):
    potrero = calculo.potrero
    registrada = potrero.superficie_ha
    uso = f'{numero(superficie, 4)} ha'
    if registrada and superficie is not None and _decimal(superficie) != registrada:
        uso += f' de {numero(registrada, 4)} ha registradas'
    informe.seccion(
        'Información del terreno',
        informe.datos(
            [
                ('Predio', potrero.predio.nombre),
                ('Potrero', potrero.nombre),
                ('Cultivo seleccionado', cultivo or 'Sin cultivo'),
                ('Superficie utilizada', uso),
            ]
        ),
        numero_seccion=1,
    )


def _limitaciones(texto_limite):
    return ('Limitaciones del cálculo', texto_limite, 'neutro')


def _cultivo_distinto(calculo, cultivo):
    actual = calculo.potrero.cultivo.nombre if calculo.potrero.cultivo_id else ''
    if cultivo and actual and actual != cultivo:
        return (
            'Cultivo distinto al registrado',
            f'Al generar este informe, el potrero tiene registrado «{actual}»; el cálculo se hizo para «{cultivo}».',
            'aviso',
        )
    return None


def informe_calculo(calculo):
    """PDF de un cálculo guardado (cualquier operación de la calculadora)."""
    r, e = calculo.resultado or {}, calculo.entrada or {}
    operacion = calculo.operacion
    superficie = e.get('area_ha') if e.get('area_ha') not in (None, '') else r.get('area')
    cultivo = r.get('crop') or e.get('crop') or (calculo.potrero.cultivo.nombre if calculo.potrero.cultivo_id else '')
    if operacion == 'dose':
        return _informe_dosis(calculo, r, e, superficie, cultivo)
    if operacion == 'coverage':
        return _informe_cobertura(calculo, r, e, superficie, cultivo)
    if operacion == 'seed_population':
        return _informe_poblacion(calculo, r, e, superficie, cultivo)
    if operacion == 'fertilizer_nutrition':
        return _informe_nutriente(calculo, r, e, superficie, cultivo)
    return _informe_generico(calculo, r, e, superficie, cultivo)


def _informe_dosis(calculo, r, e, superficie, cultivo):
    tipo = e.get('calculation_type') or 'insumos'
    titulo, rotulo = TITULOS_CALCULO.get(tipo, TITULOS_CALCULO['insumos'])
    informe = _encabezado_calculo(calculo, titulo)
    tono, estado, procedencia = _procedencia(r)
    informe.estado(estado, tono)
    _terreno(informe, calculo, superficie, cultivo)

    dose_unit = r.get('dose_unit') or e.get('unit') or ''
    fuente = r.get('source') if r.get('verified') else 'Sin fuente técnica verificada'
    if r.get('origin') == 'catalog':
        fuente = 'Catálogo de AgroAsesor, sin respaldo completo'
    parametros = [
        ('Dosis por hectárea', numero(r.get('dose'), 3)),
        ('Unidad de medida', dose_unit),
        ('Tipo de cálculo', 'Cantidad por superficie'),
        ('Fuente de información', fuente),
    ]
    if r.get('product'):
        parametros.append(('Producto del catálogo', r['product']))
    if tipo == 'proteccion' and e.get('target'):
        parametros.append(('Objetivo de control', e['target']))
    if r.get('declared_source'):
        parametros.append(('Fuente indicada por la persona', r['declared_source']))
    informe.seccion('Parámetros del cálculo', informe.datos(parametros), numero_seccion=2)

    extra = []
    paquete = r.get('package')
    if paquete:
        extra.append(
            f"Equivale a {paquete.get('count')} envase(s) de {numero(paquete.get('size'), 3)} "
            f"{paquete.get('unit', '')} según la presentación registrada del producto."
        )
    saco = r.get('user_bag')
    if saco:
        linea = (
            f"Con sacos de {numero(saco.get('size'), 2)} kg (indicados por la persona): {saco.get('count')} saco(s); "
            f"sobran {numero(saco.get('leftover'), 2)} kg."
        )
        if saco.get('total_cost_clp') is not None:
            linea += f" Costo estimado: ${numero(saco['total_cost_clp'], 0)}."
        extra.append(linea)
    informe.seccion(
        'Resultado principal',
        informe.resultado(
            rotulo,
            _cantidad(r.get('amount')),
            r.get('unit', ''),
            f'para {numero(superficie, 4)} ha de {cultivo or "cultivo no indicado"} en {calculo.potrero.nombre}',
            tono='ok' if tono == 'ok' else 'aviso',
            extra=extra,
        ),
        numero_seccion=3,
    )
    informe.seccion(
        'Detalle de la operación',
        informe.formula(
            'Cantidad total = superficie × dosis por hectárea',
            [
                f"{numero(superficie, 4)} ha × {numero(r.get('dose'), 3)} {texto(dose_unit)} = "
                f"<b>{_cantidad(r.get('amount'))} {texto(r.get('unit', ''))}</b>"
            ],
        ),
        numero_seccion=4,
    )
    observaciones = [(f'Estado de verificación: {estado}', procedencia, tono)]
    if r.get('above_max'):
        observaciones.append(
            (
                'Dosis sobre el máximo documentado',
                f"La dosis usada supera el máximo registrado para el producto: {numero(r.get('max_dose'), 3)} "
                f"{r.get('max_unit', '')}. Revisa la etiqueta o la fuente técnica antes de usarla.",
                'alerta',
            )
        )
    observaciones.append(_cultivo_distinto(calculo, cultivo))
    if tipo == 'semillas':
        limite = (
            'La cantidad es superficie × dosis por hectárea. No ajusta por germinación, pureza ni pérdidas de '
            'siembra; para eso existe el cálculo avanzado por población.'
        )
    elif tipo == 'proteccion':
        limite = (
            'La cantidad es superficie × dosis de etiqueta. Respeta la etiqueta autorizada: dosis, período de '
            'carencia, tiempo de reingreso y elementos de protección personal.'
        )
    else:
        limite = 'La cantidad es superficie × dosis por hectárea. No incluye pérdidas de aplicación.'
    limite += ' La superficie y la dosis se usan con todos sus decimales; solo el resultado se redondea.'
    observaciones.append(_limitaciones(limite))
    informe.seccion(
        'Observaciones técnicas', informe.observaciones([o for o in observaciones if o]), numero_seccion=5
    )
    return informe.generar()


def _informe_cobertura(calculo, r, e, superficie, cultivo):
    informe = _encabezado_calculo(calculo, 'Informe de disponibilidad de insumo')
    tono, estado, procedencia = _procedencia(r)
    informe.estado(estado, tono)
    _terreno(informe, calculo, superficie, cultivo)
    unidad = r.get('unit', '')
    informe.seccion(
        'Parámetros del cálculo',
        informe.datos(
            [
                ('Dosis por hectárea', numero(r.get('dose'), 3)),
                ('Unidad de medida', r.get('dose_unit', '')),
                ('Cantidad disponible', f"{_cantidad(r.get('stock'))} {unidad}"),
                ('Tipo de cálculo', 'Cobertura de la superficie con lo disponible'),
                ('Producto del catálogo', r.get('product') or None),
                ('Fuente de información', r.get('source') if r.get('verified') else 'Sin fuente técnica verificada'),
            ]
        ),
        numero_seccion=2,
    )
    falta = _decimal(r.get('missingQty')) or Decimal(0)
    detalle = (
        f"Alcanza para toda la superficie; sobran {_cantidad(r.get('surplus'))} {unidad}."
        if falta <= 0
        else f"Faltan {_cantidad(r.get('missingQty'))} {unidad} para cubrir {numero(r.get('missingHa'), 4)} ha."
    )
    informe.seccion(
        'Resultado principal',
        informe.resultado(
            'Superficie cubierta',
            f"{numero(r.get('percent'), 0)} %",
            '',
            f"{numero(r.get('coveredHa'), 4)} de {numero(superficie, 4)} ha. {detalle}",
            tono='ok' if falta <= 0 else 'aviso',
        ),
        numero_seccion=3,
    )
    informe.seccion(
        'Detalle de la operación',
        informe.formula(
            'Necesario = superficie × dosis · Superficie cubierta = mínimo entre la superficie y disponible ÷ dosis',
            [
                f"Necesario: {numero(superficie, 4)} ha × {numero(r.get('dose'), 3)} {texto(r.get('dose_unit', ''))} = "
                f"<b>{_cantidad(r.get('needed'))} {texto(unidad)}</b>",
                f"Cubierta: {_cantidad(r.get('stock'))} {texto(unidad)} ÷ {numero(r.get('dose'), 3)} "
                f"{texto(r.get('dose_unit', ''))} = <b>{numero(r.get('coveredHa'), 4)} ha</b> (como máximo la superficie)",
            ],
        ),
        numero_seccion=4,
    )
    informe.seccion(
        'Observaciones técnicas',
        informe.observaciones(
            [
                o
                for o in (
                    (f'Estado de verificación: {estado}', procedencia, tono),
                    _cultivo_distinto(calculo, cultivo),
                    _limitaciones('Supone una aplicación pareja con la dosis indicada en toda la superficie.'),
                )
                if o
            ]
        ),
        numero_seccion=5,
    )
    return informe.generar()


def _informe_poblacion(calculo, r, e, superficie, cultivo):
    informe = _encabezado_calculo(calculo, 'Informe de cálculo avanzado de semillas')
    informe.estado(
        'Cálculo con parámetros declarados por la persona',
        'aviso',
        f"Fuente declarada de los parámetros: {r.get('source') or e.get('source') or 'no indicada'}.",
    )
    _terreno(informe, calculo, superficie, cultivo)
    informe.seccion(
        'Parámetros del cálculo',
        informe.datos(
            [
                ('Plantas objetivo', f"{numero(e.get('plants_m2'), 2)} plantas/m²"),
                ('Peso de mil semillas', f"{numero(e.get('thousand_seed_weight_g'), 2)} g"),
                ('Germinación', f"{numero(e.get('germination_pct'), 2)} %"),
                ('Pureza', f"{numero(e.get('purity_pct'), 2)} %"),
                ('Tipo de cálculo', 'Dosis por población objetivo'),
                ('Fuente de información', r.get('source') or e.get('source')),
            ]
        ),
        numero_seccion=2,
    )
    informe.seccion(
        'Resultado principal',
        informe.resultado(
            'Semilla necesaria',
            _cantidad(r.get('amount')),
            r.get('unit', 'kg'),
            f"Dosis calculada: {numero(r.get('rate'), 3)} kg/ha para {numero(superficie, 4)} ha de "
            f"{cultivo or 'cultivo no indicado'}.",
            tono='aviso',
        ),
        numero_seccion=3,
    )
    germ = _decimal(e.get('germination_pct'))
    pureza = _decimal(e.get('purity_pct'))
    informe.seccion(
        'Detalle de la operación',
        informe.formula(
            'Dosis (kg/ha) = plantas/m² × peso de mil semillas (g) ÷ (100 × germinación × pureza)',
            [
                f"{numero(e.get('plants_m2'), 2)} × {numero(e.get('thousand_seed_weight_g'), 2)} ÷ (100 × "
                f"{numero(germ / 100 if germ else None, 4)} × {numero(pureza / 100 if pureza else None, 4)}) = "
                f"<b>{numero(r.get('rate'), 3)} kg/ha</b>",
                f"{numero(superficie, 4)} ha × {numero(r.get('rate'), 3)} kg/ha = "
                f"<b>{_cantidad(r.get('amount'))} {texto(r.get('unit', 'kg'))}</b>",
            ],
        ),
        numero_seccion=4,
    )
    informe.seccion(
        'Observaciones técnicas',
        informe.observaciones(
            [
                o
                for o in (
                    (
                        'Estado de verificación',
                        'Los parámetros los ingresó la persona con la fuente indicada; AgroAsesor no los verificó.',
                        'aviso',
                    ),
                    _cultivo_distinto(calculo, cultivo),
                    _limitaciones(
                        'No considera pérdidas de establecimiento en campo salvo que se incluyan en la población '
                        'objetivo.'
                    ),
                )
                if o
            ]
        ),
        numero_seccion=5,
    )
    return informe.generar()


def _informe_nutriente(calculo, r, e, superficie, cultivo):
    informe = _encabezado_calculo(calculo, 'Informe de fertilización por nutriente')
    informe.estado(
        'Composición del fertilizante verificada',
        'ok',
        f"Fuente del producto: {r.get('productSource') or '—'}. Necesidad del nutriente según: "
        f"{r.get('nutrientSource') or '—'}.",
    )
    _terreno(informe, calculo, superficie, cultivo)
    nutriente = r.get('nutrient', '')
    informe.seccion(
        'Parámetros del cálculo',
        informe.datos(
            [
                ('Fertilizante', r.get('product')),
                ('Nutriente', nutriente),
                ('Necesidad del nutriente', f"{numero(r.get('nutrientNeedPerHa'), 3)} kg/ha"),
                ('Riqueza del fertilizante', f"{numero(r.get('nutrientPct'), 2)} %"),
                ('Tipo de cálculo', 'Dosis de producto según necesidad de nutriente'),
                ('Fuente de la necesidad', r.get('nutrientSource')),
            ]
        ),
        numero_seccion=2,
    )
    informe.seccion(
        'Resultado principal',
        informe.resultado(
            'Fertilizante necesario',
            _cantidad(r.get('amount')),
            r.get('unit', 'kg'),
            f"Aporta {_cantidad(r.get('nutrientApplied'))} kg de {nutriente} en {numero(superficie, 4)} ha.",
        ),
        numero_seccion=3,
    )
    informe.seccion(
        'Detalle de la operación',
        informe.formula(
            'Producto por hectárea = necesidad ÷ (riqueza ÷ 100) · Total = superficie × producto por hectárea',
            [
                f"{numero(r.get('nutrientNeedPerHa'), 3)} kg/ha ÷ ({numero(r.get('nutrientPct'), 2)} ÷ 100) = "
                f"<b>{numero(r.get('dose'), 3)} kg de producto/ha</b>",
                f"{numero(superficie, 4)} ha × {numero(r.get('dose'), 3)} kg/ha = "
                f"<b>{_cantidad(r.get('amount'))} {texto(r.get('unit', 'kg'))}</b>",
            ],
        ),
        numero_seccion=4,
    )
    informe.seccion(
        'Observaciones técnicas',
        informe.observaciones(
            [
                o
                for o in (
                    ('Estado de verificación', 'Composición del producto verificada con fuente en el catálogo.', 'ok'),
                    _cultivo_distinto(calculo, cultivo),
                    _limitaciones(
                        'La necesidad del nutriente debe provenir de un análisis de suelo o de una recomendación '
                        'técnica.'
                    ),
                )
                if o
            ]
        ),
        numero_seccion=5,
    )
    return informe.generar()


def _informe_generico(calculo, r, e, superficie, cultivo):
    """Operaciones antiguas (por ejemplo, rendimiento): se muestran los datos guardados tal cual."""
    informe = _encabezado_calculo(calculo, f'Informe de cálculo · {calculo.get_operacion_display()}')
    _terreno(informe, calculo, superficie, cultivo)
    filas = [(str(k), str(v)) for k, v in r.items() if isinstance(v, (str, int, float))]
    informe.seccion('Datos guardados', informe.datos(filas), numero_seccion=2)
    return informe.generar()
