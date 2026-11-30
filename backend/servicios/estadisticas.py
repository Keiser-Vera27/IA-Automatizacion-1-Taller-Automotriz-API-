"""
Cálculos del tablero: periodos, agrupación por día/semana/mes, resumen
de ingresos, garantías, órdenes abiertas y alertas de inventario.
"""

from datetime import date, datetime, timedelta

from fastapi import HTTPException

from backend.core.normalizacion import _sin_tildes
from backend.core.tiempo import fecha_ecuador, limites_dia_ecuador, ZONA_ECUADOR
from backend.repositorios import (
    catalogo as repo_catalogo,
    gastos as repo_gastos,
    inventario as repo_inventario,
    reparaciones as repo_reparaciones,
)
from backend.servicios.modulos import modulos_activos
from backend.servicios.ordenes import ESTADO_CERRADO_SIN_COBRO, MOTIVOS_CIERRE_SIN_COBRO

# ==============================================================================
# DASHBOARD ANALÍTICO (fase 1)
# ==============================================================================
# Responde tres preguntas del dueño para un período (por defecto, el mes en curso):
#   1. ¿Cómo voy?            -> indicadores con comparación y tendencia ingresos vs egresos
#   2. ¿Qué me deja plata?   -> servicios por ingreso (agrupados por el catálogo)
#   3. ¿Qué se me escapa?    -> órdenes estancadas, cierres sin cobro, garantías, inventario
# Las definiciones coinciden con el cuadre de caja: una orden cuenta el día que se
# CIERRA (fecha_salida) y un egreso el día que se registra.
DIAS_ORDEN_ESTANCADA = 3          # una orden abierta más días que esto es "estancada"
DIAS_SIN_MOVIMIENTO = 90          # repuesto con stock que no se usa hace 90 días
MAX_DIAS_DASHBOARD = 1100         # ~3 años: evita consultas desmedidas
MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def texto_rango(d1: date, d2: date) -> str:
    """'1–30 sep 2026', '15 ago – 14 sep 2026', '1 ene 2025 – 30 sep 2026'."""
    m = lambda d: MESES_CORTOS[d.month - 1]
    if d1 == d2:
        return f"{d1.day} {m(d1)} {d1.year}"
    if (d1.year, d1.month) == (d2.year, d2.month):
        return f"{d1.day}–{d2.day} {m(d2)} {d2.year}"
    if d1.year == d2.year:
        return f"{d1.day} {m(d1)} – {d2.day} {m(d2)} {d2.year}"
    return f"{d1.day} {m(d1)} {d1.year} – {d2.day} {m(d2)} {d2.year}"


def periodo_anterior(desde: date, hasta: date) -> tuple[date, date]:
    """Período con el que se compara:
       - un mes (completo o en curso): el mismo tramo del mes anterior (1–30 sep -> 1–30 ago)
       - el año en curso: el mismo tramo del año anterior
       - cualquier otro rango: los mismos días inmediatamente antes."""
    import calendar
    if desde.day == 1 and (desde.year, desde.month) == (hasta.year, hasta.month):
        y, mes = (desde.year, desde.month - 1) if desde.month > 1 else (desde.year - 1, 12)
        return date(y, mes, 1), date(y, mes, min(hasta.day, calendar.monthrange(y, mes)[1]))
    if (desde.month, desde.day) == (1, 1) and desde.year == hasta.year:
        ultimo = calendar.monthrange(hasta.year - 1, hasta.month)[1]
        return date(desde.year - 1, 1, 1), date(hasta.year - 1, hasta.month, min(hasta.day, ultimo))
    n = (hasta - desde).days + 1
    return desde - timedelta(days=n), desde - timedelta(days=1)


def granularidad(desde: date, hasta: date) -> str:
    dias = (hasta - desde).days + 1
    return "dia" if dias <= 62 else ("semana" if dias <= 366 else "mes")


def inicio_bucket(d: date, gran: str) -> date:
    if gran == "semana":
        return d - timedelta(days=d.weekday())      # lunes de esa semana
    if gran == "mes":
        return d.replace(day=1)
    return d


def buckets(desde: date, hasta: date, gran: str) -> list[date]:
    lista, d = [], inicio_bucket(desde, gran)
    while d <= hasta:
        lista.append(d)
        if gran == "dia":
            d += timedelta(days=1)
        elif gran == "semana":
            d += timedelta(days=7)
        else:
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return lista


