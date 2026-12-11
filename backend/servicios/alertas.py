"""
Alertas internas de clientes ("lista negra"): reglas del negocio.

Para qué sirve: que el taller recuerde a los clientes con antecedentes (no
pagan lo acordado, disputan el precio, incumplen acuerdos, conflictivos) y que
el personal sea advertido cuando vuelvan. NO bloquea el trabajo salvo en el
nivel 2: advierte y pide una confirmación explícita, que queda registrada.

Reglas clave (diseño: "Alertas de clientes — Diseño técnico final")
- Capacidades: "personal" consulta, verifica identidad y confirma el nivel 1.
  "supervisor" (también las cuentas "jefe") además crea, corrige, desactiva,
  revisa, gestiona teléfonos, deudas y solicitudes, y autoriza el nivel 2.
  La base vuelve a validar cada acción contra auth.users.
- Identificación (sin tabla de clientes): una alerta solo se ATRIBUYE cuando
  coincide la cédula válida, o un teléfono confiable sin contradicción. Placa
  = "vehiculo"; nombre, últimos 8 dígitos o teléfono no confiable = "posible";
  datos en conflicto = "ambigua". Sin atribución solo se muestra el nombre de
  referencia y qué dato coincidió (minimización): ni incidentes ni montos.
- Sin puntuaciones: no se calcula ni muestra ningún puntaje de riesgo.
- Privacidad: esta información es SOLO interna. Nada de este módulo se usa en
  comprobantes, cotizaciones públicas, Excel ni en el analista de Geor IA.
  Los logs de este módulo solo llevan ids y códigos de error, nunca nombres,
  cédulas, teléfonos ni descripciones (tests/test_alertas.py lo vigila).
- Tolerancia a fallos: si la migración no se ha ejecutado o una LECTURA falla,
  se responde "sin alertas" y el resto del sistema sigue igual.
"""

import re
from datetime import date, timedelta

