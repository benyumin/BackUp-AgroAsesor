"""Piezas comunes de las pantallas de gestión del panel: pestañas, filtros, orden, listas, fichas y enlaces."""

from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode

from ..formato import numero_chileno
from ..gestion_admin import ACCIONES, SIN_CONFIRMAR, TIPOS
from .base import render_page

POR_PAGINA = 20
DIAS_POR_VENCER = 60

TABS = (
    ('resumen', 'Resumen', 'admin_panel'),
    ('usuarios', 'Usuarios', 'admin_usuarios'),
    ('predios', 'Predios', 'admin_predios'),
    ('potreros', 'Potreros', 'admin_potreros'),
    ('semillas', 'Semillas', 'admin_semillas'),
    ('insumos', 'Insumos', 'admin_insumos'),
)

ESTADOS_REGISTRO = [('vigentes', 'Vigentes'), ('archivados', 'Archivados'), ('todos', 'Todos')]

ICONOS_ACCION = {
    'archivar': 'archive',
    'restaurar': 'archive-restore',
    'desactivar': 'user-x',
    'activar': 'user-check',
    'retirar': 'eye-off',
    'publicar': 'eye',
    'eliminar': 'trash-2',
}


def tabs_admin(actual):
    return [
        {'clave': clave, 'texto': texto, 'url': reverse(nombre), 'activa': clave == actual}
        for clave, texto, nombre in TABS
    ]


# ---------------------------------------------------------------- formato


def ha(valor):
    return f'{numero_chileno(valor, 4)} ha' if valor is not None else '—'


def numero(valor, decimales=2):
    return numero_chileno(valor, decimales)


def dia(valor):
    if not valor:
        return ''
    if hasattr(valor, 'astimezone'):
        valor = timezone.localtime(valor)
    return valor.strftime('%d-%m-%Y')


def dia_hora(valor):
    if not valor:
        return ''
    return timezone.localtime(valor).strftime('%d-%m-%Y %H:%M')


def nombre_cuenta(cuenta):
    if cuenta is None:
        return 'Cuenta eliminada'
    return cuenta.get_full_name() or cuenta.get_username()


def celda(texto, sub='', insignia='', url=''):
    """Una celda de tabla: texto principal, una línea secundaria opcional, una insignia (ok, aviso o apagado) y un enlace."""
    return {'texto': texto, 'sub': sub, 'insignia': insignia, 'url': url}


def boton(texto, url, estilo='btn-ghost-agro', icono=''):
    return {'texto': texto, 'url': url, 'estilo': estilo, 'icono': icono}


def insignia(texto, clase=''):
    """Etiqueta de estado para el encabezado de una ficha: ``clase`` es ok, aviso o apagado."""
    return {'texto': texto, 'clase': clase}


def cifra(valor, etiqueta, url=''):
    """Una cifra grande de la ficha (por ejemplo «3» «potreros»), con enlace opcional a la lista que la explica."""
    return {'valor': valor, 'etiqueta': etiqueta, 'url': url}


# ---------------------------------------------------------------- enlaces de acciones


def url_accion(tipo, accion, pks, volver=''):
    """Enlace a la pantalla que confirma (o aplica) una acción sobre uno o varios registros."""
    pks = list(pks) if isinstance(pks, (list, tuple, set)) else [pks]
    consulta = [('ids', pk) for pk in pks] + [('accion', accion)]
    if volver:
        consulta.append(('volver', volver))
    return f"{reverse('admin_accion', args=[tipo])}?{urlencode(consulta)}"


def volver_seguro(request, defecto):
    """Dirección a la que volver tras una acción: solo del propio panel, nunca un enlace externo."""
    destino = request.POST.get('volver') or request.GET.get('volver') or ''
    if destino.startswith('/panel-admin/') and url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}
    ):
        return destino
    return defecto


def menu_acciones(tipo, pk, acciones, volver):
    """Opciones de acción del menú «⋯» (archivar, desactivar, eliminar…). Las que devuelven algo se aplican con un clic."""
    opciones = []
    for clave in acciones:
        opcion = {
            'texto': ACCIONES[clave][0] + ('…' if clave == 'eliminar' else ''),
            'icono': ICONOS_ACCION[clave],
            'peligro': clave == 'eliminar',
        }
        if clave in SIN_CONFIRMAR:
            opcion.update(post=True, id=pk, accion=clave, volver=volver, url=reverse('admin_accion', args=[tipo]))
        else:
            opcion['url'] = url_accion(tipo, clave, pk, volver)
        opciones.append(opcion)
    return opciones


def menu_fila(tipo, pk, ficha, editar, acciones, volver, extras=()):
    """Menú «⋯» de una fila: ver la ficha, editar, atajos propios y las acciones que correspondan a su estado."""
    opciones = [{'texto': 'Ver ficha', 'url': ficha, 'icono': 'eye'}]
    if editar:
        opciones.append({'texto': 'Editar', 'url': editar, 'icono': 'pencil'})
    for texto, url, icono in extras:
        opciones.append({'texto': texto, 'url': url, 'icono': icono})
    if acciones:
        opciones.append({'separador': True})
        opciones.extend(menu_acciones(tipo, pk, acciones, volver))
    return opciones


# ---------------------------------------------------------------- filtros y orden


def filtro(request, nombre, etiqueta, opciones, defecto=''):
    actual = request.GET.get(nombre, defecto)
    if actual not in {valor for valor, _texto in opciones}:
        actual = defecto
    return {'nombre': nombre, 'etiqueta': etiqueta, 'opciones': opciones, 'actual': actual}


def chip(request, clave, texto):
    """Etiqueta de un filtro puesto desde otra pantalla (por ejemplo «Predios de Ana») y el enlace para quitarlo."""
    resto = [(k, v) for k, v in request.GET.items() if k not in {clave, 'pagina'} and v]
    return {'texto': texto, 'url': request.path + ('?' + urlencode(resto) if resto else '')}


