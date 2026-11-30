"""
Cotizaciones: totales, enlace público, mensaje para el cliente y
aplicación de la cotización aprobada a la orden.
"""

import os
import re
from datetime import datetime
from fastapi import HTTPException, Request

from backend.core.config import supabase
from backend.core.normalizacion import _num, _sin_tildes
from backend.core.tiempo import ZONA_ECUADOR, ahora_utc_str
from backend.servicios.materiales import materiales_segun_modulos, registrar_materiales_en_orden
from backend.servicios.modulos import modulo_activo
from backend.servicios.ordenes import guardar_reparacion, texto_trabajos, trabajos_de_orden

# ==============================================================================
# COTIZACIONES CON APROBACIÓN DEL CLIENTE
# ==============================================================================
# Flujo:
#   1. Con el vehículo en el taller (orden abierta), se arma la cotización:
#      servicios del catálogo, repuestos del inventario u otros, cada uno con
#      prioridad (urgente / recomendado / opcional).
#   2. Se envía por WhatsApp un link secreto (token). El cliente lo abre sin
#      iniciar sesión y aprueba o rechaza CADA línea.
#   3. Lo aprobado se agrega solo a la orden: trabajos con su precio, materiales
#      de los servicios (kits) y repuestos cotizados (se descuentan del stock).
# El cliente responde una sola vez; la cotización queda como constancia de lo
# que autorizó ("yo no aprobé eso" deja de ser un problema).
MIGRACION_COTIZACIONES = "sql/2026-10-01_cotizaciones.sql"
PATRON_TOKEN = re.compile(r"[A-Za-z0-9_\-]{24,64}")


def _error_cotizaciones(e: Exception):
    if "cotizacion" in str(e):
        raise HTTPException(status_code=500, detail=f"Falta ejecutar en Supabase la migración {MIGRACION_COTIZACIONES}.")
    raise e


def url_publica(request: Request) -> str:
    """Dirección pública del sistema (para los links que se mandan al cliente).
    Se puede fijar con la variable de entorno URL_PUBLICA; si no, se arma con
    los encabezados del proxy de Render (https)."""
    fija = os.getenv("URL_PUBLICA")
    if fija:
        return fija.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def resumen_cotizacion(cot: dict, items: list[dict], base_url: str | None = None) -> dict:
    hoy = datetime.now(ZONA_ECUADOR).date().isoformat()
    aprobados = [i for i in items if i.get("decision") == "aprobado"]
    r = {
        "id": cot["id"], "estado": cot["estado"], "vence": str(cot.get("vence") or "")[:10],
        "vencida": cot["estado"] == "pendiente" and str(cot.get("vence") or "")[:10] < hoy,
        "total": float(cot.get("total") or 0), "total_aprobado": cot.get("total_aprobado"),
        "nota": cot.get("nota") or "", "comentario_cliente": cot.get("comentario_cliente") or "",
        "aplicada_a_orden": bool(cot.get("aplicada_a_orden")),
        "creado_en": cot.get("creado_en"), "respondido_en": cot.get("respondido_en"),
        "n_items": len(items), "n_aprobados": len(aprobados),
        "items": [{"id": i["id"], "tipo": i["tipo"], "descripcion": i["descripcion"],
                   "cantidad": float(i["cantidad"]), "precio_unitario": float(i["precio_unitario"]),
                   "subtotal": round(float(i["cantidad"]) * float(i["precio_unitario"]), 2),
                   "prioridad": i.get("prioridad") or "recomendado", "decision": i.get("decision") or "pendiente"}
                  for i in sorted(items, key=lambda x: (x.get("orden") or 0, str(x["id"])))],
    }
    if base_url:
        r["link"] = f"{base_url}/web/cotizacion.html?t={cot['token']}"
    return r


def mensaje_cotizacion(nombre_taller: str, orden: dict, cot: dict, link: str) -> str:
    saludo = f"Hola {str(orden.get('cliente') or '').split(' ')[0]}".strip() if orden.get("cliente") else "Hola"
    vehiculo = " ".join(x for x in [orden.get("modelo") or "", f"placa {orden.get('vehiculo')}"] if x).strip()
    return (f"{saludo}, le saluda {nombre_taller}. Le enviamos la cotización para su {vehiculo}: "
            f"total ${float(cot['total']):,.2f}. Puede revisar y aprobar cada trabajo aquí: {link}")


def _nombre_taller(taller_id) -> str:
    fila = supabase.table("talleres").select("nombre").eq("id", taller_id).limit(1).execute().data or []
    return (fila[0].get("nombre") if fila else None) or "su taller"


# ---------------------- Avisos al taller: el cliente respondió ----------------------
# La respuesta llega desde el link público, sin que el taller esté mirando. La
# página consulta estos avisos cada 30 s (y al volver a la pestaña) y muestra
# un pop-up UNA sola vez: al pulsar OK se marcan como vistos (aviso_visto_en),
# así no se repiten en otro dispositivo del mismo taller.
MIGRACION_AVISOS_COTIZACION = "sql/2026-10-06_avisos_cotizacion.sql"


