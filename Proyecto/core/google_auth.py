"""Inicio de sesión con Google (OAuth 2.0 + OpenID Connect, flujo «authorization code» con PKCE).

Django sigue siendo quien autentica y guarda la sesión; Google solo confirma el correo de la persona.
No hay dependencias nuevas ni tablas nuevas: se usa la biblioteca estándar de Python.

Flujo
1. ``google_iniciar`` (POST con token CSRF): genera ``state``, ``nonce`` y el verificador PKCE, los guarda en la
   sesión de Django y redirige a la pantalla de consentimiento de Google.
2. ``google_callback``: comprueba que ``state`` coincide (protege contra CSRF en el retorno), canjea el ``code``
   directamente con Google por HTTPS (con ``client_secret`` y el verificador PKCE) y valida el ``id_token``:
   emisor, audiencia (= nuestro client_id), vencimiento, ``nonce`` y ``email_verified``.
   Como el ``id_token`` llega directo desde el endpoint de tokens de Google por TLS, OpenID Connect Core
   (§3.1.3.7, punto 6) permite validar el emisor por TLS en vez de verificar la firma.
3. La cuenta se elige por el ``sub`` de Google (identificador estable), no solo por el correo: ver las reglas en
   ``core.vinculacion_google``. Si el ``sub`` ya está vinculado, entra a esa cuenta; si no hay ninguna cuenta con ese
   correo, se pide completar el registro de agricultor (``google_completar``, que crea también el vínculo); si existe
   una cuenta con ese correo que no se puede reconocer sin dudas, se pide confirmar que es suya (``google_vincular``).
   Al entrar va a la pantalla de su rol (``core.auth.destino_inicial``); los roles no se tocan.

Configuración (variables de entorno, nunca en el código ni en GitHub):
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET y, opcional, GOOGLE_REDIRECT_URI.
En Vercel se definen en Settings → Environment Variables (ámbito «Production») y hay que volver a desplegar.
La URL de retorno que debe autorizarse en Google Cloud es ``<dominio>/cuenta/google/retorno/`` (ver ``direccion_de_retorno``).
"""

import base64
import hashlib
import json
import logging
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import limites
from . import vinculacion_google as vinculacion
from .auth import destino_inicial
from .forms import RegistroGoogleForm
from .models import AceptacionPoliticas, IdentidadGoogle
from .recuperacion import mismo_correo

logger = logging.getLogger(__name__)

URL_AUTORIZACION = 'https://accounts.google.com/o/oauth2/v2/auth'
URL_TOKEN = 'https://oauth2.googleapis.com/token'
EMISORES = {'accounts.google.com', 'https://accounts.google.com'}
CLAVE_FLUJO = 'google_oauth'
CLAVE_REGISTRO = 'google_registro'
CLAVE_VINCULO = 'google_vinculo'
VIGENCIA_FLUJO = 10 * 60  # segundos para volver desde Google
VIGENCIA_REGISTRO = 30 * 60  # segundos para completar el registro
VIGENCIA_VINCULO = 10 * 60  # segundos para confirmar que una cuenta existente es propia
BACKEND = 'core.auth.EmailBackend'

MENSAJE_FALLO = 'No se pudo completar el inicio de sesión con Google. Inténtalo de nuevo.'
MENSAJE_DESACTIVADA = 'Esta cuenta está desactivada. Contacta al administrador de AgroAsesor.'
MENSAJE_NO_VINCULADA = (
    'No se pudo vincular esta cuenta con Google. Entra con tu contraseña o contacta al administrador de AgroAsesor.'
)


class ErrorGoogle(Exception):
    """La respuesta de Google no es válida o no se pudo confirmar."""


def google_variables_faltantes():
    """Nombres (nunca valores) de las variables de Google que no están definidas."""
    return [
        nombre
        for nombre in ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET')
        if not str(getattr(settings, nombre, '') or '').strip()
    ]


def google_configurado():
    return not google_variables_faltantes()


_aviso_emitido = False


def _avisar_si_falta_configuracion():
    """Deja UNA línea en el log del servidor (por instancia) cuando el botón se oculta por falta de variables."""
    global _aviso_emitido
    if _aviso_emitido:
        return
    _aviso_emitido = True
    logger.warning(
        'Inicio de sesión con Google desactivado: faltan las variables %s. En Vercel defínelas para el ámbito '
        'Production y vuelve a desplegar.',
        ', '.join(google_variables_faltantes()),
    )


