from celery import shared_task
from .ia.trabajos import ejecutar, limpiar


@shared_task(ignore_result=True)
def ejecutar_trabajo(pk):
    # Único argumento en Redis: UUID. Nunca claves, sesión, prompts ni adjuntos.
    ejecutar(pk)


@shared_task(ignore_result=True)
def limpiar_trabajos():
    limpiar()


@shared_task(ignore_result=True)
def sincronizar_fuente(pk):
    """Indexa una fuente recién aprobada por el administrador. El resultado queda en el catálogo."""
    from .ia.biblioteca import sincronizar, limpiar_interrumpidas
    from .ia.proveedor import ErrorIA
    limpiar_interrumpidas()
    try:
        sincronizar(pk)
    except ErrorIA:
        pass  # Estado, mensaje y próximo intento quedan registrados en la fuente.


@shared_task(ignore_result=True)
def indexar_vectores_biblioteca(institucion_id, usuario_id, proveedor, maximo):
    """Lote de embeddings pedido por un administrador, con la conexión de su institución."""
    from .models import Institucion, Usuario
    from .tenancy import institucion_activa
    from .ia.biblioteca import indexar_vectores
    from .ia.configuracion import leer_conexiones, usar_configuraciones
    from .ia.ejecucion import registrar_operacion, usar_proveedor
    from .ia.proveedor import ErrorIA
    institucion = Institucion.objects.get(pk=institucion_id)
    usuario = Usuario.objects.get(pk=usuario_id, tipo_usuario='ADMIN')
    with institucion_activa(institucion), usar_configuraciones(leer_conexiones(institucion)), usar_proveedor(proveedor):
        try:
            with registrar_operacion(usuario, proveedor, 'Vectores de la biblioteca'):
                indexar_vectores(proveedor, maximo=maximo)
        except ErrorIA:
            pass  # El error queda en el registro de IA de la institución.


@shared_task(ignore_result=True)
def actualizar_biblioteca():
    from django.conf import settings
    from django.db.models import Q
    from django.utils import timezone
    from .models import FuenteBiblioteca
    from .ia.biblioteca import sincronizar, limpiar_interrumpidas
    from .ia.proveedor import ErrorIA
    if not settings.BIBLIOTECA_AUTOMATICA:
        return
    limpiar_interrumpidas()
    # Un documento por ejecución; el arrendamiento evita solapamientos entre workers.
    fuente = FuenteBiblioteca.objects.filter(aprobada=True, automatica=True).filter(
        Q(proxima_revision__isnull=True) | Q(proxima_revision__lte=timezone.now())).filter(
        Q(bloqueo_hasta__isnull=True) | Q(bloqueo_hasta__lt=timezone.now())).order_by('proxima_revision', 'pk').first()
    if fuente:
        try:
            sincronizar(fuente.pk)
        except ErrorIA:
            pass  # Diagnóstico seguro y próximo intento persistidos en el catálogo.
