"""
Órdenes cerradas de un día e interpretación de fechas pedidas en lenguaje natural.
"""

import re
from datetime import date, datetime, timedelta

from backend.core.normalizacion import (
    _sin_tildes,
    normalizar_metodo_pago,
    normalizar_nombre_tecnico,
)
from backend.core.tiempo import (
    _DIAS_TEXTO,
    _MESES_TEXTO,
    fecha_legible,
    hora_ecuador,
    limites_dia_ecuador,
    ZONA_ECUADOR,
)
from backend.repositorios import (
    gastos as repo_gastos,
    reparaciones as repo_reparaciones,
    tecnicos as repo_tecnicos,
)
from backend.servicios.ordenes import ESTADO_CERRADO_SIN_COBRO, texto_trabajos, trabajos_de_orden
from backend.servicios.tecnicos import canonizar_tecnico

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
    filas = repo_reparaciones.cerradas_del_dia(taller_id, ["Terminado", ESTADO_CERRADO_SIN_COBRO],
                                               inicio_utc, fin_utc, maximo=MAX_ORDENES_DIA)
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


def cuadre_del_dia(fecha: str | None, cliente_seguro, taller_id):
    """Cuadre de caja de un día: totales, pagos por método, egresos, técnicos y movimiento de vehículos."""
    inicio_utc, fin_utc = limites_dia_ecuador(fecha)

    ordenes_cerradas = repo_reparaciones.terminadas_para_caja(taller_id, inicio_utc, fin_utc)
    egresos = repo_gastos.del_rango(cliente_seguro, taller_id, inicio_utc, fin_utc)

    # Movimiento de vehículos: cuántos ingresaron hoy y cuántos siguen en el taller
    ingresados_hoy = repo_reparaciones.contar_ingresadas(taller_id, inicio_utc, fin_utc)
    pendientes_taller = _pendientes_al_cierre(taller_id, fecha, fin_utc)

    # Vehículos cerrados SIN COBRO hoy (garantías, sin presupuesto, etc.).
    # No suman a ingresos ni comisiones, pero se muestran para el control.
    try:
        cerrados_sin_cobro = repo_reparaciones.cerradas_sin_cobro(
            taller_id, ESTADO_CERRADO_SIN_COBRO, inicio_utc, fin_utc,
            "vehiculo, cliente, modelo, oficial, fecha_salida, motivo_cierre, detalle_cierre", ordenar=True)
    except Exception:
        cerrados_sin_cobro = []   # migración aún no ejecutada

    # Porcentajes de comisión (cliente admin: tecnicos no tiene política RLS de SELECT)
    tecnicos_bd = repo_tecnicos.con_comision(taller_id)
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}

    alertas: list[str] = []
    ingresos = _resumir_ingresos(ordenes_cerradas, mapa_comisiones, nombres_oficiales, alertas)
    egresos_res = _resumir_egresos(egresos, alertas)
    total_ingresos, total_egresos = ingresos["total"], egresos_res["total"]

    # Efectivo esperado en caja: los egresos del taller se pagan de caja (efectivo)
    efectivo_cobrado = ingresos["por_metodo"].get("Efectivo", {}).get("total", 0.0)
    efectivo_en_caja = efectivo_cobrado - total_egresos
    ranking_tecnicos = _ranking_tecnicos(ingresos["rendimiento"])

    return {
        "fecha": fecha or datetime.now(ZONA_ECUADOR).strftime("%Y-%m-%d"),
        # Totales
        "total_ingresos": round(total_ingresos, 2),
        "total_egresos": round(total_egresos, 2),
        "neto": round(total_ingresos - total_egresos, 2),
        "total_mano_obra": round(total_ingresos - ingresos["repuestos"], 2),
        "total_repuestos": round(ingresos["repuestos"], 2),
        "efectivo_cobrado": round(efectivo_cobrado, 2),
        "efectivo_en_caja": round(efectivo_en_caja, 2),
        "total_comisiones": round(sum(t["comision_a_pagar"] for t in ranking_tecnicos), 2),
        # Desgloses
        "ingresos_por_metodo": _ingresos_por_metodo(ingresos["por_metodo"], total_ingresos),
        "ordenes_cerradas": ingresos["detalle"],
        "egresos": egresos_res["detalle"],
        "egresos_por_responsable": egresos_res["por_responsable"],
        "rendimiento_tecnicos": ranking_tecnicos,
        "vehiculos": {"ingresados_hoy": ingresados_hoy, "entregados_hoy": len(ordenes_cerradas),
                      "cerrados_sin_cobro": len(cerrados_sin_cobro), "pendientes_en_taller": pendientes_taller},
        "cerrados_sin_cobro": [
            {"hora": hora_ecuador(c.get("fecha_salida")), "vehiculo": c.get("vehiculo") or "-",
             "modelo": c.get("modelo") or "", "cliente": c.get("cliente") or "-",
             "oficial": canonizar_tecnico(c.get("oficial"), nombres_oficiales) or "-",
             "motivo": c.get("motivo_cierre") or "-", "detalle": c.get("detalle_cierre") or ""}
            for c in cerrados_sin_cobro
        ],
        "alertas": alertas,
    }


