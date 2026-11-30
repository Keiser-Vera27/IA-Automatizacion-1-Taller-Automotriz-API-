"""
Técnicos registrados del taller y unificación de sus nombres.
"""


from backend.core.config import supabase
from backend.core.normalizacion import normalizar_nombre_tecnico

# ==============================================================================
# TÉCNICOS REGISTRADOS Y VALIDACIÓN DE ÓRDENES DE TRABAJO
# ==============================================================================

def obtener_tecnicos_registrados(taller_id) -> dict[str, str]:
    """{nombre_normalizado: nombre_oficial} de los técnicos del taller.
    Cliente admin: la tabla tecnicos no tiene política RLS de SELECT (filtrado por taller_id)."""
    filas = supabase.table("tecnicos").select("nombre").eq("taller_id", taller_id).execute().data or []
    return {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in filas if t.get("nombre")}

def canonizar_tecnico(nombre, mapa_tecnicos: dict[str, str]) -> str:
    """Devuelve el nombre oficial si coincide con un técnico registrado; si no, ''."""
    return mapa_tecnicos.get(normalizar_nombre_tecnico(nombre), "") if nombre else ""
