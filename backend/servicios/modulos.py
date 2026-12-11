"""
Planes y módulos por taller: qué funciones tiene activas cada taller,
con caché y dependencias entre módulos.
"""

import time

from fastapi import HTTPException

from backend.core.tiempo import hoy_ecuador_str
from backend.modelos.admin import ModulosTallerRequest, PlanRequest
from backend.repositorios import modulos as repo_modulos, talleres as repo_talleres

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
    "alertas_clientes": {
        "nombre": "Alertas de clientes",
        "descripcion": "Lista interna de clientes con antecedentes (no pagan, disputan precios...) con aviso al volver.",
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
    fila = repo_talleres.plan(taller_id)
    plan = (fila[0].get("plan_codigo") if fila else None) or "pro"
    modulos_plan = [f["modulo"] for f in repo_modulos.modulos_del_plan(plan)]
    excepciones = repo_modulos.excepciones_del_taller(taller_id)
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
    planes = repo_modulos.listar_planes()
    por_plan: dict[str, list] = {}
    for f in repo_modulos.listar_modulos_de_planes():
        por_plan.setdefault(f["plan_codigo"], []).append(f["modulo"])
    for p in planes:
        p["modulos"] = [m for m in MODULOS if m in por_plan.get(p["codigo"], [])]
    return planes


def catalogo_modulos() -> list[dict]:
    return [{"clave": k, "nombre": v["nombre"], "descripcion": v["descripcion"],
             "requiere": v["requiere"], "requiere_nombres": [MODULOS[r]["nombre"] for r in v["requiere"]]}
            for k, v in MODULOS.items()]


def registrar_historial_modulos(admin_email: str | None, filas: list[dict]):
    """Deja constancia de cada cambio. Nunca bloquea la operación principal."""
    if not filas:
        return
    email = admin_email or "admin"
    try:
        repo_modulos.registrar_historial([{**f, "admin_email": email} for f in filas])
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
    taller = repo_talleres.obtener_uno(taller_id)
    if not taller:
        raise HTTPException(status_code=404, detail="Ese taller no existe")
    taller = taller[0]
    planes = leer_planes()
    plan_codigo = taller.get("plan_codigo") or "pro"
    plan = next((p for p in planes if p["codigo"] == plan_codigo), {"modulos": []})
    excepciones = {e["modulo"]: e for e in repo_modulos.excepciones_del_taller(taller_id)}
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
        historial = repo_modulos.historial_del_taller(taller_id, 15)
    except Exception:
        historial = []
    return {
        "taller": {"id": taller["id"], "nombre": taller.get("nombre"), "plan_codigo": plan_codigo,
                   "periodo": taller.get("periodo_facturacion") or taller.get("plan")},
        "planes": [{"codigo": p["codigo"], "nombre": p["nombre"], "modulos": p["modulos"]} for p in planes],
        "modulos": modulos,
        "historial": historial,
    }


def actualizar_plan(codigo: str, datos: PlanRequest, admin_email):
    """Cambia precios y módulos de un plan."""
    try:
        actual = next((p for p in leer_planes() if p["codigo"] == codigo), None)
    except Exception as e:
        error_migracion_planes(e)
    if not actual:
        raise HTTPException(status_code=404, detail="Ese plan no existe")

    nuevos = set(datos.modulos)
    desconocidos = nuevos - set(MODULOS)
    if desconocidos:
        raise HTTPException(status_code=400, detail=f"Módulos desconocidos: {', '.join(sorted(desconocidos))}")
    problema = validar_dependencias(nuevos)
    if problema:
        raise HTTPException(status_code=400, detail=problema)

    repo_modulos.actualizar_plan(codigo, {
        "nombre": datos.nombre.strip(),
        "precio_mensual": round(datos.precio_mensual, 2),
        "precio_trimestral": round(datos.precio_trimestral, 2),
        "precio_anual": round(datos.precio_anual, 2),
    })

    antes = set(actual["modulos"])
    if nuevos != antes:
        repo_modulos.borrar_modulos_del_plan(codigo)
        if nuevos:
            repo_modulos.agregar_modulos_al_plan([{"plan_codigo": codigo, "modulo": m} for m in sorted(nuevos)])

    detalle = []
    if nuevos - antes:
        detalle.append("agregó " + ", ".join(MODULOS[m]["nombre"] for m in sorted(nuevos - antes)))
    if antes - nuevos:
        detalle.append("quitó " + ", ".join(MODULOS[m]["nombre"] for m in sorted(antes - nuevos)))
    precios_antes = tuple(float(actual[f"precio_{p}"] or 0) for p in PERIODOS_FACTURACION)
    precios_nuevos = (datos.precio_mensual, datos.precio_trimestral, datos.precio_anual)
    if tuple(round(x, 2) for x in precios_nuevos) != tuple(round(x, 2) for x in precios_antes):
        detalle.append("precios " + " / ".join(f"${x:.2f}" for x in precios_nuevos))
    if datos.nombre.strip() != actual["nombre"]:
        detalle.append(f"nombre '{actual['nombre']}' -> '{datos.nombre.strip()}'")
    if detalle:
        registrar_historial_modulos(admin_email, [{"plan_codigo": codigo, "accion": "plan_editado", "detalle": "; ".join(detalle)}])

    invalidar_cache_modulos()   # afecta a todos los talleres de ese plan
    return {"status": "éxito", "planes": leer_planes()}


def guardar_modulos_taller(taller_id: str, datos: ModulosTallerRequest, admin_email):
    """Guarda el plan y las excepciones de módulos de un taller."""
    try:
        actual = estado_modulos_taller(taller_id)
    except HTTPException:
        raise
    except Exception as e:
        error_migracion_planes(e)

    hoy = hoy_ecuador_str()
    planes = {p["codigo"]: p for p in actual["planes"]}
    plan_nuevo = datos.plan_codigo or actual["taller"]["plan_codigo"]
    if plan_nuevo not in planes:
        raise HTTPException(status_code=400, detail=f"El plan '{plan_nuevo}' no existe")

    # 1) Validar TODO antes de escribir nada
    excepciones = {m["clave"]: m for m in actual["modulos"] if m["estado"] != "plan"}
    nuevas: dict[str, dict | None] = {}          # modulo -> fila nueva (None = quitar excepción)
    for a in datos.ajustes:
        if a.modulo not in MODULOS:
            raise HTTPException(status_code=400, detail=f"Módulo desconocido: {a.modulo}")
        if a.estado == "plan":
            nuevas[a.modulo] = None
            continue
        if a.hasta and a.hasta.isoformat() < hoy:
            raise HTTPException(status_code=400, detail=f"La fecha de fin de \"{MODULOS[a.modulo]['nombre']}\" ya pasó.")
        nuevas[a.modulo] = {"taller_id": taller_id, "modulo": a.modulo, "habilitado": a.estado == "activado",
                            "hasta": a.hasta.isoformat() if a.hasta else None, "nota": a.nota.strip() or None}

    resultado = {k: v for k, v in excepciones.items()}
    filas_resultado = [{"modulo": k, "habilitado": v["estado"] == "activado", "hasta": v["hasta"]}
                       for k, v in resultado.items() if k not in nuevas]
    filas_resultado += [f for f in nuevas.values() if f]
    efectivos = calcular_modulos(planes[plan_nuevo]["modulos"], filas_resultado, hoy)
    for k, f in nuevas.items():
        if f and f["habilitado"] and k not in efectivos:
            faltan = [MODULOS[r]["nombre"] for r in MODULOS[k]["requiere"] if r not in efectivos]
            raise HTTPException(status_code=400, detail=f"\"{MODULOS[k]['nombre']}\" necesita también: {', '.join(faltan)}.")

    # 2) Escribir solo lo que cambió y dejar constancia
    historial = []
    if plan_nuevo != actual["taller"]["plan_codigo"]:
        repo_talleres.actualizar(taller_id, {"plan_codigo": plan_nuevo})
        historial.append({"taller_id": taller_id, "accion": "cambio_plan",
                          "detalle": f"{planes[actual['taller']['plan_codigo']]['nombre'] if actual['taller']['plan_codigo'] in planes else actual['taller']['plan_codigo']} -> {planes[plan_nuevo]['nombre']}"})
    for k, f in nuevas.items():
        previa = excepciones.get(k)
        if f is None:
            if previa:
                repo_modulos.borrar_excepcion(taller_id, k)
                historial.append({"taller_id": taller_id, "modulo": k, "accion": "segun_plan",
                                  "detalle": "Se quitó la excepción: manda el plan"})
            continue
        if previa and (previa["estado"] == "activado") == f["habilitado"] and previa["hasta"] == f["hasta"] \
                and (previa["nota"] or None) == f["nota"]:
            continue   # sin cambios
        repo_modulos.borrar_excepcion(taller_id, k)
        repo_modulos.agregar_excepcion(f)
        partes = [f"hasta {f['hasta']}" if f["hasta"] else "sin fecha de fin"]
        if f["nota"]:
            partes.append(f["nota"])
        historial.append({"taller_id": taller_id, "modulo": k,
                          "accion": "activado" if f["habilitado"] else "desactivado", "detalle": "; ".join(partes)})
    registrar_historial_modulos(admin_email, historial)
    invalidar_cache_modulos(taller_id)
    return {"status": "éxito", "cambios": len(historial), **estado_modulos_taller(taller_id)}
