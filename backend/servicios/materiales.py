"""
Materiales por servicio: kits que se calculan según el vehículo y se
descuentan (o devuelven) del inventario.
"""

from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import _entero_o_none, _num, _sin_tildes
from backend.core.tiempo import _instante
from backend.servicios.modulos import modulo_activo

# ------------------------------------------------------------------------------
# MATERIALES POR SERVICIO (kits que se descuentan solos del inventario)
# ------------------------------------------------------------------------------
CILINDROS_SUPUESTOS = 4   # si no se conoce el motor y un material es "por cilindro"

def normalizar_cilindros(valor) -> int | None:
    n = _entero_o_none(valor)
    return n if n and 1 <= n <= 16 else None

def calcular_materiales(taller_id, lineas: list[dict], modelo: str, cilindros,
                        repuestos_manuales: list[dict] | None = None, usar_kits: bool = True) -> dict:
    """Materiales que consumen los trabajos 'lineas' (según su servicio del catálogo),
    más los repuestos nombrados en el mensaje. Devuelve:
      {"items": [{inventario_id, codigo, nombre, cantidad, precio_unitario, incluido,
                  origen, trabajo, stock}], "avisos": [...], "cilindros_supuestos": bool}
    Reglas:
      - Materiales con modelo vacío: todos los vehículos. Con modelo: solo si el
        modelo del vehículo lo contiene; la variante más específica gana.
      - "por cilindro": cantidad x cilindros del motor (4 si no se conoce).
      - Si el mensaje nombra un material del kit, manda la cantidad del mensaje.
      - Incluido en el precio: se registra a COSTO (la comisión no cuenta
        materiales) y no se suma al total. Aparte: a precio de venta y se cobra."""
    repuestos_manuales = [r for r in (repuestos_manuales or []) if r.get("codigo")]
    items, avisos, supuesto = [], [], False
    servicio_ids = sorted({l.get("servicio_id") for l in lineas if l.get("servicio_id") is not None}, key=str)

    kit_rows, incluidos = [], {}
    if servicio_ids and usar_kits:
        try:
            kit_rows = (supabase.table("servicio_materiales").select("*")
                        .eq("taller_id", taller_id).in_("servicio_id", servicio_ids).execute().data) or []
            for sv in (supabase.table("servicios").select("id, materiales_incluidos")
                       .eq("taller_id", taller_id).in_("id", servicio_ids).execute().data or []):
                incluidos[str(sv["id"])] = sv.get("materiales_incluidos") is not False
        except Exception as e:
            print(f"Materiales por servicio no disponibles (¿falta la migración 2026-09-24?): {e}")
            kit_rows = []

    # Inventario involucrado (kit + manuales), en una sola consulta por tipo de clave
    inv_por_id, inv_por_codigo = {}, {}
    ids_inv = sorted({r["inventario_id"] for r in kit_rows}, key=str)
    if ids_inv:
        for f in (supabase.table("inventario").select("id, codigo, nombre, cantidad, costo, precio_venta")
                  .eq("taller_id", taller_id).in_("id", ids_inv).execute().data or []):
            inv_por_id[str(f["id"])] = f
    codigos = sorted({str(r["codigo"]) for r in repuestos_manuales})
    if codigos:
        for f in (supabase.table("inventario").select("id, codigo, nombre, cantidad, costo, precio_venta")
                  .eq("taller_id", taller_id).in_("codigo", codigos).execute().data or []):
            inv_por_codigo[str(f["codigo"])] = f
            inv_por_id.setdefault(str(f["id"]), f)
    ids_manuales = {str(inv_por_codigo[str(r["codigo"])]["id"]) for r in repuestos_manuales if str(r["codigo"]) in inv_por_codigo}

    n_cil = normalizar_cilindros(cilindros)
    modelo_n = _sin_tildes(modelo)
    for linea in lineas:
        sid = linea.get("servicio_id")
        if sid is None:
            continue
        filas = [r for r in kit_rows if str(r["servicio_id"]) == str(sid)]
        generales = [r for r in filas if not str(r.get("modelo") or "").strip()]
        variantes = [r for r in filas if str(r.get("modelo") or "").strip() and _sin_tildes(r["modelo"]).strip() in modelo_n]
        if variantes:
            mas_especifica = max(len(_sin_tildes(r["modelo"]).strip()) for r in variantes)
            variantes = [r for r in variantes if len(_sin_tildes(r["modelo"]).strip()) == mas_especifica]
        elegidas = {str(r["inventario_id"]): r for r in generales}
        elegidas.update({str(r["inventario_id"]): r for r in variantes})   # la variante gana
        incluido = incluidos.get(str(sid), True)
        for inv_id, r in elegidas.items():
            if inv_id in ids_manuales:
                continue   # el mensaje dijo otra cantidad: manda el mensaje
            inv = inv_por_id.get(inv_id)
            if not inv:
                continue
            cantidad = float(r.get("cantidad") or 0)
            if r.get("por_cilindro"):
                if not n_cil:
                    supuesto = True
                cantidad *= (n_cil or CILINDROS_SUPUESTOS)
            cantidad = int(round(cantidad))
            if cantidad <= 0:
                continue
            items.append({
                "inventario_id": inv["id"], "codigo": inv.get("codigo", ""), "nombre": inv.get("nombre", ""),
                "cantidad": cantidad, "incluido": incluido, "origen": "kit", "trabajo": linea["descripcion"],
                "precio_unitario": float((inv.get("costo") if incluido else inv.get("precio_venta")) or 0),
                "stock": inv.get("cantidad"),
            })

    for r in repuestos_manuales:
        inv = inv_por_codigo.get(str(r["codigo"]))
        if not inv:
            continue
        precio_lista = round(float(inv.get("precio_venta") or 0), 2)
        # Precio acordado con el cliente (mensaje o ventana de cierre); si no hay, el de lista
        negociado = r.get("precio_unitario")
        items.append({
            "inventario_id": inv["id"], "codigo": inv.get("codigo", ""), "nombre": inv.get("nombre", ""),
            "cantidad": int(r.get("cantidad") or 0), "incluido": False, "origen": "manual", "trabajo": None,
            "precio_unitario": precio_lista if negociado is None else float(negociado),
            "precio_lista": precio_lista, "stock": inv.get("cantidad"),
        })

    # Avisos de stock (no bloquean el trabajo)
    necesario: dict[str, int] = {}
    for it in items:
        necesario[str(it["inventario_id"])] = necesario.get(str(it["inventario_id"]), 0) + it["cantidad"]
    for inv_id, cant in necesario.items():
        inv = inv_por_id.get(inv_id) or {}
        stock = inv.get("cantidad")
        if stock is not None and cant > stock:
            avisos.append(f"Solo quedan {stock} de {inv.get('nombre') or inv.get('codigo')} ({inv.get('codigo')}); se necesitan {cant}.")
    if supuesto:
        avisos.append(f"No se conoce el número de cilindros: se calcularon materiales para {CILINDROS_SUPUESTOS}.")
    return {"items": items, "avisos": avisos, "cilindros_supuestos": supuesto}

