"""
Rutas del panel de administración global (solo superadministrador).
"""

from datetime import date, datetime, timedelta
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from backend.core.config import supabase
from backend.core.consultas import _paginar
from backend.core.seguridad import obtener_superadmin
from backend.core.tiempo import ZONA_ECUADOR, fecha_ecuador, hoy_ecuador_str, limites_dia_ecuador
from backend.modelos.admin import (
    ActualizarTallerRequest,
    ModulosTallerRequest,
    NuevoTallerRequest,
    NuevoUsuarioTallerRequest,
    PagoRequest,
    PlanRequest,
)
from backend.servicios.cola import ESTADOS_NO_REPROCESABLES, FILTROS_COLA
from backend.servicios.estadisticas import MESES_CORTOS
from backend.servicios.modulos import (
    MESES_POR_PERIODO,
    MIGRACION_PLANES,
    MODULOS,
    PERIODOS_FACTURACION,
    calcular_modulos,
    catalogo_modulos,
    error_migracion_planes,
    es_error_migracion_planes,
    estado_modulos_taller,
    excepcion_vigente,
    invalidar_cache_modulos,
    leer_config_modulos,
    leer_planes,
    modulos_activos,
    registrar_historial_modulos,
    validar_dependencias,
)
from backend.servicios.pagos import (
    MIGRACION_PAGOS,
    SEMANAS_USO,
    falta_tabla_pagos,
    precio_esperado,
    salud_taller,
    sumar_meses,
)
from backend.trabajadores.cola import trabajador_silencioso

router = APIRouter()

@router.post("/admin/talleres")
def crear_taller(datos: NuevoTallerRequest, request: Request):
    obtener_superadmin(request)

    periodo = datos.periodo_facturacion or (datos.plan if datos.plan in PERIODOS_FACTURACION else "mensual")
    fila_taller = {
        "nombre": datos.nombre_taller,
        "email": datos.email_jefe,
        "plan": periodo,                 # columna antigua: se mantiene como copia del periodo
        "estado_pago": "activo",
    }
    try:
        if datos.plan_codigo not in {p["codigo"] for p in leer_planes()}:
            raise HTTPException(status_code=400, detail=f"El plan '{datos.plan_codigo}' no existe")
        resultado_taller = supabase.table("talleres").insert(
            {**fila_taller, "plan_codigo": datos.plan_codigo, "periodo_facturacion": periodo}).execute()
    except HTTPException:
        raise
    except Exception as e:
        if not es_error_migracion_planes(e):
            raise
        # Migración de planes aún no ejecutada: se crea como antes
        resultado_taller = supabase.table("talleres").insert(fila_taller).execute()

    if not resultado_taller.data:
        raise HTTPException(status_code=500, detail="No se pudo crear el registro del taller")

    taller_id = resultado_taller.data[0]["id"]

    try:
        supabase.auth.admin.create_user({
            "email": datos.email_jefe,
            "password": datos.password_jefe,
            "email_confirm": True,
            "app_metadata": {"taller_id": taller_id, "rol": "jefe"}
        })
    except Exception as e:
        return {
            "status": "parcial",
            "taller_id": taller_id,
            "mensaje": f"Taller creado, pero el usuario jefe falló: {e}."
        }

    return {"status": "éxito", "taller_id": taller_id, "mensaje": f"Taller '{datos.nombre_taller}' creado."}


@router.get("/admin/talleres")
def listar_talleres(request: Request):
    obtener_superadmin(request)
    data = supabase.table("talleres").select("*").order("id").execute().data
    try:
        # Todo en 3 consultas (no 3 por taller)
        planes = {p["codigo"]: p for p in leer_planes()}
        excepciones_por_taller: dict[str, list] = {}
        for e in supabase.table("taller_modulos").select("*").execute().data or []:
            excepciones_por_taller.setdefault(str(e["taller_id"]), []).append(e)
        hoy = hoy_ecuador_str()
        for t in data:
            plan = planes.get(t.get("plan_codigo") or "pro") or {"nombre": t.get("plan_codigo"), "modulos": []}
            excepciones = excepciones_por_taller.get(str(t["id"]), [])
            t["plan_nombre"] = plan["nombre"]
            t["periodo"] = t.get("periodo_facturacion") or t.get("plan")
            t["modulos"] = sorted(calcular_modulos(plan["modulos"], excepciones, hoy))
            t["n_excepciones"] = sum(1 for e in excepciones if excepcion_vigente(e, hoy))
    except Exception as e:
        print(f"Listado de talleres sin datos de planes (¿falta {MIGRACION_PLANES}?): {e}")
    return {"talleres": data}


