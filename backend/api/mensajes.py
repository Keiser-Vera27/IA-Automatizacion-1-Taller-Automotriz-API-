"""
Ruta de recepción de mensajes de la app: enruta cada texto a registro,
consulta analítica o pregunta.
"""

import asyncio
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from backend.core.config import supabase
from backend.core.normalizacion import normalizar_placa
from backend.core.seguridad import obtener_cliente_seguro
from backend.core.tiempo import DIAS_SEMANA_ES, ZONA_ECUADOR, ahora_utc_str, validar_fecha_iso
from backend.ia.analista import responder_consulta_analitica
from backend.ia.prompts import construir_prompt_extraccion
from backend.ia.proveedores import generar_json_con_respaldo
from backend.modelos.ordenes import (
    ClasificacionMensaje,
    RouterIntencion,
    SolicitudUnificada,
    TrabajoTaller,
)
from backend.servicios.caja import (
    es_pedido_ordenes_dia,
    interpretar_fecha_consulta,
    ordenes_cerradas_del_dia,
)
from backend.servicios.cola import (
    aplicar_precios_corregidos,
    encolar_registro,
    firmar_borrador,
    verificar_borrador,
)
from backend.servicios.modulos import MODULOS, modulo_activo
from backend.servicios.ordenes import (
    CAMPOS_EDITABLES_ORDEN,
    CAMPOS_VACIABLES_ORDEN,
    validar_orden_trabajo,
)
from backend.servicios.tecnicos import obtener_tecnicos_registrados
from backend.trabajadores.cola import trabajador_silencioso

router = APIRouter()

# ==============================================================================
# RECEPCIÓN WEB UNIFICADA (ENRUTADOR INTELIGENTE MODIFICADO)
# ==============================================================================

