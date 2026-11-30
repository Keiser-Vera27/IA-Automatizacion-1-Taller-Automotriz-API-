"""
Panel de administración global: métricas de todos los talleres, ficha 360
de un taller y resumen de ingresos de la plataforma.
"""

from datetime import date, datetime, timedelta

from fastapi import HTTPException

from backend.core.tiempo import fecha_ecuador, limites_dia_ecuador, ZONA_ECUADOR
from backend.repositorios import (
    cola_mensajes as repo_cola,
    pagos as repo_pagos,
    reparaciones as repo_reparaciones,
    talleres as repo_talleres,
)
from backend.servicios.estadisticas import MESES_CORTOS
from backend.servicios.modulos import (
    leer_planes,
    MESES_POR_PERIODO,
    MODULOS,
    modulos_activos,
    PERIODOS_FACTURACION,
)
from backend.servicios.pagos import (
    falta_tabla_pagos,
    MIGRACION_PAGOS,
    precio_esperado,
    salud_taller,
    SEMANAS_USO,
    sumar_meses,
)


def metricas_globales():
    """Métricas de todos los talleres: activos, MRR, uso de IA hoy y alertas."""
    try:
        # 1. Consultar talleres
        talleres = repo_talleres.listar()
        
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
        cola_hoy = repo_cola.del_dia(hoy_inicio, hoy_fin)
        ai_today = len(cola_hoy)
        errors = sum(1 for msj in cola_hoy if str(msj.get("estado")).startswith("Error"))

        # =========================================================
        # 4. LÓGICA DE ALERTAS PREVENTIVAS
        # =========================================================
        hoy_obj = datetime.now(ZONA_ECUADOR).date()
        limite_inactividad_obj = hoy_obj - timedelta(days=3) # 3 días sin uso = Riesgo
        limite_inactividad_str = limite_inactividad_obj.strftime("%Y-%m-%d 00:00:00")

        # Buscar talleres con actividad reciente
        reparaciones_recientes = repo_reparaciones.talleres_con_ingresos_desde(limite_inactividad_str)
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


def ficha_360(taller_id: str):
    """Ficha completa de un taller para el panel: datos, actividad y uso de IA."""
    try:
        # 1. Info básica
        taller_res = repo_talleres.obtener(taller_id)
        if not taller_res:
            raise HTTPException(status_code=404, detail="Taller no encontrado")
        taller = taller_res[0]
        
        # 2. Métricas de uso cruzando la tabla 'reparaciones'
        reparaciones = repo_reparaciones.del_taller_para_panel(taller_id)
        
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
        mensajes_hoy = repo_cola.del_taller_en_rango(taller_id, hoy_inicio, hoy_fin)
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


def resumen_de_ingresos(meses: int):
    """Resumen del panel: ingresos por mes, MRR por plan, próximos cobros y talleres."""
    hoy = datetime.now(ZONA_ECUADOR).date()
    talleres = repo_talleres.listar() or []
    try:
        planes = {p["codigo"]: p for p in leer_planes()}
    except Exception:
        planes = {}
    nombre_plan = lambda c: (planes.get(c) or {}).get("nombre") or (c or "Sin plan")

    pagos, falta_migracion = _leer_pagos()
    lista_meses = _meses_a_mostrar(meses, pagos, hoy)
    serie, total_anterior, pagado_por_taller = _ingresos_por_mes(pagos, lista_meses)
    total_periodo = round(sum(v["total"] for v in serie), 2)
    mrr, mrr_por_plan, proximos, por_cobrar_mes = _mrr_y_proximos_cobros(talleres, planes, hoy, nombre_plan)
    uso, ultima = _uso_semanal(talleres, hoy)
    filas_talleres = _filas_de_talleres(talleres, planes, nombre_plan, pagado_por_taller, uso, ultima)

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


def _leer_pagos():
    """(pagos, aviso de migración pendiente o None)."""
    try:
        return repo_pagos.todos_resumidos(), None
    except Exception as e:
        if not falta_tabla_pagos(e):
            raise HTTPException(status_code=500, detail=str(e))
        return [], MIGRACION_PAGOS


def _meses_a_mostrar(meses: int, pagos: list[dict], hoy: date) -> list[date]:
    """Primer día de cada mes del periodo, del más antiguo al actual (0 = desde el primer pago)."""
    if meses <= 0:
        primero = min((date.fromisoformat(p["fecha_pago"][:10]) for p in pagos), default=hoy)
        n_meses = max(1, (hoy.year - primero.year) * 12 + hoy.month - primero.month + 1)
    else:
        n_meses = min(max(meses, 1), 36)
    inicio_mes_actual = hoy.replace(day=1)
    return [sumar_meses(inicio_mes_actual, -i) for i in range(n_meses - 1, -1, -1)]