@router.patch("/admin/talleres/{taller_id}")
def actualizar_taller(taller_id: str, datos: ActualizarTallerRequest, request: Request):
    obtener_superadmin(request)
    cambios = {k: v for k, v in datos.model_dump().items() if v is not None}
    if not cambios:
        raise HTTPException(status_code=400, detail="No enviaste ningún campo para actualizar")

    # 'plan' antiguo = periodo. Ambas columnas se mantienen iguales.
    if cambios.get("plan") in PERIODOS_FACTURACION and "periodo_facturacion" not in cambios:
        cambios["periodo_facturacion"] = cambios["plan"]
    if "periodo_facturacion" in cambios:
        cambios["plan"] = cambios["periodo_facturacion"]

    plan_anterior = None
    if "plan_codigo" in cambios:
        try:
            if cambios["plan_codigo"] not in {p["codigo"] for p in leer_planes()}:
                raise HTTPException(status_code=400, detail=f"El plan '{cambios['plan_codigo']}' no existe")
            plan_anterior = leer_config_modulos(taller_id)[0]
        except HTTPException:
            raise
        except Exception as e:
            error_migracion_planes(e)

    try:
        supabase.table("talleres").update(cambios).eq("id", taller_id).execute()
    except Exception as e:
        error_migracion_planes(e)

    if plan_anterior is not None and plan_anterior != cambios["plan_codigo"]:
        registrar_historial_modulos(request, [{"taller_id": taller_id, "accion": "cambio_plan",
                                               "detalle": f"{plan_anterior} -> {cambios['plan_codigo']}"}])
        invalidar_cache_modulos(taller_id)
    return {"status": "éxito", "mensaje": "Taller actualizado", "cambios": cambios}


@router.post("/admin/talleres/{taller_id}/usuarios")
def agregar_usuario_taller(taller_id: str, datos: NuevoUsuarioTallerRequest, request: Request):
    obtener_superadmin(request)
    taller = supabase.table("talleres").select("id").eq("id", taller_id).execute().data
    if not taller:
        raise HTTPException(status_code=404, detail="Ese taller no existe")

    try:
        supabase.auth.admin.create_user({
            "email": datos.email,
            "password": datos.password,
            "email_confirm": True,
            "app_metadata": {"taller_id": taller_id, "rol": datos.rol}
        })
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo crear el usuario: {e}")

    return {"status": "éxito", "mensaje": f"Usuario agregado."}