from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.core.normalizacion import (
    _sin_tildes,
    identificador_normalizado,
    identificadores_de,
    sufijo8_de_telefono,
)
from backend.core.tiempo import hoy_ecuador_str
from backend.modelos.alertas import (
    ActualizacionAlerta,
    ActualizacionSolicitud,
    CambioEstadoAlerta,
    CorreccionIncidente,
    DecisionIdentidad,
    IdentificadorEntrada,
    IncidenteEntrada,
    MovimientoDeuda,
    NuevaAlerta,
    NuevaSolicitudTitular,
    RetiroIdentificador,
    RevisionAlerta,
    TelefonoCompartido,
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

# Qué hacer con un cliente según sus antecedentes (se muestra en la franja)
RECOMENDACIONES = {
    "incumplimiento_pago": "Pedir un abono antes de iniciar y no entregar el vehículo sin el pago completo.",
    "disputa_precio": "Dejar el presupuesto aprobado por escrito (cotización) antes de empezar.",
    "comportamiento_conflictivo": "Atenderlo con un supervisor presente y dejar todo acordado por escrito.",
    "incumplimiento_acuerdo": "Confirmar por escrito plazos, repuestos y condiciones antes de iniciar.",
    "otro": "Revisar los antecedentes con un supervisor antes de aceptar el trabajo.",
}

NIVELES = {"confirmacion": "Confirmación", "autorizacion_supervisor": "Autorización de supervisor"}
ESTADOS_DEUDA = {"pendiente": "Pendiente", "abonado_parcialmente": "Abonado parcialmente",
                 "saldado": "Saldado", "disputado": "En disputa", "condonado": "Condonado"}
RESULTADOS = {
    "atribuida": "Cliente con alerta",
    "vehiculo": "Este vehículo tiene antecedentes con otro propietario: verifica quién lo trae.",
    "posible": "Posible coincidencia: verifica la identidad.",
    "ambigua": "Posible coincidencia con datos en conflicto: verifica la identidad.",
}
TIPOS_TEXTO = {"cedula": "cédula", "telefono": "teléfono", "placa": "placa", "nombre": "nombre",
               "sufijo8": "últimos 8 dígitos del teléfono"}

# Códigos de error de Postgres que lanzan las funciones -> respuesta HTTP clara
_ERRORES_BD = {
    "42501": 403,   # insufficient_privilege: la capacidad no alcanza
    "P0002": 404,   # no_data_found: no existe en este taller
    "23505": 409,   # unique_violation: cédula/teléfono ya en otra alerta
    "23514": 400,   # check_violation: dato inválido o acción no permitida
    "23503": 400,   # foreign_key_violation: orden de otro taller
    "22P02": 400,   # dato con formato inválido
    "P0001": 400,   # raise exception genérico (trigger de validación)
}


def _log(mensaje: str) -> None:
    """Único punto de log del módulo. Solo ids y códigos: nunca datos de clientes."""
    print(f"[alertas] {mensaje}")


def _error_bd(e: APIError, mensaje_defecto: str):
    """Traduce el error de la base a un HTTPException con un mensaje entendible."""
    codigo = str(getattr(e, "code", ""))
    estado = _ERRORES_BD.get(codigo)
    if estado is None:
        _log(f"Error de base no esperado: código {codigo or '?'}")
        raise HTTPException(status_code=500, detail=mensaje_defecto)
    detalle = getattr(e, "message", None) or mensaje_defecto
    if estado == 409:
        detalle = "Esa cédula o teléfono ya pertenece a otra alerta vigente de este taller."
    raise HTTPException(status_code=estado, detail=detalle)


def _accion(funcion, mensaje_error: str, *args):
    try:
        return funcion(*args)
    except APIError as e:
        _error_bd(e, mensaje_error)


def _exigir_supervisor(usuario, accion: str) -> None:
    if not usuario.es_supervisor:
        raise HTTPException(status_code=403, detail=f"Solo un supervisor del taller puede {accion}.")


# ==============================================================================
# CONTENIDO DE LOS INCIDENTES: solo hechos verificables
# ==============================================================================
# Listas ampliables. Se comparan palabras completas, sin tildes ni mayúsculas.
INSULTOS = {
    "ladron", "ladrona", "estafador", "estafadora", "ratero", "ratera", "rata", "sinverguenza",
    "idiota", "imbecil", "estupido", "estupida", "tonto", "tonta", "mentiroso", "mentirosa",
    "delincuente", "maldito", "maldita", "hijueputa", "cabron", "pendejo", "pendeja", "basura",
    "tramposo", "tramposa", "malandro", "cretino", "cretina", "vago", "vaga", "borracho", "borracha",
    "lacra", "mamaguevo", "huevon", "huevona", "cojudo", "cojuda", "loco", "loca",
}
SENSIBLES = {
    # salud
    "enfermedad", "enfermo", "enferma", "diabetes", "diabetico", "diabetica", "cancer", "vih", "sida",
    "embarazada", "embarazo", "discapacidad", "discapacitado", "discapacitada", "depresion",
    "psiquiatrico", "psiquiatrica", "alcoholico", "alcoholica", "drogadicto", "drogadicta",
    # religión
    "religion", "religioso", "religiosa", "evangelico", "evangelica", "catolico", "catolica",
    "musulman", "musulmana", "judio", "judia", "ateo", "atea",
    # origen étnico
    "indigena", "afroecuatoriano", "afroecuatoriana", "montubio", "montubia", "cholo", "chola",
    "raza", "etnia", "extranjero", "extranjera", "venezolano", "venezolana", "colombiano", "colombiana",
    # orientación sexual
    "gay", "lesbiana", "homosexual", "bisexual", "transexual",
    # opinión política
    "correista", "anticorreista", "partido politico", "militante",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_NUMERO_LARGO = re.compile(r"\d(?:[\s.\-]?\d){6,}")       # 7 o más dígitos seguidos


def validar_descripcion(texto: str) -> str:
    """Devuelve la descripción limpia o rechaza con un mensaje que explica el motivo."""
    limpio = " ".join(str(texto or "").split())
    normal = " " + re.sub(r"[^a-z0-9 ]", " ", _sin_tildes(limpio)) + " "
    normal = re.sub(r"\s+", " ", normal)
    if _EMAIL.search(limpio) or _NUMERO_LARGO.search(limpio):
        raise HTTPException(status_code=400, detail=(
            "La descripción no debe incluir cédulas, teléfonos ni correos: esos datos van en los "
            "identificadores de la alerta. Describe solo los hechos."))
    insultos = sorted(p for p in INSULTOS if f" {p} " in normal)
    if insultos:
        raise HTTPException(status_code=400, detail=(
            "La descripción contiene calificativos personales. Escribe solo hechos verificables, "
            "por ejemplo: \"Se acordaron $120; pagó $50 el 3 de noviembre y no volvió por el saldo\"."))
    sensibles = sorted(p for p in SENSIBLES if f" {p} " in normal)
    if sensibles:
        raise HTTPException(status_code=400, detail=(
            "La descripción menciona datos sensibles (salud, religión, origen, orientación o política) "
            "que no hacen falta para la alerta. Quítalos y deja solo los hechos."))
    return limpio


# ==============================================================================
# IDENTIFICACIÓN: de las coincidencias de la base al resultado
# ==============================================================================
def ids_de_orden(orden: dict) -> dict[str, str]:
    """Identificadores normalizados de una orden/ficha, más los últimos 8 dígitos
    cuando el teléfono no se pudo normalizar completo."""
    ids = identificadores_de(cliente=orden.get("cliente") or orden.get("nombre"), cedula=orden.get("cedula"),
                             telefono=orden.get("telefono"), placa=orden.get("vehiculo") or orden.get("placa"))
    sufijo = sufijo8_de_telefono(orden.get("telefono"))
    if sufijo:
        ids["sufijo8"] = sufijo
    return ids


def _buscar(taller_id, filas_ids: list[dict]) -> tuple[list[dict], dict[str, list[str]]]:
    """Una consulta para todas las filas + las cédulas de las órdenes con los
    teléfonos que coincidieron (para saber si cada teléfono es confiable)."""
    por_tipo = {t: set() for t in ("cedula", "telefono", "placa", "nombre", "sufijo8")}
    for ids in filas_ids:
        for tipo, valor in ids.items():
            por_tipo[tipo].add(valor)
    if not any(por_tipo.values()):
        return [], {}
    coincidencias = repo_alertas.buscar_activas(
        taller_id, por_tipo["cedula"], por_tipo["telefono"], por_tipo["placa"], por_tipo["nombre"], por_tipo["sufijo8"])
    telefonos = {c["valor_coincidencia"] for c in coincidencias if c["tipo_coincidencia"] == "telefono"}
    cedulas_tel = {}
    if telefonos:
        try:
            cedulas_tel = repo_alertas.cedulas_por_telefono(taller_id, telefonos)
        except Exception as e:
            _log(f"Confiabilidad de teléfonos no disponible ({type(e).__name__})")
    return coincidencias, cedulas_tel


def _telefono_confiable(fila: dict, cedulas_tel: dict) -> bool:
    """Un teléfono atribuye solo si es celular, no está marcado como compartido y en
    las órdenes del taller no aparece con 2 o más cédulas válidas distintas."""
    valor = fila["valor_coincidencia"]
    if fila.get("telefono_compartido") or not str(valor).startswith("09"):
        return False
    validas = {c for c in (identificador_normalizado("cedula", x) for x in cedulas_tel.get(valor, [])) if c}
    return len(validas) < 2


def _resolver(ids: dict, coincidencias: list[dict], cedulas_tel: dict) -> list[dict]:
    """Resultado por alerta para UNA orden. Ver la tabla "Resultado" del diseño."""
    propias = [c for c in coincidencias
               if ids.get(c["tipo_coincidencia"]) == c["valor_coincidencia"]]
    por_alerta: dict[int, dict] = {}
    for c in propias:
        a = por_alerta.setdefault(c["alerta_id"], {"fila": c, "tipos": {}, "tel_confiable": False})
        a["tipos"][c["tipo_coincidencia"]] = c["valor_coincidencia"]
        if c["tipo_coincidencia"] == "telefono":
            a["tel_confiable"] = _telefono_confiable(c, cedulas_tel)

    cedula_orden = ids.get("cedula")
    resultados = []
    for alerta_id, a in por_alerta.items():
        tipos, cedulas_alerta = a["tipos"], a["fila"].get("cedulas_alerta") or []
        contradice = bool(cedula_orden and cedulas_alerta and cedula_orden not in cedulas_alerta)
        if "cedula" in tipos:
            resultado = "atribuida"
        elif "telefono" in tipos:
            resultado = "ambigua" if contradice else ("atribuida" if a["tel_confiable"] else "posible")
        elif "placa" in tipos:
            resultado = "vehiculo"
        else:                      # solo nombre o últimos 8 dígitos
            resultado = "descartada" if contradice else "posible"
        if resultado != "descartada":
            resultados.append({**a["fila"], "alerta_id": alerta_id, "resultado": resultado, "coincidencias": tipos})

    # Dos o más alertas distintas con un dato fuerte (cédula o teléfono): conflicto
    fuertes = [r for r in resultados if {"cedula", "telefono"} & set(r["coincidencias"])]
    if len(fuertes) > 1:
        for r in fuertes:
            r["resultado"] = "ambigua"
    return sorted(resultados, key=lambda r: (r["resultado"] != "atribuida", r["alerta_id"]))


def _detalle_atribuido(f: dict) -> dict:
    categorias = f.get("categorias") or []
    recomendaciones = [RECOMENDACIONES[c] for c in categorias if c in RECOMENDACIONES] or [RECOMENDACIONES["otro"]]
    return {
        "nivel": f.get("nivel"),
        "nivel_texto": NIVELES.get(f.get("nivel"), ""),
        "motivo": f.get("motivo_general"),
        "incidentes": f.get("incidentes") or 0,
        "ultimo_incidente": f.get("ultimo_incidente"),
        "categorias": [CATEGORIAS.get(c, c) for c in categorias],
        "recomendaciones": recomendaciones,
        "saldo_pendiente": round(float(f.get("saldo_pendiente") or 0), 2),
        "saldo_en_disputa": round(float(f.get("saldo_en_disputa") or 0), 2),
        "revision_vencida": bool(f.get("revision_vencida")),
    }


def publico(r: dict, atribuida: bool | None = None) -> dict:
    """Lo que ve el usuario. Sin atribución: SOLO el nombre de referencia y qué dato
    coincidió (puede ser otra persona). Nunca una puntuación ni la "fuerza"."""
    atribuida = r["resultado"] == "atribuida" if atribuida is None else atribuida
    salida = {
        "alerta_id": r["alerta_id"],
        "nombre": r.get("nombre_referencia"),
        "resultado": "atribuida" if atribuida else r["resultado"],
        "mensaje": RESULTADOS["atribuida" if atribuida else r["resultado"]],
        "datos_coincidentes": [TIPOS_TEXTO[t] for t in r["coincidencias"]],
    }
    if atribuida:
        salida.update(_detalle_atribuido(r))
    return salida


def alertas_de(taller_id, ids: dict[str, str]) -> list[dict]:
    """Resultados (internos, con todos los datos) para UN cliente/orden."""
    if not ids or not modulo_activo(taller_id, MODULO):
        return []
    try:
        coincidencias, cedulas_tel = _buscar(taller_id, [ids])
    except Exception as e:
        _log(f"Búsqueda no disponible ({type(e).__name__}); ¿falta la migración?")
        return []
    return _resolver(ids, coincidencias, cedulas_tel)


def alertas_de_orden(taller_id, orden: dict) -> list[dict]:
    return alertas_de(taller_id, ids_de_orden(orden))


def alertas_para_mostrar(taller_id, orden: dict) -> list[dict]:
    """Versión pública para la ficha del vehículo y la verificación previa."""
    return [publico(r) for r in alertas_de_orden(taller_id, orden)]


def marcar_filas(taller_id, filas: list[dict], campo_placa: str = "placa") -> None:
    """Distintivo LIGERO en búsquedas, listas y tarjetas: "Cliente con alerta" si
    está atribuida, "Verificar identidad" si no. Sin motivo ni montos. Una sola
    consulta para todas las filas."""
    if not filas or not modulo_activo(taller_id, MODULO):
        return
    por_fila = [ids_de_orden({**f, "placa": f.get(campo_placa)}) for f in filas]
    try:
        coincidencias, cedulas_tel = _buscar(taller_id, por_fila)
    except Exception as e:
        _log(f"Distintivos no disponibles ({type(e).__name__}); ¿falta la migración?")
        return
    if not coincidencias:
        return
    for fila, ids in zip(filas, por_fila):
        resultados = _resolver(ids, coincidencias, cedulas_tel)
        if resultados:
            atribuida = any(r["resultado"] == "atribuida" for r in resultados)
            fila["alerta"] = {"atribuida": atribuida,
                              "texto": "Cliente con alerta" if atribuida else "Verificar identidad"}


# ==============================================================================
# VERIFICACIÓN DE IDENTIDAD DESDE LA FICHA
# ==============================================================================
def decidir_identidad_ficha(taller_id, usuario, alerta_id: int, datos: DecisionIdentidad) -> dict:
    """"Es la misma persona" / "Es otra persona" en la ficha. Se comprueba que esa
    alerta realmente coincida SIN atribución con los datos de la ficha (no sirve
    para revelar alertas cualquiera) y queda la constancia."""
    exigir_modulo(taller_id, MODULO)
    resultados = alertas_de_orden(taller_id, {"placa": datos.placa, "cedula": datos.cedula,
                                              "telefono": datos.telefono, "cliente": datos.nombre})
    r = next((x for x in resultados if x["alerta_id"] == alerta_id), None)
    if r is None or r["resultado"] == "atribuida":
        raise HTTPException(status_code=404, detail="No hay una coincidencia por verificar para esos datos.")
    tipo = "identidad_confirmada" if datos.decision == "misma" else "identidad_descartada"
    _accion(repo_alertas.confirmar, "No se pudo registrar la verificación.",
            taller_id, alerta_id, usuario, tipo, "ficha", r["coincidencias"], r["resultado"])
    return {"status": "ok", "alerta": publico(r, atribuida=True) if datos.decision == "misma" else None}


# ==============================================================================
# GEOR IA: verificación + confirmación antes de registrar un INGRESO
# ==============================================================================
def revisar_ingreso(alertas: list[dict], usuario, estado_previo: dict | None,
                    identidad_nueva: dict | None, confirmadas_nuevas) -> tuple[dict | None, dict, list]:
    """
    Decide qué falta antes de registrar el ingreso de un cliente con alertas.
    Devuelve (respuesta_o_None, estado, constancias):
      - respuesta "confirmar_alerta": falta verificar identidad o confirmar/autorizar.
      - respuesta "requiere_autorizacion": hay una alerta de nivel 2 atribuida y la
        cuenta es de personal. No se guarda nada; un supervisor debe registrarla.
      - None: todo resuelto; 'constancias' es lo que se registrará al encolar.
    'estado' viaja dentro del borrador firmado y queda ligado al usuario: un
    borrador decidido por una persona no lo puede usar otra.
    """
    if estado_previo and estado_previo.get("u") and estado_previo["u"] != usuario.id:
        raise HTTPException(status_code=403, detail=(
            "Esta confirmación la inició otra persona. Vuelve a escribir el registro desde tu sesión."))
    decisiones = {str(k): dict(v) for k, v in ((estado_previo or {}).get("d") or {}).items()}
    nuevas_identidad = {str(k): v for k, v in (identidad_nueva or {}).items()}
    nuevas_confirmadas = {str(x) for x in (confirmadas_nuevas or [])}

    items, constancias = [], []
    falta, sin_permiso = False, False
    for r in alertas:
        clave = str(r["alerta_id"])
        d = decisiones.setdefault(clave, {"identidad": None, "ok": False})
        if r["resultado"] != "atribuida" and d["identidad"] is None and clave in nuevas_identidad:
            d["identidad"] = nuevas_identidad[clave]
        if d["identidad"] == "otra":
            items.append({**publico(r), "paso": "resuelta"})
            constancias.append(("identidad_descartada", r))
            continue
        atribuida = r["resultado"] == "atribuida" or d["identidad"] == "misma"
        if not atribuida:
            falta = True
            items.append({**publico(r), "paso": "identidad"})
            continue
        if d["identidad"] == "misma":
            constancias.append(("identidad_confirmada", r))
        nivel2 = r.get("nivel") == "autorizacion_supervisor"
        if nivel2 and not usuario.es_supervisor:
            sin_permiso = True
            items.append({**publico(r, atribuida=True), "paso": "autorizacion"})
            continue
        if not d["ok"] and clave in nuevas_confirmadas:
            d["ok"] = True
        if not d["ok"]:
            falta = True
        items.append({**publico(r, atribuida=True), "paso": "resuelta" if d["ok"] else
                      ("autorizacion" if nivel2 else "confirmacion")})
        constancias.append(("autorizacion" if nivel2 else "confirmacion", r))

    estado = {"u": usuario.id, "d": decisiones}
    if sin_permiso:
        return {
            "status": "requiere_autorizacion",
            "alertas": items,
            "mensaje_bd": ("Este cliente requiere la autorización de un supervisor. No se registró nada: "
                           "pide a un supervisor que registre el ingreso desde su sesión."),
        }, estado, []
    if falta:
        return {
            "status": "confirmar_alerta",
            "alertas": items,
            "es_supervisor": usuario.es_supervisor,
            "mensaje_bd": "Este cliente coincide con una alerta del taller. Revísala antes de continuar.",
        }, estado, []
    return None, estado, constancias


def registrar_constancias(taller_id, usuario, constancias: list, mensaje_id) -> None:
    """Deja constancia de cada decisión (identidad, confirmación o autorización).
    Se llama al encolar el ingreso; la orden se enlaza después (enlazar_orden)."""
    for tipo, r in constancias:
        resultado = "atribuida" if tipo in ("confirmacion", "autorizacion") else r["resultado"]
        repo_alertas.confirmar(taller_id, r["alerta_id"], usuario, tipo, "ingreso_geor",
                               r["coincidencias"], resultado, mensaje_id, None)


def enlazar_orden(taller_id, mensaje_id, reparacion_id) -> None:
    """Lo llama el trabajador de la cola al crear la orden. Nunca interrumpe el registro."""
    if not mensaje_id or not reparacion_id or not modulo_activo(taller_id, MODULO):
        return
    try:
        repo_alertas.enlazar_orden(taller_id, int(mensaje_id), int(reparacion_id))
    except Exception as e:
        _log(f"No se pudo enlazar la orden {int(reparacion_id)} al mensaje {int(mensaje_id)} ({type(e).__name__})")


def resumen_para_aviso(alertas: list[dict]) -> list[dict]:
    """Una línea para la ventana de cierre que ya existe (sin modal propio).
    Solo alertas atribuidas: sin atribución no se muestran montos."""
    salida = []
    for r in alertas:
        if r["resultado"] != "atribuida":
            continue
        d = _detalle_atribuido(r)
        if d["saldo_pendiente"] > 0:
            linea = f"Cliente con saldo pendiente de ${d['saldo_pendiente']:.2f}: cobrar antes de entregar."
        elif d["saldo_en_disputa"] > 0:
            linea = f"Cliente con monto en disputa: ${d['saldo_en_disputa']:.2f}."
        else:
            linea = "Cliente con alerta: " + d["recomendaciones"][0]
        salida.append({"alerta_id": r["alerta_id"], "nombre": r.get("nombre_referencia"), "linea": linea})
    return salida


# ==============================================================================
# GESTIÓN (supervisor; escritura auditada)
# ==============================================================================
_AYUDA_IDENTIFICADOR = {
    "cedula": "una cédula (10 dígitos) o RUC (13) válidos",
    "telefono": "celular 09xxxxxxxx o convencional 0Xxxxxxxx",
    "placa": "letras y números, como ABC1234",
    "nombre": "nombre y apellido",
}


def _identificadores_json(entradas: list[IdentificadorEntrada]) -> list[dict]:
    """Normaliza lo que escribió el usuario; avisa con claridad si un dato no sirve.
    Una cédula con dígito verificador inválido no se guarda."""
    salida, vistos = [], set()
    for e in entradas:
        valor = identificador_normalizado(e.tipo, e.valor)
        if not valor:
            raise HTTPException(status_code=400, detail=(
                f"Uno de los datos no es válido como {TIPOS_TEXTO[e.tipo]}: usa {_AYUDA_IDENTIFICADOR[e.tipo]}."))
        if (e.tipo, valor) not in vistos:
            vistos.add((e.tipo, valor))
            salida.append({"tipo": e.tipo, "valor": valor, "original": e.valor.strip()[:120]})
    return salida


def _monto(v):
    return None if v is None else round(float(v), 2)


def _incidente_json(inc: IncidenteEntrada) -> dict:
    if inc.fecha_incidente.isoformat() > hoy_ecuador_str():
        raise HTTPException(status_code=400, detail="La fecha del incidente no puede ser futura.")
    salida = {
        "categoria": inc.categoria,
        "descripcion": validar_descripcion(inc.descripcion),
        "fecha_incidente": inc.fecha_incidente.isoformat(),
        "reparacion_id": inc.reparacion_id,
    }
    if inc.monto_acordado is not None:
        salida["monto_acordado"] = _monto(inc.monto_acordado)
        salida["monto_recibido"] = _monto(inc.monto_recibido or 0)
    return salida


def crear(taller_id, usuario, datos: NuevaAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "agregar clientes a la lista de alertas")
    ids = _identificadores_json(datos.identificadores)
    incidente = _incidente_json(datos.incidente) if datos.incidente else None
    alerta_id = _accion(repo_alertas.crear, "No se pudo crear la alerta.", taller_id, usuario,
                        datos.nombre_referencia, datos.motivo_general, datos.nivel, datos.motivo_nivel, ids, incidente)
    return {"status": "ok", "alerta_id": alerta_id}


def listar(taller_id, usuario, estado: str | None) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "ver la lista de alertas")
    if estado not in (None, "", "activa", "inactiva"):
        raise HTTPException(status_code=400, detail="Estado no válido.")
    alertas = repo_alertas.listar(taller_id, estado or None)
    ids = [a["id"] for a in alertas]
    conteo = repo_alertas.contar_incidentes(taller_id, ids)
    datos: dict = {}
    for i in repo_alertas.identificadores(taller_id, ids):
        if i["activo"]:
            datos.setdefault(i["alerta_id"], []).append(
                {"tipo": i["tipo"], "valor": i["valor"], "compartido": i.get("compartido", False)})
    hoy = hoy_ecuador_str()
    for a in alertas:
        a["incidentes"] = conteo.get(a["id"], 0)
        a["identificadores"] = datos.get(a["id"], [])
        a["nivel_texto"] = NIVELES.get(a["nivel"], "")
        a["revision_vencida"] = a["estado"] == "activa" and str(a.get("revisar_antes_de") or "9999") < hoy
    return {"alertas": alertas, "categorias": CATEGORIAS, "niveles": NIVELES}


def detalle(taller_id, usuario, alerta_id: int) -> dict:
    """Ficha completa de una alerta (supervisor): identificadores con su historial,
    incidentes con sus versiones, deudas con estado y movimientos, bitácora,
    confirmaciones, solicitudes y teléfonos usados por otro titular."""
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "ver el detalle de una alerta")
    alerta = repo_alertas.obtener(taller_id, alerta_id)
    if not alerta:
        raise HTTPException(status_code=404, detail="Alerta no encontrada.")
    versiones = repo_alertas.incidentes(taller_id, alerta_id)
    reemplazadas = {v["corrige_a"] for v in versiones if v.get("corrige_a")}
    for v in versiones:
        v["categoria_texto"] = CATEGORIAS.get(v["categoria"], v["categoria"])
        v["vigente"] = v["id"] not in reemplazadas and not v["anulado"]
        v["reemplazado"] = v["id"] in reemplazadas
    deudas = repo_alertas.deudas(taller_id, alerta_id)
    for d in deudas:
        d["estado_texto"] = ESTADOS_DEUDA.get(d["estado"], d["estado"])
    try:
        conflictos = repo_alertas.telefonos_en_conflicto(taller_id, alerta_id, usuario.id)
    except Exception as e:
        _log(f"Conflictos de teléfono no disponibles para la alerta {int(alerta_id)} ({type(e).__name__})")
        conflictos = []
    alerta["nivel_texto"] = NIVELES.get(alerta["nivel"], "")
    alerta["revision_vencida"] = alerta["estado"] == "activa" and str(alerta.get("revisar_antes_de")) < hoy_ecuador_str()
    vigentes = [v for v in versiones if v["vigente"]]
    return {
        "alerta": alerta,
        "identificadores": repo_alertas.identificadores(taller_id, [alerta_id]),
        "telefonos_en_conflicto": conflictos,
        "incidentes": versiones,
        "deudas": deudas,
        "movimientos": repo_alertas.movimientos(taller_id, alerta_id),
        "eventos": repo_alertas.eventos(taller_id, alerta_id),
        "confirmaciones": repo_alertas.confirmaciones(taller_id, alerta_id),
        "solicitudes": repo_alertas.solicitudes(taller_id, alerta_id=alerta_id),
        "categorias": CATEGORIAS,
        "recomendaciones": sorted({RECOMENDACIONES[v["categoria"]] for v in vigentes if v["categoria"] in RECOMENDACIONES}),
    }


