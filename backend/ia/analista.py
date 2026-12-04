"""
Gerente analítico: responde preguntas sobre los datos del taller usando
herramientas (funciones de reporte) y redacta la respuesta con la IA.
"""

import json

from backend.core.busqueda_repuestos import ordenar_por_parecido
from backend.core.normalizacion import _sin_tildes, normalizar_placa
from backend.core.tiempo import limites_dia_ecuador, validar_fecha_iso
from backend.ia.proveedores import (
    elegir_herramienta_con_respaldo,
    hay_respaldo,
    redactar_con_respaldo,
)
from backend.repositorios import analitica as repo_analitica, inventario as repo_inventario, reparaciones as repo_reparaciones

# ==============================================================================
# GERENTE ANALÍTICO 
# ==============================================================================

HERRAMIENTAS_REPORTES = [
    {
        "type": "function",
        "function": {
            "name": "historial_vehiculo",
            "description": (
                "Busca el historial de reparaciones de un vehículo por su placa. "
                "cuándo vino la última vez,"
                "por qué motivo o daño llegó,  "
                "qué se le hizo, cuánto se cobró, método de pago o técnico responsable."
            ),
            "parameters": {
                "type": "object",
                "properties": {"placa": {"type": "string", "description": "Placa del vehículo, ej: ABB777"}},
                "required": ["placa"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cliente_top_visitas",
            "description": "Devuelve el cliente que más veces ha visitado el taller en un año específico.",
            "parameters": {
                "type": "object",
                "properties": {"anio": {"type": "integer", "description": "Año a consultar, ej: 2026"}},
                "required": ["anio"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cliente_top_gasto",
            "description": "Devuelve el cliente que más dinero ha gastado en el taller y el monto total.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fecha_inicio": {"type": "string", "description": "Fecha inicio YYYY-MM-DD, opcional"},
                    "fecha_fin": {"type": "string", "description": "Fecha fin YYYY-MM-DD, opcional"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clientes_top_gasto",
            "description": (
                "Ranking de los clientes que más dinero han gastado en el taller (top 3 por defecto, "
                "o la cantidad que pida el usuario, hasta 10), con el total gastado, el número de "
                "visitas cobradas y los vehículos de cada uno. Úsala cuando pidan VARIOS clientes: "
                "'top 3 de clientes', 'los 5 clientes que más gastan', 'mis mejores clientes'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cantidad": {"type": "integer", "description": "Cuántos clientes devolver, 1 a 10. Por defecto 3"},
                    "fecha_inicio": {"type": "string", "description": "Fecha inicio YYYY-MM-DD, opcional"},
                    "fecha_fin": {"type": "string", "description": "Fecha fin YYYY-MM-DD, opcional"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rendimiento_tecnico",
            "description": (
                "Calcula cuánto dinero ha generado un técnico específico, o el ranking de todos "
                "los técnicos, en un mes y año dado."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "mes": {"type": "integer", "description": "Mes numérico, 1 a 12"},
                    "anio": {"type": "integer", "description": "Año, ej: 2026"},
                    "tecnico": {"type": "string", "description": "Nombre del técnico/oficial, opcional"},
                },
                "required": ["mes", "anio"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "info_repuesto",
            "description": (
                "Busca repuestos en el inventario por nombre, código, marca o descripción libre "
                "de compatibilidad (ej: 'sensor CKP Sail 1.4 2013'). No hace falta el código exacto: "
                "la búsqueda es flexible y puede devolver varios resultados de distintas marcas. "
                "Un modelo de vehículo (Spark, Sail, Aveo) es la APLICACIÓN del repuesto, no su marca."
            ),
            "parameters": {
                "type": "object",
                "properties": {"nombre_o_codigo": {"type": "string", "description": "Descripción, nombre, marca o código del repuesto, tal como lo dijo el usuario"}},
                "required": ["nombre_o_codigo"],
            },
        },
    },
]

def ranking_clientes_por_gasto(cliente_seguro, taller_id, cantidad=3,
                               fecha_inicio: str | None = None, fecha_fin: str | None = None) -> list[dict]:
    """
    Top N de clientes por dinero gastado (órdenes 'Terminado', igual que el "Total gastado"
    de la ficha del vehículo). Agrupa por nombre del cliente sin tildes ni mayúsculas para
    que "José Pérez" y "jose perez" cuenten como el mismo; si la orden no tiene nombre,
    usa el teléfono. Fechas opcionales (YYYY-MM-DD, hora de Ecuador) sobre la fecha de salida.
    """
    try:
        cantidad = max(1, min(10, int(cantidad or 3)))
    except (TypeError, ValueError):
        cantidad = 3
    inicio = validar_fecha_iso(fecha_inicio) if fecha_inicio else None
    fin = validar_fecha_iso(fecha_fin) if fecha_fin else None
    filas = repo_analitica.cobradas_para_ranking(
        cliente_seguro, taller_id,
        limites_dia_ecuador(inicio)[0] if inicio else None,
        limites_dia_ecuador(fin)[1] if fin else None)

    grupos: dict[str, dict] = {}
    for o in filas:
        nombre = str(o.get("cliente") or "").strip()
        telefono = str(o.get("telefono") or "").strip()
        clave = _sin_tildes(nombre).strip() or telefono
        if not clave:
            continue   # sin nombre ni teléfono no hay a quién atribuirle el gasto
        g = grupos.setdefault(clave, {"cliente": nombre or telefono, "telefono": telefono,
                                      "total_gastado": 0.0, "visitas": 0, "vehiculos": []})
        g["total_gastado"] += float(o.get("cobro") or 0)
        g["visitas"] += 1
        placa = str(o.get("vehiculo") or "").strip()
        if placa and placa not in g["vehiculos"]:
            g["vehiculos"].append(placa)
        if telefono and not g["telefono"]:
            g["telefono"] = telefono

    ranking = sorted(grupos.values(), key=lambda g: g["total_gastado"], reverse=True)[:cantidad]
    for g in ranking:
        g["total_gastado"] = round(g["total_gastado"], 2)
    return ranking


def ejecutar_funcion_reporte(cliente_seguro, nombre_funcion: str, args: dict) -> dict:
    if nombre_funcion == "historial_vehiculo":
        placa = normalizar_placa(args.get("placa", ""))
        data = repo_reparaciones.historial_de_placa(cliente_seguro, args.get("_taller_id"), placa, 10)
        return {"resultados": data}

    if nombre_funcion == "cliente_top_visitas":
        anio = args.get("anio")
        data = repo_analitica.cliente_top_visitas(cliente_seguro, args.get("_taller_id"), anio)
        return {"resultado": data[0] if data else None}

    if nombre_funcion == "cliente_top_gasto":
        params = {"p_taller_id": args.get("_taller_id")}
        if args.get("fecha_inicio"):
            params["p_fecha_inicio"] = args["fecha_inicio"]
        if args.get("fecha_fin"):
            params["p_fecha_fin"] = args["fecha_fin"]
        data = repo_analitica.cliente_top_gasto(cliente_seguro, params)
        return {"resultado": data[0] if data else None}

    if nombre_funcion == "clientes_top_gasto":
        return {"resultados": ranking_clientes_por_gasto(
            cliente_seguro, args.get("_taller_id"), args.get("cantidad"),
            args.get("fecha_inicio"), args.get("fecha_fin"))}

    if nombre_funcion == "rendimiento_tecnico":
        params = {"p_taller_id": args.get("_taller_id"), "p_mes": args.get("mes"), "p_anio": args.get("anio")}
        if args.get("tecnico"):
            params["p_tecnico"] = args["tecnico"]
        data = repo_analitica.rendimiento_tecnico(cliente_seguro, params)
        return {"resultados": data}

    if nombre_funcion == "info_repuesto":
        termino = args.get("nombre_o_codigo", "")
        # Búsqueda de texto completo (no ILIKE literal): encuentra coincidencias
        # aunque el usuario no sepa el código exacto ni el orden de las palabras
        # ("sensor CKP Sail 1.4 2013" en vez de "CKP001"). El campo "aplicacion"
        # es el que guarda la compatibilidad de vehículo — nunca lo infiere la IA.
        taller_id = args.get("_taller_id")
        data = repo_analitica.buscar_repuestos(cliente_seguro, taller_id, termino, 15)
        if data:
            return {"resultados": data}
        # La búsqueda de la base exige TODAS las palabras y no entiende tildes ni
        # abreviaturas ("cuerpos aceleracion chev spark"). Si no encontró nada, se
        # busca con tolerancia sobre el inventario del taller y se avisa qué palabras
        # no aparecieron (por ejemplo, un vehículo que no figura en la aplicación).
        parecidos = ordenar_por_parecido(repo_inventario.todo_del_taller(cliente_seguro, taller_id), termino)
        if not parecidos["resultados"]:
            return {"resultados": []}
        faltan = parecidos["palabras_sin_coincidencia"]
        return {
            "resultados": parecidos["resultados"],
            "nota": ("Coincidencia parcial: estos repuestos no mencionan "
                     + ", ".join(f"'{p}'" for p in faltan)
                     + " en su nombre, marca, código ni aplicación registrada. Dilo al usuario: "
                       "puede que sí le sirvan pero su aplicación no esté cargada.") if faltan else "",
        }

    return {"error": f"Función '{nombre_funcion}' no reconocida"}

def formatear_resultado_sin_ia(nombre_funcion: str, resultado: dict) -> str:
    if nombre_funcion == "info_repuesto":
        items = resultado.get("resultados", [])
        if not items:
            return "No encontré ningún repuesto que coincida con esa descripción."
        lineas = [f"**Encontrado{'s' if len(items) > 1 else ''} ({len(items)}):**"]
        if resultado.get("nota"):
            lineas.insert(0, "_Coincidencia parcial: revisa la aplicación de estos repuestos._")
        for r in items:
            lineas.append(
                f"- **{r.get('nombre', '?')}** — Marca: {r.get('marca', 'N/A')} · "
                f"Código: {r.get('codigo', 'S/C')} · Aplicación: {r.get('aplicacion', 'N/A')} · "
                f"Precio: ${r.get('precio_venta', 0)} · Stock: {r.get('cantidad', 0)} · "
                f"Proveedor: {r.get('proveedor', 'N/A')}"
            )
        return "\n".join(lineas)

    if nombre_funcion == "historial_vehiculo":
        items = resultado.get("resultados", [])
        if not items:
            return "No encontré registros para esa placa."
        lineas = ["**Historial del vehículo:**"]
        for r in items:
            lineas.append(
                f"- {r.get('fecha_hora', '?')}: {r.get('trabajo_realizado', 'N/A')} — "
                f"${r.get('cobro', 0)} ({r.get('metodo_pago', 'N/A')}) por {r.get('oficial', 'N/A')}"
            )
        return "\n".join(lineas)

    if nombre_funcion in ("cliente_top_visitas", "cliente_top_gasto"):
        r = resultado.get("resultado")
        if not r:
            return "No hay datos suficientes para calcular esto todavía."
        return f"**Resultado:** {r}"

    if nombre_funcion == "clientes_top_gasto":
        items = resultado.get("resultados", [])
        if not items:
            return "No hay órdenes cobradas para armar el ranking de clientes en ese periodo."
        lineas = [f"**Top {len(items)} de clientes que más han gastado:**"]
        for i, r in enumerate(items, start=1):
            vehiculos = ", ".join(r.get("vehiculos") or []) or "sin placa"
            lineas.append(f"{i}. **{r.get('cliente', '?')}**: ${r.get('total_gastado', 0):,.2f} "
                          f"({r.get('visitas', 0)} visitas, vehículos: {vehiculos})")
        return "\n".join(lineas)

    if nombre_funcion == "rendimiento_tecnico":
        items = resultado.get("resultados", [])
        if not items:
            return "No hay registros de técnicos para ese periodo."
        lineas = ["**Rendimiento por técnico:**"]
        for r in items:
            lineas.append(f"- {r.get('oficial', '?')}: ${r.get('total_generado', 0)} ({r.get('trabajos', 0)} trabajos)")
        return "\n".join(lineas)

    return f"Resultado: {resultado}"

def responder_consulta_analitica(cliente_seguro, texto_usuario: str, taller_id) -> str:
    """
    Motor analítico de dos turnos: el modelo decide qué función llamar,
    nosotros la ejecutamos contra Supabase, y el modelo redacta la
    respuesta final en español con el resultado real. Groq es el
    proveedor principal; DeepSeek es el respaldo si Groq falla.
    """
    instruccion_sistema = (
        "Eres el gerente analítico de un taller mecánico. Para responder preguntas "
        "sobre historial de vehículos, clientes, técnicos o repuestos, SIEMPRE debes "
        "llamar a la función correspondiente en vez de inventar una respuesta. "
        "Si la pregunta no menciona mes/año explícito para técnicos, usa el mes y año actuales."
    )

    llamada_nombre = None
    args = {}
    texto_directo = None

    try:
        msj = elegir_herramienta_con_respaldo(
            [
                {"role": "system", "content": instruccion_sistema},
                {"role": "user", "content": texto_usuario},
            ],
            HERRAMIENTAS_REPORTES,
        )
    except Exception as e:
        print(f"La IA no pudo decidir la consulta analítica: {e}")
        if not hay_respaldo():
            return "El asistente de IA no está disponible en este momento. Intenta de nuevo en unos minutos."
        return "El asistente de IA no está disponible en este momento (ni el proveedor principal ni el de respaldo). Intenta de nuevo en unos minutos."

    if msj.tool_calls:
        llamada_nombre = msj.tool_calls[0].function.name
        args = json.loads(msj.tool_calls[0].function.arguments or "{}")
    else:
        texto_directo = msj.content or "No pude interpretar esa pregunta como una consulta de reportes."

    if texto_directo is not None:
        return texto_directo

    resultado_funcion = ejecutar_funcion_reporte(cliente_seguro, llamada_nombre, {**args, "_taller_id": taller_id})

    # --- Segundo turno: redactar la respuesta final con el resultado real ---
    instruccion_redaccion = (
        "Redacta la respuesta final en español, clara y con formato Markdown. "
        "Si el resultado viene vacío, dilo explícitamente en vez de inventar datos. "
        "Si el resultado trae varios repuestos (distintas marcas, códigos o aplicaciones), "
        "Si el resultado trae una 'nota' de coincidencia parcial, dilo con tus palabras: "
        "los repuestos encontrados no indican ese vehículo en su aplicación registrada. "
        "Nunca digas que un modelo de vehículo (Spark, Aveo...) es la marca del repuesto. "
        "MUÉSTRALOS TODOS por separado con su marca, precio y stock — nunca elijas uno solo "
        "ni afirmes cuál es el correcto para el vehículo del cliente; esa decisión es del taller, "
        "no tuya. Nunca afirmes que un repuesto es compatible con un vehículo salvo que el campo "
        "'aplicación' del resultado lo confirme explícitamente."
    )
    mensajes_redaccion = [
        {"role": "system", "content": instruccion_redaccion},
        {"role": "user", "content": texto_usuario},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": llamada_nombre, "arguments": json.dumps(args)},
        }]},
        {"role": "tool", "tool_call_id": "call_1", "content": json.dumps(resultado_funcion)},
    ]

    try:
        return redactar_con_respaldo(mensajes_redaccion)
    except Exception as e:
        print(f"Ningún proveedor de IA pudo redactar la respuesta final: {e}")

    # Última red de seguridad: mostrar el dato crudo sin redacción de IA.
    return formatear_resultado_sin_ia(llamada_nombre, resultado_funcion)
