"""
Repositorio de planes y módulos: tablas 'planes', 'plan_modulos',
'taller_modulos' (excepciones por taller) y 'modulos_historial'.
"""

from backend.core.config import supabase


# --- Planes -------------------------------------------------------------------
def listar_planes() -> list[dict]:
    return supabase.table("planes").select("*").order("orden").execute().data or []


def actualizar_plan(codigo: str, cambios: dict) -> None:
    supabase.table("planes").update(cambios).eq("codigo", codigo).execute()


# --- Módulos incluidos en cada plan ------------------------------------------
def listar_modulos_de_planes() -> list[dict]:
    return supabase.table("plan_modulos").select("*").execute().data or []


def modulos_del_plan(plan: str) -> list[dict]:
    return supabase.table("plan_modulos").select("modulo").eq("plan_codigo", plan).execute().data or []


def borrar_modulos_del_plan(codigo: str) -> None:
    supabase.table("plan_modulos").delete().eq("plan_codigo", codigo).execute()


def agregar_modulos_al_plan(filas: list[dict]) -> None:
    supabase.table("plan_modulos").insert(filas).execute()


# --- Excepciones por taller ----------------------------------------------------
def listar_excepciones() -> list[dict]:
    """Excepciones de todos los talleres."""
    return supabase.table("taller_modulos").select("*").execute().data or []


def excepciones_del_taller(taller_id) -> list[dict]:
    return supabase.table("taller_modulos").select("*").eq("taller_id", taller_id).execute().data or []


def agregar_excepcion(fila: dict) -> None:
    supabase.table("taller_modulos").insert(fila).execute()


def borrar_excepcion(taller_id, modulo: str) -> None:
    supabase.table("taller_modulos").delete().eq("taller_id", taller_id).eq("modulo", modulo).execute()


# --- Historial de cambios ------------------------------------------------------
def registrar_historial(filas: list[dict]) -> None:
    supabase.table("modulos_historial").insert(filas).execute()


def historial_del_taller(taller_id, limite: int = 15) -> list[dict]:
    return (supabase.table("modulos_historial").select("*").eq("taller_id", taller_id)
            .order("fecha", desc=True).limit(limite).execute().data or [])
