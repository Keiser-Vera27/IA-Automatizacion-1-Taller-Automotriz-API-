"""
Repositorio de pagos de la suscripción de cada taller (tabla 'pagos').
"""

from backend.core.config import supabase
from backend.core.consultas import _paginar


def registrar(pago: dict) -> list[dict]:
    return supabase.table("pagos").insert(pago).execute().data


def del_taller(taller_id) -> list[dict]:
    """Pagos del taller, del más reciente al más antiguo."""
    return supabase.table("pagos").select("*").eq("taller_id", taller_id) \
        .order("fecha_pago", desc=True).order("id", desc=True).execute().data or []


def todos_resumidos() -> list[dict]:
    """Todos los pagos (solo las columnas del resumen del panel), paginados."""
    return _paginar(lambda: supabase.table("pagos").select("taller_id, monto, fecha_pago, plan_codigo").order("id"))
