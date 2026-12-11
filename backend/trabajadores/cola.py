"""
Trabajador en segundo plano: procesa la cola de mensajes con la IA y
se revisa solo cada 3 minutos para recuperarse de fallos.
"""

import asyncio

from backend.core.tiempo import ahora_utc_str
from backend.ia.prompts import construir_prompt_extraccion
from backend.ia.proveedores import generar_json_con_respaldo
from backend.modelos.ordenes import ClasificacionMensaje
from backend.repositorios import cola_mensajes as repo_cola
from backend.servicios.cola import obtener_datos_pre_extraidos
from backend.servicios.registros import aplicar_registro, ContextoMensaje
from backend.servicios.tecnicos import obtener_tecnicos_registrados

# ==============================================================================
# TRABAJADOR SILENCIOSO
# ==============================================================================
# Recorre los mensajes pendientes de la cola. Por cada uno: obtiene lo que
# extrajo la IA (o lo extrae ahora), lo aplica con servicios/registros.py y
# deja el estado final del mensaje en la cola.

async def trabajador_silencioso():
    print("==================================================")
    print("EL TRABAJADOR SILENCIOSO SE HA DESPERTADO")

    try:
        pendientes = repo_cola.reclamar_pendientes(cantidad=20, max_intentos=3)
        print(f"Mensajes atrapados en la BD: {len(pendientes) if pendientes else 0}")
    except Exception as e:
        print(f"ERROR AL HABLAR CON SUPABASE: {e}")
        return

    print("==================================================")

    if not pendientes:
        return

    for msj in pendientes:
        await _procesar_mensaje(msj)


async def _procesar_mensaje(msj: dict) -> None:
    """Procesa un mensaje de la cola de principio a fin."""
    id_msj = msj["id"]
    taller_id = msj["taller_id"]
    ctx = ContextoMensaje(
        id_msj=id_msj,
        texto=msj["texto"],
        taller_id=taller_id,
        tiempo_actual=ahora_utc_str(),
        # Técnicos registrados del taller (normalizado -> nombre oficial)
        mapa_tecnicos=obtener_tecnicos_registrados(taller_id),
        venia_validado=False,
    )

    resultado = await _clasificar(msj, ctx)
    if resultado is None:
        await asyncio.sleep(2)     # la IA falló: el mensaje ya quedó marcado con el error
        return

    desenlace = aplicar_registro(resultado, ctx)

    cambios_cola = {"estado": desenlace.estado}
    if desenlace.nota:
        cambios_cola["ultimo_error"] = desenlace.nota
    repo_cola.actualizar(id_msj, cambios_cola)
    if desenlace.pausa:
        await asyncio.sleep(3)


async def _clasificar(msj: dict, ctx: ContextoMensaje) -> dict | None:
    """
    Datos estructurados del mensaje. Si ya viene validado desde /procesar-mensaje
    se usan tal cual (no se vuelve a llamar a la IA); si no, se extraen aquí.
    Devuelve None si la IA falló (y deja el error anotado en la cola).
    """
    resultado = obtener_datos_pre_extraidos(msj)
    # Si ya pasó por el modal de validación, no se vuelve a revisar al aplicarlo
    ctx.venia_validado = resultado is not None
    if resultado is None:
        prompt = construir_prompt_extraccion(ctx.taller_id, ctx.texto, list(ctx.mapa_tecnicos.values()))

    try:
        if resultado is None:
            resultado, proveedor_usado = await asyncio.to_thread(generar_json_con_respaldo, prompt)
        return ClasificacionMensaje.model_validate(resultado).model_dump()
    except Exception as e:
        print(f"Error procesando mensaje {ctx.id_msj}: {e}")
        intentos_usados = msj.get("intentos", 1)
        estado_final = "Error permanente (máx. reintentos alcanzado)" if intentos_usados >= 5 else "Error"
        repo_cola.actualizar(ctx.id_msj, {
            "estado": estado_final,
            "ultimo_error": _describir_error_ia(e)
        })
        return None


def _describir_error_ia(e: Exception) -> str:
    """Mensaje corto del error de la IA para el panel de la cola."""
    tipo_error = str(type(e))
    if "ValidationError" in tipo_error:
        return "Error de Formato. IA envió un dato incompleto o inválido."
    if "JSONDecodeError" in tipo_error or "Expecting value" in str(e):
        return "Error. La respuesta de la IA fue ilegible."
    return "Error (IA no disponible o tiempo agotado)."


# ==============================================================================
# AUTO-RECUPERACIÓN DE LA COLA (sin depender de que llegue un mensaje nuevo)
# ==============================================================================
# Antes, si la cola se quedaba a medias (ej: cuota de Gemini agotada), se
# congelaba hasta que alguien enviara otro mensaje nuevo desde la app —
# de ahí los retrasos de horas. Este ciclo revisa la cola cada 3 minutos
# por su cuenta, para que se recupere sola en cuanto la IA vuelva a responder.

async def iniciar_vigilancia_de_cola():
    async def ciclo_de_vigilancia():
        while True:
            await asyncio.sleep(180)  # cada 3 minutos
            try:
                await trabajador_silencioso()
            except Exception as e:
                print(f" Error en el ciclo de auto-recuperación de la cola: {e}")

    asyncio.create_task(ciclo_de_vigilancia())
    asyncio.create_task(ciclo_alertas())


# Revisión anual de las alertas de clientes: desactiva (nunca borra) las alertas
# con la revisión vencida más la gracia. La función es idempotente, así que se
# corre al arrancar y cada 6 horas: si el servidor durmió, se pone al día solo.
async def ciclo_alertas():
    from backend.servicios.alertas import tarea_diaria
    while True:
        try:
            await asyncio.to_thread(tarea_diaria)
        except Exception as e:
            print(f"[alertas] Error en la tarea diaria ({type(e).__name__})")
        await asyncio.sleep(6 * 3600)