def google_login_url():
    """Ruta del botón «Continuar con Google».

    Con credenciales, el botón inicia el flujo real. Sin credenciales solo se muestra en desarrollo (DEBUG), junto a
    un aviso de configuración; en producción se oculta para no ofrecer un acceso que no funciona.
    """
    if google_configurado() or settings.DEBUG:
        return reverse('google_iniciar')
    _avisar_si_falta_configuracion()
    return ''


def direccion_de_retorno(request):
    """URL exacta a la que Google devuelve a la persona; debe estar autorizada, carácter por carácter, en Google Cloud.

    Prioridad: ``GOOGLE_REDIRECT_URI`` (si se define) → ``SITE_URL`` + ruta de retorno → dirección de la petición
    (con ``https`` si Django confía en el proxy; ver ``SECURE_PROXY_SSL_HEADER``).
    """
    explicita = str(getattr(settings, 'GOOGLE_REDIRECT_URI', '') or '').strip()
    if explicita:
        return explicita
    sitio = str(getattr(settings, 'SITE_URL', '') or '').strip().rstrip('/')
    if sitio:
        return sitio + reverse('google_callback')
    return request.build_absolute_uri(reverse('google_callback'))


def _b64url(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b'=').decode('ascii')


def _decodificar_jwt(token):
    """Payload de un JWT (sin verificar la firma: ver la nota del módulo)."""
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except (AttributeError, IndexError, ValueError) as exc:
        raise ErrorGoogle('id_token ilegible') from exc


