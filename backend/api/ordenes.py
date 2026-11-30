"""
Rutas de órdenes de trabajo: cierre sin cobro, reapertura, pendientes y
reclamos al proveedor.
"""

from fastapi import APIRouter, HTTPException, Request
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import _sin_tildes, normalizar_kilometraje
from backend.core.seguridad import obtener_cliente_seguro
from backend.core.tiempo import ahora_utc_str, limites_dia_ecuador
from backend.modelos.ordenes import ActualizacionReclamoProveedor, CierreSinCobro
from backend.servicios.cotizaciones import resumen_cotizaciones_de_ordenes
from backend.servicios.garantias import CAUSAS_GARANTIA, _evaluar_garantia, buscar_garantias_lote
from backend.servicios.materiales import devolver_materiales_de_cierre
from backend.servicios.modulos import exigir_modulo, modulo_activo
from backend.servicios.ordenes import (
    ESTADO_CERRADO_SIN_COBRO,
    MOTIVOS_CIERRE_SIN_COBRO,
    MOTIVOS_CON_DETALLE_OBLIGATORIO,
    separar_trabajos_de_cierre,
    texto_trabajos,
)

router = APIRouter()

@router.get("/motivos-cierre")
def listar_motivos_cierre(request: Request):
    obtener_cliente_seguro(request)
    return {"motivos": [{"clave": k, "texto": v, "detalle_obligatorio": k in MOTIVOS_CON_DETALLE_OBLIGATORIO}
                        for k, v in MOTIVOS_CIERRE_SIN_COBRO.items()]}

@router.post("/reparaciones/{reparacion_id}/cerrar-sin-cobro")
def cerrar_orden_sin_cobro(reparacion_id: str, datos: CierreSinCobro, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)

    if datos.motivo not in MOTIVOS_CIERRE_SIN_COBRO:
        raise HTTPException(status_code=400, detail="Selecciona un motivo de cierre válido.")
    detalle = datos.detalle.strip()
    if datos.motivo in MOTIVOS_CON_DETALLE_OBLIGATORIO and len(detalle) < 3:
        raise HTTPException(status_code=400, detail="Para este motivo es obligatorio escribir el detalle.")

    # La orden debe ser de ESTE taller y seguir abierta (cliente admin + filtro taller_id)
    orden = (supabase.table("reparaciones").select("id, vehiculo, estado")
             .eq("id", reparacion_id).eq("taller_id", taller_id).limit(1).execute()).data
    if not orden:
        raise HTTPException(status_code=404, detail="No se encontró la orden en este taller.")
    if orden[0].get("estado") != "Pendiente":
        raise HTTPException(status_code=409, detail=f"La orden ya estaba cerrada ({orden[0].get('estado')}).")

    # Reclamo de garantía: se liga a la orden original del MISMO vehículo y taller
    datos_reclamo = {}
    if datos.motivo == "garantia":
        if not datos.orden_origen_id:
            raise HTTPException(status_code=400, detail="Selecciona la orden original que cubre esta garantía.")
        if datos.causa not in CAUSAS_GARANTIA:
            raise HTTPException(status_code=400, detail="Selecciona la causa de la falla.")
        origen = (supabase.table("reparaciones").select("id, vehiculo, estado")
                  .eq("id", datos.orden_origen_id).eq("taller_id", taller_id).limit(1).execute()).data
        if (not origen or origen[0].get("estado") != "Terminado"
                or origen[0].get("vehiculo") != orden[0].get("vehiculo")
                or str(origen[0].get("id")) == str(orden[0].get("id"))):
            raise HTTPException(status_code=400, detail="La orden original debe ser un trabajo terminado del mismo vehículo en este taller.")
        datos_reclamo = {
            "garantia_orden_origen": origen[0]["id"],
            "garantia_causa": datos.causa,
            "garantia_costo": round(float(datos.costo or 0), 2),
        }
        if datos.causa == "repuesto":
            # Queda un reclamo pendiente al proveedor del repuesto que falló
            datos_reclamo["reclamo_proveedor_estado"] = "Pendiente"
            datos_reclamo["reclamo_proveedor_nombre"] = datos.proveedor.strip()[:120] or "Proveedor no indicado"

    try:
        actualizada = (
            supabase.table("reparaciones").update({
                "estado": ESTADO_CERRADO_SIN_COBRO,
                "motivo_cierre": MOTIVOS_CIERRE_SIN_COBRO[datos.motivo],
                "detalle_cierre": detalle,
                "cobro": 0,
                "fecha_salida": ahora_utc_str(),
                **datos_reclamo,
            })
            .eq("id", reparacion_id).eq("taller_id", taller_id)
            .eq("estado", "Pendiente")          # evita cerrar dos veces si hay dos clics a la vez
            .execute()
        ).data
    except APIError as e:
        if "motivo_cierre" in str(e) or "detalle_cierre" in str(e) or "estado_check" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-23d_cierre_sin_cobro.sql.")
        if "garantia_" in str(e) or "reclamo_proveedor" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-23f_garantias_reclamos.sql.")
        raise
    if not actualizada:
        raise HTTPException(status_code=409, detail="La orden ya fue cerrada por otra persona.")

    return {"status": "ok", "vehiculo": orden[0].get("vehiculo"), "motivo": MOTIVOS_CIERRE_SIN_COBRO[datos.motivo]}


