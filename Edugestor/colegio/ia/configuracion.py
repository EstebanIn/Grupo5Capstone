"""Conexiones de IA por institución, administradas por sus administradores y cifradas en la base de datos."""
import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

PROVEEDORES = ('gemini', 'qwen')
_configuraciones = ContextVar('ia_configuraciones', default=None)


def valor(proveedor, campo):
    personal = (_configuraciones.get() or {}).get(proveedor, {})
    if campo in personal:
        return personal[campo]
    return getattr(settings, proveedor.upper() + '_' + campo.upper(), '')


@contextmanager
def usar_configuraciones(configuraciones):
    token = _configuraciones.set(configuraciones)
    try:
        yield
    finally:
        _configuraciones.reset(token)


@sensitive_variables()
def _cifrador(*, crear=False):
    if settings.SESSION_ENGINE == 'django.contrib.sessions.backends.signed_cookies':
        raise ValueError('Se requieren sesiones almacenadas en el servidor.')
    ruta = Path(settings.IA_CREDENCIALES_ARCHIVO)
    if crear and not ruta.exists():
        try:
            descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, 'wb') as archivo:
                archivo.write(Fernet.generate_key())
    return Fernet(ruta.read_bytes().strip())


def _registro(institucion, *, crear=False):
    from colegio.models import ConfiguracionIA
    if institucion is None:
        return None
    if crear:
        return ConfiguracionIA.objects.get_or_create(institucion=institucion)[0]
    return ConfiguracionIA.objects.filter(institucion=institucion).first()


@sensitive_variables()
def _descifrar(texto):
    if not texto:
        return {}
    try:
        datos = json.loads(_cifrador().decrypt(texto.encode('ascii')))
    except (OSError, ValueError, TypeError, InvalidToken):
        # Clave maestra cambiada o dato corrupto: no usar otra clave en silencio.
        return {p: {'api_key': '', 'caducada': True} for p in PROVEEDORES}
    return {p: c for p, c in datos.items() if p in PROVEEDORES and isinstance(c, dict)}


@sensitive_variables()
def leer_conexiones(institucion):
    """Conexiones de la institución (solo los campos definidos; el resto sale del servidor)."""
    registro = _registro(institucion)
    return _descifrar(registro.conexiones) if registro else {}


def proveedor_institucion(institucion):
    """Proveedor fijado por el administrador o, si no eligió, el del servidor."""
    registro = _registro(institucion)
    return (registro.proveedor if registro and registro.proveedor else None) or settings.IA_PROVEEDOR


@sensitive_variables()
def guardar_conexion(institucion, proveedor, configuracion, usuario):
    if proveedor not in PROVEEDORES:
        raise ValueError('Proveedor no válido.')
    registro = _registro(institucion, crear=True)
    conexiones = _descifrar(registro.conexiones)
    conexiones[proveedor] = configuracion
    registro.conexiones = _cifrador(crear=True).encrypt(json.dumps(conexiones).encode()).decode('ascii')
    registro.actualizado_por = usuario
    registro.save()


def quitar_conexion(institucion, proveedor, usuario):
    registro = _registro(institucion)
    if not registro:
        return
    conexiones = _descifrar(registro.conexiones)
    conexiones.pop(proveedor, None)
    registro.conexiones = (_cifrador(crear=True).encrypt(json.dumps(conexiones).encode()).decode('ascii')
                           if conexiones else '')
    registro.actualizado_por = usuario
    registro.save()


def fijar_proveedor(institucion, proveedor, usuario):
    if proveedor not in PROVEEDORES:
        raise ValueError('Proveedor no válido.')
    registro = _registro(institucion, crear=True)
    registro.proveedor, registro.actualizado_por = proveedor, usuario
    registro.save()


def estado_publico(proveedor):
    personal = (_configuraciones.get() or {}).get(proveedor)
    return {'nombre': proveedor, 'titulo': 'Google · Gemini' if proveedor == 'gemini' else 'Alibaba Model Studio · Qwen',
            'personal': bool(personal and personal.get('api_key')), 'caducada': bool(personal and personal.get('caducada')),
            'configurado': bool(valor(proveedor, 'api_key')), 'modelo': valor(proveedor, 'model'),
            'embedding': getattr(settings, proveedor.upper() + '_EMBEDDING_MODEL'),
            'base_url': valor(proveedor, 'base_url') if proveedor == 'qwen' else '',
            'verificada': personal.get('verificada', '') if personal else ''}