def resumen_cotizaciones_de_ordenes(taller_id, ids_ordenes: list) -> dict[str, dict]:
    """Para las tarjetas: la cotización más reciente (no anulada) de cada orden."""
    if not ids_ordenes:
        return {}
    try:
        cots = (supabase.table("cotizaciones").select("id, reparacion_id, estado, vence, total, total_aprobado, token")
                .eq("taller_id", taller_id).in_("reparacion_id", ids_ordenes).order("id", desc=True)
                .execute().data or [])
        ids = [c["id"] for c in cots if c.get("estado") != "anulada"]
        items = (supabase.table("cotizacion_items").select("cotizacion_id, decision")
                 .in_("cotizacion_id", ids).eq("taller_id", taller_id).execute().data or []) if ids else []
    except Exception:
        return {}   # migración aún no ejecutada
    hoy = datetime.now(ZONA_ECUADOR).date().isoformat()
    por_orden: dict[str, dict] = {}
    for c in cots:
        if c.get("estado") == "anulada" or str(c["reparacion_id"]) in por_orden:
            continue
        propios = [i for i in items if str(i["cotizacion_id"]) == str(c["id"])]
        por_orden[str(c["reparacion_id"])] = {
            "id": c["id"], "estado": c["estado"], "total": float(c.get("total") or 0),
            "total_aprobado": c.get("total_aprobado"),
            "vencida": c["estado"] == "pendiente" and str(c.get("vence") or "")[:10] < hoy,
            "n_items": len(propios), "n_aprobados": sum(1 for i in propios if i.get("decision") == "aprobado"),
        }
    return por_orden


# ---------------------------- Página pública del cliente ----------------------------
def _cotizacion_por_token(token: str) -> tuple[dict, list[dict]]:
    if not PATRON_TOKEN.fullmatch(token or ""):
        raise HTTPException(status_code=404, detail="Esta cotización no existe.")
    try:
        cot = (supabase.table("cotizaciones").select("*").eq("token", token).limit(1).execute().data or [None])[0]
    except Exception as e:
        _error_cotizaciones(e)
    if not cot or cot.get("estado") == "anulada":
        raise HTTPException(status_code=404, detail="Esta cotización no existe o el taller la anuló.")
    items = (supabase.table("cotizacion_items").select("*").eq("cotizacion_id", cot["id"])
             .eq("taller_id", cot["taller_id"]).execute().data or [])
    return cot, items


def vista_publica(cot: dict, items: list[dict]) -> dict:
    """Lo que ve el cliente: sin teléfonos, cédulas ni datos internos."""
    orden = (supabase.table("reparaciones").select("modelo, vehiculo").eq("id", cot["reparacion_id"])
             .eq("taller_id", cot["taller_id"]).limit(1).execute().data or [{}])[0]
    r = resumen_cotizacion(cot, items)
    r.pop("aplicada_a_orden", None)
    return {**r, "taller": _nombre_taller(cot["taller_id"]), "vehiculo": cot.get("vehiculo") or orden.get("vehiculo"),
            "modelo": orden.get("modelo") or "", "cliente": cot.get("cliente") or ""}


def aplicar_cotizacion_a_orden(cot: dict, aprobados: list[dict]) -> bool:
    """Agrega lo aprobado a la orden (si sigue abierta): trabajos con su precio,
    kits de los servicios y repuestos cotizados (ya cobrados en su línea)."""
    taller_id = cot["taller_id"]
    orden = (supabase.table("reparaciones").select("*").eq("id", cot["reparacion_id"])
             .eq("taller_id", taller_id).limit(1).execute().data or [None])[0]
    if not orden or orden.get("estado") != "Pendiente":
        return False   # la orden ya se cerró: queda la constancia en la cotización

    lista = [dict(t) for t in trabajos_de_orden(orden)]
    por_clave = {_sin_tildes(t["descripcion"]).strip(): t for t in lista}
    lineas_servicio = []
    for it in aprobados:
        cant = float(it["cantidad"])
        desc = it["descripcion"] if cant == 1 or it["tipo"] == "servicio" else f"{it['descripcion']} (x{_num(cant)})"
        precio = round(cant * float(it["precio_unitario"]), 2)
        linea = {"descripcion": desc, "precio": precio, "mensaje_id": None,
                 "fecha": ahora_utc_str(), "cotizacion_id": cot["id"]}
        if it["tipo"] == "servicio" and it.get("servicio_id"):
            sid = it["servicio_id"]
            linea["servicio_id"] = int(sid) if str(sid).isdigit() else sid
        existente = por_clave.get(_sin_tildes(desc).strip())
        if existente:
            # Ya estaba en la orden (ej. se registró por el chat sin precio): toma el precio cotizado
            if not float(existente.get("precio") or 0):
                existente["precio"] = precio
            existente.setdefault("cotizacion_id", cot["id"])
            if linea.get("servicio_id") and not existente.get("servicio_id"):
                existente["servicio_id"] = linea["servicio_id"]
        else:
            lista.append(linea)
            por_clave[_sin_tildes(desc).strip()] = linea
        if linea.get("servicio_id"):
            lineas_servicio.append({"descripcion": it["descripcion"], "servicio_id": linea["servicio_id"]})

    guardar_reparacion("update", {"trabajos": lista, "trabajo_realizado": texto_trabajos(lista)}, orden["id"])

    # Materiales: kits de los servicios aprobados + repuestos cotizados
    materiales = materiales_segun_modulos(taller_id, lineas_servicio, orden.get("modelo") or "",
                                          orden.get("cilindros"), [])["items"]
    if modulo_activo(taller_id, "inventario"):
        for it in aprobados:
            if it["tipo"] == "repuesto" and it.get("inventario_id"):
                inv = (supabase.table("inventario").select("id, codigo, costo").eq("id", it["inventario_id"])
                       .eq("taller_id", taller_id).limit(1).execute().data or [None])[0]
                if inv:
                    # Su precio ya va en la línea de la cotización: se registra a costo
                    # e "incluido" para no cobrarlo dos veces ni contarlo en la comisión
                    materiales.append({"inventario_id": inv["id"], "codigo": inv.get("codigo"),
                                       "cantidad": float(it["cantidad"]), "precio_unitario": float(inv.get("costo") or 0),
                                       "incluido": True, "origen": "manual", "trabajo": f"Cotización N° {cot['id']}"})
    registrar_materiales_en_orden(taller_id, orden["id"], materiales)
    return True
