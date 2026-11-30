"""
Reglas de facturación de la suscripción de cada taller y su estado de salud.
"""

from datetime import date

from backend.servicios.modulos import PERIODOS_FACTURACION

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
