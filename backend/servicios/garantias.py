"""
Garantías: plazo por taller y por servicio, cálculo del vencimiento y
búsqueda de garantías vigentes de un vehículo.
"""

from datetime import datetime, timedelta

from backend.core.config import supabase
from backend.core.normalizacion import _entero_o_none, _sin_tildes, normalizar_kilometraje
from backend.core.tiempo import ZONA_ECUADOR

# --- Garantías (etapa 1) ---
GARANTIA_DIAS_DEFECTO = 30      # respaldo si el taller aún no configuró la suya
GARANTIA_KM_DEFECTO = 1000

def obtener_garantia_taller(taller_id) -> tuple[int, int]:
    """Garantía por defecto que definió el dueño del taller (días, km)."""
    try:
        fila = (supabase.table("talleres").select("garantia_dias_defecto, garantia_km_defecto")
                .eq("id", taller_id).limit(1).execute()).data
        if fila:
            dias = fila[0].get("garantia_dias_defecto")
            km = fila[0].get("garantia_km_defecto")
            return (GARANTIA_DIAS_DEFECTO if dias is None else int(dias),
                    GARANTIA_KM_DEFECTO if km is None else int(km))
    except Exception:
        pass   # migración aún no ejecutada
    return GARANTIA_DIAS_DEFECTO, GARANTIA_KM_DEFECTO

def calcular_garantia(taller_id, trabajo_realizado: str, kilometraje,
                      dias_mensaje=None, km_mensaje=None) -> dict:
    """Garantía que se entrega al TERMINAR una orden. Prioridad:
      1. Lo que diga el mensaje de cierre ("garantía de 3 meses o 5000 km").
      2. La garantía del servicio en el catálogo (si hay varios, la más amplia).
      3. La garantía por defecto que definió el dueño del taller.
    0 días = sin garantía."""
    dias_taller, km_taller = obtener_garantia_taller(taller_id)
    dias_msj, km_msj = _entero_o_none(dias_mensaje), _entero_o_none(km_mensaje)

    trabajo = _sin_tildes(trabajo_realizado)
    coincidencias = []
    try:
        servicios = (supabase.table("servicios").select("*").eq("taller_id", taller_id).execute().data) or []
        coincidencias = [sv for sv in servicios
                         if _sin_tildes(sv.get("nombre_servicio")) and _sin_tildes(sv.get("nombre_servicio")) in trabajo]
    except Exception as e:
        print(f"No se pudo leer el catálogo para la garantía: {e}")

    if coincidencias:
        dias = max((sv.get("garantia_dias") if sv.get("garantia_dias") is not None else dias_taller) for sv in coincidencias)
        km = max((sv.get("garantia_km") if sv.get("garantia_km") is not None else km_taller) for sv in coincidencias)
        origen = ", ".join(sv.get("nombre_servicio", "") for sv in coincidencias)
    else:
        dias, km, origen = dias_taller, km_taller, "Garantía general del taller"

    if dias_msj is not None or km_msj is not None:
        # Garantía indicada en el cierre para ESTE trabajo
        dias = dias_msj if dias_msj is not None else dias
        km = km_msj if km_msj is not None else (0 if dias_msj == 0 else km)
        origen = "Indicada al cerrar el trabajo"

    if not dias:
        return {"garantia_dias": 0, "garantia_km": 0, "garantia_vence": None,
                "garantia_km_limite": None, "garantia_servicio": f"Sin garantía ({origen})"}

    vence = (datetime.now(ZONA_ECUADOR).date() + timedelta(days=int(dias))).isoformat()
    km_actual = normalizar_kilometraje(kilometraje)
    return {
        "garantia_dias": int(dias),
        "garantia_km": int(km or 0),
        "garantia_vence": vence,
        "garantia_km_limite": (km_actual + int(km)) if (km_actual and km) else None,
        "garantia_servicio": origen,
    }

_COLS_GARANTIA_SELECT = "id, vehiculo, trabajo_realizado, oficial, fecha_salida, garantia_vence, garantia_km_limite"