def _clave_mes(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def _ingresos_por_mes(pagos: list[dict], lista_meses: list[date]):
    """Serie de ingresos por mes y plan, total del periodo anterior (mismo
    largo, para comparar) y lo pagado por cada taller."""
    por_mes = {_clave_mes(m): {"mes": _clave_mes(m), "etiqueta": MESES_CORTOS[m.month - 1], "anio": m.year,
                               "total": 0.0, "por_plan": {}} for m in lista_meses}
    inicio_periodo = lista_meses[0]
    inicio_anterior = sumar_meses(inicio_periodo, -len(lista_meses))
    total_anterior = 0.0
    pagado_por_taller: dict[str, dict] = {}
    for p in pagos:
        f = date.fromisoformat(str(p["fecha_pago"])[:10])
        monto = float(p["monto"] or 0)
        t = pagado_por_taller.setdefault(str(p["taller_id"]), {"total": 0.0, "n": 0, "ultimo": None})
        t["total"] += monto
        t["n"] += 1
        t["ultimo"] = max(t["ultimo"] or f, f)
        k = _clave_mes(f)
        if k in por_mes:
            fila = por_mes[k]
            fila["total"] += monto
            codigo = p.get("plan_codigo") or "sin_plan"
            fila["por_plan"][codigo] = round(fila["por_plan"].get(codigo, 0) + monto, 2)
        elif inicio_anterior <= f < inicio_periodo:
            total_anterior += monto
    serie = [{**v, "total": round(v["total"], 2)} for v in por_mes.values()]
    return serie, total_anterior, pagado_por_taller


def _mrr_y_proximos_cobros(talleres: list[dict], planes: dict, hoy: date, nombre_plan):
    """MRR esperado (total y por plan), próximos cobros y lo que vence este mes."""
    mrr, mrr_por_plan = 0.0, {}
    proximos, por_cobrar_mes = [], 0.0
    fin_mes = sumar_meses(hoy.replace(day=1), 1)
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
    return mrr, mrr_por_plan, proximos, por_cobrar_mes


def _uso_semanal(talleres: list[dict], hoy: date):
    """Órdenes registradas por semana (últimas SEMANAS_USO) y última actividad de cada taller."""
    desde = hoy - timedelta(days=7 * SEMANAS_USO - 1)
    desde_utc = limites_dia_ecuador(desde.isoformat())[0]
    uso: dict[str, list[int]] = {str(t["id"]): [0] * SEMANAS_USO for t in talleres}
    ultima: dict[str, str] = {}
    for r in repo_reparaciones.ingresos_de_todos_desde(desde_utc):
        f = fecha_ecuador(r.get("fecha_hora"))
        tid = str(r.get("taller_id"))
        if not f or tid not in uso:
            continue
        semana = (f - desde).days // 7
        if 0 <= semana < SEMANAS_USO:
            uso[tid][semana] += 1
        if str(r["fecha_hora"]) > ultima.get(tid, ""):
            ultima[tid] = str(r["fecha_hora"])
    return uso, ultima


def _filas_de_talleres(talleres, planes, nombre_plan, pagado_por_taller, uso, ultima) -> list[dict]:
    """Una fila por taller (orden alfabético) con plan, pagos, uso y salud."""
    filas = []
    for t in sorted(talleres, key=lambda x: (x.get("nombre") or "").lower()):
        tid = str(t["id"])
        precio, periodo, codigo = precio_esperado(t, planes)
        pagado = pagado_por_taller.get(tid, {"total": 0.0, "n": 0, "ultimo": None})
        filas.append({
            "id": t["id"], "nombre": t.get("nombre"), "email": t.get("email"),
            "estado_pago": t.get("estado_pago"), "plan_codigo": codigo, "plan": nombre_plan(codigo),
            "periodo": periodo, "precio": round(precio, 2), "vence": str(t.get("fecha_vencimiento") or "")[:10] or None,
            "pagado_total": round(pagado["total"], 2), "n_pagos": pagado["n"],
            "ultimo_pago": pagado["ultimo"].isoformat() if pagado["ultimo"] else None,
            "uso_semanal": uso[tid], "ultima_actividad": ultima.get(tid),
            "salud": salud_taller(uso[tid]) if t.get("estado_pago") == "activo" else "suspendido",
        })
    return filas
