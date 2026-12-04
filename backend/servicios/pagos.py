"""
Reglas de facturación de la suscripción de cada taller y su estado de salud.
"""

from datetime import date, datetime

from fastapi import HTTPException

from backend.core.tiempo import ZONA_ECUADOR
from backend.modelos.admin import PagoRequest
from backend.repositorios import pagos as repo_pagos, talleres as repo_talleres
from backend.servicios.modulos import (
    es_error_migracion_planes,
    MESES_POR_PERIODO,
    PERIODOS_FACTURACION,
)

# ------------------------------------------------------------------------------
# PAGOS DE LOS TALLERES Y RESUMEN DEL PANEL ADMIN
#   Cada cobro queda en la tabla 'pagos' (cuánto, cuándo, cómo y qué cubre).
#   El Resumen muestra ingresos reales por mes y plan (como entró el dinero, sin
#   repartir los pagos anuales), próximos cobros, cuánto ha pagado cada taller
#   y la salud de cada taller según su uso de las últimas 8 semanas.
# ------------------------------------------------------------------------------
MIGRACION_PAGOS = "sql/2026-11-27_pagos_talleres.sql"
METODOS_PAGO = ("efectivo", "transferencia", "deposito", "tarjeta", "otro")
SEMANAS_USO = 8


def falta_tabla_pagos(e: Exception) -> bool:
    texto = str(e)
    return "pagos" in texto and ("does not exist" in texto or "PGRST" in texto or "schema cache" in texto)


def sumar_meses(d: date, meses: int) -> date:
    """Misma fecha 'meses' después; si ese día no existe (31 de feb), el último del mes."""
    total = d.month - 1 + meses
    anio, mes = d.year + total // 12, total % 12 + 1
    for dia in (d.day, 30, 29, 28):
        try:
            return date(anio, mes, dia)
        except ValueError:
            continue
    return date(anio, mes, 28)


def precio_esperado(taller: dict, planes: dict) -> tuple[float, str, str]:
    """(precio del periodo, periodo, código de plan) que le corresponde cobrar a un taller."""
    periodo = taller.get("periodo_facturacion") or (taller.get("plan") if taller.get("plan") in PERIODOS_FACTURACION else "mensual")
    codigo = taller.get("plan_codigo") or "pro"
    plan = planes.get(codigo)
    precio = float(plan.get(f"precio_{periodo}") or 0) if plan else 0.0
    return precio, periodo, codigo


def salud_taller(semanas: list[int]) -> str:
    """activo / bajando / inactivo según las últimas 2 semanas frente a las 6 anteriores."""
    recientes, previas = semanas[-2:], semanas[:-2]
    if sum(recientes) == 0:
        return "inactivo"
    prom_prev = sum(previas) / len(previas) if previas else 0
    prom_rec = sum(recientes) / len(recientes)
    if prom_prev >= 2 and prom_rec < prom_prev * 0.6:
        return "bajando"
    return "activo"


def registrar_pago(taller_id: str, datos: PagoRequest, admin_email):
    """Registra un pago y extiende la suscripción del taller."""
    filas = repo_talleres.obtener(taller_id)
    if not filas:
        raise HTTPException(status_code=404, detail="Ese taller no existe")
    taller = filas[0]

    hoy = datetime.now(ZONA_ECUADOR).date()
    fecha_pago = datos.fecha_pago or hoy
    if fecha_pago > hoy:
        raise HTTPException(status_code=400, detail="La fecha del pago no puede ser futura")

    # Si no se indica hasta cuándo cubre: desde el vencimiento actual (si aún no
    # venció) o desde hoy, más los meses del periodo pagado.
    if datos.cubre_hasta:
        cubre_hasta = datos.cubre_hasta
    else:
        vence = taller.get("fecha_vencimiento")
        base = date.fromisoformat(str(vence)[:10]) if vence else hoy
        cubre_hasta = sumar_meses(max(base, hoy), MESES_POR_PERIODO[datos.periodo])

    pago = {
        "taller_id": taller_id, "monto": round(datos.monto, 2), "fecha_pago": fecha_pago.isoformat(),
        "plan_codigo": taller.get("plan_codigo"), "periodo": datos.periodo, "metodo": datos.metodo,
        "nota": datos.nota.strip(), "cubre_hasta": cubre_hasta.isoformat(),
        "admin_email": admin_email,
    }
    try:
        guardado = repo_pagos.registrar(pago)
    except Exception as e:
        if falta_tabla_pagos(e):
            raise HTTPException(status_code=500, detail=f"Falta ejecutar en Supabase la migración {MIGRACION_PAGOS}.")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar el pago: {e}")

    # Renovación: activo hasta la nueva fecha y con el periodo que pagó
    cambios = {"estado_pago": "activo", "fecha_vencimiento": cubre_hasta.isoformat(), "plan": datos.periodo}
    try:
        repo_talleres.actualizar(taller_id, {**cambios, "periodo_facturacion": datos.periodo})
    except Exception as e:
        if not es_error_migracion_planes(e):
            raise
        repo_talleres.actualizar(taller_id, cambios)

    return {"status": "éxito", "pago": guardado[0] if guardado else pago,
            "mensaje": f"Pago de ${datos.monto:,.2f} registrado. {taller.get('nombre')} queda activo hasta el {cubre_hasta.isoformat()}."}
