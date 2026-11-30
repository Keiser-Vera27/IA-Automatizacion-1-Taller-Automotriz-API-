"""
Planes y módulos por taller: qué funciones tiene activas cada taller,
con caché y dependencias entre módulos.
"""

import time
from fastapi import HTTPException, Request

from backend.core.config import supabase
from backend.core.tiempo import hoy_ecuador_str

# ==============================================================================
# MÓDULOS POR TALLER (qué funciones tiene cada taller según su plan)
# ==============================================================================
# - La LISTA de módulos vive aquí, porque cada módulo corresponde a código real.
# - Los PLANES (qué módulos incluye cada uno) y las EXCEPCIONES por taller viven
#   en la base (planes, plan_modulos, taller_modulos) y se editan desde el panel
#   admin, sin tocar código.
# - Las funciones núcleo NO son módulos y nunca se apagan: chat de registro,
#   órdenes, cuadre de caja, orden en PNG, catálogo de servicios y la garantía
#   impresa en la orden.
# - Apagar un módulo NUNCA borra datos: solo los oculta. Si se vuelve a
#   activar, todo reaparece intacto.
# - El bloqueo es en el backend (exigir_modulo en cada endpoint y en el
#   trabajador de la cola); ocultar botones en la página es solo comodidad.
MODULOS: dict[str, dict] = {
    "inventario": {
        "nombre": "Inventario de repuestos",
        "descripcion": "Stock, carga desde Excel, auditoría y descuento de repuestos en las órdenes.",
        "requiere": [],
    },
    "materiales_servicio": {
        "nombre": "Materiales por servicio",
        "descripcion": "Kits de materiales que se descuentan solos al registrar un servicio.",
        "requiere": ["inventario"],
    },
    "control_garantias": {
        "nombre": "Control de garantías",
        "descripcion": "Reporte de reclamos, tasa de retorno por técnico/servicio y reclamos a proveedores.",
        "requiere": [],
    },
    "tecnicos": {
        "nombre": "Ranking y nómina de técnicos",
        "descripcion": "Ranking anual en vivo y liquidación de comisiones por fechas.",
        "requiere": [],
    },
    "dashboard": {
        "nombre": "Dashboard analítico",
        "descripcion": "Gráficos de repuestos, clientes y servicios más vendidos.",
        "requiere": [],
    },
    "consultas_ia": {
        "nombre": "Consultas con IA",
        "descripcion": "Preguntas en lenguaje natural sobre el historial (ej. ¿qué cliente gastó más este mes?).",
        "requiere": [],
    },
    "cotizaciones": {
        "nombre": "Cotizaciones",
        "descripcion": "Presupuestos que el cliente aprueba o rechaza línea por línea desde un link por WhatsApp.",
        "requiere": [],
    },
}

PERIODOS_FACTURACION = ("mensual", "trimestral", "anual")
MESES_POR_PERIODO = {"mensual": 1, "trimestral": 3, "anual": 12}
MIGRACION_PLANES = "sql/2026-09-25_planes_y_modulos.sql"

# Caché en memoria: evita 3 consultas extra en cada petición. Un cambio hecho
# desde el panel se ve al instante en este servidor (se invalida) y, si hubiera
# varios procesos, como máximo en TTL_CACHE_MODULOS segundos.
TTL_CACHE_MODULOS = 60
_cache_modulos: dict[str, tuple[float, frozenset]] = {}


def aplicar_dependencias(activos: set) -> set:
    """Quita los módulos cuyo requisito no está activo (ej. materiales sin inventario)."""
    activos = set(activos)
    cambio = True
    while cambio:
        cambio = False
        for m in list(activos):
            if any(r not in activos for r in MODULOS.get(m, {}).get("requiere", [])):
                activos.discard(m)
                cambio = True
    return activos