def actualizar(taller_id, usuario, alerta_id: int, datos: ActualizacionAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "cambiar el nivel o el motivo")
    if datos.nivel and not datos.motivo_nivel:
        raise HTTPException(status_code=400, detail="Cambiar el nivel exige una justificación (10 a 300 caracteres).")
    _accion(repo_alertas.actualizar, "No se pudo actualizar la alerta.",
            taller_id, alerta_id, usuario, datos.nivel, datos.motivo_nivel, datos.motivo_general)
    return {"status": "ok"}


def cambiar_estado(taller_id, usuario, alerta_id: int, datos: CambioEstadoAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "activar o desactivar una alerta")
    _accion(repo_alertas.cambiar_estado, "No se pudo cambiar el estado.",
            taller_id, alerta_id, usuario, datos.estado, datos.motivo)
    return {"status": "ok"}


def revisar(taller_id, usuario, alerta_id: int, datos: RevisionAlerta) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "revisar una alerta")
    proxima = _accion(repo_alertas.revisar, "No se pudo registrar la revisión.", taller_id, alerta_id, usuario, datos.nota)
    return {"status": "ok", "proxima_revision": proxima}


def registrar_incidente(taller_id, usuario, alerta_id: int, datos: IncidenteEntrada) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "registrar incidentes")
    nuevo = _accion(repo_alertas.registrar_incidente, "No se pudo registrar el incidente.",
                    taller_id, alerta_id, usuario, _incidente_json(datos))
    return {"status": "ok", "incidente_id": nuevo}


