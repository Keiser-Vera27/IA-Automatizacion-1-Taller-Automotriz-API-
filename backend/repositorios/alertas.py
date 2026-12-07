"""
Repositorio de alertas de clientes: tablas alertas_cliente, alerta_identificadores,
alerta_incidentes, alerta_confirmaciones y alerta_eventos (ver
sql/2026-12-07_alertas_clientes.sql).

- Usa SOLO el cliente admin (service_role): esas tablas no tienen políticas
  RLS para usuarios, a propósito. Por eso TODA consulta filtra por taller_id.
- Las escrituras pasan por funciones RPC: cada acción y su evento de la
  bitácora se guardan en la misma transacción, y la base re-valida el rol.
"""

from backend.core.config import supabase


# --- Lectura -------------------------------------------------------------------
def buscar_activas(taller_id, cedulas=(), telefonos=(), placas=(), nombres=()) -> list[dict]:
    """Alertas ACTIVAS que coinciden con alguno de los identificadores (una consulta)."""
    return supabase.rpc("alertas_buscar", {
        "p_taller_id": str(taller_id),
        "p_cedulas": list(cedulas), "p_telefonos": list(telefonos),
        "p_placas": list(placas), "p_nombres": list(nombres),
    }).execute().data or []


def listar(taller_id, estado: str | None = None) -> list[dict]:
    consulta = (supabase.table("alertas_cliente")
                .select("id, nombre_referencia, estado, nivel, motivo_general, activada_en, "
                        "activada_por_email, desactivada_en, motivo_desactivacion, actualizada_en")
                .eq("taller_id", taller_id))
    if estado:
        consulta = consulta.eq("estado", estado)
    return consulta.order("actualizada_en", desc=True).limit(500).execute().data or []


def obtener(taller_id, alerta_id) -> dict | None:
    filas = (supabase.table("alertas_cliente").select("*")
             .eq("taller_id", taller_id).eq("id", alerta_id).limit(1).execute().data)
    return filas[0] if filas else None


def identificadores(taller_id, alerta_ids: list) -> list[dict]:
    if not alerta_ids:
        return []
    return (supabase.table("alerta_identificadores")
            .select("id, alerta_id, tipo, valor, valor_original, activo, agregado_en, retirado_en")
            .eq("taller_id", taller_id).in_("alerta_id", alerta_ids)
            .order("agregado_en").execute().data or [])


def incidentes(taller_id, alerta_id) -> list[dict]:
    """TODAS las versiones (también las corregidas), para mostrar el historial."""
    return (supabase.table("alerta_incidentes").select("*")
            .eq("taller_id", taller_id).eq("alerta_id", alerta_id)
            .order("registrado_en").execute().data or [])


def eventos(taller_id, alerta_id, limite: int = 200) -> list[dict]:
    return (supabase.table("alerta_eventos")
            .select("id, tipo, detalle, monto, usuario_email, rol, creado_en")
            .eq("taller_id", taller_id).eq("alerta_id", alerta_id)
            .order("creado_en", desc=True).limit(limite).execute().data or [])


def confirmaciones(taller_id, alerta_id, limite: int = 50) -> list[dict]:
    return (supabase.table("alerta_confirmaciones")
            .select("id, confirmado_por_email, rol_confirmante, confirmado_en, origen, coincidencia, reparacion_id")
            .eq("taller_id", taller_id).eq("alerta_id", alerta_id)
            .order("confirmado_en", desc=True).limit(limite).execute().data or [])


def contar_incidentes(taller_id, alerta_ids: list) -> dict:
    """{alerta_id: n_incidentes_vigentes} para la lista."""
    if not alerta_ids:
        return {}
    filas = (supabase.table("alerta_incidentes_vigentes").select("alerta_id")
             .eq("taller_id", taller_id).in_("alerta_id", alerta_ids).execute().data or [])
    conteo: dict = {}
    for f in filas:
        conteo[f["alerta_id"]] = conteo.get(f["alerta_id"], 0) + 1
    return conteo


# --- Escritura (RPC transaccionales) ---------------------------------------------
def _quien(u) -> dict:
    """Parámetros comunes: quién hace la acción (ya verificado contra el token)."""
    return {"p_usuario": u.id, "p_email": u.email, "p_rol": u.rol}


def crear(taller_id, u, nombre, motivo, nivel, identificadores_json: list, incidente_json: dict | None) -> int:
    return supabase.rpc("alerta_crear", {
        "p_taller_id": str(taller_id), **_quien(u), "p_nombre": nombre, "p_motivo": motivo,
        "p_nivel": nivel, "p_identificadores": identificadores_json, "p_incidente": incidente_json,
    }).execute().data


def registrar_incidente(taller_id, alerta_id, u, incidente_json: dict) -> int:
    return supabase.rpc("alerta_registrar_incidente", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u), "p_incidente": incidente_json,
    }).execute().data


def corregir_incidente(taller_id, incidente_id, u, cambios: dict, motivo: str, anular: bool) -> int:
    return supabase.rpc("alerta_corregir_incidente", {
        "p_taller_id": str(taller_id), "p_incidente_id": incidente_id, **_quien(u),
        "p_cambios": cambios, "p_motivo": motivo, "p_anular": anular,
    }).execute().data


def cambiar_estado(taller_id, alerta_id, u, estado: str, motivo: str) -> None:
    supabase.rpc("alerta_cambiar_estado", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u),
        "p_estado": estado, "p_motivo": motivo,
    }).execute()


def actualizar(taller_id, alerta_id, u, nivel: str | None, motivo: str | None) -> None:
    supabase.rpc("alerta_actualizar", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u),
        "p_nivel": nivel, "p_motivo": motivo,
    }).execute()


def agregar_identificadores(taller_id, alerta_id, u, identificadores_json: list) -> int:
    return supabase.rpc("alerta_agregar_identificadores", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u),
        "p_identificadores": identificadores_json,
    }).execute().data


def retirar_identificador(taller_id, identificador_id, u) -> None:
    supabase.rpc("alerta_retirar_identificador", {
        "p_taller_id": str(taller_id), "p_identificador_id": identificador_id, **_quien(u),
    }).execute()


def registrar_pago(taller_id, alerta_id, u, monto: float, nota: str) -> None:
    supabase.rpc("alerta_registrar_pago", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u),
        "p_monto": monto, "p_nota": nota,
    }).execute()


def confirmar(taller_id, alerta_id, u, origen: str, coincidencia: dict,
              reparacion_id=None, mensaje_id=None) -> int:
    return supabase.rpc("alerta_confirmar", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, **_quien(u),
        "p_origen": origen, "p_coincidencia": coincidencia,
        "p_reparacion_id": reparacion_id, "p_mensaje_id": mensaje_id,
    }).execute().data


def enlazar_orden(taller_id, mensaje_id, reparacion_id) -> int:
    return supabase.rpc("alerta_enlazar_orden", {
        "p_taller_id": str(taller_id), "p_mensaje_id": mensaje_id, "p_reparacion_id": reparacion_id,
    }).execute().data
