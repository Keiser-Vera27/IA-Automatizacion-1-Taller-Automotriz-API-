"""
Rutas de búsqueda y ficha de vehículos.
"""

from fastapi import APIRouter, Request

from backend.servicios.acceso import obtener_cliente_seguro
from backend.servicios.vehiculos import buscar, ficha, resumen

router = APIRouter()

@router.get("/vehiculos/buscar")
def buscar_vehiculos(request: Request, q: str = ""):
    """Vehículos del taller que coinciden con placa, cliente, cédula o teléfono."""
    _, taller_id = obtener_cliente_seguro(request)
    return buscar(q, taller_id)


@router.get("/vehiculos/resumen")
def resumen_vehiculos(request: Request):
    """Cifras de la vista (vehículos registrados, en el taller ahora, garantías
    activas y visitas del mes) y los vehículos con su visita más reciente."""
    _, taller_id = obtener_cliente_seguro(request)
    return resumen(taller_id)


@router.get("/vehiculos/{placa}/ficha")
def ficha_vehiculo(placa: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    return ficha(placa, taller_id)
