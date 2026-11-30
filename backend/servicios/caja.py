"""
Órdenes cerradas de un día e interpretación de fechas pedidas en lenguaje natural.
"""

import re
from datetime import date, datetime, timedelta

from backend.core.config import supabase
from backend.core.consultas import _paginar
from backend.core.normalizacion import _sin_tildes, normalizar_metodo_pago
from backend.core.tiempo import (
    ZONA_ECUADOR,
    _DIAS_TEXTO,
    _MESES_TEXTO,
    fecha_legible,
    hora_ecuador,
    limites_dia_ecuador,
)
from backend.servicios.ordenes import ESTADO_CERRADO_SIN_COBRO, texto_trabajos, trabajos_de_orden

MAX_ORDENES_DIA = 2000   # tope de seguridad; un taller cierra 10-20 por día


def interpretar_fecha_consulta(texto: str, hoy: date | None = None) -> str | None:
    """
    Lee la fecha que pide el usuario SIN usar IA. Devuelve 'YYYY-MM-DD' o None.
    Entiende: '9 de octubre del 2026', '9 octubre', '09/10/2026' (día/mes),
    '2026-10-09', 'hoy', 'ayer', 'anteayer', 'el viernes', 'el viernes pasado'.
    Una fecha completa tiene prioridad sobre el día de la semana
    ('viernes 9 de octubre' -> 9 de octubre).
    """
    hoy = hoy or datetime.now(ZONA_ECUADOR).date()
    t = _sin_tildes(texto)

    def armar(anio: int, mes: int, dia: int) -> str | None:
        try:
            return date(anio, mes, dia).isoformat()
        except ValueError:   # 31 de febrero, etc.
            return None

    # 1) ISO: 2026-10-09
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        return armar(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    # 2) Numérica día/mes/año (formato de Ecuador): 09/10/2026, 9-10-26
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2}|\d{4})\b", t)
    if m:
        anio = int(m.group(3))
        anio = anio + 2000 if anio < 100 else anio
        return armar(anio, int(m.group(2)), int(m.group(1)))

    # 3) Texto: '9 de octubre del 2026', '9 octubre', 'octubre 9 de 2026'
    nombres_mes = "|".join(_MESES_TEXTO)
    m = (re.search(rf"\b(\d{{1,2}})\s+(?:de\s+)?({nombres_mes})\b(?:\s+(?:de\s+|del\s+)?(\d{{4}}))?", t)
         or re.search(rf"\b({nombres_mes})\s+(\d{{1,2}})\b(?:\s*,?\s*(?:de\s+|del\s+)?(\d{{4}}))?", t))
    if m:
        if m.group(1).isdigit():
            dia, mes = int(m.group(1)), _MESES_TEXTO[m.group(2)]
        else:
            dia, mes = int(m.group(2)), _MESES_TEXTO[m.group(1)]
        if m.group(3):
            return armar(int(m.group(3)), mes, dia)
        # Sin año: el más reciente que no sea futuro ('15 de diciembre' en enero = año pasado)
        fecha = armar(hoy.year, mes, dia)
        if fecha and fecha > hoy.isoformat():
            fecha = armar(hoy.year - 1, mes, dia)
        return fecha

    # 4) Relativas
    if re.search(r"\b(anteayer|antier|antes de ayer)\b", t):
        return (hoy - timedelta(days=2)).isoformat()
    if re.search(r"\bayer\b", t):
        return (hoy - timedelta(days=1)).isoformat()
    if re.search(r"\bhoy\b", t):
        return hoy.isoformat()

    # 5) Día de la semana: el más reciente ya ocurrido ('el viernes' = viernes pasado)
    m = re.search(r"\b(lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b", t)
    if m:
        atras = (hoy.weekday() - _DIAS_TEXTO[m.group(1)]) % 7
        if atras == 0 and re.search(r"\bpasad[oa]\b", t):
            atras = 7   # hoy es viernes y pide "el viernes pasado"
        return (hoy - timedelta(days=atras)).isoformat()
    return None


