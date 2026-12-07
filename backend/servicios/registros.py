"""
Aplicar un registro ya extraído por la IA: reparación (orden de trabajo),
gasto, ingreso de repuestos al inventario o devolución.

Lo usa el trabajador de la cola. Aquí solo están las reglas del negocio de
cada tipo de registro; el trabajador se encarga de leer la cola, llamar a la
IA y dejar el estado final del mensaje.
"""

from dataclasses import dataclass

from postgrest.exceptions import APIError

from backend.core.busqueda_repuestos import es_aplicacion_vacia
from backend.core.normalizacion import _sin_tildes, normalizar_kilometraje
from backend.repositorios import (
    gastos as repo_gastos,
    inventario as repo_inventario,
    reparaciones as repo_reparaciones,
)
from backend.servicios import ajustes_inventario
from backend.servicios import alertas as servicio_alertas
from backend.servicios.cola import ESTADO_COLA_INCOMPLETO
from backend.servicios.garantias import calcular_garantia
from backend.servicios.materiales import (
    materiales_segun_modulos,
    normalizar_cilindros,
    registrar_materiales_en_orden,
    total_materiales_cobrables,
)
from backend.servicios.modulos import modulo_activo
from backend.servicios.ordenes import (
    normalizar_trabajos_nuevos,
    texto_trabajos,
    total_trabajos,
    trabajos_de_orden,
    unir_trabajos,
    validar_orden_trabajo,
)
from backend.servicios.tecnicos import canonizar_tecnico


@dataclass
class ContextoMensaje:
    """Datos del mensaje de la cola que se está aplicando."""
    id_msj: object
    texto: str
    taller_id: object
    tiempo_actual: str
    mapa_tecnicos: dict[str, str]
    venia_validado: bool      # ya pasó por la ventana de validación de la app


@dataclass
class Desenlace:
    """Cómo queda el mensaje en la cola después de aplicarlo."""
    estado: str = "Procesado"
    nota: str | None = None
    pausa: bool = True        # False: estado final inmediato, sin esperar antes del siguiente


@dataclass
class OrdenAplicada:
    """Resultado de guardar la orden: qué trabajos agregó este mensaje."""
    reparacion_id: object = None
    lineas_para_kit: list | None = None   # trabajos nuevos de verdad (sus materiales se descuentan)
    lista_final: list | None = None       # todos los trabajos de la orden
    modelo: str = ""
    cilindros: object = None


# ==============================================================================
# ENTRADA: aplicar un registro según su tipo
# ==============================================================================
def aplicar_registro(resultado: dict, ctx: ContextoMensaje) -> Desenlace:
    tipo = resultado.get("tipo")

    # Plan sin inventario: un ingreso/devolución/ajuste de repuestos no se aplica
    if tipo in ("inventario", "devolucion", "ajuste") and not modulo_activo(ctx.taller_id, "inventario"):
        return Desenlace("Omitido (módulo no incluido)",
                         "El plan del taller no incluye Inventario de repuestos.", pausa=False)

    if tipo == "reparacion" and resultado.get("reparacion"):
        return aplicar_reparacion(resultado["reparacion"], ctx)
    if tipo == "gasto" and resultado.get("gasto"):
        return aplicar_gasto(resultado["gasto"], ctx)
    if tipo == "inventario" and resultado.get("inventario"):
        return aplicar_ingreso_inventario(resultado["inventario"], ctx)
    if tipo == "devolucion" and resultado.get("devolucion"):
        return aplicar_devolucion(resultado["devolucion"], ctx)
    if tipo == "ajuste" and resultado.get("ajuste"):
        return aplicar_ajuste(resultado["ajuste"], ctx)
    return Desenlace("Error (No clasificable)", pausa=False)


def aplicar_ajuste(d: dict, ctx: ContextoMensaje) -> Desenlace:
    """Corrección de un repuesto existente. Doble candado: debe venir validado desde
    la app (no extraído aquí por el trabajador) y con la confirmación del usuario."""
    if not (ctx.venia_validado and d.get("confirmado")):
        return Desenlace("Omitido (ajuste sin confirmar)",
                         "Los ajustes de inventario solo se aplican después de confirmarlos en la app.", pausa=False)
    aplicado, nota = ajustes_inventario.aplicar(ctx.taller_id, d, ctx.tiempo_actual)
    return Desenlace("Procesado" if aplicado else "Error (ajuste no aplicado)", nota, pausa=False)


