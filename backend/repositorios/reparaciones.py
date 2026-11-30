"""
Repositorio de órdenes de trabajo (tablas 'reparaciones' y 'reparacion_detalles').

Es el único lugar que conoce cómo están guardadas las órdenes. Si cambia una
columna, solo se toca este archivo.

Nota sobre el cliente: casi todas las consultas usan el cliente admin porque
los JOIN a reparacion_detalles/inventario no tienen política RLS de SELECT.
Todas siguen aisladas por taller con .eq("taller_id", ...).
"""

from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.consultas import _paginar

# Columnas reutilizadas en varias consultas
COLUMNAS_BUSQUEDA = "id, vehiculo, modelo, cliente, cedula, telefono, fecha_hora, estado"
COLUMNAS_GARANTIA_VIGENTE = "id, vehiculo, trabajo_realizado, oficial, fecha_salida, garantia_vence, garantia_km_limite"
COLUMNAS_RECLAMO = ("id, vehiculo, cliente, fecha_salida, detalle_cierre, garantia_orden_origen, garantia_causa, "
                    "garantia_costo, reclamo_proveedor_estado, reclamo_proveedor_nombre, reclamo_proveedor_monto")
CON_DETALLES = "*, reparacion_detalles(*, inventario(codigo, nombre))"

# Columnas nuevas de garantía/kilometraje: si la migración aún no se ejecutó,
# se guarda la orden sin ellas en lugar de fallar.
COLUMNAS_GARANTIA = ("kilometraje", "garantia_dias", "garantia_km", "garantia_vence",
                     "garantia_km_limite", "garantia_servicio", "trabajos", "cilindros")


# ==============================================================================
# ESCRITURA DE ÓRDENES
# ==============================================================================
def guardar(operacion: str, datos: dict, id_orden=None):
    """Inserta ("insert") o actualiza ("update") una orden. Si faltan columnas
    de migraciones nuevas, guarda sin ellas en vez de fallar."""
    def ejecutar(payload):
        tabla = supabase.table("reparaciones")
        if operacion == "insert":
            return tabla.insert(payload).execute()
        return tabla.update(payload).eq("id", id_orden).execute()
    try:
        return ejecutar(datos)
    except APIError as e:
        # Migración 2026-10-07 sin ejecutar: se guarda igual, solo sin esa columna
        if "motivo_antes_cierre" in str(e) and "motivo_antes_cierre" in datos:
            print("Aviso: falta la columna reparaciones.motivo_antes_cierre (migración 2026-10-07).")
            return guardar(operacion, {k: v for k, v in datos.items() if k != "motivo_antes_cierre"}, id_orden)
        if any(c in str(e) for c in COLUMNAS_GARANTIA):
            print("Aviso: faltan columnas de garantía/kilometraje (ejecuta la migración 2026-09-23e). Se guarda sin ellas.")
            return ejecutar({k: v for k, v in datos.items() if k not in COLUMNAS_GARANTIA})
        raise


def fijar_cobro(taller_id, reparacion_id, cobro: float) -> None:
    supabase.table("reparaciones").update({"cobro": cobro}).eq("id", reparacion_id).eq("taller_id", taller_id).execute()


def actualizar_si_estado(taller_id, reparacion_id, estado_esperado: str, cambios: dict) -> list[dict]:
    """Actualiza la orden solo si sigue en 'estado_esperado' (evita que dos
    clics a la vez la cambien dos veces). Devuelve las filas cambiadas."""
    return (supabase.table("reparaciones").update(cambios)
            .eq("id", reparacion_id).eq("taller_id", taller_id).eq("estado", estado_esperado).execute()).data


def actualizar_reclamo_proveedor(taller_id, reparacion_id, cambios: dict) -> list[dict]:
    """Solo cambia órdenes que tienen un reclamo al proveedor."""
    return (supabase.table("reparaciones")
            .update(cambios)
            .eq("id", reparacion_id).eq("taller_id", taller_id)
            .not_.is_("reclamo_proveedor_estado", "null")
            .execute()).data


# ==============================================================================
# LECTURA DE UNA ORDEN
# ==============================================================================
def obtener(taller_id, reparacion_id, columnas: str = "*") -> list[dict]:
    """La orden pedida (lista con 0 o 1 elemento)."""
    return (supabase.table("reparaciones").select(columnas)
            .eq("id", reparacion_id).eq("taller_id", taller_id).limit(1).execute()).data