def corregir_incidente(taller_id, usuario, incidente_id: int, datos: CorreccionIncidente) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "corregir o anular incidentes")
    cambios: dict = {}
    if datos.categoria:
        cambios["categoria"] = datos.categoria
    if datos.descripcion:
        cambios["descripcion"] = validar_descripcion(datos.descripcion)
    if datos.fecha_incidente:
        if datos.fecha_incidente.isoformat() > hoy_ecuador_str():
            raise HTTPException(status_code=400, detail="La fecha del incidente no puede ser futura.")
        cambios["fecha_incidente"] = datos.fecha_incidente.isoformat()
    if datos.monto_acordado is not None:
        # 0 = el incidente deja de ser económico (la base guarda NULL en ambos montos)
        cambios["monto_acordado"] = _monto(datos.monto_acordado) or None
        if cambios["monto_acordado"] is None:
            cambios["monto_recibido"] = None
    if datos.monto_recibido is not None and cambios.get("monto_acordado", 1) is not None:
        cambios["monto_recibido"] = _monto(datos.monto_recibido)
    if not cambios and not datos.anular:
        raise HTTPException(status_code=400, detail="No hay cambios que guardar.")
    nuevo = _accion(repo_alertas.corregir_incidente, "No se pudo corregir el incidente.",
                    taller_id, incidente_id, usuario, cambios, datos.motivo_correccion, datos.anular)
    return {"status": "ok", "incidente_id": nuevo}