# ==============================================================================
# REPARACIÓN (orden de trabajo)
# ==============================================================================
def aplicar_reparacion(d: dict, ctx: ContextoMensaje) -> Desenlace:
    placa = str(d.get("vehiculo", "")).strip()
    es_venta_mostrador = not placa or placa == "S/C"

    d, cierra, desenlace = _decidir_cierre(d, ctx)
    if not cierra:
        d["cobro"] = 0.0     # un ingreso/avance nunca registra cobro

    # Solo se guarda un técnico REGISTRADO, con su nombre oficial
    # (evita "Ninguno registrado", "jordy" vs "Jordy", nombres inventados)
    d["oficial"] = canonizar_tecnico(d.get("oficial"), ctx.mapa_tecnicos)
    nuevos = _lineas_del_mensaje(d, ctx)

    ultima_orden = None
    if placa and placa != "S/C":
        res_rep = repo_reparaciones.ultima_de_placa(ctx.taller_id, placa)
        ultima_orden = res_rep[0] if res_rep else None

    # Cierre duplicado: el mismo vehículo ya se cerró hoy y no hay orden abierta
    if cierra and ultima_orden and ultima_orden["estado"] == 'Terminado':
        if str(ultima_orden.get("fecha_salida") or "")[:10] == ctx.tiempo_actual[:10]:
            return Desenlace("Bloqueado (Duplicado)", pausa=False)

    if ultima_orden and ultima_orden["estado"] == 'Pendiente':
        aplicada = _agregar_a_orden_abierta(d, ctx, ultima_orden, nuevos, cierra)
    else:
        aplicada = _crear_orden(d, ctx, ultima_orden, nuevos, cierra, placa, es_venta_mostrador)

    if aplicada.reparacion_id:
        _registrar_materiales_y_cobro(d, ctx, aplicada, cierra)
        # Si el ingreso se confirmó pese a una alerta del cliente, la constancia
        # queda enlazada a la orden creada (no hace nada si no hubo alerta)
        servicio_alertas.enlazar_orden(ctx.taller_id, ctx.id_msj, aplicada.reparacion_id)
    return desenlace


def _decidir_cierre(d: dict, ctx: ContextoMensaje) -> tuple[dict, bool, Desenlace]:
    """
    ¿Se cierra la orden? SOLO si el usuario lo confirmó en la ventana de
    cierre (d["cierra"] True). Un mensaje que no pasó por la validación previa
    (la IA no respondía al enviarlo) NUNCA cierra: se aplica como avance y
    queda marcado para confirmar el cierre.
    """
    desenlace = Desenlace()
    cierra = d.get("cierra") is True
    if not ctx.venia_validado:
        _, _, ctx_msj = validar_orden_trabajo(d, ctx.taller_id, ctx.mapa_tecnicos, ctx.texto)
        if ctx_msj.get("es_cierre"):
            desenlace = Desenlace(
                ESTADO_COLA_INCOMPLETO,
                "El mensaje pedía cerrar la orden, pero llegó sin confirmar: se registró como avance. Vuelve a enviar el cierre.")
        d = {**d, "trabajos_nuevos": normalizar_trabajos_nuevos(d, ctx.taller_id)}
        if d.get("etapa") == "ingreso":
            d["trabajos_nuevos"], d["trabajo_realizado"] = [], ""
        cierra = False
    return d, cierra, desenlace


def _lineas_del_mensaje(d: dict, ctx: ContextoMensaje) -> list[dict]:
    """Trabajos que trae el mensaje, marcados con su mensaje y fecha."""
    return [{"descripcion": t["descripcion"], "precio": float(t.get("precio") or 0),
             "mensaje_id": str(ctx.id_msj), "fecha": ctx.tiempo_actual,
             **({"servicio_id": t["servicio_id"]} if t.get("servicio_id") is not None else {})}
            for t in (d.get("trabajos_nuevos") or []) if str(t.get("descripcion") or "").strip()]


