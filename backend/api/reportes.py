"""
Rutas de reportes: cuadre del día, órdenes cerradas, ranking, liquidación
y garantías.
"""

from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Request
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import normalizar_metodo_pago, normalizar_nombre_tecnico
from backend.core.seguridad import obtener_cliente_seguro
from backend.core.tiempo import ZONA_ECUADOR, hora_ecuador, limites_dia_ecuador, validar_fecha_iso
from backend.servicios.caja import ordenes_cerradas_del_dia
from backend.servicios.garantias import CAUSAS_GARANTIA
from backend.servicios.modulos import exigir_modulo
from backend.servicios.ordenes import ESTADO_CERRADO_SIN_COBRO
from backend.servicios.tecnicos import canonizar_tecnico

router = APIRouter()

@router.get("/reporte-dia")
def reporte_del_dia(request: Request, fecha: str | None = None):
    """
    Cuadre de caja del día (día calendario de Ecuador; 'fecha' opcional YYYY-MM-DD).
    Incluye todo lo necesario para cerrar caja:
      - Totales: ingresos, egresos, neto, mano de obra vs repuestos.
      - Ingresos por método de pago (efectivo / transferencia por banco / tarjeta).
      - Efectivo esperado en caja (efectivo cobrado - egresos).
      - Detalle de órdenes cerradas (hora, placa, cliente, trabajo, técnico, pago).
      - Egresos con detalle y total por responsable.
      - Rendimiento y comisiones por técnico.
      - Movimiento de vehículos del día y alertas de datos incompletos.
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    inicio_utc, fin_utc = limites_dia_ecuador(fecha)

    ordenes_cerradas = (
        # Cliente admin: el JOIN a reparacion_detalles no tiene política RLS de
        # SELECT. Sigue aislado por .eq("taller_id", ...).
        supabase.table("reparaciones")
        .select("vehiculo, cliente, modelo, oficial, trabajo_realizado, cobro, metodo_pago, banco, "
                "fecha_hora, fecha_salida, reparacion_detalles(cantidad, precio_unitario)")
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio_utc)
        .lte("fecha_salida", fin_utc)
        .order("fecha_salida")   # cronológico: de la mañana a la noche
        .execute()
    ).data or []

    egresos = (
        cliente_seguro.table("gastos")
        .select("monto, motivo, vehiculo, responsable, fecha_hora")
        .eq("taller_id", taller_id)
        .gte("fecha_hora", inicio_utc)
        .lte("fecha_hora", fin_utc)
        .order("fecha_hora")
        .execute()
    ).data or []

    # Movimiento de vehículos: cuántos ingresaron hoy y cuántos siguen en el taller
    ingresados_hoy = (
        supabase.table("reparaciones").select("id", count="exact")
        .eq("taller_id", taller_id).gte("fecha_hora", inicio_utc).lte("fecha_hora", fin_utc)
        .limit(1).execute()
    ).count or 0
    hoy_iso = datetime.now(ZONA_ECUADOR).date().isoformat()
    if not fecha or fecha >= hoy_iso:
        pendientes_taller = (
            supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Pendiente")
            .limit(1).execute()
        ).count or 0
    else:
        # Cuadre de un día pasado: vehículos que seguían en el taller al final de
        # ESE día (ingresaron hasta esa noche y no habían salido), no los de hoy.
        siguen_pendientes = (
            supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Pendiente")
            .lte("fecha_hora", fin_utc).limit(1).execute()
        ).count or 0
        salieron_despues = (
            supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).neq("estado", "Pendiente")
            .lte("fecha_hora", fin_utc).gt("fecha_salida", fin_utc).limit(1).execute()
        ).count or 0
        pendientes_taller = siguen_pendientes + salieron_despues

    # Vehículos cerrados SIN COBRO hoy (garantías, sin presupuesto, etc.).
    # No suman a ingresos ni comisiones, pero se muestran para el control.
    try:
        cerrados_sin_cobro = (
            supabase.table("reparaciones")
            .select("vehiculo, cliente, modelo, oficial, fecha_salida, motivo_cierre, detalle_cierre")
            .eq("taller_id", taller_id).eq("estado", ESTADO_CERRADO_SIN_COBRO)
            .gte("fecha_salida", inicio_utc).lte("fecha_salida", fin_utc)
            .order("fecha_salida")
            .execute()
        ).data or []
    except Exception:
        cerrados_sin_cobro = []   # migración aún no ejecutada

    # Porcentajes de comisión (cliente admin: tecnicos no tiene política RLS de SELECT)
    tecnicos_bd = supabase.table("tecnicos").select("nombre, porcentaje_comision").eq("taller_id", taller_id).execute().data
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}

    # ---------------- Ingresos: por orden, por método de pago y por técnico ----------------
    total_ingresos = total_repuestos = 0.0
    por_metodo: dict[str, dict] = {}
    rendimiento: dict[str, dict] = {}
    alertas: list[str] = []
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

        # Alertas: datos que impiden un cuadre correcto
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

    # ---------------- Egresos: detalle y total por responsable ----------------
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

    # Efectivo esperado en caja: los egresos del taller se pagan de caja (efectivo)
    efectivo_cobrado = por_metodo.get("Efectivo", {}).get("total", 0.0)
    efectivo_en_caja = efectivo_cobrado - total_egresos

    ranking_tecnicos = [
        {
            "tecnico": nombre,
            "trabajos": d["trabajos"],
            "total_generado": round(d["total_generado"], 2),
            "mano_de_obra": round(d["mano_de_obra"], 2),
            "comision_a_pagar": round(d["comision_a_pagar"], 2),
        }
        for nombre, d in sorted(rendimiento.items(), key=lambda item: item[1]["total_generado"], reverse=True)
    ]

    return {
        "fecha": fecha or datetime.now(ZONA_ECUADOR).strftime("%Y-%m-%d"),
        # Totales
        "total_ingresos": round(total_ingresos, 2),
        "total_egresos": round(total_egresos, 2),
        "neto": round(total_ingresos - total_egresos, 2),
        "total_mano_obra": round(total_ingresos - total_repuestos, 2),
        "total_repuestos": round(total_repuestos, 2),
        "efectivo_cobrado": round(efectivo_cobrado, 2),
        "efectivo_en_caja": round(efectivo_en_caja, 2),
        "total_comisiones": round(sum(t["comision_a_pagar"] for t in ranking_tecnicos), 2),
        # Desgloses
        "ingresos_por_metodo": ingresos_por_metodo,
        "ordenes_cerradas": detalle_ordenes,
        "egresos": detalle_egresos,
        "egresos_por_responsable": egresos_por_responsable,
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


@router.get("/ordenes-cerradas")
def ordenes_cerradas(request: Request, fecha: str):
    """Mismo resultado que el pedido por chat, para consultarlo directo por fecha."""
    _, taller_id = obtener_cliente_seguro(request)
    fecha_ok = validar_fecha_iso(fecha)
    if not fecha_ok:
        raise HTTPException(status_code=400, detail="Fecha inválida. Usa el formato AAAA-MM-DD.")
    if fecha_ok > datetime.now(ZONA_ECUADOR).date().isoformat():
        raise HTTPException(status_code=400, detail=f"La fecha {fecha_ok} todavía no ha llegado.")
    return ordenes_cerradas_del_dia(taller_id, fecha_ok)

# ==============================================================================
# RANKING ANUAL Y LEADERBOARD DE TÉCNICOS
# ==============================================================================

@router.get("/ranking-anual")
def ranking_anual(request: Request, anio: int | None = None):
    """
    Devuelve el acumulado histórico de todo el año (restando repuestos) 
    para mostrar un dashboard de posiciones en vivo ordenado del que más genera.
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "tecnicos")
    
    if not anio:
        anio = datetime.now(ZONA_ECUADOR).year

    inicio_ano = f"{anio}-01-01 00:00:00"
    fin_ano = f"{anio}-12-31 23:59:59"

    # Consultamos las órdenes terminadas del año trayendo los repuestos
    # (cliente admin: reparacion_detalles no tiene política RLS de SELECT)
    ordenes = (
        supabase.table("reparaciones")
        .select("oficial, cobro, reparacion_detalles(cantidad, precio_unitario)")
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio_ano)
        .lte("fecha_salida", fin_ano)
        .execute()
    ).data

    tecnicos_bd = supabase.table("tecnicos").select("nombre, porcentaje_comision").eq("taller_id", taller_id).execute().data  # cliente admin: la tabla tecnicos no tiene politica RLS de SELECT
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}

    # SOLO técnicos registrados. Los nombres se cruzan normalizados ("jordy" =
    # "Jordy") y se muestran con el nombre oficial. Los registrados sin trabajos
    # aparecen con 0. Lo que no tiene técnico válido no entra al ranking.
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    acumulado: dict[str, dict] = {
        nombre: {"trabajos": 0, "total_generado": 0.0, "mano_de_obra_total": 0.0, "comision_acumulada": 0.0}
        for nombre in nombres_oficiales.values()
    }
    excluidos = {"trabajos": 0, "monto": 0.0}
    for o in ordenes:
        cobro = o.get("cobro", 0) or 0
        tecnico = canonizar_tecnico(o.get("oficial"), nombres_oficiales)
        if not tecnico:
            excluidos["trabajos"] += 1
            excluidos["monto"] += cobro
            continue
        reg = acumulado[tecnico]
        detalles = o.get("reparacion_detalles", [])
        total_repuestos = sum((r.get("cantidad", 0) * r.get("precio_unitario", 0)) for r in detalles)

        # Restamos los repuestos para calcular la mano de obra real
        mano_de_obra = max(0.0, cobro - total_repuestos)

        reg["trabajos"] += 1
        reg["total_generado"] += cobro
        reg["mano_de_obra_total"] += mano_de_obra

        porcentaje = mapa_comisiones.get(normalizar_nombre_tecnico(tecnico), 0)
        reg["comision_acumulada"] += mano_de_obra * (porcentaje / 100.0)

    ranking = [
        {
            "posicion": i + 1,
            "tecnico": nombre,
            "trabajos_totales": datos["trabajos"],
            "facturacion_anual": round(datos["total_generado"], 2),
            "mano_de_obra_acumulada": round(datos["mano_de_obra_total"], 2),
            "comision_acumulada": round(datos["comision_acumulada"], 2)
        }
        for i, (nombre, datos) in enumerate(sorted(
            acumulado.items(), key=lambda x: (x[1]["mano_de_obra_total"], x[1]["trabajos"]), reverse=True
        ))
    ]

    return {
        "anio": anio,
        "leaderboard": ranking,
        # Informativo: trabajos del año sin técnico registrado (no cuentan en el ranking)
        "excluidos": {"trabajos": excluidos["trabajos"], "monto": round(excluidos["monto"], 2)}
    }

