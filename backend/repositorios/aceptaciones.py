"""
Repositorio del registro de aceptaciones de documentos legales
(tabla 'aceptaciones_legales'). Solo se inserta y se consulta: la tabla no
permite modificar ni borrar filas, porque es la prueba de cada aceptación.
"""

from backend.core.config import supabase


def registrar(filas: list[dict]) -> list[dict]:
    """Guarda una fila por documento aceptado."""
    return supabase.table("aceptaciones_legales").insert(filas).execute().data or []


def del_usuario(usuario_id: str) -> list[dict]:
    """Aceptaciones de un usuario (documento, versión y fecha), la más reciente primero."""
    return supabase.table("aceptaciones_legales") \
        .select("documento, version, aceptado_en") \
        .eq("usuario_id", usuario_id).order("aceptado_en", desc=True).execute().data or []


def de_un_taller(taller_id) -> list[dict]:
    """Historial completo de un taller (para el panel de administración o una auditoría)."""
    return supabase.table("aceptaciones_legales").select("*").eq("taller_id", taller_id) \
        .order("aceptado_en", desc=True).execute().data or []
