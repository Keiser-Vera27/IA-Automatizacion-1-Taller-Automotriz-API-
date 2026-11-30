"""
Repositorio de cotizaciones (tablas 'cotizaciones' y 'cotizacion_items').
"""

from backend.core.config import supabase


# --- Cotizaciones -------------------------------------------------------------
def crear(fila: dict) -> dict:
    return supabase.table("cotizaciones").insert(fila).execute().data[0]


def de_la_orden(taller_id, reparacion_id) -> list[dict]:
    return (supabase.table("cotizaciones").select("*").eq("taller_id", taller_id)
            .eq("reparacion_id", reparacion_id).order("id", desc=True).execute().data or [])


def resumen_de_ordenes(taller_id, ids_ordenes: list) -> list[dict]:
    return (supabase.table("cotizaciones").select("id, reparacion_id, estado, vence, total, total_aprobado, token")
            .eq("taller_id", taller_id).in_("reparacion_id", ids_ordenes).order("id", desc=True)
            .execute().data or [])


def por_token(token: str) -> dict | None:
    return (supabase.table("cotizaciones").select("*").eq("token", token).limit(1).execute().data or [None])[0]


def respondidas_sin_ver(taller_id, limite: int) -> list[dict]:
    return (supabase.table("cotizaciones")
            .select("id, reparacion_id, vehiculo, cliente, total, total_aprobado, comentario_cliente, "
                    "aplicada_a_orden, respondido_en")
            .eq("taller_id", taller_id).eq("estado", "respondida").is_("aviso_visto_en", "null")
            .order("respondido_en").limit(limite).execute().data or [])


def anular_pendiente(taller_id, cotizacion_id) -> list[dict]:
    """Anula solo si sigue pendiente; devuelve las filas cambiadas."""
    return (supabase.table("cotizaciones").update({"estado": "anulada"})
            .eq("id", cotizacion_id).eq("taller_id", taller_id).eq("estado", "pendiente").execute().data or [])


def marcar_respondida(cotizacion_id, cambios: dict) -> list[dict]:
    """Marca la respuesta solo si sigue pendiente (evita doble respuesta)."""
    return (supabase.table("cotizaciones").update(cambios)
            .eq("id", cotizacion_id).eq("estado", "pendiente").execute().data or [])


def marcar_aplicada(cotizacion_id) -> None:
    supabase.table("cotizaciones").update({"aplicada_a_orden": True}).eq("id", cotizacion_id).execute()


def marcar_avisos_vistos(taller_id, ids: list, momento: str) -> None:
    supabase.table("cotizaciones").update({"aviso_visto_en": momento}) \
        .eq("taller_id", taller_id).in_("id", ids).is_("aviso_visto_en", "null").execute()


# --- Ítems de cada cotización -------------------------------------------------
def crear_items(filas: list[dict]) -> list[dict]:
    return supabase.table("cotizacion_items").insert(filas).execute().data or []


def items_de(taller_id, cotizacion_ids: list, columnas: str = "*") -> list[dict]:
    return (supabase.table("cotizacion_items").select(columnas).in_("cotizacion_id", cotizacion_ids)
            .eq("taller_id", taller_id).execute().data or [])


def items_de_ordenados(taller_id, cotizacion_ids: list, columnas: str) -> list[dict]:
    return (supabase.table("cotizacion_items").select(columnas)
            .in_("cotizacion_id", cotizacion_ids).eq("taller_id", taller_id).order("orden").execute().data or [])


def items_de_una(taller_id, cotizacion_id) -> list[dict]:
    return (supabase.table("cotizacion_items").select("*").eq("cotizacion_id", cotizacion_id)
            .eq("taller_id", taller_id).execute().data or [])


def fijar_decision(cotizacion_id, item_id, decision: str) -> None:
    supabase.table("cotizacion_items").update({"decision": decision}) \
        .eq("id", item_id).eq("cotizacion_id", cotizacion_id).execute()
