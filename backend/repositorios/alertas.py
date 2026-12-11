"""
Repositorio de alertas de clientes (ver sql/2026-12-08_alertas_clientes.sql).

- Usa SOLO el cliente admin (service_role): esas tablas no tienen políticas
  RLS para usuarios, a propósito. Por eso TODA consulta filtra por taller_id.
- Las escrituras pasan por funciones de la base: cada acción y su evento de la
  bitácora se guardan en la misma transacción.
- Quién opera se pasa SOLO como id (sale del token verificado). La base busca
  ese id en auth.users, comprueba que sea del taller y calcula su capacidad
  real: el backend no puede "pasar" un rol ni un correo.
"""

from backend.core.config import supabase


def _rpc(nombre: str, parametros: dict):
    return supabase.rpc(nombre, parametros).execute().data


# ==============================================================================
# LECTURA
# ==============================================================================
def buscar_activas(taller_id, cedulas=(), telefonos=(), placas=(), nombres=(), sufijos8=()) -> list[dict]:
    """Alertas ACTIVAS que coinciden con algún identificador (una fila por alerta y
    dato que coincidió). Los últimos 8 dígitos salen con tipo 'sufijo8'."""
    return _rpc("alertas_buscar", {
        "p_taller_id": str(taller_id),
        "p_cedulas": sorted(set(cedulas)), "p_telefonos": sorted(set(telefonos)),
        "p_placas": sorted(set(placas)), "p_nombres": sorted(set(nombres)),
        "p_sufijos8": sorted(set(sufijos8)),
    }) or []


def cedulas_por_telefono(taller_id, telefonos) -> dict[str, list[str]]:
    """{telefono: [cédulas de las órdenes del taller con ese teléfono]}. Sirve para
    saber si un teléfono es confiable (no lo usan dos personas distintas).
    Usa el índice reparaciones (taller_id, telefono) de la migración 2."""
    telefonos = sorted(set(telefonos))
    if not telefonos:
        return {}
    filas = (supabase.table("reparaciones").select("telefono, cedula")
             .eq("taller_id", str(taller_id)).in_("telefono", telefonos)
             .limit(2000).execute().data or [])
    salida: dict[str, list[str]] = {}
    for f in filas:
        salida.setdefault(f["telefono"], []).append(f.get("cedula"))
    return salida


def listar(taller_id, estado: str | None = None) -> list[dict]:
    consulta = (supabase.table("alertas_cliente")
                .select("id, nombre_referencia, estado, nivel, motivo_nivel, motivo_general, activada_en, "
                        "activada_por_email, revisar_antes_de, ultima_revision_en, desactivada_en, "
                        "desactivada_por_sistema, motivo_desactivacion, actualizada_en")
                .eq("taller_id", str(taller_id)))
    if estado:
        consulta = consulta.eq("estado", estado)
    return consulta.order("actualizada_en", desc=True).limit(500).execute().data or []


def obtener(taller_id, alerta_id) -> dict | None:
    filas = (supabase.table("alertas_cliente").select("*")
             .eq("taller_id", str(taller_id)).eq("id", alerta_id).limit(1).execute().data)
    return filas[0] if filas else None


def identificadores(taller_id, alerta_ids: list) -> list[dict]:
    if not alerta_ids:
        return []
    return (supabase.table("alerta_identificadores")
            .select("id, alerta_id, tipo, valor, activo, compartido, compartido_en, compartido_motivo, "
                    "agregado_en, retirado_en, causa_retiro, motivo_retiro")
            .eq("taller_id", str(taller_id)).in_("alerta_id", list(alerta_ids))
            .order("agregado_en").execute().data or [])


def alertas_por_identificadores(taller_id, pares: list[tuple[str, str]]) -> list[int]:
    """Ids de TODAS las alertas del taller (activas o no, identificador vigente o
    retirado) con alguno de esos (tipo, valor). Para las solicitudes del titular."""
    ids: set[int] = set()
    for tipo, valor in pares:
        filas = (supabase.table("alerta_identificadores").select("alerta_id")
                 .eq("taller_id", str(taller_id)).eq("tipo", tipo).eq("valor", valor)
                 .limit(100).execute().data or [])
        ids.update(f["alerta_id"] for f in filas)
    return sorted(ids)


def resumen_alertas(taller_id, alerta_ids: list) -> list[dict]:
    if not alerta_ids:
        return []
    return (supabase.table("alertas_cliente")
            .select("id, nombre_referencia, estado, activada_en, desactivada_en")
            .eq("taller_id", str(taller_id)).in_("id", list(alerta_ids)).execute().data or [])


def incidentes(taller_id, alerta_id) -> list[dict]:
    """TODAS las versiones (también las corregidas), para el historial."""
    return (supabase.table("alerta_incidentes").select("*")
            .eq("taller_id", str(taller_id)).eq("alerta_id", alerta_id)
            .order("registrado_en").execute().data or [])


