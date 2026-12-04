"""
Repositorio de inventario de repuestos (tabla 'inventario' y la función RPC
'importar_inventario_lote').
"""

from backend.core.config import supabase
from backend.core.consultas import _paginar

COLUMNAS_PARA_MATERIALES = "id, codigo, nombre, cantidad, costo, precio_venta"


# --- Lecturas -----------------------------------------------------------------
def todo_del_taller(db, taller_id) -> list[dict]:
    """Inventario completo del taller (cliente con RLS), para exportar."""
    return db.table("inventario").select("*").eq("taller_id", taller_id).execute().data


def opciones(taller_id) -> list[dict]:
    """Lista corta para los selectores del frontend."""
    return (supabase.table("inventario").select("codigo, nombre, cantidad, precio_venta").eq("taller_id", taller_id)
            .order("codigo").limit(3000).execute()).data or []


def codigos_y_nombres(taller_id, limite: int = 500) -> list[dict]:
    return supabase.table("inventario").select("codigo, nombre").eq("taller_id", taller_id).limit(limite).execute().data


def para_alertas(taller_id) -> list[dict]:
    return _paginar(lambda: supabase.table("inventario").select("id, codigo, nombre, cantidad, costo")
                    .eq("taller_id", taller_id))


def por_ids(taller_id, ids: list) -> list[dict]:
    return (supabase.table("inventario").select(COLUMNAS_PARA_MATERIALES)
            .eq("taller_id", taller_id).in_("id", ids).execute().data or [])


def por_codigos(taller_id, codigos: list) -> list[dict]:
    return (supabase.table("inventario").select(COLUMNAS_PARA_MATERIALES)
            .eq("taller_id", taller_id).in_("codigo", codigos).execute().data or [])


def buscar_por_codigo(taller_id, codigo: str, columnas: str = "id") -> dict | None:
    """Primer repuesto con ese código (o None)."""
    return (supabase.table("inventario").select(columnas).eq("taller_id", taller_id)
            .eq("codigo", codigo).limit(1).execute().data or [None])[0]


def buscar_por_codigo_sin_mayusculas(taller_id, codigo: str, columnas: str) -> dict | None:
    """Repuesto con ese código sin distinguir mayúsculas ("CAC003" = "cac003")."""
    exacto = str(codigo or "").strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if not exacto:
        return None
    return (supabase.table("inventario").select(columnas).eq("taller_id", taller_id)
            .ilike("codigo", exacto).limit(1).execute().data or [None])[0]


def existencias_por_codigo(taller_id, codigo: str) -> list[dict]:
    """id y cantidad de los repuestos con ese código (puede haber varios)."""
    return supabase.table("inventario").select("id, cantidad, aplicacion").eq("codigo", codigo).eq("taller_id", taller_id).execute().data


def obtener(taller_id, inventario_id, columnas: str = "cantidad") -> dict | None:
    return (supabase.table("inventario").select(columnas).eq("id", inventario_id)
            .eq("taller_id", taller_id).limit(1).execute().data or [None])[0]


# --- Escrituras ---------------------------------------------------------------
def crear(fila: dict) -> None:
    supabase.table("inventario").insert(fila).execute()


def actualizar(inventario_id, cambios: dict) -> None:
    supabase.table("inventario").update(cambios).eq("id", inventario_id).execute()


def fijar_cantidad(taller_id, inventario_id, cantidad: int) -> None:
    supabase.table("inventario").update({"cantidad": cantidad}).eq("id", inventario_id).eq("taller_id", taller_id).execute()


def importar_lote(taller_id, items: list[dict], fecha: str) -> list[dict]:
    """Carga masiva (crea o actualiza por código) mediante la función RPC."""
    return supabase.rpc("importar_inventario_lote", {
        "p_taller_id": taller_id,
        "p_items": items,
        "p_fecha": fecha,
    }).execute().data or []