# ==============================================================================
# REPORTE DE LIQUIDACIÓN / QUINCENA POR RANGO DE FECHAS PERSONALIZADO
# ==============================================================================

@router.get("/reporte-liquidacion")
def reporte_liquidacion(request: Request, fecha_inicio: str, fecha_fin: str):
    """
    Calcula el consolidado de trabajos, mano de obra y comisiones por técnico 
    en un rango de fechas totalmente personalizado (ej. cortes quincenales por feriados).
    Formato esperado de fechas: YYYY-MM-DD
    """
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "tecnicos")

    # Usar los límites del día en Ecuador para asegurar precisión exacta de horario
    inicio_utc, _ = limites_dia_ecuador(fecha_inicio)
    _, fin_utc = limites_dia_ecuador(fecha_fin)

    # Consultar las órdenes terminadas dentro del rango de corte seleccionado
    # (cliente admin: reparacion_detalles no tiene política RLS de SELECT)
    ordenes = (
        supabase.table("reparaciones")
        .select("vehiculo, cliente, modelo, oficial, trabajo_realizado, cobro, fecha_salida, reparacion_detalles(cantidad, precio_unitario)")
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio_utc)
        .lte("fecha_salida", fin_utc)
        .execute()
    ).data

    # Descargar los porcentajes actuales de comisión de los técnicos
    tecnicos_bd = supabase.table("tecnicos").select("nombre, porcentaje_comision").eq("taller_id", taller_id).execute().data  # cliente admin: la tabla tecnicos no tiene politica RLS de SELECT
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}

    # SOLO técnicos registrados (con su nombre oficial); los demás no se liquidan
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    liquidacion: dict[str, dict] = {
        nombre: {"trabajos": 0, "total_generado": 0.0, "mano_de_obra_total": 0.0, "comision_total": 0.0}
        for nombre in nombres_oficiales.values()
    }
    for o in ordenes:
        tecnico = canonizar_tecnico(o.get("oficial"), nombres_oficiales)
        if not tecnico:
            continue
        reg = liquidacion[tecnico]

        cobro = o.get("cobro", 0) or 0
        detalles = o.get("reparacion_detalles", [])
        total_repuestos = sum((r.get("cantidad", 0) * r.get("precio_unitario", 0)) for r in detalles)
        
        # Restamos los repuestos para calcular la mano de obra real del periodo
        mano_de_obra = max(0.0, cobro - total_repuestos)

        reg["trabajos"] += 1
        reg["total_generado"] += cobro
        reg["mano_de_obra_total"] += mano_de_obra
        
        porcentaje = mapa_comisiones.get(normalizar_nombre_tecnico(tecnico), 0)
        reg["comision_total"] += mano_de_obra * (porcentaje / 100.0)

    resultado = [
        {
            "tecnico": nombre,
            "trabajos_realizados": datos["trabajos"],
            "facturacion_total": round(datos["total_generado"], 2),
            "mano_de_obra_acumulada": round(datos["mano_de_obra_total"], 2),
            "comision_a_pagar": round(datos["comision_total"], 2)
        }
        for nombre, datos in sorted(liquidacion.items(), key=lambda x: x[1]["comision_total"], reverse=True)
    ]

    return {
        "periodo": f"Desde {fecha_inicio} hasta {fecha_fin}",
        "liquidacion_tecnicos": resultado
    }


