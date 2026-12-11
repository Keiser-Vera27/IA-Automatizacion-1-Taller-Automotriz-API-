"""
Repositorio de la cola de mensajes de Geor IA (tabla 'cola_mensajes' y la
función RPC 'reclamar_mensajes_pendientes').
"""

from postgrest.exceptions import APIError

from backend.core.config import supabase

# Filtros del panel admin. Cada uno recibe una consulta y le agrega su condición.
FILTROS_COLA = {
    "errores": lambda q: q.ilike("estado", "Error%"),
    "bloqueados": lambda q: q.ilike("estado", "Bloqueado%"),
    "pendientes": lambda q: q.in_("estado", ["Pendiente", "Procesando"]),
}


def encolar(db, fila: dict, datos_extraidos: dict | None = None):
    """
    Guarda un mensaje en la cola y devuelve su id (o None si la base no lo
    devolvió). Si ya viene validado, se guarda también lo extraído (el
    trabajador no vuelve a llamar a la IA). Si la columna datos_extraidos aún
    no existe (migración sin ejecutar), se guarda sin ella.
    """
    if datos_extraidos is not None:
        try:
            res = db.table("cola_mensajes").insert({**fila, "datos_extraidos": datos_extraidos}).execute()
            return _id_insertado(res)
        except APIError as e:
            if "datos_extraidos" not in str(e):
                raise
            print("Aviso: falta la columna cola_mensajes.datos_extraidos; se encola sin datos pre-extraídos.")
    return _id_insertado(db.table("cola_mensajes").insert(fila).execute())


def _id_insertado(respuesta):
    datos = getattr(respuesta, "data", None)
    return datos[0].get("id") if isinstance(datos, list) and datos else None


def reclamar_pendientes(cantidad: int = 20, max_intentos: int = 3) -> list[dict]:
    """Toma (con bloqueo) los mensajes pendientes para procesarlos."""
    return supabase.rpc("reclamar_mensajes_pendientes", {"cantidad": cantidad, "max_intentos": max_intentos}).execute().data


def datos_extraidos(mensaje_id) -> list[dict]:
    return supabase.table("cola_mensajes").select("datos_extraidos").eq("id", mensaje_id).limit(1).execute().data


def obtener_estado(mensaje_id) -> list[dict]:
    return supabase.table("cola_mensajes").select("id, estado").eq("id", mensaje_id).limit(1).execute().data


def actualizar(mensaje_id, cambios: dict) -> None:
    supabase.table("cola_mensajes").update(cambios).eq("id", mensaje_id).execute()


def listar_para_panel(filtro: str, limite: int) -> list[dict]:
    """Últimos mensajes (con el nombre del taller), opcionalmente filtrados."""
    consulta = supabase.table("cola_mensajes").select("id, texto, estado, fecha_hora, taller_id, talleres(nombre)")
    if filtro in FILTROS_COLA:
        consulta = FILTROS_COLA[filtro](consulta)
    return consulta.order("id", desc=True).limit(limite).execute().data


def contar_por_filtro(filtro: str) -> int:
    return FILTROS_COLA[filtro](supabase.table("cola_mensajes").select("id", count="exact")).limit(1).execute().count or 0


def del_dia(inicio: str, fin: str) -> list[dict]:
    """Mensajes de todos los talleres en un rango (id y estado)."""
    return supabase.table("cola_mensajes").select("id, estado").gte("fecha_hora", inicio).lte("fecha_hora", fin).execute().data


def del_taller_en_rango(taller_id, inicio: str, fin: str) -> list[dict]:
    return supabase.table("cola_mensajes").select("id").eq("taller_id", taller_id).gte("fecha_hora", inicio).lte("fecha_hora", fin).execute().data