def etiqueta_bucket(d: date, gran: str) -> str:
    if gran == "mes":
        return f"{MESES_CORTOS[d.month - 1]} {str(d.year)[2:]}"
    return f"{d.day} {MESES_CORTOS[d.month - 1]}"


def resumen_periodo(taller_id, desde: date, hasta: date, detalle: bool = True) -> dict:
    """Totales y serie de un período. Con detalle=False (período anterior) solo
    se calcula lo necesario para comparar."""
    inicio_utc, _ = limites_dia_ecuador(desde.isoformat())
    _, fin_utc = limites_dia_ecuador(hasta.isoformat())
    gran = granularidad(desde, hasta)

    cerradas = repo_reparaciones.cerradas_para_resumen(taller_id, ["Terminado", ESTADO_CERRADO_SIN_COBRO],
                                                       inicio_utc, fin_utc)
    gastos = repo_gastos.montos_del_rango(taller_id, inicio_utc, fin_utc)
    terminadas = [o for o in cerradas if o.get("estado") == "Terminado"]

    facturado = sum(float(o.get("cobro") or 0) for o in terminadas)
    egresos = sum(float(g.get("monto") or 0) for g in gastos)
    con_cobro = [o for o in terminadas if float(o.get("cobro") or 0) > 0]

    # Serie por día / semana / mes (los períodos sin movimiento quedan en 0)
    claves = buckets(desde, hasta, gran)
    ingresos_b = {k: 0.0 for k in claves}
    egresos_b = {k: 0.0 for k in claves}
    for o in terminadas:
        d = fecha_ecuador(o.get("fecha_salida"))
        if d:
            ingresos_b[inicio_bucket(d, gran)] = ingresos_b.get(inicio_bucket(d, gran), 0.0) + float(o.get("cobro") or 0)
    for g in gastos:
        d = fecha_ecuador(g.get("fecha_hora"))
        if d:
            egresos_b[inicio_bucket(d, gran)] = egresos_b.get(inicio_bucket(d, gran), 0.0) + float(g.get("monto") or 0)

    r = {
        "facturado": round(facturado, 2),
        "egresos": round(egresos, 2),
        "neto": round(facturado - egresos, 2),
        "atendidos": len(terminadas),
        "ticket": round(facturado / len(con_cobro), 2) if con_cobro else 0.0,
        "serie_ingresos": [round(ingresos_b[k], 2) for k in claves],
        "serie_egresos": [round(egresos_b[k], 2) for k in claves],
        # La primera semana/mes puede empezar antes del período: se rotula desde su inicio real
        "etiquetas": [etiqueta_bucket(max(k, desde), gran) for k in claves],
        "granularidad": gran,
    }
    if not detalle:
        return r

    # Vehículos que ingresaron en el período (abiertos o no)
    r["ingresados"] = repo_reparaciones.contar_ingresadas(taller_id, inicio_utc, fin_utc)

    # ---- Servicios: agrupados por el servicio del catálogo (no por cómo se escribió)
    catalogo = {str(s["id"]): s.get("nombre_servicio") or "Servicio"
                for s in repo_catalogo.nombres(taller_id)}
    servicios: dict[str, dict] = {}

    def sumar_servicio(clave, nombre, precio):
        s = servicios.setdefault(clave, {"nombre": nombre, "cantidad": 0, "ingreso": 0.0})
        s["cantidad"] += 1
        s["ingreso"] += precio

    for o in terminadas:
        trabajos = o.get("trabajos") if isinstance(o.get("trabajos"), list) else []
        trabajos = [t for t in trabajos if isinstance(t, dict) and str(t.get("descripcion") or "").strip()]
        if trabajos:
            for t in trabajos:
                sid = t.get("servicio_id")
                desc = str(t["descripcion"]).strip()
                if sid is not None and str(sid) in catalogo:
                    sumar_servicio(f"s{sid}", catalogo[str(sid)], float(t.get("precio") or 0))
                else:
                    sumar_servicio("t" + _sin_tildes(desc).lower().strip(), desc[:60], float(t.get("precio") or 0))
        else:
            # Órdenes antiguas (antes de 'trabajos'): solo se cuentan, sin precio por trabajo
            for desc in str(o.get("trabajo_realizado") or "").split("|"):
                desc = desc.strip()
                if desc:
                    sumar_servicio("t" + _sin_tildes(desc).lower().strip(), desc[:60], 0.0)

    ordenados = sorted(servicios.values(), key=lambda s: (s["ingreso"], s["cantidad"]), reverse=True)
    principales, resto = ordenados[:8], ordenados[8:]
    r["servicios"] = {
        "items": [{**s, "ingreso": round(s["ingreso"], 2)} for s in principales],
        "otros": ({"nombre": f"Otros ({len(resto)})", "cantidad": sum(s["cantidad"] for s in resto),
                   "ingreso": round(sum(s["ingreso"] for s in resto), 2)} if resto else None),
        "total_ingreso": round(sum(s["ingreso"] for s in ordenados), 2),
    }

    # ---- Cierres sin cobro, por motivo
    motivos: dict[str, int] = {}
    for o in cerradas:
        if o.get("estado") == ESTADO_CERRADO_SIN_COBRO:
            texto = MOTIVOS_CIERRE_SIN_COBRO.get(o.get("motivo_cierre") or "", "Sin motivo")
            motivos[texto] = motivos.get(texto, 0) + 1
    r["sin_cobro"] = {"total": sum(motivos.values()),
                      "motivos": [{"motivo": k, "cantidad": v} for k, v in sorted(motivos.items(), key=lambda x: -x[1])]}
    r["inicio_utc"], r["fin_utc"] = inicio_utc, fin_utc
    return r


