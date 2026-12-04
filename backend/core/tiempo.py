"""
Fechas y horas: zona horaria de Ecuador, conversión a UTC y formatos
de fecha legibles en español. No conoce nada del negocio.
"""

import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

# ==============================================================================
# MANEJO DE ZONA HORARIA (ECUADOR)
# ==============================================================================
# IMPORTANTE: todo fecha_hora que guardamos en Supabase se genera con
# ahora_utc_str(), es decir, es UTC explícito (no depende de en qué
# timezone esté corriendo el servidor/contenedor). Para calcular "el día
# de hoy" para un taller en Ecuador, convertimos el día calendario de
# Ecuador a su rango equivalente en UTC antes de filtrar en la base.

ZONA_ECUADOR = ZoneInfo("America/Guayaquil")


def ahora_utc_str() -> str:
    """Timestamp actual en UTC explícito, en el formato que usamos para guardar fecha_hora."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def limites_dia_ecuador(fecha_str: str | None = None) -> tuple[str, str]:
    """
    Devuelve (inicio_utc, fin_utc) del día calendario en Ecuador (00:00:00 a 23:59:59
    hora de Guayaquil), convertidos a UTC, en el mismo formato de texto usado al
    guardar fecha_hora. Si no se pasa fecha_str, usa el día actual en Ecuador.
    """
    if fecha_str:
        dia_base = datetime.strptime(fecha_str, "%Y-%m-%d").replace(tzinfo=ZONA_ECUADOR)
    else:
        dia_base = datetime.now(ZONA_ECUADOR)

    inicio_local = dia_base.replace(hour=0, minute=0, second=0, microsecond=0)
    fin_local = dia_base.replace(hour=23, minute=59, second=59, microsecond=0)

    inicio_utc = inicio_local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    fin_utc = fin_local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return inicio_utc, fin_utc


def hoy_ecuador_str() -> str:
    return datetime.now(ZONA_ECUADOR).strftime("%Y-%m-%d")

def hora_ecuador(fecha_utc) -> str:
    """'2026-09-23 19:32:05' (UTC) -> '14:32' (hora de Ecuador)."""
    if not fecha_utc:
        return ""
    try:
        texto = str(fecha_utc).replace("T", " ").replace("Z", "")[:19]
        dt = datetime.strptime(texto, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(ZONA_ECUADOR).strftime("%H:%M")
    except ValueError:
        return ""

# ==============================================================================
# ÓRDENES CERRADAS DE UN DÍA PASADO (respaldo si no se descargó el cierre)
# Desde el chat: "dame las órdenes cerradas el viernes 9 de octubre del 2026".
# Devuelve las órdenes de ese día para descargarlas una por una en PNG; el
# cierre de caja de esa fecha lo arma el frontend con /reporte-dia?fecha=...
# ==============================================================================

DIAS_SEMANA_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
            "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
# Variantes sin tildes para leer lo que escribe el usuario ("setiembre" también)
_MESES_TEXTO = {m: i + 1 for i, m in enumerate(MESES_ES)} | {"setiembre": 9}
_DIAS_TEXTO = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3,
               "viernes": 4, "sabado": 5, "domingo": 6}


def fecha_legible(fecha_iso: str) -> str:
    """'2026-10-09' -> 'viernes 9 de octubre de 2026'."""
    d = date.fromisoformat(fecha_iso)
    return f"{DIAS_SEMANA_ES[d.weekday()]} {d.day} de {MESES_ES[d.month - 1]} de {d.year}"


def validar_fecha_iso(texto: str | None) -> str | None:
    """Devuelve la fecha si es un YYYY-MM-DD real (la IA a veces inventa formatos)."""
    texto = str(texto or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
        return None
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        return None


def _instante(valor) -> str:
    """'2026-10-07T17:33:00+00:00' y '2026-10-07 17:33:00' -> '2026-10-07 17:33:00'."""
    return str(valor or "").replace("T", " ")[:19]


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def fecha_ecuador(valor) -> date | None:
    """Fecha calendario en Ecuador de un timestamp guardado en UTC."""
    if not valor:
        return None
    texto = str(valor).replace("T", " ").replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(texto)
    except ValueError:
        try:
            dt = datetime.strptime(texto[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZONA_ECUADOR).date()