def ultima_de_placa(taller_id, placa: str) -> list[dict]:
    """Orden más reciente (por id) de un vehículo."""
    return (supabase.table("reparaciones").select("*").eq("vehiculo", placa)
            .eq("taller_id", taller_id).order("id", desc=True).limit(1).execute()).data


def ultima_de_placa_con_detalles(taller_id, placa: str) -> list[dict]:
    """Orden más reciente (por fecha) de un vehículo, con sus repuestos anidados."""
    return (
        supabase.table("reparaciones")
        .select(CON_DETALLES)
        .eq("vehiculo", placa)
        .eq("taller_id", taller_id)
        .order("fecha_hora", desc=True)
        .limit(1)
        .execute()
    ).data


def abierta_de_placa(taller_id, placa) -> list[dict]:
    return (supabase.table("reparaciones").select("id")
            .eq("taller_id", taller_id).eq("vehiculo", placa).eq("estado", "Pendiente")
            .limit(1).execute()).data


# ==============================================================================
# LISTADOS DE ÓRDENES
# ==============================================================================
def pendientes_con_detalles(taller_id) -> list[dict]:
    return (
        supabase.table("reparaciones")
        .select(CON_DETALLES)
        .eq("taller_id", taller_id)
        .eq("estado", "Pendiente")
        .execute()
    ).data


def terminadas_con_detalles(taller_id, inicio: str, fin: str) -> list[dict]:
    return (
        supabase.table("reparaciones")
        .select(CON_DETALLES)
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio)
        .lte("fecha_salida", fin)
        .execute()
    ).data


def cerradas_sin_cobro(taller_id, estado_sin_cobro: str, inicio: str, fin: str, columnas: str,
                       ordenar: bool = False) -> list[dict]:
    consulta = (supabase.table("reparaciones").select(columnas)
                .eq("taller_id", taller_id).eq("estado", estado_sin_cobro)
                .gte("fecha_salida", inicio).lte("fecha_salida", fin))
    if ordenar:
        consulta = consulta.order("fecha_salida")
    return consulta.execute().data or []


def cerradas_del_dia(taller_id, estados: list[str], inicio: str, fin: str, maximo: int) -> list[dict]:
    """Órdenes cerradas (con o sin cobro) en un rango, con sus repuestos."""
    return _paginar(lambda: supabase.table("reparaciones")
                    .select(CON_DETALLES)
                    .eq("taller_id", taller_id)
                    .in_("estado", estados)
                    .gte("fecha_salida", inicio)
                    .lte("fecha_salida", fin)
                    .order("fecha_salida"), maximo=maximo)


def terminadas_para_caja(taller_id, inicio: str, fin: str) -> list[dict]:
    """Órdenes terminadas del día con lo necesario para el cuadre de caja."""
    return (
        supabase.table("reparaciones")
        .select("vehiculo, cliente, modelo, oficial, trabajo_realizado, cobro, metodo_pago, banco, "
                "fecha_hora, fecha_salida, reparacion_detalles(cantidad, precio_unitario)")
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio)
        .lte("fecha_salida", fin)
        .order("fecha_salida")   # cronológico: de la mañana a la noche
        .execute()
    ).data or []


def terminadas_para_comisiones(taller_id, inicio: str, fin: str, columnas: str) -> list[dict]:
    """Órdenes terminadas en un rango (ranking anual y liquidación)."""
    return (
        supabase.table("reparaciones")
        .select(columnas)
        .eq("taller_id", taller_id)
        .eq("estado", "Terminado")
        .gte("fecha_salida", inicio)
        .lte("fecha_salida", fin)
        .execute()
    ).data


def terminadas_previas_de_placa(taller_id, placa: str, limite: int = 10) -> list[dict]:
    return (supabase.table("reparaciones")
            .select("*, reparacion_detalles(cantidad, precio_unitario, inventario(codigo, nombre, proveedor))")
            .eq("taller_id", taller_id).eq("vehiculo", placa).eq("estado", "Terminado")
            .order("fecha_salida", desc=True).limit(limite).execute()).data or []


