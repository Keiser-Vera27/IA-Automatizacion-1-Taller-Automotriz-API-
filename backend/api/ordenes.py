"""
Rutas de órdenes de trabajo: cierre sin cobro, reapertura, pendientes y
reclamos al proveedor.
"""

from fastapi import APIRouter, HTTPException, Request

from backend.modelos.ordenes import ActualizacionReclamoProveedor, CierreSinCobro
from backend.repositorios import reparaciones as repo_reparaciones
from backend.servicios.acceso import obtener_cliente_seguro
from backend.servicios.cierres import cerrar_sin_cobro, ordenes_previas, reabrir
from backend.servicios.modulos import exigir_modulo
from backend.servicios.ordenes import MOTIVOS_CIERRE_SIN_COBRO, MOTIVOS_CON_DETALLE_OBLIGATORIO
from backend.servicios.pendientes import vehiculos_en_taller

router = APIRouter()

@router.get("/motivos-cierre")
def listar_motivos_cierre(request: Request):
    obtener_cliente_seguro(request)
    return {"motivos": [{"clave": k, "texto": v, "detalle_obligatorio": k in MOTIVOS_CON_DETALLE_OBLIGATORIO}
                        for k, v in MOTIVOS_CIERRE_SIN_COBRO.items()]}

@router.post("/reparaciones/{reparacion_id}/cerrar-sin-cobro")
def cerrar_orden_sin_cobro(reparacion_id: str, datos: CierreSinCobro, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)

    return cerrar_sin_cobro(reparacion_id, datos, taller_id)


# ==============================================================================
# REABRIR ORDEN (corrige un cierre por error, solo órdenes cerradas HOY)
# ==============================================================================
@router.post("/reparaciones/{reparacion_id}/reabrir")
def reabrir_orden(reparacion_id: str, request: Request):
    """Vuelve a poner en Pendiente una orden cerrada hoy (con o sin cobro).
    - Se DESHACE lo que trajo el mensaje de cierre: sus trabajos, los materiales
      que descontó (vuelven al stock) y lo que agregó al motivo. Al cerrarla de
      nuevo se escribe el cierre desde cero, sin duplicar trabajos.
    - Se conservan los trabajos y repuestos registrados ANTES del cierre
      (ingreso, avances y cotizaciones aprobadas).
    - Se borra lo demás del cierre: cobro, pago, garantía entregada, motivo de
      cierre y el reclamo de garantía."""
    _, taller_id = obtener_cliente_seguro(request)
    return reabrir(reparacion_id, taller_id)


# ==============================================================================
# GARANTÍAS — ETAPA 2: reclamos ligados, reporte y reclamos a proveedores
# ==============================================================================
@router.get("/reparaciones/{reparacion_id}/ordenes-previas")
def ordenes_previas_vehiculo(reparacion_id: str, request: Request):
    """Trabajos terminados anteriores del mismo vehículo (para elegir cuál cubre
    la garantía). Incluye el estado de su garantía y los repuestos con proveedor."""
    _, taller_id = obtener_cliente_seguro(request)
    return ordenes_previas(reparacion_id, taller_id)

@router.patch("/reparaciones/{reparacion_id}/reclamo-proveedor")
def actualizar_reclamo_proveedor(reparacion_id: str, datos: ActualizacionReclamoProveedor, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "control_garantias")
    res = repo_reparaciones.actualizar_reclamo_proveedor(taller_id, reparacion_id, {
        "reclamo_proveedor_estado": datos.estado,
        "reclamo_proveedor_monto": round(datos.monto, 2) if datos.estado == "Aprobado" else 0,
    })
    if not res:
        raise HTTPException(status_code=404, detail="No se encontró el reclamo en este taller.")
    return {"status": "ok"}


@router.get("/vehiculos-pendientes")
def listar_pendientes(request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    return vehiculos_en_taller(taller_id)
