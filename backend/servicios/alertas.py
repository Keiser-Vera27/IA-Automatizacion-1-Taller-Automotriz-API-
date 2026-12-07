"""
Alertas internas de clientes ("lista negra"): reglas del negocio.

Para qué sirve: que el taller recuerde a los clientes con antecedentes (no
pagan lo acordado, disputan el precio, incumplen acuerdos, conflictivos) y que
el personal sea advertido cuando vuelvan. NO bloquea el trabajo: advierte y
pide confirmación explícita, que queda registrada.

Reglas clave
- Privacidad: esta información es SOLO interna. Nada de este módulo se usa en
  comprobantes, cotizaciones públicas, Excel exportados ni en las respuestas
  del analista de Geor IA (tests/test_alertas.py lo vigila).
- Identificación: no hay tabla de clientes; se reconoce al cliente por
  identificadores normalizados. La fuerza de la coincidencia importa:
    fuerte  -> cédula o teléfono (casi seguro es la misma persona)
    media   -> placa (el carro pudo cambiar de dueño)
    debil   -> solo el nombre (puede ser un homónimo: verificar)
- Tolerancia a fallos: si la migración no se ha ejecutado o la consulta falla,
  las funciones de LECTURA devuelven "sin alertas" y el resto del sistema
  sigue funcionando igual que hoy. Nunca se rompe una búsqueda ni un registro
  por culpa de este módulo.
- Permisos: jefe = crear, corregir, desactivar, cambiar nivel, retirar datos y
  registrar pagos. Supervisor = consultar, registrar incidentes, agregar datos y
  confirmar. La base re-valida el rol en cada función (defensa en profundidad).
"""

from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.core.normalizacion import identificador_normalizado, identificadores_de
from backend.core.tiempo import hoy_ecuador_str
from backend.modelos.alertas import (
    ActualizacionAlerta,
    CambioEstadoAlerta,
    ConfirmacionAlerta,
    CorreccionIncidente,
    IdentificadorEntrada,
    IncidenteEntrada,
    NuevaAlerta,
    PagoDeuda,
)
from backend.repositorios import alertas as repo_alertas
from backend.servicios.modulos import exigir_modulo, modulo_activo

MODULO = "alertas_clientes"

CATEGORIAS = {
    "incumplimiento_pago": "Incumplimiento de pago",
    "disputa_precio": "Disputa por precios",
    "comportamiento_conflictivo": "Comportamiento conflictivo",
    "incumplimiento_acuerdo": "Incumplimiento de acuerdos",
    "otro": "Otros",
}

# Qué hacer con un cliente según sus antecedentes (se muestra en la advertencia)
RECOMENDACIONES = {
    "incumplimiento_pago": "Pedir un abono antes de iniciar y no entregar el vehículo sin el pago completo.",
    "disputa_precio": "Dejar el presupuesto aprobado por escrito (cotización) antes de empezar.",
    "comportamiento_conflictivo": "Atenderlo con el jefe presente y dejar todo acordado por escrito.",
    "incumplimiento_acuerdo": "Confirmar por escrito plazos, repuestos y condiciones antes de iniciar.",
    "otro": "Revisar los antecedentes con el jefe antes de aceptar el trabajo.",
}

FUERZA_POR_TIPO = {"cedula": "fuerte", "telefono": "fuerte", "placa": "media", "nombre": "debil"}
_ORDEN_FUERZA = {"fuerte": 3, "media": 2, "debil": 1}
NIVELES = {"advertencia": "Advertencia", "requiere_jefe": "Requiere autorización del jefe"}

# Códigos de error de Postgres que lanzan las funciones -> respuesta HTTP clara
_ERRORES_BD = {
    "42501": 403,   # insufficient_privilege: el rol no alcanza
    "P0002": 404,   # no_data_found: no existe en este taller
    "23505": 409,   # unique_violation: cédula/teléfono ya en otra alerta
    "23514": 400,   # check_violation: dato inválido o acción no permitida
    "23503": 400,   # foreign_key_violation: orden de otro taller
    "22P02": 400,   # dato con formato inválido
}


