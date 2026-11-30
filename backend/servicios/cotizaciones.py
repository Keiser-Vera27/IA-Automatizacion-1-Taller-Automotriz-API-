"""
Cotizaciones: totales, enlace público, mensaje para el cliente y
aplicación de la cotización aprobada a la orden.
"""

import re
from datetime import datetime, timedelta

from fastapi import HTTPException, Request

from backend.core.config import URL_PUBLICA
from backend.core.normalizacion import _num, _sin_tildes, normalizar_telefono_ec
from backend.core.tiempo import ahora_utc_str, ZONA_ECUADOR
from backend.modelos.cotizaciones import MAX_AVISOS_COTIZACION, NuevaCotizacion, RespuestaCotizacion
from backend.repositorios import (
    catalogo as repo_catalogo,
    cotizaciones as repo_cotizaciones,
    inventario as repo_inventario,
    reparaciones as repo_reparaciones,
    talleres as repo_talleres,
)
from backend.servicios.materiales import materiales_segun_modulos, registrar_materiales_en_orden
from backend.servicios.modulos import exigir_modulo, modulo_activo
from backend.servicios.ordenes import texto_trabajos, trabajos_de_orden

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
    fija = URL_PUBLICA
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
    fila = repo_talleres.nombre(taller_id)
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
        cots = repo_cotizaciones.resumen_de_ordenes(taller_id, ids_ordenes)
        ids = [c["id"] for c in cots if c.get("estado") != "anulada"]
        items = repo_cotizaciones.items_de(taller_id, ids, "cotizacion_id, decision") if ids else []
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
        cot = repo_cotizaciones.por_token(token)
    except Exception as e:
        _error_cotizaciones(e)
    if not cot or cot.get("estado") == "anulada":
        raise HTTPException(status_code=404, detail="Esta cotización no existe o el taller la anuló.")
    items = repo_cotizaciones.items_de_una(cot["taller_id"], cot["id"])
    return cot, items


def vista_publica(cot: dict, items: list[dict]) -> dict:
    """Lo que ve el cliente: sin teléfonos, cédulas ni datos internos."""
    orden = (repo_reparaciones.obtener(cot["taller_id"], cot["reparacion_id"], "modelo, vehiculo") or [{}])[0]
    r = resumen_cotizacion(cot, items)
    r.pop("aplicada_a_orden", None)
    return {**r, "taller": _nombre_taller(cot["taller_id"]), "vehiculo": cot.get("vehiculo") or orden.get("vehiculo"),
            "modelo": orden.get("modelo") or "", "cliente": cot.get("cliente") or ""}


def aplicar_cotizacion_a_orden(cot: dict, aprobados: list[dict]) -> bool:
    """Agrega lo aprobado a la orden (si sigue abierta): trabajos con su precio,
    kits de los servicios y repuestos cotizados (ya cobrados en su línea)."""
    taller_id = cot["taller_id"]
    orden = (repo_reparaciones.obtener(taller_id, cot["reparacion_id"]) or [None])[0]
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

    repo_reparaciones.guardar("update", {"trabajos": lista, "trabajo_realizado": texto_trabajos(lista)}, orden["id"])

    # Materiales: kits de los servicios aprobados + repuestos cotizados
    materiales = materiales_segun_modulos(taller_id, lineas_servicio, orden.get("modelo") or "",
                                          orden.get("cilindros"), [])["items"]
    if modulo_activo(taller_id, "inventario"):
        for it in aprobados:
            if it["tipo"] == "repuesto" and it.get("inventario_id"):
                inv = repo_inventario.obtener(taller_id, it["inventario_id"], "id, codigo, costo")
                if inv:
                    # Su precio ya va en la línea de la cotización: se registra a costo
                    # e "incluido" para no cobrarlo dos veces ni contarlo en la comisión
                    materiales.append({"inventario_id": inv["id"], "codigo": inv.get("codigo"),
                                       "cantidad": float(it["cantidad"]), "precio_unitario": float(inv.get("costo") or 0),
                                       "incluido": True, "origen": "manual", "trabajo": f"Cotización N° {cot['id']}"})
    registrar_materiales_en_orden(taller_id, orden["id"], materiales)
    return True


