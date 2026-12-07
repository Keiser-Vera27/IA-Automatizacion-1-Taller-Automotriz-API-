"""
Ruta de recepción de mensajes de la app: enruta cada texto a registro,
consulta analítica o pregunta.
"""

import asyncio
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from backend.core.normalizacion import normalizar_placa
from backend.core.tiempo import ahora_utc_str, validar_fecha_iso, ZONA_ECUADOR
from backend.ia.analista import responder_consulta_analitica
from backend.ia.prompts import construir_prompt_enrutador, construir_prompt_extraccion
from backend.ia.proveedores import generar_json_con_respaldo
from backend.modelos.ordenes import ClasificacionMensaje, RouterIntencion, SolicitudUnificada
from backend.repositorios import reparaciones as repo_reparaciones
from backend.servicios.acceso import obtener_cliente_seguro, obtener_sesion
from backend.servicios import alertas as servicio_alertas
from backend.servicios import ajustes_inventario
from backend.servicios.caja import (
    es_pedido_ordenes_dia,
    interpretar_fecha_consulta,
    ordenes_cerradas_del_dia,
)
from backend.servicios.cola import encolar_registro, firmar_borrador, leer_borrador_confirmado
from backend.servicios.modulos import modulo_activo, MODULOS
from backend.servicios.ordenes import validar_orden_trabajo
from backend.servicios.repeticiones import BLOQUEAR, CONFIRMAR, revisar_envio
from backend.servicios.tecnicos import obtener_tecnicos_registrados
from backend.core import limites
from backend.trabajadores.cola import trabajador_silencioso

router = APIRouter()

# Tope de mensajes a Geor IA por taller
MENSAJES_POR_VENTANA = 40
VENTANA_MENSAJES = 5 * 60

# ==============================================================================
# RECEPCIÓN WEB UNIFICADA (ENRUTADOR INTELIGENTE)
# ==============================================================================
# Cada texto que escribe el personal pasa por aquí. Primero se decide qué
# pide (registro, consulta, órdenes de un día o imprimir una orden) y luego
# se atiende con la función de esa acción.

