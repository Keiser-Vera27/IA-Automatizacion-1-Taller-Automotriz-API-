"""
Materiales por servicio: kits que se calculan según el vehículo y se
descuentan (o devuelven) del inventario.
"""

from backend.core.normalizacion import _entero_o_none, _num, _sin_tildes
from backend.core.tiempo import _instante
from backend.repositorios import (
    catalogo as repo_catalogo,
    inventario as repo_inventario,
    reparaciones as repo_reparaciones,
)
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
    servicio_ids = sorted({l.get("servicio_id") for l in lineas if l.get("servicio_id") is not None}, key=str)

    kit_rows, incluidos = _kits_de_servicios(taller_id, servicio_ids) if (servicio_ids and usar_kits) else ([], {})
    inv_por_id, inv_por_codigo = _inventario_involucrado(taller_id, kit_rows, repuestos_manuales)
    ids_manuales = {str(inv_por_codigo[str(r["codigo"])]["id"]) for r in repuestos_manuales if str(r["codigo"]) in inv_por_codigo}

    items, supuesto = _materiales_de_kits(lineas, kit_rows, incluidos, inv_por_id, ids_manuales, modelo, cilindros)
    items += _repuestos_nombrados(repuestos_manuales, inv_por_codigo)
    avisos = _avisos_de_stock(items, inv_por_id)
    if supuesto:
        avisos.append(f"No se conoce el número de cilindros: se calcularon materiales para {CILINDROS_SUPUESTOS}.")
    return {"items": items, "avisos": avisos, "cilindros_supuestos": supuesto}


def _kits_de_servicios(taller_id, servicio_ids: list) -> tuple[list[dict], dict[str, bool]]:
    """Materiales de los servicios y si cada servicio los incluye en su precio."""
    kit_rows, incluidos = [], {}
    try:
        kit_rows = repo_catalogo.materiales_de_servicios(taller_id, servicio_ids)
        for sv in repo_catalogo.materiales_incluidos(taller_id, servicio_ids):
            incluidos[str(sv["id"])] = sv.get("materiales_incluidos") is not False
    except Exception as e:
        print(f"Materiales por servicio no disponibles (¿falta la migración 2026-09-24?): {e}")
        kit_rows = []
    return kit_rows, incluidos


def _inventario_involucrado(taller_id, kit_rows: list[dict], repuestos_manuales: list[dict]):
    """Inventario de los kits y de los repuestos nombrados, en una sola consulta
    por tipo de clave. Devuelve (por id, por código)."""
    inv_por_id, inv_por_codigo = {}, {}
    ids_inv = sorted({r["inventario_id"] for r in kit_rows}, key=str)
    if ids_inv:
        for f in repo_inventario.por_ids(taller_id, ids_inv):
            inv_por_id[str(f["id"])] = f
    codigos = sorted({str(r["codigo"]) for r in repuestos_manuales})
    if codigos:
        for f in repo_inventario.por_codigos(taller_id, codigos):
            inv_por_codigo[str(f["codigo"])] = f
            inv_por_id.setdefault(str(f["id"]), f)
    return inv_por_id, inv_por_codigo


def _elegir_materiales_del_kit(filas: list[dict], modelo_n: str) -> dict[str, dict]:
    """Materiales generales del servicio + la variante de modelo más específica
    (la variante gana sobre el general del mismo repuesto)."""
    generales = [r for r in filas if not str(r.get("modelo") or "").strip()]
    variantes = [r for r in filas if str(r.get("modelo") or "").strip() and _sin_tildes(r["modelo"]).strip() in modelo_n]
    if variantes:
        mas_especifica = max(len(_sin_tildes(r["modelo"]).strip()) for r in variantes)
        variantes = [r for r in variantes if len(_sin_tildes(r["modelo"]).strip()) == mas_especifica]
    elegidas = {str(r["inventario_id"]): r for r in generales}
    elegidas.update({str(r["inventario_id"]): r for r in variantes})
    return elegidas


