"""
Rutas de cotizaciones (internas y la vista pública para el cliente).
"""

from fastapi import APIRouter, HTTPException, Request

from backend.core.tiempo import ahora_utc_str
from backend.modelos.cotizaciones import AvisosVistos, NuevaCotizacion, RespuestaCotizacion
from backend.repositorios import cotizaciones as repo_cotizaciones
from backend.servicios.acceso import obtener_cliente_seguro
from backend.servicios.cotizaciones import (
    _cotizacion_por_token,
    _error_cotizaciones,
    avisos_pendientes,
    crear,
    de_la_orden,
    responder,
    url_publica,
    vista_publica,
)
from backend.core import limites
from backend.servicios.modulos import exigir_modulo

router = APIRouter()

@router.post("/reparaciones/{reparacion_id}/cotizaciones")
def crear_cotizacion(reparacion_id: str, datos: NuevaCotizacion, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    base = url_publica(request)
    return crear(reparacion_id, datos, taller_id, base)


@router.get("/reparaciones/{reparacion_id}/cotizaciones")
def listar_cotizaciones(reparacion_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    base = url_publica(request)
    return de_la_orden(reparacion_id, taller_id, base)


@router.post("/cotizaciones/{cotizacion_id}/anular")
def anular_cotizacion(cotizacion_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    try:
        filas = repo_cotizaciones.anular_pendiente(taller_id, cotizacion_id)
    except Exception as e:
        _error_cotizaciones(e)
    if not filas:
        raise HTTPException(status_code=400, detail="Solo se puede anular una cotización que el cliente aún no responde.")
    return {"status": "ok"}


@router.get("/cotizaciones/avisos")
def avisos_cotizaciones(request: Request):
    """Cotizaciones respondidas por el cliente que el taller aún no ha visto."""
    _, taller_id = obtener_cliente_seguro(request)
    return avisos_pendientes(taller_id)


@router.post("/cotizaciones/avisos/visto")
def marcar_avisos_vistos(datos: AvisosVistos, request: Request):
    """El taller pulsó OK en el aviso: no se vuelve a mostrar."""
    _, taller_id = obtener_cliente_seguro(request)
    try:
        repo_cotizaciones.marcar_avisos_vistos(taller_id, datos.ids, ahora_utc_str())
    except Exception as e:
        print(f"No se pudieron marcar los avisos de cotización como vistos: {e}")
    return {"status": "ok"}


@router.get("/publico/cotizaciones/{token}")
def ver_cotizacion_publica(token: str, request: Request):
    # Sin sesión: se limita por IP para que nadie pruebe códigos en masa
    limites.exigir(f"cotizacion:ver:{limites.ip_de(request)}", 60, 60, "Demasiadas consultas seguidas.")
    cot, items = _cotizacion_por_token(token)
    return vista_publica(cot, items)


@router.post("/publico/cotizaciones/{token}/responder")
def responder_cotizacion(token: str, datos: RespuestaCotizacion, request: Request):
    limites.exigir(f"cotizacion:responder:{limites.ip_de(request)}", 10, 60, "Demasiados intentos seguidos.")
    return responder(token, datos)