def canjear_codigo(datos):
    """POST al endpoint de tokens de Google. Separado para poder simularlo en las pruebas."""
    cuerpo = urllib.parse.urlencode(datos).encode('ascii')
    solicitud = urllib.request.Request(
        URL_TOKEN,
        data=cuerpo,
        headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(solicitud, timeout=10) as respuesta:
            return json.loads(respuesta.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        # Google explica el rechazo con un código público (redirect_uri_mismatch, invalid_client, invalid_grant…).
        raise ErrorGoogle(f'Google rechazó el canje del código: {_codigo_de_error(exc)}') from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise ErrorGoogle('no se pudo canjear el código') from exc


def _codigo_de_error(exc):
    """Código de error que Google devuelve en el cuerpo (texto corto y público); nunca datos de la persona."""
    try:
        codigo = json.loads(exc.read(2000).decode('utf-8')).get('error')
    except (AttributeError, ValueError, UnicodeDecodeError, OSError):
        codigo = None
    return codigo if isinstance(codigo, str) and codigo.replace('_', '').isalnum() and len(codigo) <= 40 else f'HTTP {exc.code}'


def validar_id_token(token, nonce):
    """Devuelve (correo, nombre, sub) si el id_token es de Google, para esta app, vigente y con correo verificado."""
    datos = _decodificar_jwt(token)
    ahora = time.time()
    if datos.get('iss') not in EMISORES:
        raise ErrorGoogle('emisor inválido')
    audiencia = datos.get('aud')
    audiencias = audiencia if isinstance(audiencia, list) else [audiencia]
    if settings.GOOGLE_CLIENT_ID not in audiencias:
        raise ErrorGoogle('audiencia inválida')
    if not isinstance(datos.get('exp'), (int, float)) or datos['exp'] < ahora - 60:
        raise ErrorGoogle('token vencido')
    if not nonce or not secrets.compare_digest(str(datos.get('nonce', '')), nonce):
        raise ErrorGoogle('nonce inválido')
    correo = str(datos.get('email', '')).strip().lower()
    if not correo or datos.get('email_verified') not in (True, 'true'):
        raise ErrorGoogle('correo no verificado')
    sub = datos.get('sub')
    if not isinstance(sub, str) or not sub.strip() or len(sub) > 255:
        raise ErrorGoogle('sub inválido')
    nombre = str(datos.get('name') or ' '.join(filter(None, [datos.get('given_name'), datos.get('family_name')])))
    return correo, nombre.strip(), sub


@require_POST
def google_iniciar(request):
    if not google_configurado():
        messages.warning(
            request,
            'El inicio de sesión con Google todavía no está configurado: faltan GOOGLE_CLIENT_ID y '
            'GOOGLE_CLIENT_SECRET (variables de entorno; en local, el archivo .env).',
        )
        return redirect('login')
    verificador = secrets.token_urlsafe(64)
    flujo = {
        'state': secrets.token_urlsafe(32),
        'nonce': secrets.token_urlsafe(32),
        'verificador': verificador,
        'redirect_uri': direccion_de_retorno(request),
        'creado': time.time(),
    }
    request.session[CLAVE_FLUJO] = flujo
    parametros = {
        'client_id': settings.GOOGLE_CLIENT_ID,
        'redirect_uri': flujo['redirect_uri'],
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': flujo['state'],
        'nonce': flujo['nonce'],
        'code_challenge': _b64url(hashlib.sha256(verificador.encode('ascii')).digest()),
        'code_challenge_method': 'S256',
        'prompt': 'select_account',
        'access_type': 'online',
    }
    return redirect(f'{URL_AUTORIZACION}?{urllib.parse.urlencode(parametros)}')


@never_cache
def google_callback(request):
    flujo = request.session.pop(CLAVE_FLUJO, None)
    if request.GET.get('error'):
        messages.warning(request, 'Cancelaste el inicio de sesión con Google o Google no lo autorizó.')
        return redirect('login')
    state = request.GET.get('state', '')
    codigo = request.GET.get('code', '')
    motivo = None
    if not google_configurado():
        motivo = 'Google no está configurado'
    elif not flujo:
        motivo = 'no hay un inicio de sesión en curso en la sesión (cookie de sesión ausente o vencida)'
    elif not state or not codigo:
        motivo = 'el retorno no trae state o code'
    elif not secrets.compare_digest(state, flujo.get('state', '')):
        motivo = 'el state no coincide'
    elif time.time() - flujo.get('creado', 0) > VIGENCIA_FLUJO:
        motivo = 'el inicio de sesión tardó demasiado en completarse'
    if motivo:
        logger.warning('Retorno de Google rechazado: %s.', motivo)
        messages.warning(request, MENSAJE_FALLO)
        return redirect('login')
    try:
        tokens = canjear_codigo(
            {
                'code': codigo,
                'client_id': settings.GOOGLE_CLIENT_ID,
                'client_secret': settings.GOOGLE_CLIENT_SECRET,
                'redirect_uri': flujo['redirect_uri'],
                'grant_type': 'authorization_code',
                'code_verifier': flujo['verificador'],
            }
        )
        if not isinstance(tokens, dict) or 'id_token' not in tokens:
            raise ErrorGoogle('respuesta sin id_token')
        correo, nombre, sub = validar_id_token(tokens['id_token'], flujo.get('nonce', ''))
    except ErrorGoogle as exc:
        logger.warning('Inicio de sesión con Google no completado: %s.', exc)
        messages.warning(request, MENSAJE_FALLO)
        return redirect('login')

    request.session.pop(CLAVE_REGISTRO, None)
    request.session.pop(CLAVE_VINCULO, None)
    decision = vinculacion.decidir(sub, correo)
    if decision.accion == 'desactivada':
        messages.warning(request, MENSAJE_DESACTIVADA)
        return redirect('login')
    if decision.accion == 'entrar':
        vinculacion.registrar_acceso(sub, correo)
        login(request, decision.usuario, backend=BACKEND)  # misma sesión de Django; roles y permisos intactos
        return redirect(destino_inicial(decision.usuario))
    if decision.accion == 'reclamar':
        try:
            identidad = vinculacion.reclamar(decision.usuario, sub, correo)
        except IntegrityError:  # el sub o la cuenta se vincularon en paralelo
            identidad = None
        if identidad is not None:
            login(request, decision.usuario, backend=BACKEND)
            return redirect(destino_inicial(decision.usuario))
        decision = vinculacion.decidir(sub, correo)  # el reclamo ya se usó: se vuelve a evaluar sin él
        if decision.accion in ('entrar', 'reclamar', 'desactivada'):
            messages.warning(request, MENSAJE_FALLO)
            return redirect('login')
    if decision.accion == 'registro':
        request.session[CLAVE_REGISTRO] = {'correo': correo, 'nombre': nombre, 'sub': sub, 'creado': time.time()}
        return redirect('google_completar')
    vinculacion.registrar_evento(vinculacion.Evento.CONFIRMACION_PEDIDA, decision.usuario, decision.motivo, sub)
    request.session[CLAVE_VINCULO] = {'correo': correo, 'sub': sub, 'motivo': decision.motivo, 'creado': time.time()}
    return redirect('google_vincular')


@never_cache
def google_completar(request):
    """Datos obligatorios del agricultor para quien entra por primera vez con Google."""
    pendiente = request.session.get(CLAVE_REGISTRO)
    if request.user.is_authenticated:
        return redirect(destino_inicial(request.user))
    if (
        not pendiente
        or not pendiente.get('sub')  # sesión de antes de guardar el sub: se repite el paso por Google
        or time.time() - pendiente.get('creado', 0) > VIGENCIA_REGISTRO
    ):
        request.session.pop(CLAVE_REGISTRO, None)
        messages.warning(request, 'Vuelve a continuar con Google para crear tu cuenta.')
        return redirect('login')
    correo = pendiente['correo']
    form = RegistroGoogleForm(
        request.POST if request.method == 'POST' else None,
        correo=correo,
        initial={'nombre_completo': pendiente.get('nombre', '')},
    )
    error = ''
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                AceptacionPoliticas.objects.create(usuario=user, version=AceptacionPoliticas.VERSION_ACTUAL)
                vinculacion.vincular(user, pendiente['sub'], correo, IdentidadGoogle.Metodo.REGISTRO)
        except IntegrityError:  # el correo o el sub se registraron mientras tanto: no se duplica nada
            error = 'Este correo electrónico ya está registrado. Inicia sesión con tu cuenta.'
        else:
            request.session.pop(CLAVE_REGISTRO, None)
            login(request, user, backend=BACKEND)
            messages.success(request, 'Tu cuenta se creó correctamente con Google. Ya iniciaste sesión.')
            return redirect(destino_inicial(user))
    return render(request, 'registration/google_completar.html', {'form': form, 'correo': correo, 'error': error})


@never_cache
def google_vincular(request):
    """Confirmar que una cuenta existente es propia antes de vincularla con Google.

    Google ya demostró que la persona controla el correo; aquí demuestra que la cuenta es suya escribiendo su
    contraseña (con los límites de intentos del inicio de sesión). Si no la conoce, la recupera por correo, lo que
    reemplaza cualquier contraseña puesta por otra persona y cierra sus sesiones, y vuelve a continuar con Google.
    """
    if request.user.is_authenticated:
        return redirect(destino_inicial(request.user))
    pendiente = request.session.get(CLAVE_VINCULO)
    if not pendiente or time.time() - pendiente.get('creado', 0) > VIGENCIA_VINCULO:
        request.session.pop(CLAVE_VINCULO, None)
        messages.warning(request, 'Vuelve a continuar con Google para vincular tu cuenta.')
        return redirect('login')
    correo, sub, motivo = pendiente['correo'], pendiente['sub'], pendiente['motivo']
    # Solo se ofrece la contraseña si alguna cuenta activa con ese correo la tiene y ninguna está ya vinculada.
    candidatas = vinculacion.candidatos_por_correo(correo)
    con_clave = motivo != 'otra_identidad' and any(u.is_active and u.has_usable_password() for u in candidatas)
    error = ''
    status = 200
    if request.method == 'POST' and con_clave:
        user = authenticate(request, username=correo, password=request.POST.get('password', ''))
        if user is None:
            vinculacion.registrar_evento(vinculacion.Evento.CLAVE_RECHAZADA, None, motivo, sub)
            bloqueo = limites.espera_login(request, correo)
            if bloqueo:
                error, status = limites.mensaje_bloqueo(bloqueo), 429
            else:
                error = 'La contraseña no es correcta.'
        elif not mismo_correo(user.email or '', correo) or IdentidadGoogle.objects.filter(usuario=user).exists():
            error = MENSAJE_NO_VINCULADA
        else:
            try:
                vinculacion.vincular(user, sub, correo, IdentidadGoogle.Metodo.CLAVE)
            except IntegrityError:
                error = MENSAJE_NO_VINCULADA
            else:
                request.session.pop(CLAVE_VINCULO, None)
                login(request, user, backend=BACKEND)
                messages.success(request, 'Tu cuenta quedó vinculada con Google. Desde ahora puedes entrar con ambos.')
                return redirect(destino_inicial(user))
    contexto = {'correo': correo, 'motivo': motivo, 'con_clave': con_clave, 'error': error}
    return render(request, 'registration/google_vincular.html', contexto, status=status)