def agregar_identificadores(taller_id, usuario, alerta_id: int, entradas: list[IdentificadorEntrada]) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "agregar datos a una alerta")
    n = _accion(repo_alertas.agregar_identificadores, "No se pudieron agregar los datos.",
                taller_id, alerta_id, usuario, _identificadores_json(entradas))
    return {"status": "ok", "agregados": n}


def retirar_identificador(taller_id, usuario, identificador_id: int, datos: RetiroIdentificador) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "retirar datos de una alerta")
    _accion(repo_alertas.retirar_identificador, "No se pudo retirar el dato.",
            taller_id, identificador_id, usuario, datos.causa, datos.motivo)
    return {"status": "ok"}


def marcar_telefono_compartido(taller_id, usuario, identificador_id: int, datos: TelefonoCompartido) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "marcar un teléfono como compartido")
    _accion(repo_alertas.marcar_telefono_compartido, "No se pudo actualizar el teléfono.",
            taller_id, identificador_id, usuario, datos.compartido, datos.motivo)
    return {"status": "ok"}


def movimiento_deuda(taller_id, usuario, origen_id: int, datos: MovimientoDeuda) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "registrar abonos, disputas o condonaciones")
    estado = _accion(repo_alertas.movimiento_deuda, "No se pudo registrar el movimiento.",
                     taller_id, origen_id, usuario, datos.tipo, _monto(datos.monto), datos.nota)
    return {"status": "ok", "estado": estado, "estado_texto": ESTADOS_DEUDA.get(estado, estado)}