def deudas(taller_id, alerta_id) -> list[dict]:
    """Estado calculado por la base (vista alerta_deudas)."""
    return (supabase.table("alerta_deudas").select("*")
            .eq("taller_id", str(taller_id)).eq("alerta_id", alerta_id)
            .order("fecha_incidente").execute().data or [])


def movimientos(taller_id, alerta_id) -> list[dict]:
    return (supabase.table("alerta_deuda_movimientos")
            .select("id, origen_id, tipo, monto, nota, usuario_email, creado_en")
            .eq("taller_id", str(taller_id)).eq("alerta_id", alerta_id)
            .order("creado_en").execute().data or [])


def eventos(taller_id, alerta_id, limite: int = 200) -> list[dict]:
    return (supabase.table("alerta_eventos")
            .select("id, tipo, detalle, monto, usuario_email, capacidad, creado_en")
            .eq("taller_id", str(taller_id)).eq("alerta_id", alerta_id)
            .order("creado_en", desc=True).limit(limite).execute().data or [])


def confirmaciones(taller_id, alerta_id, limite: int = 50) -> list[dict]:
    return (supabase.table("alerta_confirmaciones")
            .select("id, tipo, usuario_email, capacidad, origen, resultado_identificacion, reparacion_id, creado_en")
            .eq("taller_id", str(taller_id)).eq("alerta_id", alerta_id)
            .order("creado_en", desc=True).limit(limite).execute().data or [])


def contar_incidentes(taller_id, alerta_ids: list) -> dict:
    """{alerta_id: n_incidentes_vigentes} para la lista."""
    if not alerta_ids:
        return {}
    filas = (supabase.table("alerta_incidentes_vigentes").select("alerta_id")
             .eq("taller_id", str(taller_id)).in_("alerta_id", list(alerta_ids)).execute().data or [])
    conteo: dict = {}
    for f in filas:
        conteo[f["alerta_id"]] = conteo.get(f["alerta_id"], 0) + 1
    return conteo


def solicitudes(taller_id, abiertas: bool = False, alerta_id=None, limite: int = 200) -> list[dict]:
    consulta = (supabase.table("alerta_solicitudes_titular")
                .select("id, alerta_id, tipo, recibida_en, vence_en, estado, referencia, resolucion, "
                        "registrada_por_email, registrada_en, aprobada_en, cerrada_por_email, cerrada_en")
                .eq("taller_id", str(taller_id)))
    if abiertas:
        consulta = consulta.in_("estado", ["recibida", "en_curso", "aprobada"])
    if alerta_id is not None:
        consulta = consulta.eq("alerta_id", alerta_id)
    return consulta.order("vence_en").limit(limite).execute().data or []


def telefonos_en_conflicto(taller_id, alerta_id, usuario_id) -> list[dict]:
    return _rpc("alerta_telefonos_en_conflicto", {
        "p_taller_id": str(taller_id), "p_alerta_id": alerta_id, "p_usuario": str(usuario_id)}) or []


# ==============================================================================
# ESCRITURA (funciones transaccionales; la base valida a quien opera)
# ==============================================================================
def _base(taller_id, usuario) -> dict:
    """Parámetros comunes: taller y quién opera (solo su id, verificado contra el token)."""
    return {"p_taller_id": str(taller_id), "p_usuario": str(usuario.id)}


def crear(taller_id, u, nombre, motivo, nivel, motivo_nivel, identificadores_json: list, incidente_json) -> int:
    return _rpc("alerta_crear", {
        **_base(taller_id, u), "p_nombre": nombre, "p_motivo": motivo, "p_nivel": nivel,
        "p_motivo_nivel": motivo_nivel, "p_identificadores": identificadores_json, "p_incidente": incidente_json,
    })


def actualizar(taller_id, alerta_id, u, nivel, motivo_nivel, motivo_general) -> None:
    _rpc("alerta_actualizar", {**_base(taller_id, u), "p_alerta_id": alerta_id, "p_nivel": nivel,
                               "p_motivo_nivel": motivo_nivel, "p_motivo_general": motivo_general})


def cambiar_estado(taller_id, alerta_id, u, estado: str, motivo: str) -> None:
    _rpc("alerta_cambiar_estado", {**_base(taller_id, u), "p_alerta_id": alerta_id,
                                   "p_estado": estado, "p_motivo": motivo})


def revisar(taller_id, alerta_id, u, nota: str):
    return _rpc("alerta_revisar", {**_base(taller_id, u), "p_alerta_id": alerta_id, "p_nota": nota})


def agregar_identificadores(taller_id, alerta_id, u, identificadores_json: list) -> int:
    return _rpc("alerta_agregar_identificadores", {**_base(taller_id, u), "p_alerta_id": alerta_id,
                                                   "p_identificadores": identificadores_json})


def marcar_telefono_compartido(taller_id, identificador_id, u, compartido: bool, motivo: str) -> None:
    _rpc("alerta_marcar_telefono_compartido", {**_base(taller_id, u), "p_identificador_id": identificador_id,
                                               "p_compartido": compartido, "p_motivo": motivo})