def _materiales_de_kits(lineas, kit_rows, incluidos, inv_por_id, ids_manuales, modelo, cilindros):
    """Materiales que consume cada trabajo según el kit de su servicio.
    Devuelve (items, se_supusieron_cilindros)."""
    items, supuesto = [], False
    n_cil = normalizar_cilindros(cilindros)
    modelo_n = _sin_tildes(modelo)
    for linea in lineas:
        sid = linea.get("servicio_id")
        if sid is None:
            continue
        elegidas = _elegir_materiales_del_kit([r for r in kit_rows if str(r["servicio_id"]) == str(sid)], modelo_n)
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
    return items, supuesto


def _repuestos_nombrados(repuestos_manuales: list[dict], inv_por_codigo: dict) -> list[dict]:
    """Repuestos que el mensaje nombró, al precio acordado (o al de lista)."""
    items = []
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
    return items


def _avisos_de_stock(items: list[dict], inv_por_id: dict) -> list[str]:
    """Avisos cuando no alcanza el stock (no bloquean el trabajo)."""
    avisos = []
    necesario: dict[str, int] = {}
    for it in items:
        necesario[str(it["inventario_id"])] = necesario.get(str(it["inventario_id"]), 0) + it["cantidad"]
    for inv_id, cant in necesario.items():
        inv = inv_por_id.get(inv_id) or {}
        stock = inv.get("cantidad")
        if stock is not None and cant > stock:
            avisos.append(f"Solo quedan {stock} de {inv.get('nombre') or inv.get('codigo')} ({inv.get('codigo')}); se necesitan {cant}.")
    return avisos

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
        ya_en_orden = repo_reparaciones.detalles(reparacion_id)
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
            inv_actual = repo_inventario.obtener(taller_id, it["inventario_id"], "cantidad") or {}
            nueva_cant = max(0, int(inv_actual.get("cantidad") or 0) - int(it["cantidad"]))
            repo_inventario.fijar_cantidad(taller_id, it["inventario_id"], nueva_cant)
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
            repo_reparaciones.insertar_detalle(fila)
            ya_en_orden.append(fila)
        except Exception as e_repuesto:
            # Un material con problema no tumba el resto
            print(f"No se pudo registrar el material {it.get('codigo')} de la orden {reparacion_id}: {e_repuesto}")


def total_materiales_cobrables(items: list[dict]) -> float:
    """Suma de materiales que se cobran aparte (los incluidos no suman al total)."""
    return round(sum(float(i.get("precio_unitario") or 0) * float(i.get("cantidad") or 0)
                     for i in items if not i.get("incluido")), 2)

def devolver_materiales_de_cierre(taller_id, orden: dict, claves_trabajos_cierre: set[str]) -> list[str]:
    """Devuelve al stock y quita de la orden los materiales que trajo el cierre:
    los marcados con la hora del cierre (registrado_en) y los kits de los
    trabajos del cierre (órdenes cerradas antes de existir registrado_en)."""
    salida = _instante(orden.get("fecha_salida"))
    try:
        detalles = repo_reparaciones.detalles_con_inventario(orden["id"])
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
            borrado = repo_reparaciones.quitar_detalle(orden["id"], det["id"])
            if not borrado:
                continue   # otro proceso ya lo quitó: no se devuelve dos veces al stock
            if det.get("inventario_id") is not None and modulo_activo(taller_id, "inventario"):
                inv = repo_inventario.obtener(taller_id, det["inventario_id"], "cantidad")
                if inv is not None:
                    nueva = int(inv.get("cantidad") or 0) + int(round(float(det.get("cantidad") or 0)))
                    repo_inventario.fijar_cantidad(taller_id, det["inventario_id"], nueva)
            nombre = (det.get("inventario") or {}).get("nombre") or (det.get("inventario") or {}).get("codigo") or "material"
            devueltos.append(f"{_num(float(det.get('cantidad') or 0))} × {nombre}")
        except Exception as e:
            print(f"No se pudo devolver el material {det.get('id')} de la orden {orden['id']}: {e}")
    return devueltos