def _pendientes_al_cierre(taller_id, fecha: str | None, fin_utc: str) -> int:
    """Vehículos que seguían en el taller al final del día."""
    hoy_iso = datetime.now(ZONA_ECUADOR).date().isoformat()
    if not fecha or fecha >= hoy_iso:
        return repo_reparaciones.contar_pendientes(taller_id)
    # Cuadre de un día pasado: vehículos que seguían en el taller al final de
    # ESE día (ingresaron hasta esa noche y no habían salido), no los de hoy.
    siguen_pendientes = repo_reparaciones.contar_pendientes_hasta(taller_id, fin_utc)
    salieron_despues = repo_reparaciones.contar_salidas_posteriores(taller_id, fin_utc)
    return siguen_pendientes + salieron_despues


def _resumir_ingresos(ordenes_cerradas: list[dict], mapa_comisiones: dict, nombres_oficiales: dict,
                      alertas: list[str]) -> dict:
    """Ingresos por orden, por método de pago y por técnico. Agrega a 'alertas'
    los datos que impiden un cuadre correcto."""
    total_ingresos = total_repuestos = 0.0
    por_metodo: dict[str, dict] = {}
    rendimiento: dict[str, dict] = {}
    detalle_ordenes = []

    for o in ordenes_cerradas:
        cobro = float(o.get("cobro") or 0)
        repuestos = sum(float(r.get("cantidad") or 0) * float(r.get("precio_unitario") or 0)
                        for r in (o.get("reparacion_detalles") or []))
        mano_de_obra = max(0.0, cobro - repuestos)
        categoria, banco = normalizar_metodo_pago(o.get("metodo_pago"), o.get("banco"))
        # Solo cuenta un técnico REGISTRADO (con su nombre oficial)
        tecnico = canonizar_tecnico(o.get("oficial"), nombres_oficiales)
        placa = o.get("vehiculo") or "-"

        total_ingresos += cobro
        total_repuestos += min(repuestos, cobro)

        # Agrupación por método de pago (y por banco dentro de transferencias/tarjeta)
        grupo = por_metodo.setdefault(categoria, {"metodo": categoria, "ordenes": 0, "total": 0.0, "bancos": {}})
        grupo["ordenes"] += 1
        grupo["total"] += cobro
        # Desglose por banco: siempre en transferencias; en tarjeta solo si se indicó
        if categoria == "Transferencia" or (categoria == "Tarjeta" and banco):
            b = grupo["bancos"].setdefault(banco or "Banco no indicado", {"banco": banco or "Banco no indicado", "ordenes": 0, "total": 0.0})
            b["ordenes"] += 1
            b["total"] += cobro

        # Comisión solo sobre mano de obra (se excluyen repuestos) y solo para técnicos registrados
        if tecnico:
            reg = rendimiento.setdefault(tecnico, {"trabajos": 0, "total_generado": 0.0, "mano_de_obra": 0.0, "comision_a_pagar": 0.0})
            reg["trabajos"] += 1
            reg["total_generado"] += cobro
            reg["mano_de_obra"] += mano_de_obra
            reg["comision_a_pagar"] += mano_de_obra * (mapa_comisiones.get(normalizar_nombre_tecnico(tecnico), 0) / 100.0)

        alertas.extend(_alertas_de_orden(o, placa, cobro, categoria, banco, tecnico))

        detalle_ordenes.append({
            "hora": hora_ecuador(o.get("fecha_salida")),
            "vehiculo": placa,
            "modelo": o.get("modelo") or "",
            "cliente": o.get("cliente") or "-",
            "trabajo": o.get("trabajo_realizado") or "",
            "oficial": tecnico or "Sin técnico",
            "metodo_pago": categoria,
            "banco": banco,
            "repuestos": round(min(repuestos, cobro), 2),
            "cobro": round(cobro, 2),
        })

    return {"total": total_ingresos, "repuestos": total_repuestos, "por_metodo": por_metodo,
            "rendimiento": rendimiento, "detalle": detalle_ordenes}