def _error_bd(e: APIError, mensaje_defecto: str):
    """Traduce el error de la base a un HTTPException con un mensaje entendible."""
    estado = _ERRORES_BD.get(str(getattr(e, "code", "")))
    if estado is None:
        print(f"[alertas] Error de base no esperado: {getattr(e, 'code', '')} {getattr(e, 'message', e)}")
        raise HTTPException(status_code=500, detail=mensaje_defecto)
    detalle = getattr(e, "message", None) or mensaje_defecto
    if estado == 409:
        detalle = "Esa cédula o teléfono ya pertenece a otra alerta activa de este taller."
    raise HTTPException(status_code=estado, detail=detalle)


# ==============================================================================
# BÚSQUEDA (lectura tolerante: ante cualquier fallo, "sin alertas")
# ==============================================================================
def _agrupar(filas: list[dict]) -> list[dict]:
    """Una entrada por alerta con todas sus coincidencias y la más fuerte."""
    por_alerta: dict[int, dict] = {}
    for f in filas:
        a = por_alerta.setdefault(f["alerta_id"], {
            "alerta_id": f["alerta_id"],
            "nombre": f.get("nombre_referencia"),
            "nivel": f.get("nivel"),
            "nivel_texto": NIVELES.get(f.get("nivel"), ""),
            "motivo": f.get("motivo_general"),
            "incidentes": f.get("incidentes") or 0,
            "ultimo_incidente": f.get("ultimo_incidente"),
            "categorias": [CATEGORIAS.get(c, c) for c in (f.get("categorias") or [])],
            "recomendaciones": [RECOMENDACIONES[c] for c in (f.get("categorias") or []) if c in RECOMENDACIONES],
            "monto_pendiente": float(f.get("monto_pendiente") or 0),
            "coincidencias": {},
        })
        a["coincidencias"][f["tipo_coincidencia"]] = f["valor_coincidencia"]
    for a in por_alerta.values():
        a["fuerza"] = max((FUERZA_POR_TIPO[t] for t in a["coincidencias"]), key=_ORDEN_FUERZA.get, default="debil")
        a["solo_por_nombre"] = set(a["coincidencias"]) == {"nombre"}
        a["solo_por_placa"] = set(a["coincidencias"]) == {"placa"}
        if not a["recomendaciones"]:
            a["recomendaciones"] = [RECOMENDACIONES["otro"]]
    return sorted(por_alerta.values(), key=lambda a: -_ORDEN_FUERZA[a["fuerza"]])


def alertas_de(taller_id, identificadores: dict[str, str]) -> list[dict]:
    """Alertas activas para UN cliente/orden: {"placa": "...", "cedula": "...", ...}
    (valores ya normalizados con identificadores_de)."""
    if not identificadores or not modulo_activo(taller_id, MODULO):
        return []
    try:
        filas = repo_alertas.buscar_activas(
            taller_id,
            cedulas=[identificadores["cedula"]] if identificadores.get("cedula") else [],
            telefonos=[identificadores["telefono"]] if identificadores.get("telefono") else [],
            placas=[identificadores["placa"]] if identificadores.get("placa") else [],
            nombres=[identificadores["nombre"]] if identificadores.get("nombre") else [],
        )
    except Exception as e:
        print(f"[alertas] Búsqueda no disponible (¿falta la migración?): {e}")
        return []
    return _agrupar(filas)


def alertas_de_orden(taller_id, orden: dict) -> list[dict]:
    """Alertas activas para los datos de una orden (vehiculo, cliente, cedula, telefono)."""
    ids = identificadores_de(cliente=orden.get("cliente"), cedula=orden.get("cedula"),
                             telefono=orden.get("telefono"), placa=orden.get("vehiculo") or orden.get("placa"))
    return alertas_de(taller_id, ids)