def retirar_identificador(taller_id, identificador_id, u, causa: str, motivo: str) -> None:
    _rpc("alerta_retirar_identificador", {**_base(taller_id, u), "p_identificador_id": identificador_id,
                                          "p_causa": causa, "p_motivo": motivo})


def registrar_incidente(taller_id, alerta_id, u, incidente_json: dict) -> int:
    return _rpc("alerta_registrar_incidente", {**_base(taller_id, u), "p_alerta_id": alerta_id,
                                               "p_incidente": incidente_json})


def corregir_incidente(taller_id, incidente_id, u, cambios: dict, motivo: str, anular: bool) -> int:
    return _rpc("alerta_corregir_incidente", {**_base(taller_id, u), "p_incidente_id": incidente_id,
                                              "p_cambios": cambios, "p_motivo": motivo, "p_anular": anular})


def movimiento_deuda(taller_id, origen_id, u, tipo: str, monto, nota: str) -> str:
    return _rpc("alerta_movimiento_deuda", {**_base(taller_id, u), "p_origen_id": origen_id,
                                            "p_tipo": tipo, "p_monto": monto, "p_nota": nota})


def confirmar(taller_id, alerta_id, u, tipo: str, origen: str, coincidencia: dict, resultado: str,
              mensaje_id=None, reparacion_id=None) -> int:
    return _rpc("alerta_confirmar", {
        **_base(taller_id, u), "p_alerta_id": alerta_id, "p_tipo": tipo, "p_origen": origen,
        "p_coincidencia": coincidencia, "p_resultado": resultado,
        "p_mensaje_id": mensaje_id, "p_reparacion_id": reparacion_id,
    })


def enlazar_orden(taller_id, mensaje_id, reparacion_id) -> int:
    return _rpc("alerta_enlazar_orden", {"p_taller_id": str(taller_id), "p_mensaje_id": mensaje_id,
                                         "p_reparacion_id": reparacion_id})


def registrar_solicitud(taller_id, u, tipo, recibida_en, referencia, alerta_id) -> int:
    return _rpc("alerta_registrar_solicitud", {**_base(taller_id, u), "p_tipo": tipo,
                                               "p_recibida_en": recibida_en, "p_referencia": referencia,
                                               "p_alerta_id": alerta_id})


def actualizar_solicitud(taller_id, solicitud_id, u, estado, resolucion, alerta_id) -> None:
    _rpc("alerta_actualizar_solicitud", {**_base(taller_id, u), "p_solicitud_id": solicitud_id,
                                         "p_estado": estado, "p_resolucion": resolucion, "p_alerta_id": alerta_id})


def exportar_titular(taller_id, solicitud_id, u, alerta_ids: list) -> list:
    return _rpc("alerta_exportar_titular", {**_base(taller_id, u), "p_solicitud_id": solicitud_id,
                                            "p_alerta_ids": list(alerta_ids)}) or []


# ==============================================================================
# PLATAFORMA (superadmin, validado por la base contra auth.users)
# ==============================================================================
def conteos_por_taller(admin_id) -> list[dict]:
    return _rpc("alertas_conteos_por_taller", {"p_admin": str(admin_id)}) or []


def politica_vigente() -> dict | None:
    filas = (supabase.table("alertas_politica")
             .select("id, dias_revision, dias_gracia_revision, meses_inactiva, anios_tope_deuda, "
                     "purga_activa, validada_legalmente, nota_validacion, creada_por_email, creada_en")
             .order("id", desc=True).limit(1).execute().data)
    return filas[0] if filas else None


def politica_nueva_version(admin_id, p: dict) -> int:
    return _rpc("alertas_politica_nueva_version", {
        "p_admin": str(admin_id), "p_dias_revision": p["dias_revision"], "p_dias_gracia": p["dias_gracia_revision"],
        "p_meses_inactiva": p["meses_inactiva"], "p_anios_tope": p["anios_tope_deuda"],
        "p_validada": p["validada_legalmente"], "p_purga_activa": p["purga_activa"], "p_nota": p["nota_validacion"],
    })


def vencer_revision() -> int:
    return _rpc("alertas_vencer_revision", {}) or 0


def candidatas_eliminacion(admin_id) -> list[dict]:
    return _rpc("alertas_candidatas_eliminacion", {"p_admin": str(admin_id)}) or []


def eliminar_por_solicitud(admin_id, solicitud_id) -> int:
    return _rpc("alertas_eliminar_por_solicitud", {"p_admin": str(admin_id), "p_solicitud_id": solicitud_id})


def purgar_por_conservacion(admin_id) -> int:
    return _rpc("alertas_purgar_por_conservacion", {"p_admin": str(admin_id)})


def solicitudes_aprobadas() -> list[dict]:
    """Solicitudes de eliminación u oposición aprobadas y pendientes de ejecutar.
    Solo ids, taller, tipo y fechas: nada del contenido de la alerta."""
    return (supabase.table("alerta_solicitudes_titular")
            .select("id, taller_id, alerta_id, tipo, recibida_en, vence_en, aprobada_en")
            .eq("estado", "aprobada").order("vence_en").limit(200).execute().data or [])