def _alertas_de_orden(o: dict, placa: str, cobro: float, categoria: str, banco: str, tecnico) -> list[str]:
    """Datos de una orden que impiden un cuadre correcto."""
    alertas = []
    if categoria == "Sin especificar":
        alertas.append(f"{placa}: cobro de ${cobro:.2f} sin método de pago.")
    elif categoria == "Otro":
        alertas.append(f"{placa}: método de pago no reconocido ('{o.get('metodo_pago')}').")
    elif categoria == "Transferencia" and not banco:
        alertas.append(f"{placa}: transferencia de ${cobro:.2f} sin banco indicado.")
    if cobro <= 0:
        alertas.append(f"{placa}: orden cerrada con cobro $0.00.")
    if not tecnico:
        original = str(o.get("oficial") or "").strip()
        alertas.append(f"{placa}: técnico '{original}' no está registrado (no genera comisión)."
                       if original else f"{placa}: orden sin técnico asignado (no genera comisión).")
    return alertas


def _ingresos_por_metodo(por_metodo: dict, total_ingresos: float) -> list[dict]:
    """Ingresos agrupados por método de pago, en un orden fijo, con su porcentaje."""
    orden_metodos = ["Efectivo", "Transferencia", "Tarjeta", "Otro", "Sin especificar"]
    ingresos_por_metodo = []
    for nombre in orden_metodos:
        if nombre in por_metodo:
            g = por_metodo[nombre]
            ingresos_por_metodo.append({
                "metodo": nombre,
                "ordenes": g["ordenes"],
                "total": round(g["total"], 2),
                "porcentaje": round(100 * g["total"] / total_ingresos, 1) if total_ingresos else 0.0,
                "bancos": sorted(({**b, "total": round(b["total"], 2)} for b in g["bancos"].values()),
                                 key=lambda x: x["total"], reverse=True),
            })
    return ingresos_por_metodo


def _resumir_egresos(egresos: list[dict], alertas: list[str]) -> dict:
    """Egresos con detalle y total por responsable."""
    total_egresos = 0.0
    por_responsable: dict[str, dict] = {}
    detalle_egresos = []
    for g in egresos:
        monto = float(g.get("monto") or 0)
        responsable = (g.get("responsable") or "").strip() or "Sin responsable"
        total_egresos += monto
        r = por_responsable.setdefault(responsable, {"responsable": responsable, "cantidad": 0, "total": 0.0})
        r["cantidad"] += 1
        r["total"] += monto
        vehiculo = g.get("vehiculo") or ""
        detalle_egresos.append({
            "hora": hora_ecuador(g.get("fecha_hora")),
            "motivo": g.get("motivo") or "-",
            "vehiculo": "" if vehiculo.upper() in ("N/A", "NA", "") else vehiculo,
            "responsable": responsable,
            "monto": round(monto, 2),
        })
        if responsable == "Sin responsable":
            alertas.append(f"Egreso '{g.get('motivo') or '-'}' de ${monto:.2f} sin responsable.")

    egresos_por_responsable = sorted(({**r, "total": round(r["total"], 2)} for r in por_responsable.values()),
                                     key=lambda x: x["total"], reverse=True)
    return {"total": total_egresos, "detalle": detalle_egresos, "por_responsable": egresos_por_responsable}


def _ranking_tecnicos(rendimiento: dict) -> list[dict]:
    """Técnicos ordenados por lo que generaron, con su comisión."""
    return [
        {
            "tecnico": nombre,
            "trabajos": d["trabajos"],
            "total_generado": round(d["total_generado"], 2),
            "mano_de_obra": round(d["mano_de_obra"], 2),
            "comision_a_pagar": round(d["comision_a_pagar"], 2),
        }
        for nombre, d in sorted(rendimiento.items(), key=lambda item: item[1]["total_generado"], reverse=True)
    ]