@router.get("/admin/dashboard-metrics")
def get_dashboard_metrics(request: Request):
    obtener_superadmin(request)
    
    try:
        # 1. Consultar talleres
        talleres = supabase.table("talleres").select("*").execute().data
        
        total = len(talleres)
        activos_lista = [t for t in talleres if t.get("estado_pago") == "activo"]
        activos = len(activos_lista)
        suspendidos = sum(1 for t in talleres if t.get("estado_pago") == "suspendido")

        # 2. MRR (ingreso mensual recurrente): el precio del plan y periodo de
        # cada taller activo, llevado a mes (trimestral / 3, anual / 12).
        try:
            planes = {p["codigo"]: p for p in leer_planes()}
        except Exception:
            planes = {}   # migración de planes aún no ejecutada: precios anteriores
        precios_antiguos = {"mensual": 29.99, "trimestral": 79.99, "anual": 299.99}
        mrr, por_plan = 0.0, {}
        for t in activos_lista:
            periodo = t.get("periodo_facturacion") or (t.get("plan") if t.get("plan") in PERIODOS_FACTURACION else "mensual")
            plan = planes.get(t.get("plan_codigo") or "pro")
            precio = float(plan[f"precio_{periodo}"] or 0) if plan else precios_antiguos.get(periodo, 0)
            mrr += precio / MESES_POR_PERIODO[periodo]
            nombre_plan = plan["nombre"] if plan else "Sin plan"
            por_plan[nombre_plan] = por_plan.get(nombre_plan, 0) + 1
        
        # 3. Consultar uso de sistema de hoy
        hoy_inicio, hoy_fin = limites_dia_ecuador() 
        cola_hoy = supabase.table("cola_mensajes").select("id, estado").gte("fecha_hora", hoy_inicio).lte("fecha_hora", hoy_fin).execute().data
        ai_today = len(cola_hoy)
        errors = sum(1 for msj in cola_hoy if str(msj.get("estado")).startswith("Error"))

        # =========================================================
        # 4. LÓGICA DE ALERTAS PREVENTIVAS
        # =========================================================
        hoy_obj = datetime.now(ZONA_ECUADOR).date()
        limite_inactividad_obj = hoy_obj - timedelta(days=3) # 3 días sin uso = Riesgo
        limite_inactividad_str = limite_inactividad_obj.strftime("%Y-%m-%d 00:00:00")

        # Buscar talleres con actividad reciente
        reparaciones_recientes = supabase.table("reparaciones").select("taller_id").gte("fecha_hora", limite_inactividad_str).execute().data
        talleres_con_actividad = set(r["taller_id"] for r in reparaciones_recientes)

        alertas = []
        
        for t in activos_lista:
            nombre = t.get("nombre", "Taller Desconocido")
            vencimiento_str = t.get("fecha_vencimiento")

            # A. Riesgo de abandono (Churn)
            if t["id"] not in talleres_con_actividad:
                alertas.append({"tipo": "riesgo", "mensaje": f"<b>{nombre}</b> lleva más de 3 días sin registrar actividad."})

            # B. Pagos vencidos o próximos a vencer
            if vencimiento_str:
                vencimiento_obj = datetime.strptime(vencimiento_str, "%Y-%m-%d").date()
                dias_restantes = (vencimiento_obj - hoy_obj).days

                if dias_restantes < 0:
                    alertas.append({"tipo": "critico", "mensaje": f"<b>{nombre}</b> tiene el pago vencido ({vencimiento_str})."})
                elif 0 <= dias_restantes <= 5:
                    alertas.append({"tipo": "advertencia", "mensaje": f"<b>{nombre}</b> vence en {dias_restantes} días ({vencimiento_str})."})

        # C. Alerta del sistema
        if errors > 0:
            alertas.insert(0, {"tipo": "critico", "mensaje": f"Hay <b>{errors} mensajes fallidos</b> en la cola de IA que requieren tu atención."})

        return {
            "workshops": {
                "total": total,
                "active": activos,
                "suspended": suspendidos
            },
            "subscriptions": {
                "mrr": round(mrr, 2),
                "active": activos,
                "por_plan": por_plan
            },
            "system": {
                "ai_today": ai_today,
                "errors": errors
            },
            "alertas": alertas # Nuevo nodo enviado al panel
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
# ---------------------------------------------------
@router.get("/admin/talleres/{taller_id}/ficha-360")
def obtener_ficha_360(taller_id: str, request: Request):
    obtener_superadmin(request)
    
    try:
        # 1. Info básica
        taller_res = supabase.table("talleres").select("*").eq("id", taller_id).execute().data
        if not taller_res:
            raise HTTPException(status_code=404, detail="Taller no encontrado")
        taller = taller_res[0]
        
        # 2. Métricas de uso cruzando la tabla 'reparaciones'
        reparaciones = supabase.table("reparaciones").select("vehiculo, cliente, fecha_hora").eq("taller_id", taller_id).execute().data
        
        total_reparaciones = len(reparaciones)
        # Usamos set() para contar cuántos vehículos y clientes únicos hay
        vehiculos_unicos = len(set(r.get("vehiculo") for r in reparaciones if r.get("vehiculo")))
        clientes_unicos = len(set(r.get("cliente") for r in reparaciones if r.get("cliente")))
        
        # Última actividad registrada
        ultima_actividad = "Sin actividad"
        if reparaciones:
            fechas = [r.get("fecha_hora") for r in reparaciones if r.get("fecha_hora")]
            if fechas:
                ultima_actividad = max(fechas)
                
        # 3. Uso de IA (Mensajes) hoy
        hoy_inicio, hoy_fin = limites_dia_ecuador()
        mensajes_hoy = supabase.table("cola_mensajes").select("id").eq("taller_id", taller_id).gte("fecha_hora", hoy_inicio).lte("fecha_hora", hoy_fin).execute().data
        ia_hoy = len(mensajes_hoy)

        return {
            "taller": {
                "id": taller.get("id"),
                "nombre": taller.get("nombre"),
                "email": taller.get("email"),
                "plan": taller.get("plan", "N/A"),
                "plan_codigo": taller.get("plan_codigo"),
                "periodo": taller.get("periodo_facturacion") or taller.get("plan"),
                "modulos": [MODULOS[m]["nombre"] for m in MODULOS if m in modulos_activos(taller_id)],
                "estado_pago": taller.get("estado_pago", "N/A"),
                "fecha_vencimiento": taller.get("fecha_vencimiento") or "No definida",
                # La columna real es fecha_registro (created_at no existe en talleres)
                "created_at": str(taller.get("fecha_registro") or taller.get("created_at") or "")[:10] or "Desconocida"
            },
            "uso": {
                "reparaciones": total_reparaciones,
                "vehiculos": vehiculos_unicos,
                "clientes": clientes_unicos,
                "usuarios_admin": 1 # Por defecto mínimo el jefe
            },
            "actividad": {
                "ultima_actividad": ultima_actividad,
                "ia_hoy": ia_hoy
            }
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/admin/planes")
def admin_listar_planes(request: Request):
    obtener_superadmin(request)
    try:
        return {"planes": leer_planes(), "modulos": catalogo_modulos()}
    except Exception as e:
        error_migracion_planes(e)


@router.put("/admin/planes/{codigo}")
def admin_actualizar_plan(codigo: str, datos: PlanRequest, request: Request):
    obtener_superadmin(request)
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

    supabase.table("planes").update({
        "nombre": datos.nombre.strip(),
        "precio_mensual": round(datos.precio_mensual, 2),
        "precio_trimestral": round(datos.precio_trimestral, 2),
        "precio_anual": round(datos.precio_anual, 2),
    }).eq("codigo", codigo).execute()

    antes = set(actual["modulos"])
    if nuevos != antes:
        supabase.table("plan_modulos").delete().eq("plan_codigo", codigo).execute()
        if nuevos:
            supabase.table("plan_modulos").insert([{"plan_codigo": codigo, "modulo": m} for m in sorted(nuevos)]).execute()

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
        registrar_historial_modulos(request, [{"plan_codigo": codigo, "accion": "plan_editado", "detalle": "; ".join(detalle)}])

    invalidar_cache_modulos()   # afecta a todos los talleres de ese plan
    return {"status": "éxito", "planes": leer_planes()}


@router.get("/admin/talleres/{taller_id}/modulos")
def admin_modulos_taller(taller_id: str, request: Request):
    obtener_superadmin(request)
    try:
        return estado_modulos_taller(taller_id)
    except HTTPException:
        raise
    except Exception as e:
        error_migracion_planes(e)


@router.put("/admin/talleres/{taller_id}/modulos")
def admin_guardar_modulos_taller(taller_id: str, datos: ModulosTallerRequest, request: Request):
    obtener_superadmin(request)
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
        supabase.table("talleres").update({"plan_codigo": plan_nuevo}).eq("id", taller_id).execute()
        historial.append({"taller_id": taller_id, "accion": "cambio_plan",
                          "detalle": f"{planes[actual['taller']['plan_codigo']]['nombre'] if actual['taller']['plan_codigo'] in planes else actual['taller']['plan_codigo']} -> {planes[plan_nuevo]['nombre']}"})
    for k, f in nuevas.items():
        previa = excepciones.get(k)
        if f is None:
            if previa:
                supabase.table("taller_modulos").delete().eq("taller_id", taller_id).eq("modulo", k).execute()
                historial.append({"taller_id": taller_id, "modulo": k, "accion": "segun_plan",
                                  "detalle": "Se quitó la excepción: manda el plan"})
            continue
        if previa and (previa["estado"] == "activado") == f["habilitado"] and previa["hasta"] == f["hasta"] \
                and (previa["nota"] or None) == f["nota"]:
            continue   # sin cambios
        supabase.table("taller_modulos").delete().eq("taller_id", taller_id).eq("modulo", k).execute()
        supabase.table("taller_modulos").insert(f).execute()
        partes = [f"hasta {f['hasta']}" if f["hasta"] else "sin fecha de fin"]
        if f["nota"]:
            partes.append(f["nota"])
        historial.append({"taller_id": taller_id, "modulo": k,
                          "accion": "activado" if f["habilitado"] else "desactivado", "detalle": "; ".join(partes)})
    registrar_historial_modulos(request, historial)
    invalidar_cache_modulos(taller_id)
    return {"status": "éxito", "cambios": len(historial), **estado_modulos_taller(taller_id)}


@router.post("/admin/talleres/{taller_id}/pagos")
def registrar_pago_taller(taller_id: str, datos: PagoRequest, request: Request):
    """Registra un cobro y renueva el taller: queda activo hasta 'cubre_hasta'."""
    obtener_superadmin(request)
    filas = supabase.table("talleres").select("*").eq("id", taller_id).execute().data
    if not filas:
        raise HTTPException(status_code=404, detail="Ese taller no existe")
    taller = filas[0]

    hoy = datetime.now(ZONA_ECUADOR).date()
    fecha_pago = datos.fecha_pago or hoy
    if fecha_pago > hoy:
        raise HTTPException(status_code=400, detail="La fecha del pago no puede ser futura")

    # Si no se indica hasta cuándo cubre: desde el vencimiento actual (si aún no
    # venció) o desde hoy, más los meses del periodo pagado.
    if datos.cubre_hasta:
        cubre_hasta = datos.cubre_hasta
    else:
        vence = taller.get("fecha_vencimiento")
        base = date.fromisoformat(str(vence)[:10]) if vence else hoy
        cubre_hasta = sumar_meses(max(base, hoy), MESES_POR_PERIODO[datos.periodo])

    pago = {
        "taller_id": taller_id, "monto": round(datos.monto, 2), "fecha_pago": fecha_pago.isoformat(),
        "plan_codigo": taller.get("plan_codigo"), "periodo": datos.periodo, "metodo": datos.metodo,
        "nota": datos.nota.strip(), "cubre_hasta": cubre_hasta.isoformat(),
        "admin_email": getattr(request.state, "admin_email", None),
    }
    try:
        guardado = supabase.table("pagos").insert(pago).execute().data
    except Exception as e:
        if falta_tabla_pagos(e):
            raise HTTPException(status_code=500, detail=f"Falta ejecutar en Supabase la migración {MIGRACION_PAGOS}.")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar el pago: {e}")

    # Renovación: activo hasta la nueva fecha y con el periodo que pagó
    cambios = {"estado_pago": "activo", "fecha_vencimiento": cubre_hasta.isoformat(), "plan": datos.periodo}
    try:
        supabase.table("talleres").update({**cambios, "periodo_facturacion": datos.periodo}).eq("id", taller_id).execute()
    except Exception as e:
        if not es_error_migracion_planes(e):
            raise
        supabase.table("talleres").update(cambios).eq("id", taller_id).execute()

    return {"status": "éxito", "pago": guardado[0] if guardado else pago,
            "mensaje": f"Pago de ${datos.monto:,.2f} registrado. {taller.get('nombre')} queda activo hasta el {cubre_hasta.isoformat()}."}


@router.get("/admin/talleres/{taller_id}/pagos")
def listar_pagos_taller(taller_id: str, request: Request):
    """Historial de pagos de un taller (el más reciente primero)."""
    obtener_superadmin(request)
    try:
        pagos = supabase.table("pagos").select("*").eq("taller_id", taller_id) \
            .order("fecha_pago", desc=True).order("id", desc=True).execute().data or []
    except Exception as e:
        if falta_tabla_pagos(e):
            return {"pagos": [], "total": 0, "falta_migracion": MIGRACION_PAGOS}
        raise HTTPException(status_code=500, detail=str(e))
    return {"pagos": pagos, "total": round(sum(float(p["monto"]) for p in pagos), 2)}


@router.get("/admin/resumen")
def resumen_admin(request: Request, meses: int = 6):
    """Todo lo que muestra el Resumen del panel admin en una sola respuesta.
    meses = 6 o 12 (0 = desde el primer pago)."""
    obtener_superadmin(request)
    hoy = datetime.now(ZONA_ECUADOR).date()
    talleres = supabase.table("talleres").select("*").execute().data or []
    try:
        planes = {p["codigo"]: p for p in leer_planes()}
    except Exception:
        planes = {}
    nombre_plan = lambda c: (planes.get(c) or {}).get("nombre") or (c or "Sin plan")

    # ---- Pagos ----
    pagos, falta_migracion = [], None
    try:
        pagos = _paginar(lambda: supabase.table("pagos").select("taller_id, monto, fecha_pago, plan_codigo").order("id"))
    except Exception as e:
        if not falta_tabla_pagos(e):
            raise HTTPException(status_code=500, detail=str(e))
        falta_migracion = MIGRACION_PAGOS

    # Meses a mostrar (del más antiguo al actual)
    if meses <= 0:
        primero = min((date.fromisoformat(p["fecha_pago"][:10]) for p in pagos), default=hoy)
        n_meses = max(1, (hoy.year - primero.year) * 12 + hoy.month - primero.month + 1)
    else:
        n_meses = min(max(meses, 1), 36)
    inicio_mes_actual = hoy.replace(day=1)
    lista_meses = [sumar_meses(inicio_mes_actual, -i) for i in range(n_meses - 1, -1, -1)]
    clave = lambda d: f"{d.year}-{d.month:02d}"

    por_mes = {clave(m): {"mes": clave(m), "etiqueta": MESES_CORTOS[m.month - 1], "anio": m.year,
                          "total": 0.0, "por_plan": {}} for m in lista_meses}
    # Periodo anterior del mismo largo (para comparar)
    inicio_periodo = lista_meses[0]
    inicio_anterior = sumar_meses(inicio_periodo, -n_meses)
    total_anterior = 0.0
    pagado_por_taller: dict[str, dict] = {}
    for p in pagos:
        f = date.fromisoformat(str(p["fecha_pago"])[:10])
        monto = float(p["monto"] or 0)
        t = pagado_por_taller.setdefault(str(p["taller_id"]), {"total": 0.0, "n": 0, "ultimo": None})
        t["total"] += monto
        t["n"] += 1
        t["ultimo"] = max(t["ultimo"] or f, f)
        k = clave(f)
        if k in por_mes:
            fila = por_mes[k]
            fila["total"] += monto
            codigo = p.get("plan_codigo") or "sin_plan"
            fila["por_plan"][codigo] = round(fila["por_plan"].get(codigo, 0) + monto, 2)
        elif inicio_anterior <= f < inicio_periodo:
            total_anterior += monto
    serie = [{**v, "total": round(v["total"], 2)} for v in por_mes.values()]
    total_periodo = round(sum(v["total"] for v in serie), 2)

    # ---- MRR esperado y próximos cobros ----
    mrr, mrr_por_plan = 0.0, {}
    proximos, por_cobrar_mes = [], 0.0
    fin_mes = sumar_meses(inicio_mes_actual, 1)
    for t in talleres:
        if t.get("estado_pago") != "activo":
            continue
        precio, periodo, codigo = precio_esperado(t, planes)
        mensual = precio / MESES_POR_PERIODO[periodo]
        mrr += mensual
        fila = mrr_por_plan.setdefault(codigo, {"codigo": codigo, "nombre": nombre_plan(codigo), "mrr": 0.0, "talleres": 0})
        fila["mrr"] += mensual
        fila["talleres"] += 1
        vence = t.get("fecha_vencimiento")
        if vence:
            fv = date.fromisoformat(str(vence)[:10])
            proximos.append({"taller_id": t["id"], "nombre": t.get("nombre"), "vence": fv.isoformat(),
                             "dias": (fv - hoy).days, "monto": round(precio, 2), "periodo": periodo,
                             "plan": nombre_plan(codigo)})
            if fv < fin_mes:
                por_cobrar_mes += precio
    proximos.sort(key=lambda x: x["vence"])

    # ---- Uso de las últimas 8 semanas por taller (órdenes registradas) ----
    desde = hoy - timedelta(days=7 * SEMANAS_USO - 1)
    desde_utc = limites_dia_ecuador(desde.isoformat())[0]
    uso: dict[str, list[int]] = {str(t["id"]): [0] * SEMANAS_USO for t in talleres}
    ultima: dict[str, str] = {}
    for r in _paginar(lambda: supabase.table("reparaciones").select("taller_id, fecha_hora").gte("fecha_hora", desde_utc).order("id")):
        f = fecha_ecuador(r.get("fecha_hora"))
        tid = str(r.get("taller_id"))
        if not f or tid not in uso:
            continue
        semana = (f - desde).days // 7
        if 0 <= semana < SEMANAS_USO:
            uso[tid][semana] += 1
        if str(r["fecha_hora"]) > ultima.get(tid, ""):
            ultima[tid] = str(r["fecha_hora"])

    filas_talleres = []
    for t in sorted(talleres, key=lambda x: (x.get("nombre") or "").lower()):
        tid = str(t["id"])
        precio, periodo, codigo = precio_esperado(t, planes)
        pagado = pagado_por_taller.get(tid, {"total": 0.0, "n": 0, "ultimo": None})
        filas_talleres.append({
            "id": t["id"], "nombre": t.get("nombre"), "email": t.get("email"),
            "estado_pago": t.get("estado_pago"), "plan_codigo": codigo, "plan": nombre_plan(codigo),
            "periodo": periodo, "precio": round(precio, 2), "vence": str(t.get("fecha_vencimiento") or "")[:10] or None,
            "pagado_total": round(pagado["total"], 2), "n_pagos": pagado["n"],
            "ultimo_pago": pagado["ultimo"].isoformat() if pagado["ultimo"] else None,
            "uso_semanal": uso[tid], "ultima_actividad": ultima.get(tid),
            "salud": salud_taller(uso[tid]) if t.get("estado_pago") == "activo" else "suspendido",
        })

    return {
        "hoy": hoy.isoformat(),
        "falta_migracion": falta_migracion,
        "ingresos": {
            "meses": serie, "total": total_periodo, "total_anterior": round(total_anterior, 2),
            "cobrado_mes_actual": serie[-1]["total"] if serie else 0,
            "mrr": round(mrr, 2), "por_cobrar_mes": round(por_cobrar_mes, 2),
        },
        "planes": [{**v, "mrr": round(v["mrr"], 2)} for v in sorted(mrr_por_plan.values(), key=lambda x: -x["mrr"])],
        "nombres_planes": {c: p.get("nombre") for c, p in planes.items()},
        "proximos_cobros": proximos[:8],
        "talleres": filas_talleres,
    }


@router.get("/admin/cola")
def obtener_cola_ia(request: Request, limite: int = 50, filtro: str = "todos"):
    """Últimos mensajes de la cola de Geor IA. filtro: todos | errores | bloqueados | pendientes.
    Devuelve también cuántos hay de cada grupo en toda la cola (para los filtros del panel)."""
    obtener_superadmin(request)
    limite = min(max(limite, 1), 200)
    try:
        consulta = supabase.table("cola_mensajes").select("id, texto, estado, fecha_hora, taller_id, talleres(nombre)")
        if filtro in FILTROS_COLA:
            consulta = FILTROS_COLA[filtro](consulta)
        res = consulta.order("id", desc=True).limit(limite).execute()

        conteos = {}
        for clave, aplicar in FILTROS_COLA.items():
            try:
                conteos[clave] = aplicar(supabase.table("cola_mensajes").select("id", count="exact")).limit(1).execute().count or 0
            except Exception:
                conteos[clave] = None   # el filtro sigue funcionando aunque falle el conteo
        return {"mensajes": res.data, "conteos": conteos, "filtro": filtro if filtro in FILTROS_COLA else "todos"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al leer la cola: {str(e)}")

@router.post("/admin/cola/{mensaje_id}/reprocesar")
def reprocesar_mensaje(mensaje_id: str, background_tasks: BackgroundTasks, request: Request):
    obtener_superadmin(request)
    fila = supabase.table("cola_mensajes").select("id, estado").eq("id", mensaje_id).limit(1).execute().data
    if not fila:
        raise HTTPException(status_code=404, detail="Ese mensaje ya no existe en la cola")
    estado = fila[0].get("estado") or ""
    if estado in ESTADOS_NO_REPROCESABLES:
        raise HTTPException(status_code=409, detail=f"Este mensaje está \"{estado}\": no se reprocesa para no duplicar el registro.")
    try:
        # 1. Regresamos el estado a "Pendiente"
        supabase.table("cola_mensajes").update({"estado": "Pendiente"}).eq("id", mensaje_id).execute()

        # 2. ¡Despertamos al trabajador silencioso inmediatamente!
        background_tasks.add_task(trabajador_silencioso)

        return {"status": "éxito", "mensaje": "Mensaje enviado a reprocesamiento"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