# ==============================================================================
# SOLICITUDES DEL TITULAR (supervisor; plazo legal de 15 días)
# ==============================================================================
DIAS_AVISO_SOLICITUD = 10      # desde el día 10 se avisa


def _con_plazo(s: dict, hoy: date) -> dict:
    try:
        vence = date.fromisoformat(str(s["vence_en"])[:10])
        s["dias_restantes"] = (vence - hoy).days
        abierta = s["estado"] in ("recibida", "en_curso", "aprobada")
        s["aviso_plazo"] = abierta and hoy >= date.fromisoformat(str(s["recibida_en"])[:10]) + timedelta(days=DIAS_AVISO_SOLICITUD)
        s["vencida"] = abierta and s["dias_restantes"] < 0
    except Exception:
        s["dias_restantes"], s["aviso_plazo"], s["vencida"] = None, False, False
    return s


def listar_solicitudes(taller_id, usuario, abiertas: bool) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "ver las solicitudes del titular")
    hoy = date.fromisoformat(hoy_ecuador_str())
    return {"solicitudes": [_con_plazo(s, hoy) for s in repo_alertas.solicitudes(taller_id, abiertas=abiertas)]}


def buscar_titular(taller_id, usuario, cedula: str, telefono: str) -> dict:
    """Todas las alertas del taller (también inactivas) que identifican a esa persona
    por cédula o teléfono. Para responder una solicitud del titular."""
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "buscar alertas de un titular")
    pares = [(t, v) for t, v in (("cedula", identificador_normalizado("cedula", cedula)),
                                 ("telefono", identificador_normalizado("telefono", telefono))) if v]
    if not pares:
        raise HTTPException(status_code=400, detail="Indica una cédula válida o un teléfono completo.")
    ids = repo_alertas.alertas_por_identificadores(taller_id, pares)
    return {"alertas": repo_alertas.resumen_alertas(taller_id, ids)}