def consulta_pager(request):
    """La búsqueda, los filtros y el orden actuales como texto de enlace, sin el número de página."""
    datos = [(clave, valor) for clave, valor in request.GET.items() if clave != 'pagina' and valor]
    return urlencode(datos)


def orden(request, opciones, defecto):
    """Orden elegido con ``?orden=clave`` o ``?orden=-clave``. Solo se aceptan las columnas que la vista declara."""
    pedido = request.GET.get('orden') or defecto
    if pedido.removeprefix('-') not in opciones:
        pedido = defecto
    descendente = pedido.startswith('-')
    clave = pedido.removeprefix('-')
    expresiones = []
    for campo in opciones[clave]:
        referencia = F(campo)
        expresiones.append(referencia.desc(nulls_last=True) if descendente else referencia.asc(nulls_last=True))
    expresiones.append('-pk' if descendente else 'pk')
    return {'clave': clave, 'descendente': descendente, 'expresiones': expresiones}


def columnas(request, definicion, actual):
    """Encabezados de la tabla. ``definicion`` es una lista de (texto, clave de orden o None)."""
    base = [(clave, valor) for clave, valor in request.GET.items() if clave not in {'orden', 'pagina'} and valor]
    resultado = []
    for texto, clave in definicion:
        if not clave:
            resultado.append({'texto': texto})
            continue
        activa = clave == actual['clave']
        siguiente = f'-{clave}' if activa and not actual['descendente'] else clave
        resultado.append(
            {
                'texto': texto,
                'url': '?' + urlencode(base + [('orden', siguiente)]),
                'activa': activa,
                'orden': ('descending' if actual['descendente'] else 'ascending') if activa else 'none',
                'flecha': ('▼' if actual['descendente'] else '▲') if activa else '',
            }
        )
    return resultado


# ---------------------------------------------------------------- pantallas


def lista(
    request,
    seccion,
    titulo,
    intro,
    columnas_tabla,
    filas,
    pagina,
    filtros,
    acciones_pagina,
    vacio,
    tipo=None,
    ocultos=(),
    chips=(),
):
    """Lista con búsqueda, filtros, orden, casillas para acciones en lote y paginación."""
    acciones_lote = []
    if tipo:
        acciones_lote = [(clave, ACCIONES[clave][0] + ('…' if clave == 'eliminar' else '')) for clave in TIPOS[tipo].acciones]
    return render_page(
        request,
        'admin_lista.html',
        'admin_panel',
        {
            'tabs': tabs_admin(seccion),
            'seccion': seccion,
            'titulo': titulo,
            'intro': intro,
            'columnas': columnas_tabla,
            'filas': filas,
            'pagina': pagina,
            'filtros': filtros,
            'q': request.GET.get('q', '').strip(),
            'consulta_pager': consulta_pager(request),
            'acciones_pagina': acciones_pagina,
            'vacio': vacio,
            'tipo': tipo,
            'acciones_lote': acciones_lote,
            'ocultos': list(ocultos),
            'chips': list(chips),
            'volver': request.get_full_path(),
            'accion_url': reverse('admin_accion', args=[tipo]) if tipo else '',
        },
    )


def formulario(request, seccion, titulo, form, volver_url, intro='', **extra):
    contexto = {
        'tabs': tabs_admin(seccion),
        'seccion': seccion,
        'titulo': titulo,
        'intro': intro,
        'form': form,
        'volver_url': volver_url,
    }
    contexto.update(extra)
    return render_page(request, 'admin_form.html', 'admin_panel', contexto)


def ficha(request, seccion, volver_url, datos):
    """Ficha de detalle de un registro. ``datos`` trae título, insignias, botones, cifras y bloques de información."""
    contexto = {'tabs': tabs_admin(seccion), 'seccion': seccion, 'volver_url': volver_url}
    contexto.update(datos)
    return render_page(request, 'admin_ficha.html', 'admin_panel', contexto)


def _enlace_seguro(url):
    """Solo se enlazan direcciones del propio panel o http(s): nunca ``javascript:`` ni nada parecido."""
    url = (url or '').strip()
    if url.startswith('/') and not url.startswith('//'):
        return url, False
    if url.startswith(('http://', 'https://')):
        return url, True
    return '', False


def bloque_datos(titulo, pares, icono='', ocultar_vacios=False):
    """Pares (etiqueta, valor) o (etiqueta, valor, enlace); los vacíos se muestran con una raya."""
    filas = []
    for par in pares:
        etiqueta, valor = par[0], par[1]
        vacio = valor in (None, '')
        if vacio and ocultar_vacios:
            continue
        url, externo = _enlace_seguro(par[2]) if len(par) > 2 and not vacio else ('', False)
        filas.append({'etiqueta': etiqueta, 'valor': '—' if vacio else valor, 'url': url, 'externo': externo})
    return {'tipo': 'datos', 'titulo': titulo, 'datos': filas, 'icono': icono}


def bloque_tabla(titulo, encabezados, filas, vacio, enlace=None):
    """Tabla corta dentro de una ficha. ``filas`` es una lista de listas de celdas (``celda(...)``)."""
    return {
        'tipo': 'tabla',
        'titulo': titulo,
        'encabezados': encabezados,
        'filas': filas,
        'vacio': vacio,
        'enlace': enlace,
    }


def bloque_linea(titulo, eventos, vacio):
    """Línea de tiempo: ``eventos`` es una lista de dicts con ``cuando``, ``texto`` y ``quien``."""
    return {'tipo': 'linea', 'titulo': titulo, 'eventos': eventos, 'vacio': vacio}