def _agregar_a_orden_abierta(d: dict, ctx: ContextoMensaje, ultima_orden: dict,
                             nuevos: list[dict], cierra: bool) -> OrdenAplicada:
    """Orden ABIERTA: se agregan trabajos (y se cierra solo si se confirmó)."""
    # Normalización estricta de Cédula y Banco a string plano
    cedula_extraida = str(d.get("cedula") or "").strip()
    banco_extraido = str(d.get("banco") or "").strip()

    # Idempotencia: si este mensaje ya se aplicó (reintento), no se duplican trabajos
    existentes = trabajos_de_orden(ultima_orden)
    ya_aplicado = any(str(t.get("mensaje_id")) == str(ctx.id_msj) for t in existentes)
    lista_trabajos = existentes if ya_aplicado else unir_trabajos(existentes, nuevos)
    claves_previas = {_sin_tildes(t["descripcion"]).strip() for t in existentes}
    lineas_para_kit = [] if ya_aplicado else [t for t in nuevos if _sin_tildes(t["descripcion"]).strip() not in claves_previas]
    trabajo_final = texto_trabajos(lista_trabajos)

    motivo_bd = ultima_orden.get("motivo", "") or ""
    motivo_ia = d.get("motivo", "") or ""
    motivo_final = f"{motivo_bd} | {motivo_ia}".strip(" |") if motivo_bd and motivo_ia and motivo_ia not in motivo_bd else (motivo_ia or motivo_bd)

    # FUNCIÓN DE HERENCIA (prioriza el dato nuevo válido)
    def _heredar_o_actualizar(campo, valor_nuevo):
        val_str = str(valor_nuevo or "").strip()
        val_antiguo = str(ultima_orden.get(campo) or "").strip()
        return val_str if val_str and val_str.lower() != "none" else val_antiguo

    datos_actualizar = {
        "motivo": motivo_final,
        "trabajos": lista_trabajos,
        "trabajo_realizado": trabajo_final,
        "cliente": _heredar_o_actualizar("cliente", d.get("cliente")),
        "cedula": _heredar_o_actualizar("cedula", cedula_extraida),
        "telefono": _heredar_o_actualizar("telefono", d.get("telefono")),
        "oficial": _heredar_o_actualizar("oficial", d.get("oficial")),
        "modelo": _heredar_o_actualizar("modelo", d.get("modelo")),
        "color": _heredar_o_actualizar("color", d.get("color")),
        "anio": _heredar_o_actualizar("anio", d.get("anio")),
        "cilindraje": _heredar_o_actualizar("cilindraje", d.get("cilindraje")),
        "kilometraje": normalizar_kilometraje(d.get("kilometraje")) or ultima_orden.get("kilometraje"),
        "cilindros": normalizar_cilindros(d.get("cilindros")) or ultima_orden.get("cilindros"),
        "metodo_pago": _heredar_o_actualizar("metodo_pago", d.get("metodo_pago")),
        "banco": _heredar_o_actualizar("banco", banco_extraido),
    }

    if cierra:
        datos_actualizar["estado"] = "Terminado"
        datos_actualizar["fecha_salida"] = ctx.tiempo_actual
        # Motivo tal como estaba antes de este cierre: si se reabre la
        # orden, se restaura (lo que agregó el mensaje de cierre se descarta)
        datos_actualizar["motivo_antes_cierre"] = motivo_bd
        # Cobro: el dicho en el cierre o, si no, la suma de los trabajos
        datos_actualizar["cobro"] = float(d.get("cobro") or 0) or total_trabajos(lista_trabajos)
        # Garantía que se entrega con este trabajo
        datos_actualizar.update(calcular_garantia(ctx.taller_id, trabajo_final, datos_actualizar["kilometraje"],
                                                  d.get("garantia_dias"), d.get("garantia_km")))
    else:
        datos_actualizar["estado"] = "Pendiente"

    repo_reparaciones.guardar("update", datos_actualizar, ultima_orden["id"])
    return OrdenAplicada(ultima_orden["id"], lineas_para_kit, lista_trabajos,
                         datos_actualizar["modelo"], datos_actualizar["cilindros"])


