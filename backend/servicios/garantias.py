"""
Garantías: plazo por taller y por servicio, cálculo del vencimiento y
búsqueda de garantías vigentes de un vehículo.
"""

from datetime import datetime, timedelta

from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.core.normalizacion import (
    _entero_o_none,
    _sin_tildes,
    normalizar_kilometraje,
    normalizar_nombre_tecnico,
)
from backend.core.tiempo import limites_dia_ecuador, ZONA_ECUADOR
from backend.repositorios import (
    catalogo as repo_catalogo,
    reparaciones as repo_reparaciones,
    talleres as repo_talleres,
    tecnicos as repo_tecnicos,
)
from backend.servicios.tecnicos import canonizar_tecnico

# --- Garantías (etapa 1) ---
GARANTIA_DIAS_DEFECTO = 30      # respaldo si el taller aún no configuró la suya
GARANTIA_KM_DEFECTO = 1000

def obtener_garantia_taller(taller_id) -> tuple[int, int]:
    """Garantía por defecto que definió el dueño del taller (días, km)."""
    try:
        fila = repo_talleres.garantia_por_defecto(taller_id)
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
        servicios = repo_catalogo.todos(taller_id) or []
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
        filas = repo_reparaciones.con_garantia_vigente(taller_id, placa, desde)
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
        filas = repo_reparaciones.con_garantia_vigente_lote(taller_id, placas, desde)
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

CAUSAS_GARANTIA = {"mano_obra": "Falla de mano de obra", "repuesto": "Falla del repuesto", "otra": "Otra causa"}


def reporte_de_garantias(desde: str | None, hasta: str | None, taller_id):
    """Reporte de garantías de un rango: entregadas, reclamos, costos y reclamos al proveedor."""
    desde_d, hasta_d = _rango_del_reporte(desde, hasta)
    inicio_utc, _ = limites_dia_ecuador(desde_d.isoformat())
    _, fin_utc = limites_dia_ecuador(hasta_d.isoformat())

    tecnicos_bd = repo_tecnicos.nombres(taller_id)
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    tecnico_de = lambda o: canonizar_tecnico(o.get("oficial"), nombres_oficiales) or "Sin técnico registrado"

    entregadas, reclamos, pendientes_prov = _leer_garantias_del_rango(taller_id, inicio_utc, fin_utc)
    origenes = _ordenes_de_origen(taller_id, reclamos + pendientes_prov)

    por_tecnico, por_servicio = _agregar_entregadas(entregadas, tecnico_de)
    por_causa, por_repuesto, detalle, costo_total = _agregar_reclamos(
        reclamos, origenes, tecnico_de, por_tecnico, por_servicio)

    lista_tecnicos = sorted(({**t, "costo": round(t["costo"], 2), "tasa": _tasa(t["reclamos"], t["entregadas"])}
                             for t in por_tecnico.values()), key=lambda x: (-x["reclamos"], x["tecnico"]))
    lista_servicios = sorted(({**s_, "costo": round(s_["costo"], 2), "tasa": _tasa(s_["reclamos"], s_["entregadas"])}
                              for s_ in por_servicio.values() if s_["reclamos"]), key=lambda x: -x["reclamos"])
    reclamos_prov = _reclamos_a_proveedores(reclamos + pendientes_prov, origenes)

    recuperado = sum(x["recuperado"] for x in reclamos_prov if x["estado"] == "Aprobado")
    total_entregadas = len(entregadas)
    return {
        "desde": desde_d.isoformat(), "hasta": hasta_d.isoformat(),
        "resumen": {
            "entregadas": total_entregadas, "reclamos": len(reclamos),
            "tasa_retorno": _tasa(len(reclamos), total_entregadas),
            "costo_total": round(costo_total, 2), "recuperado_proveedores": round(recuperado, 2),
            "costo_neto": round(costo_total - recuperado, 2),
            "reclamos_proveedor_pendientes": sum(1 for x in reclamos_prov if x["estado"] == "Pendiente"),
        },
        "por_tecnico": lista_tecnicos,
        "por_servicio": lista_servicios,
        "por_causa": [{**c, "costo": round(c["costo"], 2)} for c in por_causa.values()],
        "por_repuesto": sorted(por_repuesto.values(), key=lambda x: -x["reclamos"]),
        "reclamos_proveedor": reclamos_prov,
        "detalle": detalle,
    }


def _rango_del_reporte(desde: str | None, hasta: str | None):
    """Fechas del reporte (por defecto, los últimos 90 días)."""
    hoy = datetime.now(ZONA_ECUADOR).date()
    try:
        desde_d = datetime.strptime(desde, "%Y-%m-%d").date() if desde else hoy - timedelta(days=90)
        hasta_d = datetime.strptime(hasta, "%Y-%m-%d").date() if hasta else hoy
    except ValueError:
        raise HTTPException(status_code=400, detail="Fechas inválidas (formato AAAA-MM-DD).")
    if desde_d > hasta_d:
        raise HTTPException(status_code=400, detail="La fecha 'desde' no puede ser mayor que 'hasta'.")
    return desde_d, hasta_d


def _leer_garantias_del_rango(taller_id, inicio_utc: str, fin_utc: str):
    """(entregadas, reclamos, reclamos al proveedor pendientes)."""
    try:
        # Garantías ENTREGADAS en el período (trabajos terminados con garantía)
        entregadas = repo_reparaciones.entregadas_con_garantia(taller_id, inicio_utc, fin_utc)
        # RECLAMOS atendidos en el período
        reclamos = repo_reparaciones.reclamos_de_garantia(taller_id, inicio_utc, fin_utc)
        # Reclamos a proveedores aún PENDIENTES (de cualquier fecha: no se deben olvidar)
        pendientes_prov = repo_reparaciones.reclamos_pendientes_con_proveedor(taller_id)
    except APIError as e:
        if "garantia" in str(e) or "reclamo_proveedor" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase las migraciones de garantías (2026-09-23e y 2026-09-23f).")
        raise
    return entregadas, reclamos, pendientes_prov