def historial_de_placa(db, taller_id, placa: str, limite: int = 10) -> list[dict]:
    """Últimas órdenes cuya placa contiene el texto (cliente con RLS)."""
    return (
        db.table("reparaciones")
        .select("*")
        .eq("taller_id", taller_id)
        .ilike("vehiculo", f"%{placa}%")
        .order("fecha_hora", desc=True)
        .limit(limite)
        .execute()
    ).data


def ficha_de_placa(taller_id, placa: str, maximo: int) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones")
                    .select(CON_DETALLES)
                    .eq("taller_id", taller_id).eq("vehiculo", placa)
                    .order("id", desc=True), maximo=maximo)


def buscar_por_campo(taller_id, campo: str, valor: str, limite: int = 200) -> list[dict]:
    """Órdenes cuyo 'campo' contiene 'valor' (búsqueda de vehículos)."""
    return (supabase.table("reparaciones").select(COLUMNAS_BUSQUEDA)
            .eq("taller_id", taller_id).ilike(campo, f"%{valor}%")
            .order("id", desc=True).limit(limite).execute().data or [])


def todas_para_busqueda(taller_id) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones").select(COLUMNAS_BUSQUEDA)
                    .eq("taller_id", taller_id).order("id", desc=True))


def abiertas(taller_id) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones")
                    .select("id, vehiculo, cliente, modelo, motivo, oficial, fecha_hora")
                    .eq("taller_id", taller_id).eq("estado", "Pendiente"))


def cerradas_para_resumen(taller_id, estados: list[str], inicio: str, fin: str) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones")
                    .select("id, estado, cobro, fecha_salida, trabajos, trabajo_realizado, motivo_cierre")
                    .eq("taller_id", taller_id)
                    .in_("estado", estados)
                    .gte("fecha_salida", inicio).lte("fecha_salida", fin))


def consumo_de_repuestos_desde(taller_id, desde: str) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones")
                    .select("id, fecha_hora, reparacion_detalles(inventario_id, cantidad)")
                    .eq("taller_id", taller_id).gte("fecha_hora", desde))


def del_taller_para_panel(taller_id) -> list[dict]:
    return supabase.table("reparaciones").select("vehiculo, cliente, fecha_hora").eq("taller_id", taller_id).execute().data


def talleres_con_ingresos_desde(desde: str) -> list[dict]:
    """taller_id de todas las órdenes ingresadas desde una fecha (todos los talleres)."""
    return supabase.table("reparaciones").select("taller_id").gte("fecha_hora", desde).execute().data


def ingresos_de_todos_desde(desde: str) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones").select("taller_id, fecha_hora").gte("fecha_hora", desde).order("id"))


# ==============================================================================
# GARANTÍAS
# ==============================================================================
def con_garantia_vigente(taller_id, placa: str, desde: str) -> list[dict]:
    return (supabase.table("reparaciones").select(COLUMNAS_GARANTIA_VIGENTE)
            .eq("taller_id", taller_id).eq("vehiculo", placa).eq("estado", "Terminado")
            .gte("garantia_vence", desde)
            .order("fecha_salida", desc=True).limit(20).execute()).data or []


def con_garantia_vigente_lote(taller_id, placas: list[str], desde: str) -> list[dict]:
    return (supabase.table("reparaciones").select(COLUMNAS_GARANTIA_VIGENTE)
            .eq("taller_id", taller_id).eq("estado", "Terminado")
            .in_("vehiculo", placas).gte("garantia_vence", desde)
            .order("fecha_salida", desc=True).execute()).data or []


def entregadas_con_garantia(taller_id, inicio: str, fin: str) -> list[dict]:
    return (supabase.table("reparaciones")
            .select("id, oficial, trabajo_realizado, garantia_servicio")
            .eq("taller_id", taller_id).eq("estado", "Terminado").gt("garantia_dias", 0)
            .gte("fecha_salida", inicio).lte("fecha_salida", fin)
            .execute()).data or []


def reclamos_de_garantia(taller_id, inicio: str, fin: str) -> list[dict]:
    return (supabase.table("reparaciones")
            .select(COLUMNAS_RECLAMO)
            .eq("taller_id", taller_id).not_.is_("garantia_orden_origen", "null")
            .gte("fecha_salida", inicio).lte("fecha_salida", fin)
            .order("fecha_salida", desc=True)
            .execute()).data or []


