"""
Prompts de la IA: extracción de órdenes desde texto libre y clasificación
de la intención de cada mensaje. Ningún endpoint escribe prompts.
"""

from datetime import date

from backend.core.tiempo import DIAS_SEMANA_ES
from backend.repositorios import catalogo as repo_catalogo, inventario as repo_inventario
from backend.servicios.modulos import modulo_activo

def construir_prompt_extraccion(taller_id, texto: str, nombres_tecnicos: list[str]) -> str:
    """Prompt de extracción de registros (reparación/gasto/inventario/devolución).
    Se usa en dos lugares: la pre-validación síncrona de /procesar-mensaje y el
    trabajador de la cola (cuando el mensaje llegó sin datos pre-extraídos)."""
    lista_tecnicos_str = ", ".join(nombres_tecnicos) if nombres_tecnicos else "(no hay técnicos registrados)"

    lista_servicios_str = _servicios_para_la_ia(taller_id)
    lista_inventario_str = _inventario_para_la_ia(taller_id)

    # PROMPT CON EXTRACCIÓN MEJORADA DE CÉDULA Y BANCO
    prompt = f"""
    Eres un asistente contable inteligente de un taller mecánico.
    Analiza el siguiente mensaje y clasifícalo ESTRICTAMENTE en una de estas 5 categorías: 'reparacion', 'gasto', 'inventario', 'devolucion' o 'ajuste'.

    REGLA DE VENTAS DIRECTAS AL MOSTRADOR:
    Si el mensaje describe la venta de un repuesto a un cliente que no ingresó su vehículo (ej. "se le vendió...", "compró...", "llevó un repuesto"), OBLIGATORIAMENTE es una 'reparacion' con etapa "cierre".
    - Escribe "Venta de repuestos al mostrador" en el campo 'trabajo_realizado'.
    - En el campo 'motivo', escribe "Compra de repuesto".
    - Pon la placa del vehículo obligatoriamente como "S/C" (Sin Código).

    Catálogo oficial de servicios y precios base de este taller:
    {lista_servicios_str}

    Catálogo de repuestos en inventario (código: nombre):
    {lista_inventario_str}

    REGLA DE INGRESO DE REPUESTOS AL INVENTARIO (tipo 'inventario'):
    Si el mensaje dice que entran repuestos al stock (ej. "ingresa 3 bujías a inventario",
    "llegaron 2 filtros del proveedor X"), es 'inventario', NUNCA 'reparacion'.
    - 'codigo' es el CÓDIGO DEL REPUESTO que dice el mensaje (ej. "código cac003" -> "cac003").
      Aunque tenga forma de placa (3 letras y 3 números), en un ingreso a inventario es el
      código del repuesto, NO la placa de un vehículo.
    - 'marca' es la marca del REPUESTO (ej. Stark, Bosch, NGK), no la del vehículo.
    - 'aplicacion' son los vehículos con los que es compatible, escritos completos y con la
      marca del vehículo: "para chev spark" -> "Chevrolet Spark"; "sail 1.4 2013" ->
      "Chevrolet Sail 1.4 2013"; "aveo y spark" -> "Chevrolet Aveo, Chevrolet Spark".
      Usa "General" SOLO si el mensaje no dice para qué vehículo es.

    REGLA DE AJUSTES DE INVENTARIO (tipo 'ajuste'):
    Si el mensaje pide CORREGIR o MODIFICAR un repuesto que YA está en el catálogo de arriba
    (ej. "deja el cac003 en 3 unidades", "quita 2 bujías NGK del stock", "el stock real del
    filtro FA12 es 5", "cambia el precio de venta del cac003 a 160", "corrige el nombre del
    VSS005 a sensor de velocidad"), es 'ajuste'. NO es 'inventario' (eso es cuando LLEGAN
    repuestos nuevos), ni 'devolucion' (un cliente devuelve), ni 'reparacion' (se usó en un carro).
    - 'codigo': el código EXACTO del catálogo. Si el mensaje nombra el repuesto sin código,
      búscalo en el catálogo; si hay duda o no está, deja 'codigo' vacío.
    - Stock: "deja en N" / "el stock real es N" -> cantidad_operacion "fijar", cantidad N.
      "quita/resta/saca N" -> "restar". "agrega/suma N" (corrección, no compra) -> "sumar".
      Si no se habla de cantidad, cantidad_operacion y cantidad en null.
    - Nombre, marca, aplicación, proveedor, costo o precio de venta: SOLO los que el mensaje
      pide cambiar; los demás en null.

    REGLA DE REPUESTOS USADOS:
    Si el mensaje menciona que se usó, cambió o vendió un repuesto (por nombre o por código), 
    BUSCA en el catálogo de inventario de arriba cuál coincide y pon su "codigo" EXACTO en 
    'repuestos_usados'. Si el repuesto mencionado no se parece a ninguno del catálogo, NO lo 
    inventes: omítelo de 'repuestos_usados' (mejor dejarlo fuera que inventar un código que no existe).

    REGLA DE PRECIO NEGOCIADO DE REPUESTOS:
    Si el mensaje dice a qué precio se vendió o se dejó un repuesto (ej. "el TPS se le dejó en 30$",
    "la bomba a 45", "se le cobró 12 el filtro"), pon ese valor en 'precio_unitario' de ESE repuesto
    (precio por unidad). Si no se menciona su precio, deja 'precio_unitario' en null (el sistema
    usará el precio del inventario). Ese precio NO es el 'cobro' total de la orden.

    ETAPA DE LA ORDEN (campo "etapa", OBLIGATORIO en reparaciones). Es la regla MÁS IMPORTANTE:
    - "ingreso": el vehículo LLEGA al taller. Lo que el cliente PIDE o el problema que reporta
      (ej. "quiere mantenimiento a inyectores", "llega por ruido en frenos") va SOLO en 'motivo'.
      En un ingreso: trabajos_nuevos = [], trabajo_realizado = "", cobro = 0. Aunque lo pedido
      coincida con un servicio del catálogo, SIGUE SIENDO el motivo, NO un trabajo hecho.
    - "avance": el vehículo YA está en el taller y se reporta un trabajo adicional, un hallazgo
      o un repuesto a cambiar (ej. "se encontró la bobina 2 dañada, se cambia", "también se le
      hace ABC"). Cada trabajo va como un elemento de trabajos_nuevos. cobro = 0.
    - "cierre": SOLO si el mensaje dice EXPLÍCITAMENTE que se terminó, está listo, se entregó,
      se cobró o el cliente pagó / retiró el vehículo. Si hay duda, NO es cierre.
    - Un mismo mensaje puede traer ingreso y cierre juntos (ej. "llegó Juan con el Spark, se le
      cambió el aceite y se cobraron 35") -> etapa "cierre", con motivo y trabajos_nuevos.

    PRECIOS DE LOS TRABAJOS (trabajos_nuevos):
    1. Si el mensaje menciona el precio de ese trabajo, usa ese precio.
    2. Si no, y el trabajo coincide con un servicio del catálogo, usa su 'precio_base'.
    3. Si no, precio 0.0.

    COBRO: SOLO en etapa "cierre" y SOLO si el mensaje menciona el monto total cobrado o pagado
    (respeta descuentos o rebajas). Si no se menciona, cobro = 0.0 (el sistema sumará los trabajos).

    Responde en JSON con esta estructura EXACTA:
    {{
      "tipo": "reparacion" | "gasto" | "inventario" | "devolucion" | "ajuste",
      "reparacion": {{
          "vehiculo": "EXTRAE SOLO LA PLACA AQUÍ (sin guiones, ej. ABB3322). Si es venta directa, usa 'S/C'",
          "modelo": "Marca y modelo (ej. Chevrolet Sail)",
          "color": "Color del auto (ej. negro)",
          "anio": "Año (ej. 2023)",
          "cilindraje": "Cilindraje (ej. 1.4)",
          "kilometraje": "Kilometraje del odómetro SOLO en números, sin puntos ni 'km' (ej. 'ingresa con 85.400 km' -> 85400). Vacío si no se menciona.",
          "cilindros": "Número de cilindros del motor SOLO si se menciona (ej. 'V6' -> 6, '4 cilindros' -> 4). Vacío si no.",
          "garantia_dias": "SOLO si el mensaje indica la garantía entregada: en DÍAS (ej. '3 meses de garantía' -> 90, '1 año' -> 365, 'sin garantía' -> 0). Vacío si no se menciona.",
          "garantia_km": "SOLO si el mensaje indica garantía en kilómetros (ej. 'o 5.000 km' -> 5000). Vacío si no se menciona.",
          "cliente": "Nombre del cliente",
          "cedula": "Número de cédula, RUC o CI en texto plano, conservando los ceros iniciales (ej. 0912345678). Si el mensaje dice que el cliente NO quiso dar o no tiene cédula, escribe 0000000000. Vacío si no se menciona.",
          "telefono": "Número de teléfono (si se menciona)",
          "motivo": "Razón de ingreso o fallo reportado (ej. 'fallo de cilindro').",
          "etapa": "ingreso" | "avance" | "cierre",
          "trabajos_nuevos": [
              {{"descripcion": "Trabajo hecho o por hacer en ESTE mensaje (nombre del catálogo si coincide). Vacío [] en un ingreso.", "precio": 0.0}}
          ],
          "trabajo_realizado": "Resumen de los trabajos hechos SOLO en avance o cierre. En un ingreso, SIEMPRE vacío.",
          "oficial": "DEBES elegir estrictamente uno de esta lista: [{lista_tecnicos_str}]. Si el mensaje no menciona un técnico o no coincide con ninguno, déjalo vacío (\"\"). NUNCA inventes un nombre.",
          "cobro": "0.0 salvo en un cierre que mencione el monto cobrado",
          "metodo_pago": "efectivo, transferencia, tarjeta, etc.",
          "banco": "Nombre exacto del banco si es transferencia (ej. Pichincha, Guayaquil, Produbanco, Pacifico)",
          "repuestos_usados": [
              {{"codigo": "codigo_repuesto_EXACTO_del_catalogo", "cantidad": 1, "precio_unitario": null}}
          ]
      }} | null,
      "gasto": {{
          "monto": 0.0,
          "motivo": "",
          "vehiculo": "placa o N/A",
          "responsable": ""
      }} | null,
      "inventario": {{
          "codigo": "", "nombre": "", "marca": "", "aplicacion": "vehículos compatibles o General",
          "cantidad": 0, "costo": 0.0, "precio_venta": 0.0, "proveedor": ""
      }} | null,
      "devolucion": {{
          "codigo": "", "cantidad": 0, "motivo": ""
      }} | null,
      "ajuste": {{
          "codigo": "", "cantidad_operacion": "fijar" | "restar" | "sumar" | null, "cantidad": null,
          "nombre": null, "marca": null, "aplicacion": null, "proveedor": null, "costo": null, "precio_venta": null
      }} | null
    }}

    Mensaje: "{texto}"
    """
    return prompt


