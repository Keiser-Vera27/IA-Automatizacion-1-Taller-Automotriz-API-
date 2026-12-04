"""
Técnicos registrados del taller y unificación de sus nombres.
"""


from backend.core.normalizacion import normalizar_nombre_tecnico
from backend.repositorios import tecnicos as repo_tecnicos

# ==============================================================================
# TÉCNICOS REGISTRADOS Y VALIDACIÓN DE ÓRDENES DE TRABAJO
# ==============================================================================

def obtener_tecnicos_registrados(taller_id) -> dict[str, str]:
    """{nombre_normalizado: nombre_oficial} de los técnicos del taller.
    Cliente admin: la tabla tecnicos no tiene política RLS de SELECT (filtrado por taller_id)."""
    filas = repo_tecnicos.nombres(taller_id)
    return {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in filas if t.get("nombre")}

def canonizar_tecnico(nombre, mapa_tecnicos: dict[str, str]) -> str:
    """Devuelve el nombre oficial si coincide con un técnico registrado; si no, ''."""
    return mapa_tecnicos.get(normalizar_nombre_tecnico(nombre), "") if nombre else ""