def excepcion_vigente(fila: dict, hoy: str) -> bool:
    """Una excepción con fecha 'hasta' vale hasta ese día inclusive."""
    hasta = str(fila.get("hasta") or "")[:10]
    return not hasta or hasta >= hoy


def calcular_modulos(modulos_plan, excepciones, hoy: str | None = None) -> set:
    """Módulos efectivos = los del plan, más/menos las excepciones vigentes, sin
    los que quedan sin su requisito."""
    hoy = hoy or hoy_ecuador_str()
    activos = {m for m in modulos_plan if m in MODULOS}
    for e in excepciones or []:
        m = e.get("modulo")
        if m not in MODULOS or not excepcion_vigente(e, hoy):
            continue
        if e.get("habilitado"):
            activos.add(m)
        else:
            activos.discard(m)
    return aplicar_dependencias(activos)


def leer_config_modulos(taller_id) -> tuple[str, list[str], list[dict]]:
    """(plan del taller, módulos de ese plan, excepciones del taller).
    Lanza excepción si la migración de planes aún no se ejecutó."""
    fila = supabase.table("talleres").select("plan_codigo").eq("id", taller_id).limit(1).execute().data or []
    plan = (fila[0].get("plan_codigo") if fila else None) or "pro"
    modulos_plan = [f["modulo"] for f in (supabase.table("plan_modulos").select("modulo")
                                          .eq("plan_codigo", plan).execute().data or [])]
    excepciones = supabase.table("taller_modulos").select("*").eq("taller_id", taller_id).execute().data or []
    return plan, modulos_plan, excepciones


def modulos_activos(taller_id) -> frozenset:
    clave = str(taller_id)
    ahora = time.monotonic()
    guardado = _cache_modulos.get(clave)
    if guardado and guardado[0] > ahora:
        return guardado[1]
    try:
        _, modulos_plan, excepciones = leer_config_modulos(taller_id)
        activos = frozenset(calcular_modulos(modulos_plan, excepciones))
        _cache_modulos[clave] = (ahora + TTL_CACHE_MODULOS, activos)
    except Exception as e:
        # Migración aún no ejecutada o falla puntual de la base: el taller NO
        # pierde funciones por un problema nuestro. Se reintenta en 10 s.
        print(f"Módulos no disponibles para el taller {clave} (¿falta {MIGRACION_PLANES}?): {e}")
        activos = frozenset(MODULOS)
        _cache_modulos[clave] = (ahora + 10, activos)
    return activos


def modulo_activo(taller_id, modulo: str) -> bool:
    return modulo in modulos_activos(taller_id)


def exigir_modulo(taller_id, modulo: str):
    """Corta la petición si el plan del taller no incluye el módulo."""
    if not modulo_activo(taller_id, modulo):
        raise HTTPException(
            status_code=403,
            detail=(f"La función \"{MODULOS[modulo]['nombre']}\" no está incluida en el plan de tu taller. "
                    "Si la necesitas, comunícate con Keiser para activarla."))


def invalidar_cache_modulos(taller_id=None):
    if taller_id is None:
        _cache_modulos.clear()
    else:
        _cache_modulos.pop(str(taller_id), None)
    # ==============================================================================
# MONITOR DE IA Y COLA DE PROCESAMIENTO
# ==============================================================================
# ------------------------------------------------------------------------------
# PLANES Y MÓDULOS (panel admin)
# ------------------------------------------------------------------------------
def es_error_migracion_planes(e: Exception) -> bool:
    texto = str(e)
    return any(n in texto for n in ("planes", "plan_modulos", "taller_modulos", "modulos_historial",
                                     "plan_codigo", "periodo_facturacion"))


def error_migracion_planes(e: Exception):
    """Convierte 'tabla/columna no existe' en un mensaje claro para el admin."""
    if es_error_migracion_planes(e):
        raise HTTPException(status_code=500, detail=f"Falta ejecutar en Supabase la migración {MIGRACION_PLANES}.")
    raise e