def construir_prompt_enrutador(texto_usuario: str, hoy_ec: date) -> str:
    """
    Prompt que clasifica la intención de un mensaje: registro, consulta,
    generar_orden u ordenes_dia. Incluye la fecha de hoy en Ecuador para que
    la IA resuelva "ayer", "el viernes", etc. (reglas + ejemplos few-shot).
    """
    hoy_txt = f"{DIAS_SEMANA_ES[hoy_ec.weekday()]} {hoy_ec.isoformat()}"

    return f"""
    Eres el enrutador principal de un sistema de gestión de taller automotriz.
    Tu única tarea es clasificar la intención del texto en una de estas cuatro categorías: 'registro', 'consulta', 'generar_orden' u 'ordenes_dia'.
    Hoy es {hoy_txt} (hora de Ecuador).

    REGLAS CRÍTICAS DE CLASIFICACIÓN:
    1. REGISTRO (Por defecto para ingresos): El usuario proporciona información que debe guardarse.
       - IMPORTANTE: La sola presencia de un vehículo, cliente, placa o diagnóstico implica un REGISTRO de entrada.
       - NUNCA clasifiques como 'generar_orden' o 'consulta' a menos que el usuario pida explícitamente buscar, imprimir o descargar.
       - Pedir que se CORRIJA o MODIFIQUE el inventario (stock, precio, nombre de un repuesto) también
         es REGISTRO, aunque empiece con "cambia", "deja" o "corrige".
    2. CONSULTA: El usuario pregunta por datos históricos o estadísticas (ej. ¿cuándo vino?, ¿cuánto gastó?).
    3. GENERAR_ORDEN: El usuario pide EXPLÍCITAMENTE imprimir, descargar, generar factura u orden de un vehículo que YA existe.
    4. ORDENES_DIA: El usuario pide VER o DESCARGAR las órdenes cerradas/entregadas de un DÍA concreto,
       o el cierre/cuadre de caja de un día. Devuelve en "fecha" ese día en formato YYYY-MM-DD.

    EJEMPLOS DE CLASIFICACIÓN:
    - "Ingresa el Spark GSC8797 por falla de freno" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "Chevrolet Spark blanco Placa GSC8797, Jeferson Laje quiere escaneo" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "Deja el cac003 en 3 unidades" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "Cambia el precio de venta del cac003 a 160" -> {{"accion": "registro", "placa": "", "fecha": ""}}
    - "¿Cuántos cac003 quedan?" -> {{"accion": "consulta", "placa": "", "fecha": ""}}
    - "¿Cuándo vino el carro placa GSC8797?" -> {{"accion": "consulta", "placa": "", "fecha": ""}}
    - "Genera la orden de trabajo para GSC8797" -> {{"accion": "generar_orden", "placa": "GSC8797", "fecha": ""}}
    - "Imprime la ficha del cliente" -> {{"accion": "generar_orden", "placa": "", "fecha": ""}}
    - "Dame las órdenes cerradas el 3 de septiembre de 2026" -> {{"accion": "ordenes_dia", "placa": "", "fecha": "2026-09-03"}}
    - "Necesito el cierre de caja de ayer" -> {{"accion": "ordenes_dia", "placa": "", "fecha": "<fecha de ayer>"}}

    Responde ESTRICTAMENTE en formato JSON válido con las claves "accion", "placa" y "fecha".
    Texto: "{texto_usuario}"
    """