def marcar_filas(taller_id, filas: list[dict], campo_placa: str = "placa") -> None:
    """Agrega a cada fila (búsqueda, lista de vehículos, tarjetas del taller) un
    distintivo LIGERO "alerta" si su cliente tiene una alerta activa. Una sola
    consulta para todas las filas. No expone motivos ni incidentes: eso solo
    se ve al abrir la ficha."""
    if not filas or not modulo_activo(taller_id, MODULO):
        return
    por_fila = []
    cedulas, telefonos, placas, nombres = set(), set(), set(), set()
    for f in filas:
        ids = identificadores_de(cliente=f.get("cliente"), cedula=f.get("cedula"),
                                 telefono=f.get("telefono"), placa=f.get(campo_placa))
        por_fila.append(ids)
        cedulas.update([ids["cedula"]] if "cedula" in ids else [])
        telefonos.update([ids["telefono"]] if "telefono" in ids else [])
        placas.update([ids["placa"]] if "placa" in ids else [])
        nombres.update([ids["nombre"]] if "nombre" in ids else [])
    if not (cedulas or telefonos or placas or nombres):
        return
    try:
        coincidencias = repo_alertas.buscar_activas(taller_id, cedulas, telefonos, placas, nombres)
    except Exception as e:
        print(f"[alertas] Distintivos no disponibles (¿falta la migración?): {e}")
        return
    if not coincidencias:
        return
    indice: dict[tuple, list[dict]] = {}
    for c in coincidencias:
        indice.setdefault((c["tipo_coincidencia"], c["valor_coincidencia"]), []).append(c)
    for fila, ids in zip(filas, por_fila):
        propias = [c for tipo, valor in ids.items() for c in indice.get((tipo, valor), [])]
        if propias:
            grupo = _agrupar(propias)
            fila["alerta"] = {"nivel": grupo[0]["nivel"], "fuerza": grupo[0]["fuerza"],
                              "solo_por_nombre": grupo[0]["solo_por_nombre"]}


# ==============================================================================
# GESTIÓN (escritura auditada)
# ==============================================================================
def _identificadores_json(entradas: list[IdentificadorEntrada]) -> list[dict]:
    """Normaliza lo que escribió el usuario; avisa con claridad si un dato no sirve."""
    salida, vistos = [], set()
    for e in entradas:
        valor = identificador_normalizado(e.tipo, e.valor)
        if not valor:
            ayuda = {
                "cedula": "10 dígitos (cédula) o 13 (RUC)",
                "telefono": "celular 09xxxxxxxx o convencional 0Xxxxxxxx",
                "placa": "letras y números, como ABC1234",
                "nombre": "nombre y apellido",
            }[e.tipo]
            raise HTTPException(status_code=400, detail=f"El dato \"{e.valor}\" no es válido como {e.tipo}: usa {ayuda}.")
        if (e.tipo, valor) not in vistos:
            vistos.add((e.tipo, valor))
            salida.append({"tipo": e.tipo, "valor": valor, "original": e.valor.strip()[:120]})
    return salida


def _incidente_json(inc: IncidenteEntrada) -> dict:
    if inc.fecha_incidente.isoformat() > hoy_ecuador_str():
        raise HTTPException(status_code=400, detail="La fecha del incidente no puede ser futura.")
    return {
        "categoria": inc.categoria,
        "descripcion": inc.descripcion,
        "fecha_incidente": inc.fecha_incidente.isoformat(),
        "monto_adeudado": round(inc.monto_adeudado, 2) if inc.monto_adeudado else None,
        "reparacion_id": inc.reparacion_id,
    }