def garantias_periodo(taller_id, inicio_utc: str, fin_utc: str) -> dict | None:
    """Reclamos de garantía atendidos en el período y tasa de retorno."""
    try:
        entregadas = repo_reparaciones.contar_entregadas_con_garantia(taller_id, inicio_utc, fin_utc)
        reclamos = repo_reparaciones.costos_de_reclamos(taller_id, inicio_utc, fin_utc)
    except Exception as e:
        print(f"Dashboard sin datos de garantías (¿faltan migraciones?): {e}")
        return None
    return {
        "entregadas": entregadas,
        "reclamos": len(reclamos),
        "costo": round(sum(float(x.get("garantia_costo") or 0) for x in reclamos), 2),
        "tasa": round(100.0 * len(reclamos) / entregadas, 1) if entregadas else None,
    }


def ordenes_abiertas(taller_id) -> dict:
    """Órdenes abiertas ahora mismo y las estancadas (más de DIAS_ORDEN_ESTANCADA días)."""
    abiertas = repo_reparaciones.abiertas(taller_id)
    hoy = datetime.now(ZONA_ECUADOR).date()
    estancadas = []
    for o in abiertas:
        d = fecha_ecuador(o.get("fecha_hora"))
        dias = (hoy - d).days if d else 0
        if dias > DIAS_ORDEN_ESTANCADA:
            estancadas.append({"id": o["id"], "placa": o.get("vehiculo") or "S/C", "cliente": o.get("cliente") or "",
                               "modelo": o.get("modelo") or "", "motivo": o.get("motivo") or "",
                               "tecnico": o.get("oficial") or "", "dias": dias})
    estancadas.sort(key=lambda x: -x["dias"])
    return {"total": len(abiertas), "dias_limite": DIAS_ORDEN_ESTANCADA,
            "estancadas_total": len(estancadas), "estancadas": estancadas[:10]}


