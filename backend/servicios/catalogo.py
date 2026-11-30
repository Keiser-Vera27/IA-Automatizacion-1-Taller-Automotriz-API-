"""
Validaciones del catálogo de servicios del taller.
"""

from fastapi import HTTPException

from backend.repositorios import catalogo as repo_catalogo

def _servicio_del_taller(servicio_id: str, taller_id) -> dict:
    fila = repo_catalogo.obtener(taller_id, servicio_id)
    if not fila:
        raise HTTPException(status_code=404, detail="No se encontró el servicio en este taller.")
    return fila[0]

def _error_migracion_materiales(e: Exception):
    if "servicio_materiales" in str(e) or "materiales_incluidos" in str(e):
        raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-24_materiales_por_servicio.sql.")
    raise e