def _servicios_para_la_ia(taller_id) -> str:
    """Catálogo de servicios del taller en texto (nombre: precio base)."""
    try:
        servicios = repo_catalogo.todos(taller_id)
        if not servicios:
            return "No hay servicios registrados aún."
        return "\n".join([
            f"- {s.get('nombre_servicio', s.get('nombre', 'Servicio'))}: ${s.get('precio_base', s.get('precio', 0.0))}"
            for s in servicios
        ])
    except Exception as e:
        print(f"Error interno leyendo el catálogo de servicios: {e}")
        return "Catálogo de servicios no disponible."


def _inventario_para_la_ia(taller_id) -> str:
    """
    Catálogo de repuestos en inventario (código: nombre). Sin esto, la IA no
    tiene forma de saber qué "codigo" poner en repuestos_usados cuando el
    mensaje solo menciona el nombre de la pieza (ej. "usé un filtro de aceite").
    """
    try:
        if not modulo_activo(taller_id, "inventario"):
            return ("Este taller NO lleva inventario: nunca uses los tipos 'inventario', 'devolucion' ni 'ajuste' "
                    "y deja repuestos_usados vacío.")
        inventario = repo_inventario.codigos_y_nombres(taller_id, 500)
        if not inventario:
            return "No hay repuestos registrados en el inventario aún."
        return "\n".join([
            f"- {i.get('codigo', 'S/C')}: {i.get('nombre', '')}"
            for i in inventario
        ])
    except Exception as e:
        print(f"Error interno leyendo el inventario: {e}")
        return "Catálogo de inventario no disponible."