def leer_planes() -> list[dict]:
    """Planes con sus módulos: [{codigo, nombre, precios..., modulos: [...]}]."""
    planes = supabase.table("planes").select("*").order("orden").execute().data or []
    por_plan: dict[str, list] = {}
    for f in supabase.table("plan_modulos").select("*").execute().data or []:
        por_plan.setdefault(f["plan_codigo"], []).append(f["modulo"])
    for p in planes:
        p["modulos"] = [m for m in MODULOS if m in por_plan.get(p["codigo"], [])]
    return planes


def catalogo_modulos() -> list[dict]:
    return [{"clave": k, "nombre": v["nombre"], "descripcion": v["descripcion"],
             "requiere": v["requiere"], "requiere_nombres": [MODULOS[r]["nombre"] for r in v["requiere"]]}
            for k, v in MODULOS.items()]


def registrar_historial_modulos(request: Request, filas: list[dict]):
    """Deja constancia de cada cambio. Nunca bloquea la operación principal."""
    if not filas:
        return
    email = getattr(request.state, "admin_email", None) or "admin"
    try:
        supabase.table("modulos_historial").insert([{**f, "admin_email": email} for f in filas]).execute()
    except Exception as e:
        print(f"No se pudo guardar el historial de módulos: {e}")


def validar_dependencias(modulos: set) -> str | None:
    """Mensaje de error si un módulo está sin su requisito, o None."""
    for m in MODULOS:
        if m in modulos:
            faltan = [MODULOS[r]["nombre"] for r in MODULOS[m]["requiere"] if r not in modulos]
            if faltan:
                return f"\"{MODULOS[m]['nombre']}\" necesita también: {', '.join(faltan)}."
    return None


def estado_modulos_taller(taller_id: str) -> dict:
    """Todo lo que el panel necesita para la ventana 'Módulos' de un taller."""
    taller = supabase.table("talleres").select("*").eq("id", taller_id).limit(1).execute().data
    if not taller:
        raise HTTPException(status_code=404, detail="Ese taller no existe")
    taller = taller[0]
    planes = leer_planes()
    plan_codigo = taller.get("plan_codigo") or "pro"
    plan = next((p for p in planes if p["codigo"] == plan_codigo), {"modulos": []})
    excepciones = {e["modulo"]: e for e in supabase.table("taller_modulos").select("*")
                   .eq("taller_id", taller_id).execute().data or []}
    hoy = hoy_ecuador_str()
    efectivos = calcular_modulos(plan["modulos"], excepciones.values(), hoy)

    modulos = []
    for m in catalogo_modulos():
        k = m["clave"]
        e = excepciones.get(k)
        vigente = bool(e) and excepcion_vigente(e, hoy)
        pedido = (bool(e["habilitado"]) if vigente else k in plan["modulos"])
        modulos.append({
            **m,
            "en_plan": k in plan["modulos"],
            "estado": ("activado" if e["habilitado"] else "desactivado") if e else "plan",
            "hasta": str(e.get("hasta"))[:10] if e and e.get("hasta") else None,
            "nota": (e or {}).get("nota") or "",
            "vencida": bool(e) and not vigente,
            "activo": k in efectivos,
            # Pedido (por plan o excepción) pero apagado porque falta su requisito
            "bloqueado": pedido and k not in efectivos,
        })
    try:
        historial = (supabase.table("modulos_historial").select("*").eq("taller_id", taller_id)
                     .order("fecha", desc=True).limit(15).execute().data or [])
    except Exception:
        historial = []
    return {
        "taller": {"id": taller["id"], "nombre": taller.get("nombre"), "plan_codigo": plan_codigo,
                   "periodo": taller.get("periodo_facturacion") or taller.get("plan")},
        "planes": [{"codigo": p["codigo"], "nombre": p["nombre"], "modulos": p["modulos"]} for p in planes],
        "modulos": modulos,
        "historial": historial,
    }