def _ordenes_de_origen(taller_id, reclamos: list[dict]) -> dict[str, dict]:
    """Órdenes originales de los reclamos (una sola consulta), con sus repuestos."""
    ids_origen = sorted({r["garantia_orden_origen"] for r in reclamos if r.get("garantia_orden_origen")}, key=str)
    if not ids_origen:
        return {}
    filas = repo_reparaciones.origenes_de_reclamos(taller_id, ids_origen)
    return {str(f["id"]): f for f in filas}


def _servicio_de(o) -> str:
    """Servicio con el que se entregó la garantía (o el trabajo realizado)."""
    s = (o or {}).get("garantia_servicio") or ""
    if not s or s.startswith("Garantía general") or s.startswith("Indicada") or s.startswith("Sin garantía"):
        s = (o or {}).get("trabajo_realizado") or "Sin detalle"
    return s[:80]


def _tasa(reclamos_n, entregadas_n):
    """Porcentaje de reclamos sobre garantías entregadas."""
    return round(100 * reclamos_n / entregadas_n, 1) if entregadas_n else None


def _agregar_entregadas(entregadas: list[dict], tecnico_de):
    """Garantías entregadas por técnico y por servicio."""
    por_tecnico: dict[str, dict] = {}
    por_servicio: dict[str, dict] = {}
    for e in entregadas:
        t = por_tecnico.setdefault(tecnico_de(e), {"tecnico": tecnico_de(e), "entregadas": 0, "reclamos": 0, "costo": 0.0})
        t["entregadas"] += 1
        sv = _servicio_de(e)
        por_servicio.setdefault(sv, {"servicio": sv, "entregadas": 0, "reclamos": 0, "costo": 0.0})["entregadas"] += 1
    return por_tecnico, por_servicio


def _agregar_reclamos(reclamos: list[dict], origenes: dict, tecnico_de, por_tecnico: dict, por_servicio: dict):
    """Reclamos por técnico, servicio, causa y repuesto. Devuelve
    (por_causa, por_repuesto, detalle, costo_total)."""
    por_causa = {k: {"causa": v, "reclamos": 0, "costo": 0.0} for k, v in CAUSAS_GARANTIA.items()}
    por_repuesto: dict[str, dict] = {}
    detalle = []
    costo_total = 0.0
    for r in reclamos:
        o = origenes.get(str(r.get("garantia_orden_origen")))
        costo = float(r.get("garantia_costo") or 0)
        costo_total += costo
        tec = tecnico_de(o or {})
        t = por_tecnico.setdefault(tec, {"tecnico": tec, "entregadas": 0, "reclamos": 0, "costo": 0.0})
        t["reclamos"] += 1; t["costo"] += costo
        sv = _servicio_de(o)
        s_ = por_servicio.setdefault(sv, {"servicio": sv, "entregadas": 0, "reclamos": 0, "costo": 0.0})
        s_["reclamos"] += 1; s_["costo"] += costo
        causa = r.get("garantia_causa") or "otra"
        if causa in por_causa:
            por_causa[causa]["reclamos"] += 1; por_causa[causa]["costo"] += costo
        if causa == "repuesto" and o:
            for dd in (o.get("reparacion_detalles") or []):
                inv = dd.get("inventario") or {}
                clave = inv.get("codigo") or inv.get("nombre") or "?"
                rp = por_repuesto.setdefault(clave, {"codigo": inv.get("codigo", ""), "nombre": inv.get("nombre", ""),
                                                     "proveedor": inv.get("proveedor", "") or "", "reclamos": 0})
                rp["reclamos"] += 1
        detalle.append({
            "id": r.get("id"), "fecha": str(r.get("fecha_salida") or "")[:10], "vehiculo": r.get("vehiculo") or "-",
            "cliente": r.get("cliente") or "-", "orden_origen": r.get("garantia_orden_origen"),
            "trabajo_original": (o or {}).get("trabajo_realizado") or "-", "tecnico": tec,
            "causa": CAUSAS_GARANTIA.get(causa, causa), "detalle": r.get("detalle_cierre") or "", "costo": round(costo, 2),
        })
    return por_causa, por_repuesto, detalle, costo_total


def _reclamos_a_proveedores(reclamos: list[dict], origenes: dict) -> list[dict]:
    """Reclamos a proveedores: los del período + TODOS los pendientes (sin repetir)."""
    vistos, reclamos_prov = set(), []
    for r in reclamos:
        if not r.get("reclamo_proveedor_estado") or str(r["id"]) in vistos:
            continue
        vistos.add(str(r["id"]))
        o = origenes.get(str(r.get("garantia_orden_origen"))) or {}
        repuestos = ", ".join(((d.get("inventario") or {}).get("nombre") or "") for d in (o.get("reparacion_detalles") or [])) or "-"
        reclamos_prov.append({
            "id": r["id"], "fecha": str(r.get("fecha_salida") or "")[:10], "vehiculo": r.get("vehiculo") or "-",
            "orden_origen": r.get("garantia_orden_origen"), "repuestos": repuestos,
            "proveedor": r.get("reclamo_proveedor_nombre") or "-", "estado": r.get("reclamo_proveedor_estado"),
            "costo": round(float(r.get("garantia_costo") or 0), 2),
            "recuperado": round(float(r.get("reclamo_proveedor_monto") or 0), 2),
        })
    reclamos_prov.sort(key=lambda x: (x["estado"] != "Pendiente", x["fecha"]), reverse=False)
    return reclamos_prov
