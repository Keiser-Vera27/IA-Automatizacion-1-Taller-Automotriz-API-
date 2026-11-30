"""
Rutas de reportes: cuadre del día, órdenes cerradas, ranking, liquidación
y garantías.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request

from backend.core.tiempo import validar_fecha_iso, ZONA_ECUADOR
from backend.servicios.acceso import obtener_cliente_seguro
from backend.servicios.caja import cuadre_del_dia, ordenes_cerradas_del_dia
from backend.servicios.comisiones import liquidacion, ranking_del_ano
from backend.servicios.garantias import reporte_de_garantias
from backend.servicios.modulos import exigir_modulo

router = APIRouter()

@router.get("/reporte-dia")
def reporte_del_dia(request: Request, fecha: str | None = None):
    """
    Cuadre de caja del día (día calendario de Ecuador; 'fecha' opcional YYYY-MM-DD).
    Incluye todo lo necesario para cerrar caja:
      - Totales: ingresos, egresos, neto, mano de obra vs repuestos.
      - Ingresos por método de pago (efectivo / transferencia por banco / tarjeta).
      - Efectivo esperado en caja (efectivo cobrado - egresos).
      - Detalle de órdenes cerradas (hora, placa, cliente, trabajo, técnico, pago).
      - Egresos con detalle y total por responsable.
      - Rendimiento y comisiones por técnico.
      - Movimiento de vehículos del día y alertas de datos incompletos.
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    return cuadre_del_dia(fecha, cliente_seguro, taller_id)


@router.get("/ordenes-cerradas")
def ordenes_cerradas(request: Request, fecha: str):
    """Mismo resultado que el pedido por chat, para consultarlo directo por fecha."""
    _, taller_id = obtener_cliente_seguro(request)
    fecha_ok = validar_fecha_iso(fecha)
    if not fecha_ok:
        raise HTTPException(status_code=400, detail="Fecha inválida. Usa el formato AAAA-MM-DD.")
    if fecha_ok > datetime.now(ZONA_ECUADOR).date().isoformat():
        raise HTTPException(status_code=400, detail=f"La fecha {fecha_ok} todavía no ha llegado.")
    return ordenes_cerradas_del_dia(taller_id, fecha_ok)

# ==============================================================================
# RANKING ANUAL Y LEADERBOARD DE TÉCNICOS
# ==============================================================================

@router.get("/ranking-anual")
def ranking_anual(request: Request, anio: int | None = None):
    """
    Devuelve el acumulado histórico de todo el año (restando repuestos) 
    para mostrar un dashboard de posiciones en vivo ordenado del que más genera.
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "tecnicos")
    
    return ranking_del_ano(anio, taller_id)

# ==============================================================================
# REPORTE DE LIQUIDACIÓN / QUINCENA POR RANGO DE FECHAS PERSONALIZADO
# ==============================================================================

@router.get("/reporte-liquidacion")
def reporte_liquidacion(request: Request, fecha_inicio: str, fecha_fin: str):
    """
    Calcula el consolidado de trabajos, mano de obra y comisiones por técnico 
    en un rango de fechas totalmente personalizado (ej. cortes quincenales por feriados).
    Formato esperado de fechas: YYYY-MM-DD
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "tecnicos")

    return liquidacion(fecha_inicio, fecha_fin, taller_id)


@router.get("/reporte-garantias")
def reporte_garantias(request: Request, desde: str | None = None, hasta: str | None = None):
    """Control de garantías del taller en un período (por defecto, últimos 90 días):
    garantías entregadas, reclamos, tasa de retorno y costo, por técnico, por
    servicio, por causa y por repuesto; más los reclamos a proveedores."""
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "control_garantias")
    return reporte_de_garantias(desde, hasta, taller_id)
