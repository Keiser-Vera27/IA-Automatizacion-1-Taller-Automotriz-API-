"""
Rutas con datos generales del taller autenticado y su tablero.
"""

from fastapi import APIRouter, Request

from backend.repositorios import talleres as repo_talleres
from backend.servicios.acceso import obtener_cliente_seguro, obtener_sesion
from backend.servicios.estadisticas import tablero
from backend.servicios.modulos import exigir_modulo, modulos_activos

router = APIRouter()

@router.get("/mi-taller")
def mi_taller(request: Request):
    """
    Devuelve el nombre del taller del usuario autenticado, tal como lo
    ingresó el admin al crearlo, para mostrarlo en el saludo de bienvenida.
    """
    _, taller_id, usuario = obtener_sesion(request)
    data = repo_talleres.obtener(taller_id)
    fila = data[0] if data else {}
    nombre = fila.get("nombre") or "tu taller"
    # Módulos activos: la página oculta lo que el plan no incluye
    # (el backend igual lo bloquea con exigir_modulo)
    # rol: la página solo muestra los botones que el usuario puede usar
    # (el backend igual verifica el rol en cada acción)
    return {"nombre_taller": nombre, "plan": fila.get("plan_codigo"),
            "modulos": sorted(modulos_activos(taller_id)), "rol": usuario.rol,
            "capacidad": usuario.capacidad}


@router.get("/dashboard-stats")
def dashboard_stats(request: Request, desde: str | None = None, hasta: str | None = None):
    """Dashboard analítico de un período (AAAA-MM-DD; por defecto, el mes en curso)."""
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "dashboard")

    return tablero(desde, hasta, taller_id)
