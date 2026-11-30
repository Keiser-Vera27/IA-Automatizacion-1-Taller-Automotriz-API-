"""
Rutas de cotizaciones (internas y la vista pública para el cliente).
"""

from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Request

from backend.core.config import supabase
from backend.core.normalizacion import normalizar_telefono_ec
from backend.core.seguridad import obtener_cliente_seguro
from backend.core.tiempo import ZONA_ECUADOR, ahora_utc_str
from backend.modelos.cotizaciones import (
    AvisosVistos,
    MAX_AVISOS_COTIZACION,
    NuevaCotizacion,
    RespuestaCotizacion,
)
from backend.servicios.cotizaciones import (
    MIGRACION_AVISOS_COTIZACION,
    _cotizacion_por_token,
    _error_cotizaciones,
    _nombre_taller,
    aplicar_cotizacion_a_orden,
    mensaje_cotizacion,
    resumen_cotizacion,
    url_publica,
    vista_publica,
)
from backend.servicios.modulos import exigir_modulo, modulo_activo

router = APIRouter()

@router.post("/reparaciones/{reparacion_id}/cotizaciones")
def crear_cotizacion(reparacion_id: str, datos: NuevaCotizacion, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    import secrets

    orden = (supabase.table("reparaciones").select("id, vehiculo, modelo, cliente, telefono, estado")
             .eq("id", reparacion_id).eq("taller_id", taller_id).limit(1).execute().data or [None])[0]
    if not orden:
        raise HTTPException(status_code=404, detail="Esa orden no existe en este taller.")
    if orden.get("estado") != "Pendiente":
        raise HTTPException(status_code=400, detail="Solo se puede cotizar una orden abierta (vehículo en el taller).")

    # Validar y completar cada línea con los datos del taller (nunca de otro taller)
    servicios = {str(s["id"]): s for s in (supabase.table("servicios").select("id, nombre_servicio")
                                           .eq("taller_id", taller_id).execute().data or [])}
    filas_items = []
    for n, it in enumerate(datos.items):
        desc = it.descripcion.strip()
        servicio_id = inventario_id = None
        if it.tipo == "servicio":
            sv = servicios.get(str(it.servicio_id)) if it.servicio_id is not None else None
            if it.servicio_id is not None and not sv:
                raise HTTPException(status_code=400, detail=f"Línea {n + 1}: ese servicio no está en tu catálogo.")
            servicio_id = str(sv["id"]) if sv else None
            desc = desc or (sv["nombre_servicio"] if sv else "")
        elif it.tipo == "repuesto":
            if not it.codigo:
                raise HTTPException(status_code=400, detail=f"Línea {n + 1}: indica el código del repuesto.")
            exigir_modulo(taller_id, "inventario")
            inv = (supabase.table("inventario").select("id, nombre").eq("taller_id", taller_id)
                   .eq("codigo", it.codigo.strip()).limit(1).execute().data or [None])[0]
            if not inv:
                raise HTTPException(status_code=400, detail=f"Línea {n + 1}: el código {it.codigo} no está en tu inventario.")
            inventario_id = str(inv["id"])
            desc = desc or inv.get("nombre") or it.codigo
        if not desc:
            raise HTTPException(status_code=400, detail=f"Línea {n + 1}: falta la descripción.")
        filas_items.append({"taller_id": taller_id, "tipo": it.tipo, "descripcion": desc[:200],
                            "servicio_id": servicio_id, "inventario_id": inventario_id,
                            "cantidad": round(it.cantidad, 2), "precio_unitario": round(it.precio_unitario, 2),
                            "prioridad": it.prioridad, "decision": "pendiente", "orden": n})
    total = round(sum(f["cantidad"] * f["precio_unitario"] for f in filas_items), 2)

    try:
        cot = supabase.table("cotizaciones").insert({
            "taller_id": taller_id, "reparacion_id": orden["id"], "token": secrets.token_urlsafe(24),
            "estado": "pendiente", "vehiculo": orden.get("vehiculo"), "cliente": orden.get("cliente"),
            "nota": datos.nota.strip() or None, "total": total,
            "vence": (datetime.now(ZONA_ECUADOR).date() + timedelta(days=datos.validez_dias)).isoformat(),
        }).execute().data[0]
        items = supabase.table("cotizacion_items").insert(
            [{**f, "cotizacion_id": cot["id"]} for f in filas_items]).execute().data or []
    except HTTPException:
        raise
    except Exception as e:
        _error_cotizaciones(e)

    base = url_publica(request)
    resumen = resumen_cotizacion(cot, items, base)
    mensaje = mensaje_cotizacion(_nombre_taller(taller_id), orden, cot, resumen["link"])
    telefono, valido = normalizar_telefono_ec(orden.get("telefono"))
    from urllib.parse import quote
    return {
        "cotizacion": resumen,
        "mensaje": mensaje,
        "whatsapp_url": (f"https://wa.me/593{telefono[1:]}?text={quote(mensaje)}"
                         if valido and telefono.startswith("09") else None),
    }


@router.get("/reparaciones/{reparacion_id}/cotizaciones")
def listar_cotizaciones(reparacion_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    try:
        cots = (supabase.table("cotizaciones").select("*").eq("taller_id", taller_id)
                .eq("reparacion_id", reparacion_id).order("id", desc=True).execute().data or [])
        ids = [c["id"] for c in cots]
        items = (supabase.table("cotizacion_items").select("*").in_("cotizacion_id", ids)
                 .eq("taller_id", taller_id).execute().data or []) if ids else []
    except Exception as e:
        _error_cotizaciones(e)
    base = url_publica(request)
    resultado = [resumen_cotizacion(c, [i for i in items if str(i["cotizacion_id"]) == str(c["id"])], base) for c in cots]
    # Para reenviar por WhatsApp una cotización que aún espera respuesta
    if any(r["estado"] == "pendiente" for r in resultado):
        from urllib.parse import quote
        orden = (supabase.table("reparaciones").select("vehiculo, modelo, cliente, telefono").eq("id", reparacion_id)
                 .eq("taller_id", taller_id).limit(1).execute().data or [{}])[0]
        telefono, valido = normalizar_telefono_ec(orden.get("telefono"))
        nombre = _nombre_taller(taller_id)
        for r, c in zip(resultado, cots):
            if r["estado"] == "pendiente":
                r["mensaje"] = mensaje_cotizacion(nombre, orden, c, r["link"])
                r["whatsapp_url"] = (f"https://wa.me/593{telefono[1:]}?text={quote(r['mensaje'])}"
                                     if valido and telefono.startswith("09") else None)
    return {"cotizaciones": resultado}


@router.post("/cotizaciones/{cotizacion_id}/anular")
def anular_cotizacion(cotizacion_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "cotizaciones")
    try:
        filas = (supabase.table("cotizaciones").update({"estado": "anulada"})
                 .eq("id", cotizacion_id).eq("taller_id", taller_id).eq("estado", "pendiente").execute().data or [])
    except Exception as e:
        _error_cotizaciones(e)
    if not filas:
        raise HTTPException(status_code=400, detail="Solo se puede anular una cotización que el cliente aún no responde.")
    return {"status": "ok"}


@router.get("/cotizaciones/avisos")
def avisos_cotizaciones(request: Request):
    """Cotizaciones respondidas por el cliente que el taller aún no ha visto."""
    _, taller_id = obtener_cliente_seguro(request)
    if not modulo_activo(taller_id, "cotizaciones"):
        return {"avisos": []}
    try:
        cots = (supabase.table("cotizaciones")
                .select("id, reparacion_id, vehiculo, cliente, total, total_aprobado, comentario_cliente, "
                        "aplicada_a_orden, respondido_en")
                .eq("taller_id", taller_id).eq("estado", "respondida").is_("aviso_visto_en", "null")
                .order("respondido_en").limit(MAX_AVISOS_COTIZACION).execute().data or [])
    except Exception as e:
        # Sin la migración de avisos (o sin la de cotizaciones) no hay avisos: no se rompe la página
        print(f"Avisos de cotización no disponibles (¿falta {MIGRACION_AVISOS_COTIZACION}?): {e}")
        return {"avisos": []}
    if not cots:
        return {"avisos": []}

    ids = [c["id"] for c in cots]
    items = (supabase.table("cotizacion_items").select("cotizacion_id, descripcion, decision, cantidad, precio_unitario")
             .in_("cotizacion_id", ids).eq("taller_id", taller_id).order("orden").execute().data or [])
    avisos = []
    for c in cots:
        propios = [i for i in items if str(i["cotizacion_id"]) == str(c["id"])]
        aprobados = [i["descripcion"] for i in propios if i.get("decision") == "aprobado"]
        # Cada línea con su precio y lo que decidió el cliente (también lo rechazado,
        # que el taller puede volver a ofrecer más adelante)
        lineas = [{"descripcion": i["descripcion"], "cantidad": float(i.get("cantidad") or 1),
                   "subtotal": round(float(i.get("cantidad") or 1) * float(i.get("precio_unitario") or 0), 2),
                   "decision": i.get("decision") or "pendiente"} for i in propios]
        avisos.append({
            "id": c["id"], "reparacion_id": c["reparacion_id"],
            "vehiculo": c.get("vehiculo") or "", "cliente": c.get("cliente") or "",
            "total": float(c.get("total") or 0), "total_aprobado": float(c.get("total_aprobado") or 0),
            "n_items": len(propios), "n_aprobados": len(aprobados), "aprobados": aprobados, "lineas": lineas,
            "comentario": c.get("comentario_cliente") or "",
            # Si la orden ya estaba cerrada, lo aprobado NO se agregó (hay que avisarlo)
            "aplicada_a_orden": bool(c.get("aplicada_a_orden")),
        })
    return {"avisos": avisos}


@router.post("/cotizaciones/avisos/visto")
def marcar_avisos_vistos(datos: AvisosVistos, request: Request):
    """El taller pulsó OK en el aviso: no se vuelve a mostrar."""
    _, taller_id = obtener_cliente_seguro(request)
    try:
        supabase.table("cotizaciones").update({"aviso_visto_en": ahora_utc_str()}) \
            .eq("taller_id", taller_id).in_("id", datos.ids).is_("aviso_visto_en", "null").execute()
    except Exception as e:
        print(f"No se pudieron marcar los avisos de cotización como vistos: {e}")
    return {"status": "ok"}


@router.get("/publico/cotizaciones/{token}")
def ver_cotizacion_publica(token: str):
    cot, items = _cotizacion_por_token(token)
    return vista_publica(cot, items)


@router.post("/publico/cotizaciones/{token}/responder")
def responder_cotizacion(token: str, datos: RespuestaCotizacion):
    cot, items = _cotizacion_por_token(token)
    if cot["estado"] != "pendiente":
        raise HTTPException(status_code=409, detail="Esta cotización ya fue respondida.")
    if str(cot.get("vence") or "")[:10] < datetime.now(ZONA_ECUADOR).date().isoformat():
        raise HTTPException(status_code=410, detail="Esta cotización venció. Pide al taller una nueva.")
    ids = {str(i["id"]) for i in items}
    if set(datos.decisiones) != ids:
        raise HTTPException(status_code=400, detail="Responde todas las líneas (aprobar o rechazar) antes de enviar.")

    aprobados = [i for i in items if datos.decisiones[str(i["id"])] == "aprobado"]
    total_aprobado = round(sum(float(i["cantidad"]) * float(i["precio_unitario"]) for i in aprobados), 2)
    # Candado: solo la primera respuesta cuenta (si llegan dos a la vez, la
    # segunda no encuentra la cotización 'pendiente' y no cambia nada)
    marcada = (supabase.table("cotizaciones").update({
        "estado": "respondida", "respondido_en": ahora_utc_str(), "total_aprobado": total_aprobado,
        "comentario_cliente": datos.comentario.strip() or None,
    }).eq("id", cot["id"]).eq("estado", "pendiente").execute().data or [])
    if not marcada:
        raise HTTPException(status_code=409, detail="Esta cotización ya fue respondida.")
    for i in items:
        supabase.table("cotizacion_items").update({"decision": datos.decisiones[str(i["id"])]}) \
            .eq("id", i["id"]).eq("cotizacion_id", cot["id"]).execute()
        i["decision"] = datos.decisiones[str(i["id"])]

    aplicada = False
    if aprobados:
        try:
            aplicada = aplicar_cotizacion_a_orden(marcada[0], aprobados)
        except Exception as e:
            print(f"No se pudo aplicar la cotización {cot['id']} a su orden: {e}")
        if aplicada:
            supabase.table("cotizaciones").update({"aplicada_a_orden": True}).eq("id", cot["id"]).execute()
    return vista_publica({**marcada[0], "aplicada_a_orden": aplicada}, items)