@router.get("/reporte-garantias")
def reporte_garantias(request: Request, desde: str | None = None, hasta: str | None = None):
    """Control de garantías del taller en un período (por defecto, últimos 90 días):
    garantías entregadas, reclamos, tasa de retorno y costo, por técnico, por
    servicio, por causa y por repuesto; más los reclamos a proveedores."""
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "control_garantias")
    hoy = datetime.now(ZONA_ECUADOR).date()
    try:
        desde_d = datetime.strptime(desde, "%Y-%m-%d").date() if desde else hoy - timedelta(days=90)
        hasta_d = datetime.strptime(hasta, "%Y-%m-%d").date() if hasta else hoy
    except ValueError:
        raise HTTPException(status_code=400, detail="Fechas inválidas (formato AAAA-MM-DD).")
    if desde_d > hasta_d:
        raise HTTPException(status_code=400, detail="La fecha 'desde' no puede ser mayor que 'hasta'.")
    inicio_utc, _ = limites_dia_ecuador(desde_d.isoformat())
    _, fin_utc = limites_dia_ecuador(hasta_d.isoformat())

    tecnicos_bd = supabase.table("tecnicos").select("nombre").eq("taller_id", taller_id).execute().data or []
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    tecnico_de = lambda o: canonizar_tecnico(o.get("oficial"), nombres_oficiales) or "Sin técnico registrado"

    try:
        # Garantías ENTREGADAS en el período (trabajos terminados con garantía)
        entregadas = (supabase.table("reparaciones")
                      .select("id, oficial, trabajo_realizado, garantia_servicio")
                      .eq("taller_id", taller_id).eq("estado", "Terminado").gt("garantia_dias", 0)
                      .gte("fecha_salida", inicio_utc).lte("fecha_salida", fin_utc)
                      .execute()).data or []
        # RECLAMOS atendidos en el período
        reclamos = (supabase.table("reparaciones")
                    .select("id, vehiculo, cliente, fecha_salida, detalle_cierre, garantia_orden_origen, garantia_causa, "
                            "garantia_costo, reclamo_proveedor_estado, reclamo_proveedor_nombre, reclamo_proveedor_monto")
                    .eq("taller_id", taller_id).not_.is_("garantia_orden_origen", "null")
                    .gte("fecha_salida", inicio_utc).lte("fecha_salida", fin_utc)
                    .order("fecha_salida", desc=True)
                    .execute()).data or []
        # Reclamos a proveedores aún PENDIENTES (de cualquier fecha: no se deben olvidar)
        pendientes_prov = (supabase.table("reparaciones")
                           .select("id, vehiculo, cliente, fecha_salida, detalle_cierre, garantia_orden_origen, garantia_causa, "
                                   "garantia_costo, reclamo_proveedor_estado, reclamo_proveedor_nombre, reclamo_proveedor_monto")
                           .eq("taller_id", taller_id).eq("reclamo_proveedor_estado", "Pendiente")
                           .execute()).data or []
    except APIError as e:
        if "garantia" in str(e) or "reclamo_proveedor" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase las migraciones de garantías (2026-09-23e y 2026-09-23f).")
        raise

    # Órdenes originales de los reclamos (una sola consulta), con sus repuestos
    ids_origen = sorted({r["garantia_orden_origen"] for r in reclamos + pendientes_prov if r.get("garantia_orden_origen")}, key=str)
    origenes = {}
    if ids_origen:
        filas = (supabase.table("reparaciones")
                 .select("id, oficial, trabajo_realizado, garantia_servicio, fecha_salida, "
                         "reparacion_detalles(cantidad, inventario(codigo, nombre, proveedor))")
                 .eq("taller_id", taller_id).in_("id", ids_origen).execute()).data or []
        origenes = {str(f["id"]): f for f in filas}

    def servicio_de(o):
        s = (o or {}).get("garantia_servicio") or ""
        if not s or s.startswith("Garantía general") or s.startswith("Indicada") or s.startswith("Sin garantía"):
            s = (o or {}).get("trabajo_realizado") or "Sin detalle"
        return s[:80]

    # --- Agregados ---
    por_tecnico: dict[str, dict] = {}
    por_servicio: dict[str, dict] = {}
    for e in entregadas:
        t = por_tecnico.setdefault(tecnico_de(e), {"tecnico": tecnico_de(e), "entregadas": 0, "reclamos": 0, "costo": 0.0})
        t["entregadas"] += 1
        sv = servicio_de(e)
        por_servicio.setdefault(sv, {"servicio": sv, "entregadas": 0, "reclamos": 0, "costo": 0.0})["entregadas"] += 1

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
        sv = servicio_de(o)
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

    def tasa(reclamos_n, entregadas_n):
        return round(100 * reclamos_n / entregadas_n, 1) if entregadas_n else None

    lista_tecnicos = sorted(({**t, "costo": round(t["costo"], 2), "tasa": tasa(t["reclamos"], t["entregadas"])}
                             for t in por_tecnico.values()), key=lambda x: (-x["reclamos"], x["tecnico"]))
    lista_servicios = sorted(({**s_, "costo": round(s_["costo"], 2), "tasa": tasa(s_["reclamos"], s_["entregadas"])}
                              for s_ in por_servicio.values() if s_["reclamos"]), key=lambda x: -x["reclamos"])

    # Reclamos a proveedores: los del período + TODOS los pendientes
    vistos, reclamos_prov = set(), []
    for r in reclamos + pendientes_prov:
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

    recuperado = sum(x["recuperado"] for x in reclamos_prov if x["estado"] == "Aprobado")
    total_entregadas = len(entregadas)
    return {
        "desde": desde_d.isoformat(), "hasta": hasta_d.isoformat(),
        "resumen": {
            "entregadas": total_entregadas, "reclamos": len(reclamos),
            "tasa_retorno": tasa(len(reclamos), total_entregadas),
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