def registrar_solicitud(taller_id, usuario, datos: NuevaSolicitudTitular) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "registrar solicitudes del titular")
    if re.search(r"\d{7,}", re.sub(r"[\s.\-]", "", datos.referencia)):
        raise HTTPException(status_code=400, detail=(
            "La referencia no debe incluir números de cédula ni de teléfono: anota solo el canal y la fecha."))
    nueva = _accion(repo_alertas.registrar_solicitud, "No se pudo registrar la solicitud.", taller_id, usuario,
                    datos.tipo, datos.recibida_en.isoformat(), datos.referencia, datos.alerta_id)
    return {"status": "ok", "solicitud_id": nueva}


def actualizar_solicitud(taller_id, usuario, solicitud_id: int, datos: ActualizacionSolicitud) -> dict:
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "resolver solicitudes del titular")
    if datos.estado in ("atendida", "rechazada", "aprobada") and not datos.resolucion:
        raise HTTPException(status_code=400, detail="Escribe la resolución (10 a 1000 caracteres).")
    _accion(repo_alertas.actualizar_solicitud, "No se pudo actualizar la solicitud.",
            taller_id, solicitud_id, usuario, datos.estado, datos.resolucion, datos.alerta_id)
    return {"status": "ok"}


def exportar_titular(taller_id, usuario, solicitud_id: int, alerta_ids: list[int]) -> dict:
    """Reporte de acceso: se devuelve para entregarlo y se registra la entrega.
    No se guarda copia."""
    exigir_modulo(taller_id, MODULO)
    _exigir_supervisor(usuario, "generar el reporte de acceso")
    datos = _accion(repo_alertas.exportar_titular, "No se pudo generar el reporte.",
                    taller_id, solicitud_id, usuario, sorted(set(alerta_ids)))
    return {"status": "ok", "finalidad": ("Registro interno del taller sobre incumplimientos de pago, disputas o "
                                          "acuerdos, para advertir al personal antes de aceptar un trabajo."),
            "reporte": datos}