def avisos_pendientes(taller_id):
    """Respuestas de clientes que el taller aún no ha visto."""
    if not modulo_activo(taller_id, "cotizaciones"):
        return {"avisos": []}
    try:
        cots = repo_cotizaciones.respondidas_sin_ver(taller_id, MAX_AVISOS_COTIZACION)
    except Exception as e:
        # Sin la migración de avisos (o sin la de cotizaciones) no hay avisos: no se rompe la página
        print(f"Avisos de cotización no disponibles (¿falta {MIGRACION_AVISOS_COTIZACION}?): {e}")
        return {"avisos": []}
    if not cots:
        return {"avisos": []}

    ids = [c["id"] for c in cots]
    items = repo_cotizaciones.items_de_ordenados(
        taller_id, ids, "cotizacion_id, descripcion, decision, cantidad, precio_unitario")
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


def responder(token: str, datos: RespuestaCotizacion):
    """Guarda la respuesta del cliente y, si aprobó algo, lo aplica a la orden."""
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
    marcada = repo_cotizaciones.marcar_respondida(cot["id"], {
        "estado": "respondida", "respondido_en": ahora_utc_str(), "total_aprobado": total_aprobado,
        "comentario_cliente": datos.comentario.strip() or None,
    })
    if not marcada:
        raise HTTPException(status_code=409, detail="Esta cotización ya fue respondida.")
    for i in items:
        repo_cotizaciones.fijar_decision(cot["id"], i["id"], datos.decisiones[str(i["id"])])
        i["decision"] = datos.decisiones[str(i["id"])]

    aplicada = False
    if aprobados:
        try:
            aplicada = aplicar_cotizacion_a_orden(marcada[0], aprobados)
        except Exception as e:
            print(f"No se pudo aplicar la cotización {cot['id']} a su orden: {e}")
        if aplicada:
            repo_cotizaciones.marcar_aplicada(cot["id"])
    return vista_publica({**marcada[0], "aplicada_a_orden": aplicada}, items)


def crear(reparacion_id: str, datos: NuevaCotizacion, taller_id, base):
    """Crea una cotización para una orden pendiente y arma el mensaje para WhatsApp."""
    import secrets

    orden = (repo_reparaciones.obtener(taller_id, reparacion_id, "id, vehiculo, modelo, cliente, telefono, estado")
             or [None])[0]
    if not orden:
        raise HTTPException(status_code=404, detail="Esa orden no existe en este taller.")
    if orden.get("estado") != "Pendiente":
        raise HTTPException(status_code=400, detail="Solo se puede cotizar una orden abierta (vehículo en el taller).")

    # Validar y completar cada línea con los datos del taller (nunca de otro taller)
    servicios = {str(s["id"]): s for s in repo_catalogo.nombres(taller_id)}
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
            inv = repo_inventario.buscar_por_codigo(taller_id, it.codigo.strip(), "id, nombre")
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
        cot = repo_cotizaciones.crear({
            "taller_id": taller_id, "reparacion_id": orden["id"], "token": secrets.token_urlsafe(24),
            "estado": "pendiente", "vehiculo": orden.get("vehiculo"), "cliente": orden.get("cliente"),
            "nota": datos.nota.strip() or None, "total": total,
            "vence": (datetime.now(ZONA_ECUADOR).date() + timedelta(days=datos.validez_dias)).isoformat(),
        })
        items = repo_cotizaciones.crear_items([{**f, "cotizacion_id": cot["id"]} for f in filas_items])
    except HTTPException:
        raise
    except Exception as e:
        _error_cotizaciones(e)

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


def de_la_orden(reparacion_id: str, taller_id, base):
    """Cotizaciones de una orden con sus ítems, totales y mensaje para reenviar."""
    try:
        cots = repo_cotizaciones.de_la_orden(taller_id, reparacion_id)
        ids = [c["id"] for c in cots]
        items = repo_cotizaciones.items_de(taller_id, ids) if ids else []
    except Exception as e:
        _error_cotizaciones(e)
    resultado = [resumen_cotizacion(c, [i for i in items if str(i["cotizacion_id"]) == str(c["id"])], base) for c in cots]
    # Para reenviar por WhatsApp una cotización que aún espera respuesta
    if any(r["estado"] == "pendiente" for r in resultado):
        from urllib.parse import quote
        orden = (repo_reparaciones.obtener(taller_id, reparacion_id, "vehiculo, modelo, cliente, telefono") or [{}])[0]
        telefono, valido = normalizar_telefono_ec(orden.get("telefono"))
        nombre = _nombre_taller(taller_id)
        for r, c in zip(resultado, cots):
            if r["estado"] == "pendiente":
                r["mensaje"] = mensaje_cotizacion(nombre, orden, c, r["link"])
                r["whatsapp_url"] = (f"https://wa.me/593{telefono[1:]}?text={quote(r['mensaje'])}"
                                     if valido and telefono.startswith("09") else None)
    return {"cotizaciones": resultado}
