"""
Repositorio de gastos / egresos del taller (tabla 'gastos').
"""

from backend.core.config import supabase
from backend.core.consultas import _paginar


def registrar(fila: dict) -> None:
    supabase.table("gastos").insert(fila).execute()


def del_rango(db, taller_id, inicio_utc: str, fin_utc: str) -> list[dict]:
    """Egresos con detalle de un rango, en orden cronológico (cliente con RLS)."""
    return (
        db.table("gastos")
        .select("monto, motivo, vehiculo, responsable, fecha_hora")
        .eq("taller_id", taller_id)
        .gte("fecha_hora", inicio_utc)
        .lte("fecha_hora", fin_utc)
        .order("fecha_hora")
        .execute()
    ).data or []


def montos_del_rango(taller_id, inicio_utc: str, fin_utc: str) -> list[dict]:
    """Solo monto y fecha de los gastos de un rango (paginado)."""
    return _paginar(lambda: supabase.table("gastos").select("monto, fecha_hora")
                    .eq("taller_id", taller_id).gte("fecha_hora", inicio_utc).lte("fecha_hora", fin_utc))
