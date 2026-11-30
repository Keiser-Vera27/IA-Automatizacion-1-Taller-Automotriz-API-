"""
Rutas con datos generales del taller autenticado y su tablero.
"""

from datetime import datetime
from fastapi import APIRouter, HTTPException, Request

from backend.core.config import supabase
from backend.core.seguridad import obtener_cliente_seguro
from backend.core.tiempo import ZONA_ECUADOR
from backend.servicios.estadisticas import (
    MAX_DIAS_DASHBOARD,
    alertas_inventario,
    garantias_periodo,
    ordenes_abiertas,
    periodo_anterior,
    resumen_periodo,
    texto_rango,
)
from backend.servicios.modulos import exigir_modulo, modulos_activos

router = APIRouter()

@router.get("/mi-taller")
def mi_taller(request: Request):
    """
    Devuelve el nombre del taller del usuario autenticado, tal como lo
    ingresó el admin al crearlo, para mostrarlo en el saludo de bienvenida.
    """
    _, taller_id = obtener_cliente_seguro(request)
    data = supabase.table("talleres").select("*").eq("id", taller_id).execute().data
    fila = data[0] if data else {}
    nombre = fila.get("nombre") or "tu taller"
    # Módulos activos: la página oculta lo que el plan no incluye
    # (el backend igual lo bloquea con exigir_modulo)
    return {"nombre_taller": nombre, "plan": fila.get("plan_codigo"),
            "modulos": sorted(modulos_activos(taller_id))}


@router.get("/dashboard-stats")
def dashboard_stats(request: Request, desde: str | None = None, hasta: str | None = None):
    """Dashboard analítico de un período (AAAA-MM-DD; por defecto, el mes en curso)."""
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "dashboard")

    hoy = datetime.now(ZONA_ECUADOR).date()
    try:
        desde_d = datetime.strptime(desde, "%Y-%m-%d").date() if desde else hoy.replace(day=1)
        hasta_d = datetime.strptime(hasta, "%Y-%m-%d").date() if hasta else hoy
    except ValueError:
        raise HTTPException(status_code=400, detail="Fechas inválidas (formato AAAA-MM-DD).")
    if desde_d > hasta_d:
        raise HTTPException(status_code=400, detail="La fecha 'desde' no puede ser mayor que 'hasta'.")
    if (hasta_d - desde_d).days + 1 > MAX_DIAS_DASHBOARD:
        raise HTTPException(status_code=400, detail="El período máximo es de 3 años.")

    actual = resumen_periodo(taller_id, desde_d, hasta_d)
    ant_desde, ant_hasta = periodo_anterior(desde_d, hasta_d)
    anterior = resumen_periodo(taller_id, ant_desde, ant_hasta, detalle=False)

    # La serie anterior se alinea por posición (día 1 con día 1, semana 1 con semana 1)
    n = len(actual["etiquetas"])
    serie_anterior = (anterior["serie_ingresos"] + [None] * n)[:n]

    activos = modulos_activos(taller_id)
    return {
        "periodo": {"desde": desde_d.isoformat(), "hasta": hasta_d.isoformat(),
                    "texto": texto_rango(desde_d, hasta_d), "granularidad": actual["granularidad"]},
        "anterior": {"desde": ant_desde.isoformat(), "hasta": ant_hasta.isoformat(),
                     "texto": texto_rango(ant_desde, ant_hasta)},
        "kpis": {k: {"valor": actual[k], "anterior": anterior[k]}
                 for k in ("facturado", "egresos", "neto", "atendidos", "ticket")},
        "ingresados": actual["ingresados"],
        "serie": {"etiquetas": actual["etiquetas"], "ingresos": actual["serie_ingresos"],
                  "egresos": actual["serie_egresos"], "ingresos_anterior": serie_anterior},
        "servicios": actual["servicios"],
        "fugas": {
            "abiertas": ordenes_abiertas(taller_id),
            "sin_cobro": actual["sin_cobro"],
            "garantias": (garantias_periodo(taller_id, actual["inicio_utc"], actual["fin_utc"])
                          if "control_garantias" in activos else None),
        },
        "inventario": alertas_inventario(taller_id) if "inventario" in activos else None,
    }
