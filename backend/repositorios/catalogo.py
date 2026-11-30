"""
Repositorio del catálogo de servicios del taller (tablas 'servicios' y
'servicio_materiales').
"""

from backend.core.config import supabase


# --- Servicios ----------------------------------------------------------------
def listar(db, taller_id) -> list[dict]:
    """Servicios ordenados por nombre (cliente con RLS)."""
    return db.table("servicios").select("*").eq("taller_id", taller_id).order("nombre_servicio").execute().data


def todos(taller_id) -> list[dict]:
    return supabase.table("servicios").select("*").eq("taller_id", taller_id).execute().data


def nombres(taller_id) -> list[dict]:
    return supabase.table("servicios").select("id, nombre_servicio").eq("taller_id", taller_id).execute().data or []


def con_precio(taller_id) -> list[dict]:
    return supabase.table("servicios").select("id, nombre_servicio, precio_base").eq("taller_id", taller_id).execute().data


def materiales_incluidos(taller_id, servicio_ids: list) -> list[dict]:
    return (supabase.table("servicios").select("id, materiales_incluidos")
            .eq("taller_id", taller_id).in_("id", servicio_ids).execute().data or [])


def obtener(taller_id, servicio_id) -> list[dict]:
    return (supabase.table("servicios").select("*").eq("id", servicio_id).eq("taller_id", taller_id)
            .limit(1).execute()).data


def crear(db, fila: dict) -> None:
    db.table("servicios").insert(fila).execute()


def actualizar_garantia(db, taller_id, servicio_id, dias, km) -> list[dict]:
    return (db.table("servicios")
            .update({"garantia_dias": dias, "garantia_km": km})
            .eq("id", servicio_id).eq("taller_id", taller_id).execute()).data


def actualizar_materiales_incluidos(taller_id, servicio_id, incluidos: bool) -> None:
    supabase.table("servicios").update({"materiales_incluidos": incluidos}) \
        .eq("id", servicio_id).eq("taller_id", taller_id).execute()


def eliminar(db, taller_id, servicio_id) -> None:
    db.table("servicios").delete().eq("id", servicio_id).eq("taller_id", taller_id).execute()


# --- Materiales (kits) de cada servicio --------------------------------------
def servicios_con_materiales(taller_id) -> list[dict]:
    return supabase.table("servicio_materiales").select("servicio_id").eq("taller_id", taller_id).execute().data or []


def materiales_de_servicios(taller_id, servicio_ids: list) -> list[dict]:
    return (supabase.table("servicio_materiales").select("*")
            .eq("taller_id", taller_id).in_("servicio_id", servicio_ids).execute().data) or []


def materiales_del_servicio(taller_id, servicio_id) -> list[dict]:
    return (supabase.table("servicio_materiales").select("*, inventario(codigo, nombre, cantidad)")
            .eq("taller_id", taller_id).eq("servicio_id", servicio_id).order("id").execute()).data or []


def agregar_material(fila: dict) -> None:
    supabase.table("servicio_materiales").insert(fila).execute()


def quitar_material(taller_id, servicio_id, material_id) -> list[dict]:
    return (supabase.table("servicio_materiales").delete().eq("id", material_id)
            .eq("servicio_id", servicio_id).eq("taller_id", taller_id).execute()).data