# ==============================================================================
# REABRIR ORDEN (corrige un cierre por error, solo órdenes cerradas HOY)
# ==============================================================================
@router.post("/reparaciones/{reparacion_id}/reabrir")
def reabrir_orden(reparacion_id: str, request: Request):
    """Vuelve a poner en Pendiente una orden cerrada hoy (con o sin cobro).
    - Se DESHACE lo que trajo el mensaje de cierre: sus trabajos, los materiales
      que descontó (vuelven al stock) y lo que agregó al motivo. Al cerrarla de
      nuevo se escribe el cierre desde cero, sin duplicar trabajos.
    - Se conservan los trabajos y repuestos registrados ANTES del cierre
      (ingreso, avances y cotizaciones aprobadas).
    - Se borra lo demás del cierre: cobro, pago, garantía entregada, motivo de
      cierre y el reclamo de garantía."""
    _, taller_id = obtener_cliente_seguro(request)
    orden = (supabase.table("reparaciones").select("*")
             .eq("id", reparacion_id).eq("taller_id", taller_id).limit(1).execute()).data
    if not orden:
        raise HTTPException(status_code=404, detail="No se encontró la orden en este taller.")
    o = orden[0]
    if o.get("estado") not in ("Terminado", ESTADO_CERRADO_SIN_COBRO):
        raise HTTPException(status_code=409, detail="La orden ya está abierta.")
    hoy_inicio, hoy_fin = limites_dia_ecuador()
    salida = str(o.get("fecha_salida") or "").replace("T", " ")[:19]
    if not (hoy_inicio <= salida <= hoy_fin):
        raise HTTPException(status_code=409, detail="Solo se pueden reabrir órdenes cerradas hoy.")
    # No puede haber dos órdenes abiertas del mismo vehículo
    abierta = (supabase.table("reparaciones").select("id")
               .eq("taller_id", taller_id).eq("vehiculo", o.get("vehiculo")).eq("estado", "Pendiente")
               .limit(1).execute()).data
    if abierta and o.get("vehiculo") not in ("", "S/C"):
        raise HTTPException(status_code=409, detail=f"El vehículo ya tiene otra orden abierta (N° {abierta[0]['id']}).")

    # Lo que agregó el mensaje de cierre (mismo instante que la fecha de salida)
    trabajos_quedan, trabajos_cierre = separar_trabajos_de_cierre(o)
    cambios = {"estado": "Pendiente", "fecha_salida": None, "cobro": 0, "metodo_pago": "", "banco": ""}
    if trabajos_cierre:
        cambios["trabajos"] = trabajos_quedan
        cambios["trabajo_realizado"] = texto_trabajos(trabajos_quedan)
    if o.get("motivo_antes_cierre") is not None:
        cambios["motivo"] = o["motivo_antes_cierre"]
    # Columnas de migraciones posteriores: se limpian solo si existen
    opcionales = {
        "garantia_dias": None, "garantia_km": None, "garantia_vence": None, "garantia_km_limite": None,
        "garantia_servicio": None, "motivo_cierre": None, "detalle_cierre": None,
        "garantia_orden_origen": None, "garantia_causa": None, "garantia_costo": 0,
        "reclamo_proveedor_estado": None, "reclamo_proveedor_nombre": None, "reclamo_proveedor_monto": 0,
        "motivo_antes_cierre": None,
    }
    try:
        res = (supabase.table("reparaciones").update({**cambios, **opcionales})
               .eq("id", reparacion_id).eq("taller_id", taller_id).eq("estado", o["estado"]).execute()).data
    except APIError:
        res = (supabase.table("reparaciones").update(cambios)
               .eq("id", reparacion_id).eq("taller_id", taller_id).eq("estado", o["estado"]).execute()).data
    if not res:
        raise HTTPException(status_code=409, detail="La orden cambió mientras se reabría. Actualiza la página.")
    # Después de reabrir (si falla, la orden ya está abierta: se avisa en el log)
    devueltos = devolver_materiales_de_cierre(taller_id, o, {_sin_tildes(t["descripcion"]).strip() for t in trabajos_cierre})
    return {"status": "ok", "vehiculo": o.get("vehiculo"),
            "trabajos_quitados": [t["descripcion"] for t in trabajos_cierre], "materiales_devueltos": devueltos}