@router.post("/procesar-mensaje")
async def procesar_mensaje_unificado(solicitud: SolicitudUnificada, background_tasks: BackgroundTasks, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    texto_usuario = solicitud.texto
    tiempo_actual = ahora_utc_str()

    # Fecha de hoy en Ecuador: la IA la necesita para resolver "ayer", "el viernes", etc.
    hoy_ec = datetime.now(ZONA_ECUADOR).date()
    hoy_txt = f"{DIAS_SEMANA_ES[hoy_ec.weekday()]} {hoy_ec.isoformat()}"

    # PROMPT BLINDADO CON REGLAS Y FEW-SHOT (Ejemplos)
    prompt_router = f"""
    Eres el enrutador principal de un sistema de gestión de taller automotriz.
    Tu única tarea es clasificar la intención del texto en una de estas cuatro categorías: 'registro', 'consulta', 'generar_orden' u 'ordenes_dia'.
    Hoy es {hoy_txt} (hora de Ecuador).

    REGLAS CRÍTICAS DE CLASIFICACIÓN:
    1. REGISTRO (Por defecto para ingresos): El usuario proporciona información que debe guardarse.
       - IMPORTANTE: La sola presencia de un vehículo, cliente, placa o diagnóstico implica un REGISTRO de entrada.
       - NUNCA clasifiques como 'generar_orden' o 'consulta' a menos que el usuario pida explícitamente buscar, imprimir o descargar.
    2. CONSULTA: El usuario pregunta por datos históricos o estadísticas (ej. ¿cuándo vino?, ¿cuánto gastó?).
    3. GENERAR_ORDEN: El usuario pide EXPLÍCITAMENTE imprimir, descargar, generar factura u orden de un vehículo que YA existe.
    4. ORDENES_DIA: El usuario pide VER o DESCARGAR las órdenes cerradas/entregadas de un DÍA concreto,
       o el cierre/cuadre de caja de un día. Devuelve en "fecha" ese día en formato YYYY-MM-DD.

    EJEMPLOS DE CLASIFICACIÓN:
    - "Ingresa el Spark GSC8797 por falla de freno" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "Chevrolet Spark blanco Placa GSC8797, Jeferson Laje quiere escaneo" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "¿Cuándo vino el carro placa GSC8797?" -> {{"accion": "consulta", "placa": "", "fecha": ""}}
    - "Genera la orden de trabajo para GSC8797" -> {{"accion": "generar_orden", "placa": "GSC8797", "fecha": ""}}
    - "Imprime la ficha del cliente" -> {{"accion": "generar_orden", "placa": "", "fecha": ""}}
    - "Dame las órdenes cerradas el 3 de septiembre de 2026" -> {{"accion": "ordenes_dia", "placa": "", "fecha": "2026-09-03"}}
    - "Necesito el cierre de caja de ayer" -> {{"accion": "ordenes_dia", "placa": "", "fecha": "<fecha de ayer>"}}

    Responde ESTRICTAMENTE en formato JSON válido con las claves "accion", "placa" y "fecha".
    Texto: "{texto_usuario}"
    """

    fecha_ia = ""
    if solicitud.borrador:
        # Confirmación desde el modal "faltan datos": ya sabemos que es un registro
        accion, placa_extraida = "registro", ""
    elif es_pedido_ordenes_dia(texto_usuario):
        # Pedido claro ("dame las órdenes cerradas del viernes 9 de octubre"):
        # se resuelve sin gastar una llamada a la IA y sin riesgo de que la
        # IA lo confunda con un registro.
        accion, placa_extraida = "ordenes_dia", ""
    else:
        try:
            # 1. Obtenemos el JSON de Groq o DeepSeek
            resultado_bruto, proveedor_usado = await asyncio.to_thread(generar_json_con_respaldo, prompt_router)
        
            # 2. Forzamos la validación estricta con Pydantic para evitar alucinaciones
            resultado_validado = RouterIntencion.model_validate(resultado_bruto)
        
            accion = resultado_validado.accion
            placa_extraida = resultado_validado.placa
            fecha_ia = resultado_validado.fecha
        except Exception as e:
            # Fallback de seguridad (Se mantiene igual que antes)
            print(f"Router de IA falló en ambos proveedores o falló validación Pydantic. Error: {e}")
            texto_min = texto_usuario.lower()
            palabras_consulta = (
                "cuánt", "cuant", "cuál", "cual", "quién", "quien", "qué", "que ",
                "cómo", "como ", "dame", "dime", "muéstrame", "muestrame",
                "cuando fue", "última vez", "ultima vez", "?"
            )
            if any(p in texto_min for p in palabras_consulta):
                accion = "consulta"
            else:
                accion = "registro"
            placa_extraida = ""
    # --- ÓRDENES CERRADAS DE UN DÍA (respaldo del cierre de caja) ---
    if accion == "ordenes_dia":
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

    # --- NUEVA LÓGICA: GENERAR ORDEN DE TRABAJO ---
    if accion == "generar_orden":
        placa = normalizar_placa(placa_extraida)
        
        # Buscamos la reparación más reciente de esa placa, trayendo también sus repuestos anidados.
        # Cliente admin (no cliente_seguro): el JOIN anidado a reparacion_detalles/inventario
        # requiere que esas tablas también tengan política RLS de SELECT, y no la tienen.
        orden = (
            supabase.table("reparaciones")
            .select("*, reparacion_detalles(*, inventario(codigo, nombre))")
            .eq("vehiculo", placa)
            .eq("taller_id", taller_id)
            .order("fecha_hora", desc=True)
            .limit(1)
            .execute()
        )
        
        # Lanzamos un HTTPException (Error 400) para que tu frontend salte al bloque 'if (!res.ok)'
        if not orden.data:
            raise HTTPException(status_code=400, detail=f"No se encontraron registros para la placa {placa} en este taller.")
            
        # Enviamos el paquete de datos puros al frontend
        return {
            "status": "imprimir_orden",
            "datos_orden": orden.data[0],
            "mensaje_bd": f"Preparando la orden de trabajo para el vehículo {placa}."
        }

    # --- CONSULTA ANALÍTICA ---
    if accion == "consulta" and not modulo_activo(taller_id, "consultas_ia"):
        return {
            "status": "éxito_consulta",
            "tipo_detectado": "consulta",
            "mensaje_bd": ("Las consultas con IA no están incluidas en el plan de tu taller. "
                           "Si las necesitas, comunícate con Keiser para activarlas."),
            "registrado_a_las": tiempo_actual
        }
    if accion == "consulta":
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
            cliente_seguro.table("cola_mensajes").insert({
                "taller_id": taller_id,
                "texto": texto_usuario,
                "fecha_hora": tiempo_actual,
                "estado": "Pendiente"
            }).execute()
            respuesta_analitica += "\n\nTu mensaje quedó guardado y se procesará automáticamente en cuanto la IA esté disponible."

        return {
            "status": "éxito_consulta",
            "tipo_detectado": "consulta",
            "mensaje_bd": respuesta_analitica,
            "registrado_a_las": tiempo_actual
        }

    # --- REGISTRO: validación previa + cola en segundo plano ---
    mapa_tecnicos = obtener_tecnicos_registrados(taller_id)
    resultado = None

    if solicitud.borrador:
        # Paso 2: el usuario completó los datos faltantes en el modal
        borrador = verificar_borrador(solicitud.borrador, taller_id)
        texto_usuario, resultado = borrador["texto"], borrador["resultado"]
        if resultado.get("tipo") == "reparacion" and resultado.get("reparacion"):
            # Un campo opcional del ingreso puede llegar vacío a propósito
            # (el usuario borró un dato mal escrito para completarlo al cierre)
            completados = {}
            for k, v in (solicitud.datos_confirmados or {}).items():
                valor = str(v or "").strip()
                if k in CAMPOS_EDITABLES_ORDEN and (valor or k in CAMPOS_VACIABLES_ORDEN):
                    completados[k] = valor
            # Se revalida con el modelo (normaliza la placa, etc.)
            resultado["reparacion"] = TrabajoTaller.model_validate({**resultado["reparacion"], **completados}).model_dump()
            aplicar_precios_corregidos(resultado["reparacion"], solicitud.precios)
            # Decisión del usuario en la ventana de confirmación de cierre
            if solicitud.decision_cierre:
                resultado["reparacion"]["cierra"] = solicitud.decision_cierre == "cerrar"
    else:
        # Paso 1: la IA extrae los datos AHORA para poder revisarlos antes de guardar
        try:
            prompt = construir_prompt_extraccion(taller_id, texto_usuario, list(mapa_tecnicos.values()))
            bruto, _ = await asyncio.to_thread(generar_json_con_respaldo, prompt)
            resultado = ClasificacionMensaje.model_validate(bruto).model_dump()
        except Exception as e:
            # IA no disponible: no se bloquea el trabajo del taller. El mensaje se
            # encola igual y el trabajador lo procesará cuando la IA responda.
            print(f"Pre-validación no disponible, se encola sin validar: {e}")
            resultado = None

    # Plan sin inventario: se avisa en lugar de guardar un movimiento de repuestos
    if resultado and resultado.get("tipo") in ("inventario", "devolucion") and not modulo_activo(taller_id, "inventario"):
        return {
            "status": "modulo_no_disponible",
            "modulo": "inventario",
            "mensaje_bd": (f"El \"{MODULOS['inventario']['nombre']}\" no está incluido en el plan de tu taller, "
                           "así que este movimiento de repuestos no se guardó. Si lo necesitas, comunícate con Keiser."),
        }

    garantia_aviso = None
    pendientes_cierre = []
    cierre_descartado = False
    if resultado and resultado.get("tipo") == "reparacion" and resultado.get("reparacion"):
        orden, faltantes, contexto = await asyncio.to_thread(
            validar_orden_trabajo, resultado["reparacion"], taller_id, mapa_tecnicos, texto_usuario)
        resultado["reparacion"] = orden
        garantia_aviso = contexto.get("garantia")
        pendientes_cierre = contexto.get("pendientes_cierre") or []
        if faltantes:
            # NO se guarda nada: el frontend muestra el modal para completar
            return {
                "status": "faltan_datos",
                "faltantes": faltantes,
                "tecnicos": sorted(mapa_tecnicos.values()),
                "contexto": contexto,
                "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
                "mensaje_bd": ("Faltan datos obligatorios para cerrar la orden de trabajo."
                               if contexto.get("es_cierre") else
                               "Faltan datos obligatorios para registrar el ingreso del vehículo."),
            }

        # Punto 4: NINGUNA orden se cierra sin que el usuario vea el resumen y
        # lo confirme. Mientras no confirme, no se guarda nada.
        if contexto.get("es_cierre") and not isinstance(orden.get("cierra"), bool):
            return {
                "status": "confirmar_cierre",
                "contexto": contexto,
                "borrador": firmar_borrador(taller_id, texto_usuario, resultado),
                "mensaje_bd": "Confirma el cierre de la orden.",
            }
        # Decisión final explícita para el trabajador de la cola
        orden["cierra"] = bool(contexto.get("es_cierre"))
        cierre_descartado = contexto.get("cierre_descartado", False)

    encolar_registro(cliente_seguro, taller_id, texto_usuario, tiempo_actual, resultado)
    background_tasks.add_task(trabajador_silencioso)

    return {
        "status": "éxito",
        "tipo_detectado": "registro",
        "validado": resultado is not None,
        "garantia": garantia_aviso,
        "pendientes_cierre": pendientes_cierre,
        # La IA creyó que era un cierre pero el mensaje no dice que se terminó/cobró
        "cierre_descartado": cierre_descartado,
        "mensaje_bd": "¡Recibido en la nube! Procesando registro en segundo plano."
                      if resultado is not None else
                      "Recibido. La IA no está disponible en este momento: el registro se procesará automáticamente cuando vuelva.",
        "registrado_a_las": tiempo_actual
    }
