"""
Validaciones del catálogo de servicios del taller.
"""

from fastapi import HTTPException

from backend.core.config import supabase

def _servicio_del_taller(servicio_id: str, taller_id) -> dict:
    fila = (supabase.table("servicios").select("*").eq("id", servicio_id).eq("taller_id", taller_id)
            .limit(1).execute()).data
    if not fila:
        raise HTTPException(status_code=404, detail="No se encontró el servicio en este taller.")
    return fila[0]

def _error_migracion_materiales(e: Exception):
    if "servicio_materiales" in str(e) or "materiales_incluidos" in str(e):
        raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-24_materiales_por_servicio.sql.")
    raise e