def crear(taller_id, usuario, datos: NuevaAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede agregar clientes a la lista de alertas.")
    ids = _identificadores_json(datos.identificadores)
    try:
        alerta_id = repo_alertas.crear(taller_id, usuario, datos.nombre_referencia, datos.motivo_general,
                                       datos.nivel, ids, _incidente_json(datos.incidente) if datos.incidente else None)
    except APIError as e:
        _error_bd(e, "No se pudo crear la alerta.")
    return {"status": "ok", "alerta_id": alerta_id}


def listar(taller_id, estado: str | None) -> dict:
    exigir_modulo(taller_id, MODULO)
    if estado not in (None, "", "activa", "inactiva"):
        raise HTTPException(status_code=400, detail="Estado no válido.")
    alertas = repo_alertas.listar(taller_id, estado or None)
    ids = [a["id"] for a in alertas]
    conteo = repo_alertas.contar_incidentes(taller_id, ids)
    datos = {}
    for i in repo_alertas.identificadores(taller_id, ids):
        if i["activo"]:
            datos.setdefault(i["alerta_id"], []).append({"tipo": i["tipo"], "valor": i["valor"]})
    for a in alertas:
        a["incidentes"] = conteo.get(a["id"], 0)
        a["identificadores"] = datos.get(a["id"], [])
        a["nivel_texto"] = NIVELES.get(a["nivel"], "")
    return {"alertas": alertas, "categorias": CATEGORIAS, "niveles": NIVELES}


def detalle(taller_id, alerta_id: int) -> dict:
    """Ficha completa de una alerta: datos, identificadores, incidentes con sus
    versiones (las corregidas se marcan, no se ocultan), deuda, bitácora y
    últimas confirmaciones."""
    exigir_modulo(taller_id, MODULO)
    alerta = repo_alertas.obtener(taller_id, alerta_id)
    if not alerta:
        raise HTTPException(status_code=404, detail="Alerta no encontrada.")
    versiones = repo_alertas.incidentes(taller_id, alerta_id)
    reemplazadas = {v["corrige_a"] for v in versiones if v.get("corrige_a")}
    for v in versiones:
        v["categoria_texto"] = CATEGORIAS.get(v["categoria"], v["categoria"])
        v["vigente"] = v["id"] not in reemplazadas and not v["anulado"]
        v["reemplazado"] = v["id"] in reemplazadas
    vigentes = [v for v in versiones if v["vigente"]]
    eventos = repo_alertas.eventos(taller_id, alerta_id)
    pagado = sum(float(e.get("monto") or 0) for e in eventos if e["tipo"] == "pago_registrado")
    deuda = sum(float(v.get("monto_adeudado") or 0) for v in vigentes)
    alerta["nivel_texto"] = NIVELES.get(alerta["nivel"], "")
    return {
        "alerta": alerta,
        "identificadores": repo_alertas.identificadores(taller_id, [alerta_id]),
        "incidentes": versiones,
        "deuda": {"total": round(deuda, 2), "pagado": round(pagado, 2), "pendiente": round(max(deuda - pagado, 0), 2)},
        "eventos": eventos,
        "confirmaciones": repo_alertas.confirmaciones(taller_id, alerta_id),
        "categorias": CATEGORIAS,
        "recomendaciones": sorted({RECOMENDACIONES[v["categoria"]] for v in vigentes if v["categoria"] in RECOMENDACIONES}),
    }


def _accion(funcion, mensaje_error: str, *args):
    try:
        return funcion(*args)
    except APIError as e:
        _error_bd(e, mensaje_error)


def actualizar(taller_id, usuario, alerta_id: int, datos: ActualizacionAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede cambiar el nivel o el motivo.")
    _accion(repo_alertas.actualizar, "No se pudo actualizar la alerta.",
            taller_id, alerta_id, usuario, datos.nivel, datos.motivo_general)
    return {"status": "ok"}


def cambiar_estado(taller_id, usuario, alerta_id: int, datos: CambioEstadoAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede activar o desactivar una alerta.")
    _accion(repo_alertas.cambiar_estado, "No se pudo cambiar el estado.",
            taller_id, alerta_id, usuario, datos.estado, datos.motivo)
    return {"status": "ok"}


def registrar_incidente(taller_id, usuario, alerta_id: int, datos: IncidenteEntrada) -> dict:
    exigir_modulo(taller_id, MODULO)
    nuevo = _accion(repo_alertas.registrar_incidente, "No se pudo registrar el incidente.",
                    taller_id, alerta_id, usuario, _incidente_json(datos))
    return {"status": "ok", "incidente_id": nuevo}


def corregir_incidente(taller_id, usuario, incidente_id: int, datos: CorreccionIncidente) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede corregir o anular incidentes.")
    cambios = {}
    if datos.categoria:
        cambios["categoria"] = datos.categoria
    if datos.descripcion:
        cambios["descripcion"] = " ".join(datos.descripcion.split())
    if datos.fecha_incidente:
        if datos.fecha_incidente.isoformat() > hoy_ecuador_str():
            raise HTTPException(status_code=400, detail="La fecha del incidente no puede ser futura.")
        cambios["fecha_incidente"] = datos.fecha_incidente.isoformat()
    if datos.monto_adeudado is not None:
        # 0 = "ya no se debe nada en este incidente" (la base guarda NULL)
        cambios["monto_adeudado"] = round(datos.monto_adeudado, 2) or None
    if not cambios and not datos.anular:
        raise HTTPException(status_code=400, detail="No hay cambios que guardar.")
    nuevo = _accion(repo_alertas.corregir_incidente, "No se pudo corregir el incidente.",
                    taller_id, incidente_id, usuario, cambios, datos.motivo_correccion, datos.anular)
    return {"status": "ok", "incidente_id": nuevo}


def agregar_identificadores(taller_id, usuario, alerta_id: int, entradas: list[IdentificadorEntrada]) -> dict:
    exigir_modulo(taller_id, MODULO)
    n = _accion(repo_alertas.agregar_identificadores, "No se pudieron agregar los datos.",
                taller_id, alerta_id, usuario, _identificadores_json(entradas))
    return {"status": "ok", "agregados": n}


def retirar_identificador(taller_id, usuario, identificador_id: int) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede retirar datos de una alerta.")
    _accion(repo_alertas.retirar_identificador, "No se pudo retirar el dato.", taller_id, identificador_id, usuario)
    return {"status": "ok"}


def registrar_pago(taller_id, usuario, alerta_id: int, datos: PagoDeuda) -> dict:
    exigir_modulo(taller_id, MODULO)
    if not usuario.es_jefe:
        raise HTTPException(status_code=403, detail="Solo el jefe del taller puede registrar pagos de una deuda.")
    _accion(repo_alertas.registrar_pago, "No se pudo registrar el pago.",
            taller_id, alerta_id, usuario, round(datos.monto, 2), " ".join(datos.nota.split()))
    return {"status": "ok"}


def confirmar(taller_id, usuario, datos: ConfirmacionAlerta) -> dict:
    """El usuario vio la advertencia (ficha o cierre) y decide continuar."""
    exigir_modulo(taller_id, MODULO)
    for alerta_id in dict.fromkeys(datos.alerta_ids):
        _accion(repo_alertas.confirmar, "No se pudo registrar la confirmación.",
                taller_id, alerta_id, usuario, datos.origen, datos.coincidencia, datos.reparacion_id, None)
    return {"status": "ok"}


# ==============================================================================
# GEOR IA: confirmación obligatoria antes de registrar un INGRESO
# ==============================================================================
def pendientes_de_confirmar(alertas: list[dict], confirmadas) -> list[dict]:
    """Alertas que el usuario aún no confirmó en esta orden."""
    hechas = {int(x) for x in (confirmadas or []) if str(x).isdigit()}
    return [a for a in alertas if a["alerta_id"] not in hechas]


def exigir_rol_para(alertas: list[dict], usuario) -> None:
    """Una alerta "requiere_jefe" solo la puede confirmar un jefe."""
    if any(a["nivel"] == "requiere_jefe" for a in alertas) and not usuario.es_jefe:
        raise HTTPException(
            status_code=403,
            detail="Este cliente tiene una alerta que requiere la autorización del jefe del taller. "
                   "Pide al jefe que registre el ingreso.")


def registrar_confirmaciones_de_ingreso(taller_id, usuario, alertas: list[dict], mensaje_id) -> None:
    """Deja constancia de quién continuó pese a la alerta (al encolar el ingreso).
    La orden se enlaza después, cuando el trabajador la crea (enlazar_orden)."""
    for a in alertas:
        repo_alertas.confirmar(taller_id, a["alerta_id"], usuario, "ingreso_geor",
                               a.get("coincidencias") or {}, None, mensaje_id)


def enlazar_orden(taller_id, mensaje_id, reparacion_id) -> None:
    """Lo llama el trabajador de la cola al crear la orden. Nunca interrumpe el registro."""
    if not mensaje_id or not reparacion_id or not modulo_activo(taller_id, MODULO):
        return
    try:
        repo_alertas.enlazar_orden(taller_id, int(mensaje_id), int(reparacion_id))
    except Exception as e:
        print(f"[alertas] No se pudo enlazar la orden {reparacion_id} al mensaje {mensaje_id}: {e}")


def resumen_para_aviso(alertas: list[dict]) -> list[dict]:
    """Versión corta para un aviso no bloqueante (avance o cierre de la orden)."""
    return [{"alerta_id": a["alerta_id"], "nombre": a["nombre"], "nivel": a["nivel"],
             "monto_pendiente": a["monto_pendiente"], "recomendaciones": a["recomendaciones"][:2]}
            for a in alertas]
