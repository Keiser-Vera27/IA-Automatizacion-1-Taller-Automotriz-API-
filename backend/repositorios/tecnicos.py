"""
Repositorio de técnicos (tabla 'tecnicos').
Se usa el cliente admin: la tabla tecnicos no tiene política RLS de SELECT.
Sigue aislado por taller con .eq("taller_id", ...).
"""

from backend.core.config import supabase


def nombres(taller_id) -> list[dict]:
    return supabase.table("tecnicos").select("nombre").eq("taller_id", taller_id).execute().data or []


def con_comision(taller_id) -> list[dict]:
    return supabase.table("tecnicos").select("nombre, porcentaje_comision").eq("taller_id", taller_id).execute().data
