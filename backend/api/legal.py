"""
Rutas de la aceptación de Términos y condiciones y Política de privacidad.
Los documentos son páginas estáticas en static/legal/ (servidas en /web/legal/).
"""

from fastapi import APIRouter, Request

from backend.modelos.legal import Aceptacion
from backend.servicios import legal
from backend.servicios.acceso import obtener_usuario_del_taller

router = APIRouter()


def _ip_cliente(request: Request) -> str | None:
    """IP real del usuario (Render pone la original al inicio de X-Forwarded-For)."""
    reenviada = request.headers.get("x-forwarded-for", "")
    return reenviada.split(",")[0].strip() or (request.client.host if request.client else None)


@router.get("/legal/estado")
def estado_legal(request: Request):
    """Qué documentos le falta aceptar al usuario y los textos de las casillas."""
    usuario, _ = obtener_usuario_del_taller(request)
    return legal.estado(str(usuario.id))


@router.post("/legal/aceptar")
def aceptar_legal(datos: Aceptacion, request: Request):
    """Registra la aceptación (quién, cuándo, versión, texto, IP y navegador)."""
    usuario, taller_id = obtener_usuario_del_taller(request)
    return legal.aceptar(usuario, taller_id, datos.aceptados, _ip_cliente(request),
                         request.headers.get("user-agent"))