def materiales_segun_modulos(taller_id, lineas, modelo, cilindros, repuestos_manuales) -> dict:
    """Sin inventario: no se toca el stock ni se ligan repuestos a la orden.
    Sin 'materiales por servicio': solo cuentan los repuestos nombrados en el mensaje."""
    if not modulo_activo(taller_id, "inventario"):
        return {"items": [], "avisos": [], "cilindros_supuestos": False}
    return calcular_materiales(taller_id, lineas, modelo, cilindros, repuestos_manuales,
                               usar_kits=modulo_activo(taller_id, "materiales_servicio"))


def registrar_materiales_en_orden(taller_id, reparacion_id, items: list[dict], registrado_en: str | None = None):
    """Descuenta del inventario y liga a la orden los materiales/repuestos dados.
    Lo usan el trabajador de la cola y la aprobación de cotizaciones.
    Idempotencia:
      - un material de kit del mismo trabajo no se descuenta dos veces;
      - un repuesto que ya entró por una cotización aprobada no se vuelve a
        descontar si después se menciona en el chat."""
    if not items:
        return
    try:
        ya_en_orden = supabase.table("reparacion_detalles").select("*").eq("reparacion_id", reparacion_id).execute().data or []
    except Exception:
        ya_en_orden = []
    for it in items:
        try:
            mismo = lambda x: str(x.get("inventario_id")) == str(it["inventario_id"])
            if it["origen"] == "kit" and any(
                    mismo(x) and x.get("origen") == "kit" and _sin_tildes(x.get("trabajo")) == _sin_tildes(it["trabajo"])
                    for x in ya_en_orden):
                continue
            if it["origen"] == "manual" and any(
                    mismo(x) and str(x.get("trabajo") or "").startswith("Cotización N°") for x in ya_en_orden):
                continue
            inv_actual = (supabase.table("inventario").select("cantidad").eq("id", it["inventario_id"])
                          .eq("taller_id", taller_id).limit(1).execute().data or [{}])[0]
            nueva_cant = max(0, int(inv_actual.get("cantidad") or 0) - int(it["cantidad"]))
            supabase.table("inventario").update({"cantidad": nueva_cant}).eq("id", it["inventario_id"]).eq("taller_id", taller_id).execute()
            fila = {
                "reparacion_id": reparacion_id,
                "inventario_id": it["inventario_id"],
                "cantidad": it["cantidad"],
                "precio_unitario": it["precio_unitario"],
                "origen": it["origen"], "trabajo": it["trabajo"], "incluido": it["incluido"],
            }
            if it.get("precio_lista") is not None:
                fila["precio_lista"] = it["precio_lista"]   # permite reportar descuentos
            if registrado_en:
                # Mismo instante que la fecha_salida si este mensaje cerró la orden:
                # así al reabrirla se sabe qué materiales vinieron con el cierre
                fila["registrado_en"] = registrado_en
            insertar_detalle_repuesto(fila)
            ya_en_orden.append(fila)
        except Exception as e_repuesto:
            # Un material con problema no tumba el resto
            print(f"No se pudo registrar el material {it.get('codigo')} de la orden {reparacion_id}: {e_repuesto}")