def costos_de_reclamos(taller_id, inicio: str, fin: str) -> list[dict]:
    return _paginar(lambda: supabase.table("reparaciones").select("id, garantia_costo")
                    .eq("taller_id", taller_id).not_.is_("garantia_orden_origen", "null")
                    .gte("fecha_salida", inicio).lte("fecha_salida", fin))


def reclamos_pendientes_con_proveedor(taller_id) -> list[dict]:
    return (supabase.table("reparaciones")
            .select(COLUMNAS_RECLAMO)
            .eq("taller_id", taller_id).eq("reclamo_proveedor_estado", "Pendiente")
            .execute()).data or []


def origenes_de_reclamos(taller_id, ids: list) -> list[dict]:
    return (supabase.table("reparaciones")
            .select("id, oficial, trabajo_realizado, garantia_servicio, fecha_salida, "
                    "reparacion_detalles(cantidad, inventario(codigo, nombre, proveedor))")
            .eq("taller_id", taller_id).in_("id", ids).execute()).data or []


# ==============================================================================
# CONTEOS
# ==============================================================================
def contar_ingresadas(taller_id, inicio: str, fin: str) -> int:
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).gte("fecha_hora", inicio).lte("fecha_hora", fin)
            .limit(1).execute()).count or 0


def contar_pendientes(taller_id) -> int:
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Pendiente")
            .limit(1).execute()).count or 0


def contar_pendientes_hasta(taller_id, fin: str) -> int:
    """Órdenes que ingresaron hasta 'fin' y siguen pendientes."""
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Pendiente")
            .lte("fecha_hora", fin).limit(1).execute()).count or 0


def contar_salidas_posteriores(taller_id, fin: str) -> int:
    """Órdenes que ingresaron hasta 'fin' pero salieron después."""
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).neq("estado", "Pendiente")
            .lte("fecha_hora", fin).gt("fecha_salida", fin).limit(1).execute()).count or 0


def contar_garantias_vigentes(taller_id, desde: str) -> int:
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Terminado")
            .gte("garantia_vence", desde).limit(1).execute()).count or 0


def contar_entregadas_con_garantia(taller_id, inicio: str, fin: str) -> int:
    return (supabase.table("reparaciones").select("id", count="exact")
            .eq("taller_id", taller_id).eq("estado", "Terminado").gt("garantia_dias", 0)
            .gte("fecha_salida", inicio).lte("fecha_salida", fin).limit(1).execute()).count or 0


# ==============================================================================
# REPUESTOS DE CADA ORDEN (reparacion_detalles)
# ==============================================================================
def detalles(reparacion_id) -> list[dict]:
    return supabase.table("reparacion_detalles").select("*").eq("reparacion_id", reparacion_id).execute().data or []


def detalles_con_inventario(reparacion_id) -> list[dict]:
    return (supabase.table("reparacion_detalles").select("*, inventario(codigo, nombre)")
            .eq("reparacion_id", reparacion_id).execute().data or [])


def quitar_detalle(reparacion_id, detalle_id) -> list[dict]:
    """Borra un repuesto de la orden; devuelve lo borrado (vacío si ya no estaba)."""
    return (supabase.table("reparacion_detalles").delete().eq("id", detalle_id)
            .eq("reparacion_id", reparacion_id).execute().data or [])


def insertar_detalle(fila: dict):
    """Inserta en reparacion_detalles; si faltan las columnas nuevas (migración
    2026-09-24 sin ejecutar), guarda sin ellas."""
    try:
        return supabase.table("reparacion_detalles").insert(fila).execute()
    except APIError as e:
        # registrado_en: migración 2026-10-07; precio_lista: 2026-10-05; origen/trabajo/incluido: 2026-09-24
        if "registrado_en" in str(e):
            return insertar_detalle({k: v for k, v in fila.items() if k != "registrado_en"})
        if "precio_lista" in str(e):
            return insertar_detalle({k: v for k, v in fila.items() if k != "precio_lista"})
        if any(c in str(e) for c in ("origen", "trabajo", "incluido")):
            return supabase.table("reparacion_detalles").insert(
                {k: v for k, v in fila.items() if k not in ("origen", "trabajo", "incluido", "precio_lista", "registrado_en")}).execute()
        raise