@router.post("/procesar-mensaje")
async def procesar_mensaje_unificado(solicitud: SolicitudUnificada, background_tasks: BackgroundTasks, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    texto_usuario = solicitud.texto
    tiempo_actual = ahora_utc_str()

    # Tope de uso: 40 mensajes cada 5 minutos por taller (de sobra para el trabajo
    # normal; frena un script que dispare mensajes y gaste la cuota de la IA)
    limites.exigir(f"geor:{taller_id}", MENSAJES_POR_VENTANA, VENTANA_MENSAJES,
                   "Se enviaron demasiados mensajes en poco tiempo.")

    # Mismo texto repetido: la 2.ª vez se pregunta, la 3.ª se bloquea. Va antes de
    # cualquier 'await' (y de gastar la IA). Las confirmaciones del modal reenvían
    # el mismo texto a propósito, por eso no cuentan.
    if not solicitud.borrador:
        decision, minutos = revisar_envio(taller_id, texto_usuario, solicitud.confirmar_repetido)
        if decision == CONFIRMAR:
            return {
                "status": "confirmar_repetido",
                "mensaje_bd": ("Acabas de enviar exactamente este mismo mensaje. Si es un registro "
                               "(un ingreso de repuestos, un gasto, una orden), enviarlo otra vez lo "
                               "guarda dos veces. ¿Seguro que quieres enviarlo de nuevo?"),
            }
        if decision == BLOQUEAR:
            raise HTTPException(status_code=429, detail=(
                "Ya enviaste este mismo mensaje dos veces en los últimos 10 minutos, así que no se "
                f"enviará otra vez. Si de verdad necesitas repetirlo, espera unos {minutos} min."))

    # Fecha de hoy en Ecuador: la IA la necesita para resolver "ayer", "el viernes", etc.
    hoy_ec = datetime.now(ZONA_ECUADOR).date()
    accion, placa_extraida, fecha_ia = await _detectar_accion(solicitud, texto_usuario, hoy_ec)

    if accion == "ordenes_dia":
        return _ordenes_del_dia(texto_usuario, fecha_ia, hoy_ec, taller_id)
    if accion == "generar_orden":
        return _orden_para_imprimir(placa_extraida, taller_id)
    if accion == "consulta":
        return _consulta_analitica(cliente_seguro, texto_usuario, taller_id, tiempo_actual)
    return await _registro(solicitud, texto_usuario, cliente_seguro, taller_id, tiempo_actual, background_tasks, request)


# ------------------------------------------------------------------------------
# 1. ¿Qué pide el mensaje?
# ------------------------------------------------------------------------------
async def _detectar_accion(solicitud: SolicitudUnificada, texto_usuario: str, hoy_ec) -> tuple[str, str, str]:
    """Devuelve (acción, placa, fecha) del mensaje."""
    if solicitud.borrador:
        # Confirmación desde el modal "faltan datos": ya sabemos que es un registro
        return "registro", "", ""
    if es_pedido_ordenes_dia(texto_usuario):
        # Pedido claro ("dame las órdenes cerradas del viernes 9 de octubre"):
        # se resuelve sin gastar una llamada a la IA y sin riesgo de que la
        # IA lo confunda con un registro.
        return "ordenes_dia", "", ""
    try:
        # 1. Obtenemos el JSON de Groq o DeepSeek
        prompt_router = construir_prompt_enrutador(texto_usuario, hoy_ec)
        resultado_bruto, proveedor_usado = await asyncio.to_thread(generar_json_con_respaldo, prompt_router)
        # 2. Forzamos la validación estricta con Pydantic para evitar alucinaciones
        resultado_validado = RouterIntencion.model_validate(resultado_bruto)
        return resultado_validado.accion, resultado_validado.placa, resultado_validado.fecha
    except Exception as e:
        print(f"Router de IA falló en ambos proveedores o falló validación Pydantic. Error: {e}")
        return _accion_por_palabras(texto_usuario), "", ""


def _accion_por_palabras(texto_usuario: str) -> str:
    """Respaldo sin IA: si el texto parece una pregunta es consulta; si no, registro."""
    texto_min = texto_usuario.lower()
    palabras_consulta = (
        "cuánt", "cuant", "cuál", "cual", "quién", "quien", "qué", "que ",
        "cómo", "como ", "dame", "dime", "muéstrame", "muestrame",
        "cuando fue", "última vez", "ultima vez", "?"
    )
    return "consulta" if any(p in texto_min for p in palabras_consulta) else "registro"


# ------------------------------------------------------------------------------
# 2. Acciones de lectura: órdenes de un día, imprimir orden, consulta con IA
# ------------------------------------------------------------------------------
def _ordenes_del_dia(texto_usuario: str, fecha_ia: str, hoy_ec, taller_id) -> dict:
    """Órdenes cerradas de un día (respaldo del cierre de caja)."""
    # 1) Fecha leída del texto sin IA (fiable); 2) si no, la que dio la IA
    fecha = interpretar_fecha_consulta(texto_usuario, hoy_ec) or validar_fecha_iso(fecha_ia)
    if not fecha:
        raise HTTPException(status_code=400, detail=(
            "No pude identificar el día. Escríbelo así: "
            "\"dame las órdenes cerradas del 9 de octubre de 2026\"."))
    if fecha > hoy_ec.isoformat():
        raise HTTPException(status_code=400, detail=f"La fecha {fecha} todavía no ha llegado.")
    return {
        "status": "ordenes_dia",
        **ordenes_cerradas_del_dia(taller_id, fecha),
    }


def _orden_para_imprimir(placa_extraida: str, taller_id) -> dict:
    """Última orden de la placa, con sus repuestos, para generar la orden de trabajo."""
    placa = normalizar_placa(placa_extraida)
    orden = repo_reparaciones.ultima_de_placa_con_detalles(taller_id, placa)
    # Un error 400 hace que el frontend muestre el aviso (bloque 'if (!res.ok)')
    if not orden:
        raise HTTPException(status_code=400, detail=f"No se encontraron registros para la placa {placa} en este taller.")
    return {
        "status": "imprimir_orden",
        "datos_orden": orden[0],
        "mensaje_bd": f"Preparando la orden de trabajo para el vehículo {placa}."
    }


def _consulta_analitica(cliente_seguro, texto_usuario: str, taller_id, tiempo_actual: str) -> dict:
    """Pregunta sobre los datos del taller, respondida por el gerente analítico."""
    if not modulo_activo(taller_id, "consultas_ia"):
        return {
            "status": "éxito_consulta",
            "tipo_detectado": "consulta",
            "mensaje_bd": ("Las consultas con IA no están incluidas en el plan de tu taller. "
                           "Si las necesitas, comunícate con Keiser para activarlas."),
            "registrado_a_las": tiempo_actual
        }
    try:
        respuesta_analitica = responder_consulta_analitica(cliente_seguro, texto_usuario, taller_id)
    except Exception as e:
        print(f"Falló la consulta analítica: {e}")
        respuesta_analitica = (
            "El asistente de IA no está disponible en este momento. "
            "Intenta de nuevo en unos segundos."
        )

    # Si la IA no está disponible (cuota agotada, saturación, o cualquier
    # falla), NO descartamos el mensaje. Lo guardamos en la cola para que
    # se reintente solo cuando la IA vuelva a responder. Si en verdad era
    # una pregunta (no una acción), el trabajador de la cola simplemente
    # la marcará como "Error (No clasificable)" sin efecto — inofensivo.
    señales_no_disponible = ("no está disponible", "temporalmente saturado")
    if any(s in respuesta_analitica for s in señales_no_disponible):
        encolar_registro(cliente_seguro, taller_id, texto_usuario, tiempo_actual, None)
        respuesta_analitica += "\n\nTu mensaje quedó guardado y se procesará automáticamente en cuanto la IA esté disponible."

    return {
        "status": "éxito_consulta",
        "tipo_detectado": "consulta",
        "mensaje_bd": respuesta_analitica,
        "registrado_a_las": tiempo_actual
    }


# ------------------------------------------------------------------------------
# 3. Registro: validación previa con el usuario + cola en segundo plano
# ------------------------------------------------------------------------------
async def _registro(solicitud: SolicitudUnificada, texto_usuario: str, cliente_seguro, taller_id,
                    tiempo_actual: str, background_tasks: BackgroundTasks, request: Request | None = None) -> dict:
    mapa_tecnicos = obtener_tecnicos_registrados(taller_id)

    if solicitud.borrador:
        # Paso 2: el usuario completó los datos faltantes en el modal
        texto_usuario, resultado = leer_borrador_confirmado(solicitud, taller_id)
    else:
        # Paso 1: la IA extrae los datos AHORA para poder revisarlos antes de guardar
        resultado = await _extraer_registro(texto_usuario, taller_id, mapa_tecnicos)

    # Plan sin inventario: se avisa en lugar de guardar un movimiento de repuestos
    if resultado and resultado.get("tipo") in ("inventario", "devolucion", "ajuste") and not modulo_activo(taller_id, "inventario"):
        return {
            "status": "modulo_no_disponible",
            "modulo": "inventario",
            "mensaje_bd": (f"El \"{MODULOS['inventario']['nombre']}\" no está incluido en el plan de tu taller, "
                           "así que este movimiento de repuestos no se guardó. Si lo necesitas, comunícate con Keiser."),
        }

    # Ajuste de un repuesto existente: SIEMPRE se confirma antes de guardar
    if resultado and resultado.get("tipo") == "ajuste" and resultado.get("ajuste"):
        if not solicitud.borrador:
            # Paso 1: mostrar "antes -> después" y pedir confirmación; no se guarda nada
            previa = ajustes_inventario.vista_previa(taller_id, resultado["ajuste"])
            return {
                "status": "confirmar_ajuste",
                "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
                **previa,
                "mensaje_bd": "Revisa los cambios antes de aplicarlos.",
            }
        # Paso 2: el borrador firmado volvió desde "Sí, aplicar cambios"
        resultado["ajuste"]["confirmado"] = True

    revision = {"garantia": None, "pendientes_cierre": [], "cierre_descartado": False}
    alertas_ingreso, aviso_alerta = [], []
    if resultado and resultado.get("tipo") == "reparacion" and resultado.get("reparacion"):
        # Cliente con alerta: se revisa ANTES que los datos faltantes, para que
        # el personal lo sepa desde el primer momento.
        respuesta, alertas_ingreso, aviso_alerta = await _revisar_alertas(
            solicitud, resultado, texto_usuario, taller_id, request)
        if respuesta:
            return respuesta      # el usuario debe ver la alerta y confirmar
        respuesta, revision = await _revisar_orden(resultado, texto_usuario, taller_id, mapa_tecnicos)
        if respuesta:
            return respuesta      # el usuario debe completar datos o confirmar el cierre

    # La marca interna de confirmación no viaja a la cola (el trabajador no la necesita)
    if resultado:
        resultado.pop("_alertas_confirmadas", None)
    mensaje_id = encolar_registro(cliente_seguro, taller_id, texto_usuario, tiempo_actual, resultado)
    if alertas_ingreso:
        _guardar_confirmaciones(taller_id, request, alertas_ingreso, mensaje_id)
    background_tasks.add_task(trabajador_silencioso)

    return {
        "status": "éxito",
        "tipo_detectado": "registro",
        "validado": resultado is not None,
        "tipo_ajuste": bool(resultado and resultado.get("tipo") == "ajuste"),
        "garantia": revision["garantia"],
        "pendientes_cierre": revision["pendientes_cierre"],
        # La IA creyó que era un cierre pero el mensaje no dice que se terminó/cobró
        "cierre_descartado": revision["cierre_descartado"],
        # Avance o cierre de la orden de un cliente con alerta: aviso que NO bloquea
        "alerta_aviso": aviso_alerta,
        "mensaje_bd": ("Ajuste confirmado. Aplicando los cambios al inventario."
                       if resultado is not None and resultado.get("tipo") == "ajuste" else
                       "¡Recibido en la nube! Procesando registro en segundo plano.")
                      if resultado is not None else
                      "Recibido. La IA no está disponible en este momento: el registro se procesará automáticamente cuando vuelva.",
        "registrado_a_las": tiempo_actual
    }


# ------------------------------------------------------------------------------
# Cliente con alerta interna ("lista negra")
# ------------------------------------------------------------------------------
async def _revisar_alertas(solicitud: SolicitudUnificada, resultado: dict, texto_usuario: str,
                           taller_id, request: Request | None) -> tuple[dict | None, list, list]:
    """
    ¿La orden es de un cliente con alerta activa? Devuelve (respuesta, alertas, aviso):
    - INGRESO (no hay orden abierta de esa placa): exige confirmación explícita.
      Sin ella responde "confirmar_alerta" con el borrador firmado y NO guarda
      nada. La validación es aquí, en el backend: no depende de lo que diga la IA.
    - AVANCE o CIERRE de una orden ya abierta: no bloquea (ya se confirmó al
      ingresar); devuelve un aviso para mostrar, p. ej., "cobrar antes de entregar".
    Las alertas que el usuario ya confirmó viajan dentro del borrador firmado
    (_alertas_confirmadas), así no se vuelven a pedir al completar datos.
    """
    orden = resultado["reparacion"]
    alertas = await asyncio.to_thread(servicio_alertas.alertas_de_orden, taller_id, orden)
    if not alertas:
        return None, [], []

    placa = normalizar_placa(str(orden.get("vehiculo") or "").strip())
    abierta = bool(placa and placa != "S/C" and await asyncio.to_thread(repo_reparaciones.abierta_de_placa, taller_id, placa))
    if abierta:
        return None, [], servicio_alertas.resumen_para_aviso(alertas)

    usuario = obtener_sesion(request)[2] if request is not None else None
    confirmadas = list(resultado.get("_alertas_confirmadas") or []) + list(solicitud.alertas_confirmadas or [])
    faltan = servicio_alertas.pendientes_de_confirmar(alertas, confirmadas)
    if faltan:
        requiere_jefe = any(a["nivel"] == "requiere_jefe" for a in alertas)
        return {
            "status": "confirmar_alerta",
            "alertas": alertas,
            "requiere_jefe": requiere_jefe,
            "puede_confirmar": bool(usuario and (usuario.es_jefe or not requiere_jefe)),
            "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
            "mensaje_bd": "Este cliente tiene antecedentes registrados en el taller. Revisa la alerta antes de continuar.",
        }, [], []

    # Todo confirmado: el rol debe alcanzar (una alerta "requiere_jefe" solo la confirma un jefe)
    if usuario is None:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    servicio_alertas.exigir_rol_para(alertas, usuario)
    # Se recuerda dentro del borrador por si después faltan datos (siguiente ventana)
    resultado["_alertas_confirmadas"] = sorted({a["alerta_id"] for a in alertas})
    return None, alertas, []


def _guardar_confirmaciones(taller_id, request: Request | None, alertas: list, mensaje_id) -> None:
    """Deja constancia de quién continuó pese a la alerta. El ingreso ya quedó en
    la cola: si esta constancia fallara, se informa en el log pero no se pierde el trabajo."""
    try:
        usuario = obtener_sesion(request)[2]
        servicio_alertas.registrar_confirmaciones_de_ingreso(taller_id, usuario, alertas, mensaje_id)
    except Exception as e:
        print(f"[alertas] No se pudo registrar la confirmación del mensaje {mensaje_id}: {e}")


async def _extraer_registro(texto_usuario: str, taller_id, mapa_tecnicos: dict) -> dict | None:
    """Datos estructurados del mensaje, o None si la IA no está disponible."""
    try:
        prompt = construir_prompt_extraccion(taller_id, texto_usuario, list(mapa_tecnicos.values()))
        bruto, _ = await asyncio.to_thread(generar_json_con_respaldo, prompt)
        resultado = ClasificacionMensaje.model_validate(bruto).model_dump()
        # La confirmación de un ajuste la da el usuario en la app, nunca la IA
        if resultado.get("ajuste"):
            resultado["ajuste"]["confirmado"] = False
        return resultado
    except Exception as e:
        # IA no disponible: no se bloquea el trabajo del taller. El mensaje se
        # encola igual y el trabajador lo procesará cuando la IA responda.
        print(f"Pre-validación no disponible, se encola sin validar: {e}")
        return None


async def _revisar_orden(resultado: dict, texto_usuario: str, taller_id, mapa_tecnicos: dict) -> tuple[dict | None, dict]:
    """
    Revisa la orden antes de guardarla. Devuelve (respuesta, revisión):
    'respuesta' no es None cuando hay que pedirle algo al usuario (datos que
    faltan o confirmar el cierre); en ese caso NO se guarda nada.
    """
    orden, faltantes, contexto = await asyncio.to_thread(
        validar_orden_trabajo, resultado["reparacion"], taller_id, mapa_tecnicos, texto_usuario)
    resultado["reparacion"] = orden
    revision = {"garantia": contexto.get("garantia"),
                "pendientes_cierre": contexto.get("pendientes_cierre") or [],
                "cierre_descartado": False}
    if faltantes:
        # El frontend muestra el modal para completar los datos
        return {
            "status": "faltan_datos",
            "faltantes": faltantes,
            "tecnicos": sorted(mapa_tecnicos.values()),
            "contexto": contexto,
            "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
            "mensaje_bd": ("Faltan datos obligatorios para cerrar la orden de trabajo."
                           if contexto.get("es_cierre") else
                           "Faltan datos obligatorios para registrar el ingreso del vehículo."),
        }, revision

    # NINGUNA orden se cierra sin que el usuario vea el resumen y lo confirme
    if contexto.get("es_cierre") and not isinstance(orden.get("cierra"), bool):
        return {
            "status": "confirmar_cierre",
            "contexto": contexto,
            "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
            "mensaje_bd": "Confirma el cierre de la orden.",
        }, revision
    # Decisión final explícita para el trabajador de la cola
    orden["cierra"] = bool(contexto.get("es_cierre"))
    revision["cierre_descartado"] = contexto.get("cierre_descartado", False)
    return None, revision
