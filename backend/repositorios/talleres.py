"""
Repositorio de talleres: datos de cada taller (suscripción, plan, garantía
por defecto). Todas las consultas a la tabla 'talleres' están aquí.
"""

from backend.core.config import supabase


def crear(fila: dict) -> list[dict]:
    """Inserta un taller y devuelve la fila creada."""
    return supabase.table("talleres").insert(fila).execute().data


def listar() -> list[dict]:
    return supabase.table("talleres").select("*").execute().data


def listar_ordenados() -> list[dict]:
    return supabase.table("talleres").select("*").order("id").execute().data


def obtener(taller_id) -> list[dict]:
    """Fila completa del taller (lista vacía si no existe)."""
    return supabase.table("talleres").select("*").eq("id", taller_id).execute().data


def obtener_uno(taller_id) -> list[dict]:
    """Igual que obtener(), pero pide como máximo una fila."""
    return supabase.table("talleres").select("*").eq("id", taller_id).limit(1).execute().data


def existe(taller_id) -> list[dict]:
    return supabase.table("talleres").select("id").eq("id", taller_id).execute().data


def buscar_por_email(email: str) -> list[dict]:
    return supabase.table("talleres").select("id").eq("email", email).execute().data


def estado_suscripcion(taller_id) -> list[dict]:
    return supabase.table("talleres").select("estado_pago, fecha_vencimiento").eq("id", taller_id).execute().data


def plan(taller_id) -> list[dict]:
    return supabase.table("talleres").select("plan_codigo").eq("id", taller_id).limit(1).execute().data or []


def nombre(taller_id) -> list[dict]:
    return supabase.table("talleres").select("nombre").eq("id", taller_id).limit(1).execute().data or []


def garantia_por_defecto(taller_id) -> list[dict]:
    return (supabase.table("talleres").select("garantia_dias_defecto, garantia_km_defecto")
            .eq("id", taller_id).limit(1).execute()).data


def actualizar(taller_id, cambios: dict) -> None:
    supabase.table("talleres").update(cambios).eq("id", taller_id).execute()
