"""
Cierre sin cobro y reapertura de órdenes, con la devolución de materiales
y el historial de órdenes previas del vehículo (para reclamos de garantía).
"""

from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.core.normalizacion import _sin_tildes, normalizar_kilometraje
from backend.core.tiempo import ahora_utc_str, limites_dia_ecuador
from backend.modelos.ordenes import CierreSinCobro
from backend.repositorios import reparaciones as repo_reparaciones
from backend.servicios.garantias import _evaluar_garantia, CAUSAS_GARANTIA
from backend.servicios.materiales import devolver_materiales_de_cierre
from backend.servicios.ordenes import (
    ESTADO_CERRADO_SIN_COBRO,
    MOTIVOS_CIERRE_SIN_COBRO,
    MOTIVOS_CON_DETALLE_OBLIGATORIO,
    separar_trabajos_de_cierre,
    texto_trabajos,
)


def cerrar_sin_cobro(reparacion_id: str, datos: CierreSinCobro, taller_id):
    """Cierra una orden pendiente sin cobro (garantía, sin presupuesto, etc.)."""
    if datos.motivo not in MOTIVOS_CIERRE_SIN_COBRO:
        raise HTTPException(status_code=400, detail="Selecciona un motivo de cierre válido.")
    detalle = datos.detalle.strip()
    if datos.motivo in MOTIVOS_CON_DETALLE_OBLIGATORIO and len(detalle) < 3:
        raise HTTPException(status_code=400, detail="Para este motivo es obligatorio escribir el detalle.")

    # La orden debe ser de ESTE taller y seguir abierta (cliente admin + filtro taller_id)
    orden = repo_reparaciones.obtener(taller_id, reparacion_id, "id, vehiculo, estado")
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
        origen = repo_reparaciones.obtener(taller_id, datos.orden_origen_id, "id, vehiculo, estado")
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
        # Solo si sigue "Pendiente": evita cerrar dos veces si hay dos clics a la vez
        actualizada = repo_reparaciones.actualizar_si_estado(taller_id, reparacion_id, "Pendiente", {
            "estado": ESTADO_CERRADO_SIN_COBRO,
            "motivo_cierre": MOTIVOS_CIERRE_SIN_COBRO[datos.motivo],
            "detalle_cierre": detalle,
            "cobro": 0,
            "fecha_salida": ahora_utc_str(),
            **datos_reclamo,
        })
    except APIError as e:
        if "motivo_cierre" in str(e) or "detalle_cierre" in str(e) or "estado_check" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-23d_cierre_sin_cobro.sql.")
        if "garantia_" in str(e) or "reclamo_proveedor" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-23f_garantias_reclamos.sql.")
        raise
    if not actualizada:
        raise HTTPException(status_code=409, detail="La orden ya fue cerrada por otra persona.")

    return {"status": "ok", "vehiculo": orden[0].get("vehiculo"), "motivo": MOTIVOS_CIERRE_SIN_COBRO[datos.motivo]}


def reabrir(reparacion_id: str, taller_id):
    """Reabre una orden cerrada: deshace el cierre y devuelve los materiales que trajo."""
    orden = repo_reparaciones.obtener(taller_id, reparacion_id)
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
    abierta = repo_reparaciones.abierta_de_placa(taller_id, o.get("vehiculo"))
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
        res = repo_reparaciones.actualizar_si_estado(taller_id, reparacion_id, o["estado"], {**cambios, **opcionales})
    except APIError:
        res = repo_reparaciones.actualizar_si_estado(taller_id, reparacion_id, o["estado"], cambios)
    if not res:
        raise HTTPException(status_code=409, detail="La orden cambió mientras se reabría. Actualiza la página.")
    # Después de reabrir (si falla, la orden ya está abierta: se avisa en el log)
    devueltos = devolver_materiales_de_cierre(taller_id, o, {_sin_tildes(t["descripcion"]).strip() for t in trabajos_cierre})
    return {"status": "ok", "vehiculo": o.get("vehiculo"),
            "trabajos_quitados": [t["descripcion"] for t in trabajos_cierre], "materiales_devueltos": devueltos}


def ordenes_previas(reparacion_id: str, taller_id):
    """Órdenes terminadas anteriores del mismo vehículo (para elegir la orden de origen de una garantía)."""
    actual = repo_reparaciones.obtener(taller_id, reparacion_id, "id, vehiculo, kilometraje")
    if not actual:
        raise HTTPException(status_code=404, detail="No se encontró la orden en este taller.")
    previas = repo_reparaciones.terminadas_previas_de_placa(taller_id, actual[0]["vehiculo"], 10)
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