def _crear_orden(d: dict, ctx: ContextoMensaje, ultima_orden: dict | None, nuevos: list[dict],
                 cierra: bool, placa: str, es_venta_mostrador: bool) -> OrdenAplicada:
    """No hay orden abierta: se crea una nueva (heredando datos de la anterior)."""
    cedula_extraida = str(d.get("cedula") or "").strip()
    banco_extraido = str(d.get("banco") or "").strip()

    estado_nuevo = 'Terminado' if cierra else 'Pendiente'
    fecha_sal = ctx.tiempo_actual if cierra else None
    trabajo_final = texto_trabajos(nuevos) or (str(d.get("trabajo_realizado") or "") if cierra else "")
    cobro_final = (float(d.get("cobro") or 0) or total_trabajos(nuevos)) if cierra else 0.0

    def _heredar(campo, valor_nuevo):
        val_str = str(valor_nuevo or "").strip()
        if val_str and val_str.lower() != "none":
            return val_str
        return str(ultima_orden.get(campo) or "").strip() if ultima_orden else ""

    garantia_nueva = (calcular_garantia(ctx.taller_id, trabajo_final, d.get("kilometraje"),
                                        d.get("garantia_dias"), d.get("garantia_km"))
                      if cierra and not es_venta_mostrador else {})
    aplicada = OrdenAplicada(None, nuevos, nuevos)
    try:
        insertada = repo_reparaciones.guardar("insert", {
            "taller_id": ctx.taller_id,
            "vehiculo": placa if placa else "S/C",
            "modelo": _heredar("modelo", d.get("modelo")),
            "color": _heredar("color", d.get("color")),
            "anio": _heredar("anio", d.get("anio")),
            "cilindraje": _heredar("cilindraje", d.get("cilindraje")),
            "kilometraje": normalizar_kilometraje(d.get("kilometraje")),
            "cilindros": normalizar_cilindros(d.get("cilindros")) or (ultima_orden or {}).get("cilindros"),
            "cliente": _heredar("cliente", d.get("cliente")),
            "cedula": _heredar("cedula", cedula_extraida),
            "telefono": _heredar("telefono", d.get("telefono")),
            "motivo": d.get("motivo", ""),
            "trabajos": nuevos,
            "trabajo_realizado": trabajo_final,
            "oficial": d.get("oficial", ""),
            "cobro": cobro_final,
            "metodo_pago": d.get("metodo_pago", "") if cierra else "",
            "banco": banco_extraido if cierra else "",
            "fecha_hora": ctx.tiempo_actual,
            "fecha_salida": fecha_sal,
            "estado": estado_nuevo,
            "mensaje_id": ctx.id_msj,
            **garantia_nueva
        })
        if insertada.data:
            aplicada.reparacion_id = insertada.data[0]["id"]
    except APIError as e:
        if e.code == "23505":
            print(f"Mensaje {ctx.id_msj} ya había creado esta reparación antes, no se duplica.")
        else:
            raise
    # Modelo y motor para calcular los materiales de la orden nueva
    aplicada.modelo = d.get("modelo") or (ultima_orden or {}).get("modelo") or ""
    aplicada.cilindros = normalizar_cilindros(d.get("cilindros")) or (ultima_orden or {}).get("cilindros")
    return aplicada


def _registrar_materiales_y_cobro(d: dict, ctx: ContextoMensaje, aplicada: OrdenAplicada, cierra: bool) -> None:
    """
    Descuento de inventario + detalle de repuestos usados en esta orden.
    Se hace después de guardar la orden porque recién entonces está su id real
    para dejar el detalle en reparacion_detalles, con el precio de venta de cada
    repuesto al momento de usarlo (alimenta el PNG de la orden y el descuento
    de repuestos al calcular la comisión). Se descuentan en cualquier etapa:
      - kits del catálogo de los trabajos que agrega este mensaje
      - repuestos nombrados en el mensaje (si nombra uno del kit, manda el mensaje)
    """
    materiales = materiales_segun_modulos(ctx.taller_id, aplicada.lineas_para_kit, aplicada.modelo, aplicada.cilindros,
                                          [r for r in (d.get("repuestos_usados") or []) if isinstance(r, dict)])
    registrar_materiales_en_orden(ctx.taller_id, aplicada.reparacion_id, materiales["items"],
                                  registrado_en=ctx.tiempo_actual)

    # Al cerrar sin monto dicho: cobro = trabajos + materiales que se cobran aparte
    if cierra and not float(d.get("cobro") or 0):
        try:
            detalles = repo_reparaciones.detalles(aplicada.reparacion_id)
            cobro_total = round(total_trabajos(aplicada.lista_final) + total_materiales_cobrables(
                [{**x, "incluido": bool(x.get("incluido"))} for x in detalles]), 2)
            if cobro_total > 0:
                repo_reparaciones.fijar_cobro(ctx.taller_id, aplicada.reparacion_id, cobro_total)
        except Exception as e_cobro:
            print(f"No se pudo recalcular el cobro de la orden {aplicada.reparacion_id}: {e_cobro}")