# ==============================================================================
# PLATAFORMA (superadmin): sin contenido de alertas
# ==============================================================================
def _accion_admin(funcion, mensaje_error: str, *args):
    return _accion(funcion, mensaje_error, *args)


def conteos(admin_id) -> dict:
    return {"talleres": _accion_admin(repo_alertas.conteos_por_taller, "No se pudieron leer los conteos.", admin_id)}


def politica() -> dict:
    try:
        return {"politica": repo_alertas.politica_vigente()}
    except Exception as e:
        _log(f"Política no disponible ({type(e).__name__}); ¿falta la migración?")
        return {"politica": None}


def nueva_politica(admin_id, datos) -> dict:
    nueva = _accion_admin(repo_alertas.politica_nueva_version, "No se pudo guardar la política.",
                          admin_id, datos.model_dump())
    return {"status": "ok", "version": nueva}


def candidatas(admin_id) -> dict:
    """Solo ids, taller y fecha de desactivación. No borra nada."""
    filas = _accion_admin(repo_alertas.candidatas_eliminacion, "No se pudo leer la lista.", admin_id)
    return {"candidatas": filas, "aprobadas": repo_alertas.solicitudes_aprobadas()}


def eliminar_por_solicitud(admin_id, solicitud_id: int) -> dict:
    filas = _accion_admin(repo_alertas.eliminar_por_solicitud, "No se pudo ejecutar la eliminación.",
                          admin_id, solicitud_id)
    _log(f"Eliminación por solicitud {int(solicitud_id)}: {int(filas or 0)} filas")
    return {"status": "ok", "filas_borradas": filas}


def purgar(admin_id) -> dict:
    filas = _accion_admin(repo_alertas.purgar_por_conservacion, "No se pudo ejecutar la purga.", admin_id)
    return {"status": "ok", "filas_borradas": filas}


def tarea_diaria() -> int:
    """Desactiva las alertas con la revisión vencida más la gracia. Nunca borra.
    Es idempotente: correrla dos veces el mismo día no cambia nada."""
    try:
        n = repo_alertas.vencer_revision()
        if n:
            _log(f"Tarea diaria: {int(n)} alertas desactivadas por revisión vencida")
        return int(n or 0)
    except Exception as e:
        _log(f"Tarea diaria no disponible ({type(e).__name__}); ¿falta la migración?")
        return 0
