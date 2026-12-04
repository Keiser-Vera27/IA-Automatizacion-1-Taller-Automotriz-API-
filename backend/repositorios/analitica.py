"""
Repositorio de consultas analíticas: funciones RPC de Postgres que usa el
gerente analítico. Todas exigen p_taller_id (aislamiento multi-taller) y se
ejecutan con el cliente del usuario (RLS).
"""

from backend.core.consultas import _paginar


def cliente_top_visitas(db, taller_id, anio) -> list[dict]:
    return db.rpc("cliente_top_visitas", {"p_taller_id": taller_id, "p_anio": anio}).execute().data


def cliente_top_gasto(db, params: dict) -> list[dict]:
    return db.rpc("cliente_top_gasto", params).execute().data


def rendimiento_tecnico(db, params: dict) -> list[dict]:
    return db.rpc("rendimiento_tecnico", params).execute().data


def buscar_repuestos(db, taller_id, termino: str, limite: int = 15) -> list[dict]:
    """Búsqueda de texto completo sobre nombre, marca, aplicación y código."""
    return db.rpc(
        "buscar_repuestos_flexible",
        {"p_taller_id": taller_id, "p_termino": termino, "p_limite": limite},
    ).execute().data


def cobradas_para_ranking(db, taller_id, inicio_utc: str | None = None, fin_utc: str | None = None) -> list[dict]:
    """Órdenes 'Terminado' del taller (cliente, teléfono, placa y cobro), opcionalmente
    entre dos instantes UTC sobre la fecha de salida. Para el ranking de clientes."""
    def consulta():
        q = (db.table("reparaciones")
             .select("cliente, telefono, vehiculo, cobro, fecha_salida")
             .eq("taller_id", taller_id).eq("estado", "Terminado"))
        if inicio_utc:
            q = q.gte("fecha_salida", inicio_utc)
        if fin_utc:
            q = q.lte("fecha_salida", fin_utc)
        return q.order("fecha_salida")
    return _paginar(consulta)