def _evaluar_garantia(o: dict, km_actual: int | None) -> dict | None:
    """Estado de la garantía de una orden terminada. None si no tiene, o si
    venció hace más de 60 días (ya no es relevante avisar)."""
    if not o or not o.get("garantia_vence"):
        return None
    hoy = datetime.now(ZONA_ECUADOR).date()
    vence = datetime.strptime(str(o["garantia_vence"])[:10], "%Y-%m-%d").date()
    if (hoy - vence).days > 60:
        return None
    km_limite = o.get("garantia_km_limite")
    vencida_fecha = hoy > vence
    vencida_km = bool(km_actual and km_limite and km_actual > km_limite)
    return {
        "orden_id": o.get("id"),
        "trabajo": o.get("trabajo_realizado") or "",
        "tecnico": o.get("oficial") or "",
        "entregado": str(o.get("fecha_salida") or "")[:10],
        "vence": vence.isoformat(),
        "km_limite": km_limite,
        "vigente": not (vencida_fecha or vencida_km),
        "motivo_vencida": "por fecha" if vencida_fecha else ("por kilometraje" if vencida_km else ""),
    }

def buscar_garantia(taller_id, placa: str, km_actual: int | None) -> dict | None:
    """Garantía de esta placa en ESTE taller. Si alguna orden anterior aún tiene
    garantía vigente, gana esa (antes solo se miraba la última orden, y un cambio
    de aceite sin garantía "tapaba" la garantía vigente de un trabajo anterior)."""
    desde = (datetime.now(ZONA_ECUADOR).date() - timedelta(days=60)).isoformat()
    try:
        filas = (supabase.table("reparaciones").select(_COLS_GARANTIA_SELECT)
                 .eq("taller_id", taller_id).eq("vehiculo", placa).eq("estado", "Terminado")
                 .gte("garantia_vence", desde)
                 .order("fecha_salida", desc=True).limit(20).execute()).data or []
    except Exception:
        return None   # migración de garantías aún no ejecutada
    evaluadas = [g for g in (_evaluar_garantia(f, km_actual) for f in filas) if g]
    return next((g for g in evaluadas if g["vigente"]), evaluadas[0] if evaluadas else None)

def buscar_garantias_lote(taller_id, placas: list[str]) -> dict[str, dict]:
    """Última orden terminada CON garantía de cada placa, en UNA sola consulta
    (la lista de pendientes no hace una consulta por vehículo)."""
    placas = sorted({p for p in placas if p and p != "S/C"})
    if not placas:
        return {}
    desde = (datetime.now(ZONA_ECUADOR).date() - timedelta(days=60)).isoformat()
    try:
        filas = (supabase.table("reparaciones").select(_COLS_GARANTIA_SELECT)
                 .eq("taller_id", taller_id).eq("estado", "Terminado")
                 .in_("vehiculo", placas).gte("garantia_vence", desde)
                 .order("fecha_salida", desc=True).execute()).data or []
    except Exception:
        return {}
    # Por placa: la orden más reciente con garantía VIGENTE por fecha; si ninguna
    # lo está, la más reciente (para avisar que venció hace poco)
    hoy = datetime.now(ZONA_ECUADOR).date().isoformat()
    elegida: dict[str, dict] = {}
    for f in filas:                       # ordenadas de la más reciente a la más antigua
        placa = f.get("vehiculo")
        vigente = str(f.get("garantia_vence") or "")[:10] >= hoy
        actual = elegida.get(placa)
        if actual is None or (vigente and str(actual.get("garantia_vence") or "")[:10] < hoy):
            elegida[placa] = f
    return elegida

# Columnas nuevas de garantía/kilometraje: si la migración aún no se ejecutó,
# se guarda la orden sin ellas en lugar de fallar.
COLUMNAS_GARANTIA = ("kilometraje", "garantia_dias", "garantia_km", "garantia_vence",
                     "garantia_km_limite", "garantia_servicio", "trabajos", "cilindros")

CAUSAS_GARANTIA = {"mano_obra": "Falla de mano de obra", "repuesto": "Falla del repuesto", "otra": "Otra causa"}