# ==============================================================================
# GARANTÍAS — ETAPA 2: reclamos ligados, reporte y reclamos a proveedores
# ==============================================================================
@router.get("/reparaciones/{reparacion_id}/ordenes-previas")
def ordenes_previas_vehiculo(reparacion_id: str, request: Request):
    """Trabajos terminados anteriores del mismo vehículo (para elegir cuál cubre
    la garantía). Incluye el estado de su garantía y los repuestos con proveedor."""
    _, taller_id = obtener_cliente_seguro(request)
    actual = (supabase.table("reparaciones").select("id, vehiculo, kilometraje")
              .eq("id", reparacion_id).eq("taller_id", taller_id).limit(1).execute()).data
    if not actual:
        raise HTTPException(status_code=404, detail="No se encontró la orden en este taller.")
    previas = (supabase.table("reparaciones")
               .select("*, reparacion_detalles(cantidad, precio_unitario, inventario(codigo, nombre, proveedor))")
               .eq("taller_id", taller_id).eq("vehiculo", actual[0]["vehiculo"]).eq("estado", "Terminado")
               .order("fecha_salida", desc=True).limit(10).execute()).data or []
    km_actual = normalizar_kilometraje(actual[0].get("kilometraje"))
    resultado = []
    for o in previas:
        estado = _evaluar_garantia(o, km_actual) if o.get("garantia_vence") else None
        repuestos = [{"codigo": (d.get("inventario") or {}).get("codigo", ""),
                      "nombre": (d.get("inventario") or {}).get("nombre", ""),
                      "proveedor": (d.get("inventario") or {}).get("proveedor", "") or ""}
                     for d in (o.get("reparacion_detalles") or [])]
        resultado.append({
            "id": o.get("id"),
            "fecha": str(o.get("fecha_salida") or "")[:10],
            "trabajo": o.get("trabajo_realizado") or "",
            "tecnico": o.get("oficial") or "",
            "garantia_vence": o.get("garantia_vence"),
            "garantia_vigente": bool(estado and estado["vigente"]),
            "garantia_motivo_vencida": (estado or {}).get("motivo_vencida", "") if o.get("garantia_vence") else "sin garantía",
            "repuestos": repuestos,
        })
    return {"ordenes": resultado}

@router.patch("/reparaciones/{reparacion_id}/reclamo-proveedor")
def actualizar_reclamo_proveedor(reparacion_id: str, datos: ActualizacionReclamoProveedor, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "control_garantias")
    res = (supabase.table("reparaciones")
           .update({"reclamo_proveedor_estado": datos.estado,
                    "reclamo_proveedor_monto": round(datos.monto, 2) if datos.estado == "Aprobado" else 0})
           .eq("id", reparacion_id).eq("taller_id", taller_id)
           .not_.is_("reclamo_proveedor_estado", "null")
           .execute()).data
    if not res:
        raise HTTPException(status_code=404, detail="No se encontró el reclamo en este taller.")
    return {"status": "ok"}


@router.get("/vehiculos-pendientes")
def listar_pendientes(request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    hoy_inicio, hoy_fin = limites_dia_ecuador()

    pendientes = (
        # Cliente admin: el JOIN a reparacion_detalles/inventario no tiene política RLS de SELECT
        supabase.table("reparaciones")
        .select("*, reparacion_detalles(*, inventario(codigo, nombre))")
        .eq("taller_id", taller_id)
        .eq("estado", "Pendiente")
        .execute()
    ).data

    terminados_hoy = (
        supabase.table("reparaciones")
        .select("*, reparacion_detalles(*, inventario(codigo, nombre))")
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", hoy_inicio)
        .lte("fecha_salida", hoy_fin)
        .execute()
    ).data

    # Cerrados sin cobro hoy (se muestran en la pestaña "Terminados hoy").
    # Consulta aparte: si la migración aún no se ejecutó, simplemente no hay.
    try:
        sin_cobro_hoy = (
            supabase.table("reparaciones")
            .select("id, vehiculo, cliente, modelo, color, anio, cilindraje, telefono, motivo, oficial, "
                    "estado, fecha_hora, fecha_salida, motivo_cierre, detalle_cierre")
            .eq("taller_id", taller_id)
            .eq("estado", ESTADO_CERRADO_SIN_COBRO)
            .gte("fecha_salida", hoy_inicio)
            .lte("fecha_salida", hoy_fin)
            .execute()
        ).data or []
    except Exception:
        sin_cobro_hoy = []

    # Pendientes con garantía de un trabajo anterior (se marca en la tarjeta).
    # Una sola consulta para todos los vehículos del taller.
    previas = buscar_garantias_lote(taller_id, [v.get("vehiculo") for v in pendientes])
    for v in pendientes:
        g = _evaluar_garantia(previas.get(v.get("vehiculo")), normalizar_kilometraje(v.get("kilometraje")))
        if g and g["orden_id"] != v.get("id"):
            v["garantia_previa"] = g

    # Cotización más reciente de cada orden abierta (una sola consulta)
    if modulo_activo(taller_id, "cotizaciones"):
        cotizaciones = resumen_cotizaciones_de_ordenes(taller_id, [v["id"] for v in pendientes])
        for v in pendientes:
            if str(v["id"]) in cotizaciones:
                v["cotizacion"] = cotizaciones[str(v["id"])]

    return {"vehiculos": pendientes + terminados_hoy + sin_cobro_hoy}