def es_pedido_ordenes_dia(texto: str) -> bool:
    """
    Detección SIN IA de un pedido claro de órdenes cerradas / cierre de caja de
    un día. Exige las tres cosas para no confundirlo con un registro:
    un verbo de pedido + 'órdenes' (plural) o 'cierre/cuadre de caja' + una fecha.
    """
    t = _sin_tildes(texto)
    pide = re.search(r"\b(dame|dama|deme|muestra(me)?|mostrar|ensena(me)?|ver|lista(me|r)?|busca(me|r)?|"
                     r"trae(me|r)?|descarga(me|r)?|necesito|quiero|genera(me|r)?|saca(me|r)?|cuales|"
                     r"recupera(me|r)?|pasa(me)?)\b", t)
    objeto = re.search(r"\bordenes\b|\bcierre de caja\b|\bcuadre\b|\bcierre del dia\b", t)
    return bool(pide and objeto and interpretar_fecha_consulta(texto))


def ordenes_cerradas_del_dia(taller_id, fecha: str) -> dict:
    """
    Órdenes cerradas en el día 'fecha' (YYYY-MM-DD, hora de Ecuador): las cobradas
    ('Terminado') y las cerradas sin cobro. Cada una lleva la fila completa
    (con repuestos) para que el frontend genere su PNG con la plantilla de siempre.
    """
    inicio_utc, fin_utc = limites_dia_ecuador(fecha)
    # Cliente admin: el JOIN a reparacion_detalles/inventario no tiene política RLS
    # de SELECT. El aislamiento entre talleres lo da .eq("taller_id", ...).
    filas = _paginar(lambda: supabase.table("reparaciones")
                     .select("*, reparacion_detalles(*, inventario(codigo, nombre))")
                     .eq("taller_id", taller_id)
                     .in_("estado", ["Terminado", ESTADO_CERRADO_SIN_COBRO])
                     .gte("fecha_salida", inicio_utc)
                     .lte("fecha_salida", fin_utc)
                     .order("fecha_salida"), maximo=MAX_ORDENES_DIA)
    filas.sort(key=lambda o: str(o.get("fecha_salida") or ""))   # de la mañana a la noche

    ordenes, total_cobrado, con_cobro = [], 0.0, 0
    for o in filas:
        cobrada = o.get("estado") == "Terminado"
        cobro = float(o.get("cobro") or 0) if cobrada else 0.0
        metodo, banco = normalizar_metodo_pago(o.get("metodo_pago"), o.get("banco")) if cobrada else ("", "")
        if cobrada:
            total_cobrado += cobro
            con_cobro += 1
        ordenes.append({
            "id": o.get("id"),
            "hora": hora_ecuador(o.get("fecha_salida")),
            "vehiculo": o.get("vehiculo") or "-",
            "modelo": o.get("modelo") or "",
            "cliente": o.get("cliente") or "-",
            "oficial": o.get("oficial") or "",
            "trabajo": o.get("trabajo_realizado") or texto_trabajos(trabajos_de_orden(o)),
            "estado": o.get("estado"),
            "cobro": round(cobro, 2),
            "metodo_pago": metodo,
            "banco": banco,
            "motivo_cierre": o.get("motivo_cierre") or "",
            "orden": o,   # fila completa para la plantilla PNG
        })

    sin_cobro = len(ordenes) - con_cobro
    legible = fecha_legible(fecha)
    if ordenes:
        mensaje = (f"El {legible} se cerraron {len(ordenes)} orden(es): {con_cobro} cobrada(s) por "
                   f"${total_cobrado:,.2f}" + (f" y {sin_cobro} sin cobro." if sin_cobro else "."))
    else:
        mensaje = f"No hay órdenes cerradas el {legible}."
    return {
        "fecha": fecha,
        "fecha_legible": legible,
        "resumen": {"cerradas": len(ordenes), "cobradas": con_cobro, "sin_cobro": sin_cobro,
                    "total_cobrado": round(total_cobrado, 2)},
        "ordenes": ordenes,
        "mensaje_bd": mensaje,
    }