def total_materiales_cobrables(items: list[dict]) -> float:
    """Suma de materiales que se cobran aparte (los incluidos no suman al total)."""
    return round(sum(float(i.get("precio_unitario") or 0) * float(i.get("cantidad") or 0)
                     for i in items if not i.get("incluido")), 2)

def insertar_detalle_repuesto(fila: dict):
    """Inserta en reparacion_detalles; si faltan las columnas nuevas (migración
    2026-09-24 sin ejecutar), guarda sin ellas."""
    try:
        return supabase.table("reparacion_detalles").insert(fila).execute()
    except APIError as e:
        # registrado_en: migración 2026-10-07; precio_lista: 2026-10-05; origen/trabajo/incluido: 2026-09-24
        if "registrado_en" in str(e):
            return insertar_detalle_repuesto({k: v for k, v in fila.items() if k != "registrado_en"})
        if "precio_lista" in str(e):
            return insertar_detalle_repuesto({k: v for k, v in fila.items() if k != "precio_lista"})
        if any(c in str(e) for c in ("origen", "trabajo", "incluido")):
            return supabase.table("reparacion_detalles").insert(
                {k: v for k, v in fila.items() if k not in ("origen", "trabajo", "incluido", "precio_lista", "registrado_en")}).execute()
        raise


def devolver_materiales_de_cierre(taller_id, orden: dict, claves_trabajos_cierre: set[str]) -> list[str]:
    """Devuelve al stock y quita de la orden los materiales que trajo el cierre:
    los marcados con la hora del cierre (registrado_en) y los kits de los
    trabajos del cierre (órdenes cerradas antes de existir registrado_en)."""
    salida = _instante(orden.get("fecha_salida"))
    try:
        detalles = (supabase.table("reparacion_detalles").select("*, inventario(codigo, nombre)")
                    .eq("reparacion_id", orden["id"]).execute().data or [])
    except Exception as e:
        print(f"No se pudieron leer los materiales de la orden {orden['id']} al reabrir: {e}")
        return []
    devueltos = []
    for det in detalles:
        del_cierre = (salida and _instante(det.get("registrado_en")) == salida) or (
            det.get("origen") == "kit" and _sin_tildes(det.get("trabajo")).strip() in claves_trabajos_cierre)
        if not del_cierre or det.get("id") is None:
            continue
        try:
            borrado = (supabase.table("reparacion_detalles").delete().eq("id", det["id"])
                       .eq("reparacion_id", orden["id"]).execute().data or [])
            if not borrado:
                continue   # otro proceso ya lo quitó: no se devuelve dos veces al stock
            if det.get("inventario_id") is not None and modulo_activo(taller_id, "inventario"):
                inv = (supabase.table("inventario").select("cantidad").eq("id", det["inventario_id"])
                       .eq("taller_id", taller_id).limit(1).execute().data or [None])[0]
                if inv is not None:
                    nueva = int(inv.get("cantidad") or 0) + int(round(float(det.get("cantidad") or 0)))
                    supabase.table("inventario").update({"cantidad": nueva}).eq("id", det["inventario_id"]) \
                        .eq("taller_id", taller_id).execute()
            nombre = (det.get("inventario") or {}).get("nombre") or (det.get("inventario") or {}).get("codigo") or "material"
            devueltos.append(f"{_num(float(det.get('cantidad') or 0))} × {nombre}")
        except Exception as e:
            print(f"No se pudo devolver el material {det.get('id')} de la orden {orden['id']}: {e}")
    return devueltos