# ==============================================================================
# GASTO, INGRESO DE REPUESTOS Y DEVOLUCIÓN
# ==============================================================================
def aplicar_gasto(d: dict, ctx: ContextoMensaje) -> Desenlace:
    try:
        repo_gastos.registrar({
            "taller_id": ctx.taller_id,
            "monto": d.get("monto", 0.0),
            "motivo": d.get("motivo", ""),
            "vehiculo": d.get("vehiculo", "N/A"),
            "responsable": d.get("responsable", ""),
            "fecha_hora": ctx.tiempo_actual,
            "mensaje_id": ctx.id_msj
        })
    except APIError as e:
        if e.code == "23505":
            print(f"Mensaje {ctx.id_msj} ya había creado este gasto antes, no se duplica.")
        else:
            raise
    return Desenlace()


def _numero(valor) -> float:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return 0.0


def _entero(valor) -> int:
    try:
        return int(float(valor))
    except (TypeError, ValueError):
        return 0


def aplicar_ingreso_inventario(d: dict, ctx: ContextoMensaje) -> Desenlace:
    """Suma al stock si el código ya existe; si no, crea el repuesto."""
    inv_res = repo_inventario.existencias_por_codigo(ctx.taller_id, d.get("codigo", "S/C"))

    # Un ingreso nunca resta: si la IA entregó una cantidad negativa, no se toca el stock
    cantidad = max(0, _entero(d.get("cantidad")))

    if inv_res:
        rep_existente = inv_res[0]
        nueva_cantidad = rep_existente["cantidad"] + cantidad
        cambios = {"cantidad": nueva_cantidad, "fecha_actualizacion": ctx.tiempo_actual}
        # Precios y proveedor solo se actualizan si el mensaje los trae. Antes, "llegaron
        # 2 cac003 más" (sin precios) dejaba el costo y el precio de venta en 0.
        if _numero(d.get("costo")) > 0:
            cambios["costo"] = _numero(d.get("costo"))
        if _numero(d.get("precio_venta")) > 0:
            cambios["precio_venta"] = _numero(d.get("precio_venta"))
        proveedor = str(d.get("proveedor") or "").strip()
        if proveedor and proveedor.lower() != "general":
            cambios["proveedor"] = proveedor
        # Si el repuesto estaba sin aplicación ("General") y ahora el mensaje dice para
        # qué vehículo es, se completa; una aplicación ya cargada no se pisa.
        nueva_aplicacion = str(d.get("aplicacion") or "").strip()
        if es_aplicacion_vacia(rep_existente.get("aplicacion")) and not es_aplicacion_vacia(nueva_aplicacion):
            cambios["aplicacion"] = nueva_aplicacion
        repo_inventario.actualizar(rep_existente["id"], cambios)
    else:
        try:
            repo_inventario.crear({
                "taller_id": ctx.taller_id,
                "codigo": d.get("codigo", "S/C"),
                "nombre": d.get("nombre", ""),
                "marca": d.get("marca", ""),
                "proveedor": d.get("proveedor", "General"),
                "aplicacion": str(d.get("aplicacion") or "").strip() or "General",
                "cantidad": cantidad,
                "costo": d.get("costo", 0.0),
                "precio_venta": d.get("precio_venta", 0.0),
                "fecha_actualizacion": ctx.tiempo_actual,
                "mensaje_id": ctx.id_msj
            })
        except APIError as e:
            if e.code == "23505":
                print(f"Mensaje {ctx.id_msj} ya había creado este repuesto antes, no se duplica.")
            else:
                raise
    return Desenlace()


def aplicar_devolucion(d: dict, ctx: ContextoMensaje) -> Desenlace:
    """Reingresa unidades al stock de un repuesto que ya existe."""
    inv_res = repo_inventario.existencias_por_codigo(ctx.taller_id, d.get("codigo", "S/C"))
    if not inv_res:
        return Desenlace("Error (Repuesto no encontrado)", pausa=False)
    rep = inv_res[0]
    nueva_cantidad = rep["cantidad"] + d.get("cantidad", 0)
    repo_inventario.actualizar(rep["id"], {
        "cantidad": nueva_cantidad,
        "fecha_actualizacion": ctx.tiempo_actual
    })
    return Desenlace()