def alertas_inventario(taller_id) -> dict:
    """Foto actual del inventario: lo que se acabó (y sí se usa), lo que se acabará
    pronto y el dinero parado en repuestos que no se mueven."""
    inventario = repo_inventario.para_alertas(taller_id)
    hace_90, _ = limites_dia_ecuador((datetime.now(ZONA_ECUADOR).date() - timedelta(days=DIAS_SIN_MOVIMIENTO)).isoformat())
    hace_30, _ = limites_dia_ecuador((datetime.now(ZONA_ECUADOR).date() - timedelta(days=30)).isoformat())
    ordenes = repo_reparaciones.consumo_de_repuestos_desde(taller_id, hace_90)
    uso_90: dict[str, float] = {}
    uso_30: dict[str, float] = {}
    for o in ordenes:
        reciente = str(o.get("fecha_hora") or "") >= hace_30
        for det in o.get("reparacion_detalles") or []:
            k = str(det.get("inventario_id"))
            cant = float(det.get("cantidad") or 0)
            uso_90[k] = uso_90.get(k, 0) + cant
            if reciente:
                uso_30[k] = uso_30.get(k, 0) + cant

    agotados, por_agotarse, quietos = [], [], []
    for it in inventario:
        k, stock = str(it["id"]), float(it.get("cantidad") or 0)
        fila = {"codigo": it.get("codigo") or "", "nombre": it.get("nombre") or "", "stock": stock,
                "uso_30": uso_30.get(k, 0)}
        if stock <= 0 and uso_90.get(k):
            agotados.append(fila)
        elif stock > 0 and uso_30.get(k, 0) > stock:
            por_agotarse.append(fila)       # en 30 días se usó más de lo que queda
        elif stock > 0 and not uso_90.get(k):
            quietos.append({**fila, "valor": round(stock * float(it.get("costo") or 0), 2)})
    agotados.sort(key=lambda x: -x["uso_30"])
    por_agotarse.sort(key=lambda x: x["stock"] - x["uso_30"])
    quietos.sort(key=lambda x: -x["valor"])
    return {
        "agotados": agotados[:8], "agotados_total": len(agotados),
        "por_agotarse": por_agotarse[:8], "por_agotarse_total": len(por_agotarse),
        "sin_movimiento_total": len(quietos), "sin_movimiento_valor": round(sum(q["valor"] for q in quietos), 2),
        "sin_movimiento": quietos[:5], "dias_sin_movimiento": DIAS_SIN_MOVIMIENTO,
    }


def tablero(desde: str | None, hasta: str | None, taller_id):
    """Tablero del taller para un periodo: ingresos, comparación, garantías y alertas."""
    hoy = datetime.now(ZONA_ECUADOR).date()
    try:
        desde_d = datetime.strptime(desde, "%Y-%m-%d").date() if desde else hoy.replace(day=1)
        hasta_d = datetime.strptime(hasta, "%Y-%m-%d").date() if hasta else hoy
    except ValueError:
        raise HTTPException(status_code=400, detail="Fechas inválidas (formato AAAA-MM-DD).")
    if desde_d > hasta_d:
        raise HTTPException(status_code=400, detail="La fecha 'desde' no puede ser mayor que 'hasta'.")
    if (hasta_d - desde_d).days + 1 > MAX_DIAS_DASHBOARD:
        raise HTTPException(status_code=400, detail="El período máximo es de 3 años.")

    actual = resumen_periodo(taller_id, desde_d, hasta_d)
    ant_desde, ant_hasta = periodo_anterior(desde_d, hasta_d)
    anterior = resumen_periodo(taller_id, ant_desde, ant_hasta, detalle=False)

    # La serie anterior se alinea por posición (día 1 con día 1, semana 1 con semana 1)
    n = len(actual["etiquetas"])
    serie_anterior = (anterior["serie_ingresos"] + [None] * n)[:n]

    activos = modulos_activos(taller_id)
    return {
        "periodo": {"desde": desde_d.isoformat(), "hasta": hasta_d.isoformat(),
                    "texto": texto_rango(desde_d, hasta_d), "granularidad": actual["granularidad"]},
        "anterior": {"desde": ant_desde.isoformat(), "hasta": ant_hasta.isoformat(),
                     "texto": texto_rango(ant_desde, ant_hasta)},
        "kpis": {k: {"valor": actual[k], "anterior": anterior[k]}
                 for k in ("facturado", "egresos", "neto", "atendidos", "ticket")},
        "ingresados": actual["ingresados"],
        "serie": {"etiquetas": actual["etiquetas"], "ingresos": actual["serie_ingresos"],
                  "egresos": actual["serie_egresos"], "ingresos_anterior": serie_anterior},
        "servicios": actual["servicios"],
        "fugas": {
            "abiertas": ordenes_abiertas(taller_id),
            "sin_cobro": actual["sin_cobro"],
            "garantias": (garantias_periodo(taller_id, actual["inicio_utc"], actual["fin_utc"])
                          if "control_garantias" in activos else None),
        },
        "inventario": alertas_inventario(taller_id) if "inventario" in activos else None,
    }
