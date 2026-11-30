"""
Reglas de las órdenes de trabajo: campos obligatorios al ingreso y al
cierre, lista de trabajos, validación completa y cierre sin cobro.
"""

import re
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import (
    _sin_tildes,
    normalizar_kilometraje,
    normalizar_metodo_pago,
    normalizar_telefono_ec,
    validar_identificacion_ec,
)
from backend.core.tiempo import _instante
from backend.servicios.garantias import COLUMNAS_GARANTIA, buscar_garantia
from backend.servicios.materiales import materiales_segun_modulos, total_materiales_cobrables
from backend.servicios.tecnicos import canonizar_tecnico

def guardar_reparacion(operacion: str, datos: dict, id_orden=None):
    def ejecutar(payload):
        tabla = supabase.table("reparaciones")
        if operacion == "insert":
            return tabla.insert(payload).execute()
        return tabla.update(payload).eq("id", id_orden).execute()
    try:
        return ejecutar(datos)
    except APIError as e:
        # Migración 2026-10-07 sin ejecutar: se guarda igual, solo sin esa columna
        if "motivo_antes_cierre" in str(e) and "motivo_antes_cierre" in datos:
            print("Aviso: falta la columna reparaciones.motivo_antes_cierre (migración 2026-10-07).")
            return guardar_reparacion(operacion, {k: v for k, v in datos.items() if k != "motivo_antes_cierre"}, id_orden)
        if any(c in str(e) for c in COLUMNAS_GARANTIA):
            print("Aviso: faltan columnas de garantía/kilometraje (ejecuta la migración 2026-09-23e). Se guarda sin ellas.")
            return ejecutar({k: v for k, v in datos.items() if k not in COLUMNAS_GARANTIA})
        raise

# ------------------------------------------------------------------------------
# Campos obligatorios de una orden de trabajo (en este orden se muestran en el modal)
# ------------------------------------------------------------------------------
# INGRESO del vehículo: solo lo mínimo para abrir la orden sin frenar la recepción.
CAMPOS_OBLIGATORIOS_INGRESO = [
    ("vehiculo", "Placa del vehículo"),
    ("modelo",   "Marca y modelo"),
    ("cliente",  "Nombre y apellido del cliente"),
    ("motivo",   "Motivo de ingreso al taller"),
]
# Se pueden dejar pendientes al ingresar, pero son OBLIGATORIOS para cerrar la
# orden (trabajo terminado): sin ellos la orden no pasa a "Terminado".
CAMPOS_OBLIGATORIOS_AL_CIERRE = [
    ("kilometraje", "Kilometraje actual"),
    ("cedula",   "Cédula o RUC del cliente"),
    ("telefono", "Número de celular"),
    ("oficial",  "Técnico asignado"),
]
CAMPOS_OBLIGATORIOS_ORDEN = CAMPOS_OBLIGATORIOS_INGRESO + CAMPOS_OBLIGATORIOS_AL_CIERRE
CAMPOS_SOLO_INGRESO = {c for c, _ in CAMPOS_OBLIGATORIOS_INGRESO}
# Campos que el usuario puede dejar vacíos en el modal de ingreso (dato opcional mal escrito)
CAMPOS_VACIABLES_ORDEN = {c for c, _ in CAMPOS_OBLIGATORIOS_AL_CIERRE}
# Datos que el usuario puede completar desde el modal
CAMPOS_EDITABLES_ORDEN = {c for c, _ in CAMPOS_OBLIGATORIOS_ORDEN} | {"trabajo_realizado", "cobro", "metodo_pago", "banco"}

# ------------------------------------------------------------------------------
# CIERRE DE ÓRDENES: doble candado + lista de trabajos
# ------------------------------------------------------------------------------
# Candado 2 (determinístico): además de que la IA diga "cierre", el TEXTO debe
# contener una señal clara de trabajo terminado o cobrado. Si falta, la orden
# NO se cierra (queda abierta y se agregan los trabajos como avance).
_SENALES_CIERRE = re.compile(
    r"\b(termin\w*|finaliz\w*|conclu\w*|listo|lista|entreg\w*|cobr\w*|pag[oóa]\w*|cancel[oóa]\w*|"
    r"retir\w*|se\s+(fue|llev\w*)|despach\w*|factur\w*|vend\w*|abon\w*)\b",
    re.IGNORECASE,
)

def hay_senal_cierre(texto: str) -> bool:
    return bool(_SENALES_CIERRE.search(_sin_tildes(texto or "")))

def trabajos_de_orden(orden: dict | None) -> list[dict]:
    """Trabajos ya registrados en una orden (lista jsonb). Órdenes antiguas sin
    lista: su texto de trabajo_realizado cuenta como un solo trabajo."""
    if not orden:
        return []
    lista = orden.get("trabajos")
    if isinstance(lista, list) and lista:
        return [t for t in lista if isinstance(t, dict) and str(t.get("descripcion") or "").strip()]
    texto = str(orden.get("trabajo_realizado") or "").strip()
    return [{"descripcion": texto, "precio": 0.0}] if texto else []

def normalizar_trabajos_nuevos(d: dict, taller_id) -> list[dict]:
    """Trabajos que agrega este mensaje, con precio del catálogo si no se dijo.
    Si la IA solo llenó 'trabajo_realizado' (avance/cierre), se usa como un trabajo."""
    nuevos = [t for t in (d.get("trabajos_nuevos") or []) if str((t or {}).get("descripcion") or "").strip()]
    if not nuevos and d.get("etapa") in ("avance", "cierre") and str(d.get("trabajo_realizado") or "").strip():
        nuevos = [{"descripcion": str(d["trabajo_realizado"]).strip(), "precio": 0.0}]
    if not nuevos:
        return []
    try:
        catalogo = (supabase.table("servicios").select("id, nombre_servicio, precio_base")
                    .eq("taller_id", taller_id).execute().data) or []
    except Exception:
        catalogo = []
    resultado = []
    for t in nuevos:
        desc = re.sub(r"\s+", " ", str(t.get("descripcion"))).strip()[:200]
        precio = float(t.get("precio") or 0)
        desc_n = _sin_tildes(desc)
        coincidencias = [c for c in catalogo if _sin_tildes(c.get("nombre_servicio")) and _sin_tildes(c.get("nombre_servicio")) in desc_n]
        # el nombre más largo es la coincidencia más específica
        servicio = max(coincidencias, key=lambda c: len(c["nombre_servicio"])) if coincidencias else None
        if precio <= 0 and servicio:
            precio = float(servicio.get("precio_base") or 0)
        linea = {"descripcion": desc, "precio": round(precio, 2)}
        if servicio:
            linea["servicio_id"] = servicio.get("id")   # para descontar sus materiales
        resultado.append(linea)
    return resultado

def unir_trabajos(existentes: list[dict], nuevos: list[dict]) -> list[dict]:
    """Agrega los nuevos sin repetir (misma descripción = mismo trabajo)."""
    vistos = {_sin_tildes(t["descripcion"]).strip() for t in existentes}
    lista = list(existentes)
    for t in nuevos:
        clave = _sin_tildes(t["descripcion"]).strip()
        if clave and clave not in vistos:
            vistos.add(clave)
            lista.append(t)
    return lista

def texto_trabajos(lista: list[dict]) -> str:
    return " | ".join(t["descripcion"] for t in lista)

def total_trabajos(lista: list[dict]) -> float:
    return round(sum(float(t.get("precio") or 0) for t in lista), 2)

def validar_orden_trabajo(d: dict, taller_id, mapa_tecnicos: dict[str, str], texto: str = "") -> tuple[dict, list[dict], dict]:
    """Revisa una orden (ingreso o cierre) ANTES de guardarla.
    - INGRESO: solo exige placa, marca/modelo, nombre y apellido del cliente y
      motivo. Los demás datos pueden quedar pendientes; si se escribieron pero
      con formato inválido se avisa como OPCIONAL (se corrige o se deja vacío).
    - CIERRE (trabajo terminado / cobro): exige TODOS los datos, incluidos los
      que no se escribieron al ingresar. Sin ellos la orden no se cierra.
    - Considera lo que el vehículo ya tiene en su última orden (el trabajador
      hereda esos datos), así al cerrar no se vuelve a pedir lo ya registrado.
    - CIERRE solo con doble candado: la IA dice etapa "cierre" Y el texto tiene
      una señal clara (terminó, listo, cobró, pagó...). O bien, el usuario ya
      decidió en la ventana de confirmación (d["cierra"] True/False).
    - Devuelve (orden_normalizada, faltantes, contexto)."""
    d = dict(d)
    placa = str(d.get("vehiculo") or "").strip()
    texto_trabajo = f"{d.get('trabajo_realizado', '')} {d.get('motivo', '')}".lower()
    es_mostrador = placa in ("", "S/C") and ("mostrador" in texto_trabajo or "compra de repuesto" in texto_trabajo)


    ultima = None
    if placa and placa != "S/C":
        res = (supabase.table("reparaciones").select("*").eq("vehiculo", placa)
               .eq("taller_id", taller_id).order("id", desc=True).limit(1).execute())
        ultima = res.data[0] if res.data else None
    pendiente = bool(ultima and ultima.get("estado") == "Pendiente")

    # ¿Este mensaje cierra la orden? (candado 1: la IA dice "cierre";
    # candado 2: el texto tiene una señal clara de terminado/cobrado)
    propone_cierre = d.get("etapa") == "cierre" and hay_senal_cierre(texto)
    cierre_descartado = d.get("etapa") == "cierre" and not propone_cierre
    se_cierra = d["cierra"] if isinstance(d.get("cierra"), bool) else propone_cierre
    if cierre_descartado:
        # La IA dijo "cierre" pero el texto no lo confirma. Sin orden abierta el
        # vehículo recién LLEGA (ingreso: lo pedido es el motivo, no un trabajo);
        # con orden abierta es un avance.
        d["etapa"] = "avance" if pendiente else "ingreso"
    # En un ingreso/avance el cobro nunca se toma (evita el precio del catálogo como cobro)
    if not se_cierra:
        d["cobro"] = 0.0
    if d.get("etapa") == "ingreso" and not se_cierra:
        d["trabajos_nuevos"], d["trabajo_realizado"] = [], ""
    else:
        d["trabajos_nuevos"] = normalizar_trabajos_nuevos(d, taller_id)

    # Trabajos que tendrá la orden (los ya registrados + los de este mensaje)
    existentes_orden = trabajos_de_orden(ultima) if pendiente else []
    trabajos_orden = unir_trabajos(existentes_orden, d["trabajos_nuevos"])
    claves_existentes = {_sin_tildes(t["descripcion"]).strip() for t in existentes_orden}
    lineas_nuevas = [t for t in d["trabajos_nuevos"] if _sin_tildes(t["descripcion"]).strip() not in claves_existentes]

    # Materiales: los ya usados en la orden + los que consumirán los trabajos
    # nuevos (kits del catálogo) y los repuestos nombrados en el mensaje
    materiales_previos = []
    if pendiente:
        try:
            for r in (supabase.table("reparacion_detalles").select("*, inventario(codigo, nombre)")
                      .eq("reparacion_id", ultima["id"]).execute().data or []):
                inv = r.get("inventario") or {}
                materiales_previos.append({"codigo": inv.get("codigo", ""), "nombre": inv.get("nombre", ""),
                                           "cantidad": r.get("cantidad") or 0, "precio_unitario": float(r.get("precio_unitario") or 0),
                                           "incluido": bool(r.get("incluido")), "origen": r.get("origen") or "manual",
                                           "trabajo": r.get("trabajo"), "ya_registrado": True})
        except Exception as e:
            print(f"No se pudieron leer los materiales de la orden: {e}")
    cilindros_vehiculo = d.get("cilindros") or (ultima or {}).get("cilindros")
    vista_materiales = materiales_segun_modulos(
        taller_id, lineas_nuevas, d.get("modelo") or (ultima or {}).get("modelo") or "",
        cilindros_vehiculo, [r for r in (d.get("repuestos_usados") or []) if isinstance(r, dict)])
    materiales_orden = materiales_previos + vista_materiales["items"]

    # Total: el cobro dicho en el mensaje o la suma de trabajos + materiales que se cobran aparte
    total_orden = float(d.get("cobro") or 0) or round(total_trabajos(trabajos_orden) + total_materiales_cobrables(materiales_orden), 2)

    def efectivo(campo):
        """Valor que quedará guardado: el nuevo o, si no viene, el heredado."""
        nuevo = str(d.get(campo) or "").strip()
        if nuevo and nuevo.lower() != "none":
            return nuevo
        # Motivo, técnico y kilometraje solo se heredan de una orden abierta
        # (en cada visita nueva el vehículo llega con otro kilometraje)
        if campo in ("motivo", "oficial", "kilometraje") and not pendiente:
            return ""
        return str((ultima or {}).get(campo) or "").strip()

    faltantes = []
    def falta(campo, etiqueta, problema="falta", valor="", opcional=False):
        faltantes.append({"campo": campo, "etiqueta": etiqueta, "problema": problema,
                          "valor": valor, "opcional": opcional})

    if not es_mostrador:
        # Se guarda el técnico tal como vino para poder mostrar el error
        oficial_escrito = str(d.get("oficial") or "").strip()
        d["oficial"] = canonizar_tecnico(oficial_escrito, mapa_tecnicos) or ""
        for campo, etiqueta in CAMPOS_OBLIGATORIOS_ORDEN:
            obligatorio = se_cierra or campo in CAMPOS_SOLO_INGRESO
            if obligatorio:
                valor = efectivo(campo)
            else:
                # Ingreso: el dato es opcional. Solo se revisa si se escribió
                # en ESTE mensaje (no se vuelve a reclamar un dato heredado).
                valor = oficial_escrito if campo == "oficial" else str(d.get(campo) or "").strip()
                if not valor or valor.lower() == "none":
                    continue
            opcional = not obligatorio

            if campo == "vehiculo":
                if not placa or placa == "S/C":
                    falta(campo, etiqueta)
            elif campo == "cliente":
                if not valor:
                    falta(campo, etiqueta)
                elif len(valor.split()) < 2:
                    falta(campo, etiqueta, "escribe nombre y apellido", valor)
            elif campo == "oficial":
                if not canonizar_tecnico(valor, mapa_tecnicos):
                    escrito = oficial_escrito or valor
                    falta(campo, etiqueta, f"'{escrito}' no es un técnico registrado" if escrito else "falta",
                          escrito, opcional)
            elif campo == "telefono":
                tel, ok = normalizar_telefono_ec(valor)
                if not valor:
                    falta(campo, etiqueta)
                elif not ok:
                    falta(campo, etiqueta, "número no válido (ej. 0991234567)", valor, opcional)
                elif d.get("telefono"):
                    d["telefono"] = tel
            elif campo == "kilometraje":
                km = normalizar_kilometraje(valor)
                if not valor:
                    falta(campo, etiqueta)
                elif km is None:
                    falta(campo, etiqueta, "número no válido (ej. 85400)", valor, opcional)
                elif d.get("kilometraje"):
                    d["kilometraje"] = str(km)
            elif campo == "cedula":
                ced, error = validar_identificacion_ec(valor)
                if error:
                    falta(campo, etiqueta, error, "" if error == "falta" else valor, opcional)
                elif d.get("cedula"):
                    d["cedula"] = ced
            elif not valor:
                falta(campo, etiqueta)

    # Al cerrar, es obligatorio que la orden tenga al menos un trabajo realizado
    if se_cierra and not es_mostrador and not trabajos_orden:
        falta("trabajo_realizado", "Servicio realizado o solución brindada")

    # Al cerrar, debe haber un valor cobrado (el dicho o la suma de los trabajos).
    # Si no se cobró nada, se usa el botón "Cerrar orden" (sin cobro).
    if se_cierra and total_orden <= 0:
        falta("cobro", "Valor total cobrado ($)")

    # Al cobrar, el método de pago es obligatorio para poder cuadrar caja
    if se_cierra and total_orden > 0:
        categoria, banco = normalizar_metodo_pago(efectivo("metodo_pago"), efectivo("banco"))
        if categoria in ("Sin especificar", "Otro"):
            falta("metodo_pago", "Método de pago", "falta" if categoria == "Sin especificar" else "no reconocido",
                  efectivo("metodo_pago"))
        elif categoria == "Transferencia" and not banco:
            falta("banco", "Banco de la transferencia")

    # Aviso de garantía: solo al INGRESAR un vehículo (no al cerrar su orden)
    garantia = None
    if not pendiente and not es_mostrador and placa and placa != "S/C":
        garantia = buscar_garantia(taller_id, placa, normalizar_kilometraje(efectivo("kilometraje")))

    contexto = {
        "placa": placa, "es_cierre": se_cierra, "es_mostrador": es_mostrador,
        "orden_abierta": pendiente, "garantia": garantia,
        "cliente": efectivo("cliente"), "modelo": efectivo("modelo"),
        "trabajo": texto_trabajos(trabajos_orden), "cobro": d.get("cobro") or 0,
        # editable: solo lo que agrega ESTE mensaje (lo ya guardado en la orden no se toca aquí)
        "trabajos": [{**t, "editable": _sin_tildes(t["descripcion"]).strip() not in claves_existentes}
                     for t in trabajos_orden],
        "total": round(total_orden, 2),
        "materiales": [{**{k: m.get(k) for k in ("codigo", "nombre", "cantidad", "precio_unitario", "precio_lista",
                                                   "incluido", "origen", "trabajo")},
                        "editable": m.get("origen") == "manual" and not m.get("ya_registrado")}
                       for m in materiales_orden],
        "avisos_materiales": vista_materiales["avisos"],
        "cobro_indicado": float(d.get("cobro") or 0) > 0,
        "cierre_descartado": cierre_descartado,
        "tecnico": canonizar_tecnico(efectivo("oficial"), mapa_tecnicos) or "",
        "metodo_pago": efectivo("metodo_pago"), "banco": efectivo("banco"),
        # Datos que quedan pendientes y se exigirán al cerrar la orden
        "pendientes_cierre": [] if (se_cierra or es_mostrador) else
            [etq for c, etq in CAMPOS_OBLIGATORIOS_AL_CIERRE
             if not efectivo(c) or (c == "oficial" and not canonizar_tecnico(efectivo(c), mapa_tecnicos))],
    }
    return d, faltantes, contexto
# ==============================================================================
# EXPORTACIONES E INVENTARIOS
# ==============================================================================

# ==============================================================================
# CERRAR ORDEN SIN COBRO (botón "Cerrar orden" en la tarjeta del vehículo)
# ==============================================================================
# Para vehículos que se van sin que se cobre nada. Si hubo cobro (aunque sea
# un diagnóstico) NO se usa esto: se registra como un cierre normal por el chat.
MOTIVOS_CIERRE_SIN_COBRO = {
    "garantia":        "Se cubre garantía",
    "sin_presupuesto": "Cliente sin presupuesto para la reparación",
    "sin_tiempo":      "Cliente no dispone de tiempo para la reparación",
    "fuera_capacidad": "Falla sobrepasa las capacidades del taller",
    "otro":            "Otro",
}
# En estos motivos el detalle es obligatorio (qué se hizo / cuál fue el motivo)
MOTIVOS_CON_DETALLE_OBLIGATORIO = {"garantia", "otro"}
ESTADO_CERRADO_SIN_COBRO = "Cerrado sin cobro"


def separar_trabajos_de_cierre(orden: dict) -> tuple[list[dict], list[dict]]:
    """(trabajos que se quedan, trabajos que trajo el mensaje de cierre).
    El trabajador guarda cada trabajo con la hora del mensaje que lo agregó, y
    la misma hora como fecha_salida al cerrar: así se identifican sin ambigüedad."""
    salida = _instante(orden.get("fecha_salida"))
    lista = orden.get("trabajos") if isinstance(orden.get("trabajos"), list) else []
    if not salida or not lista:
        return lista, []
    del_cierre = [t for t in lista if isinstance(t, dict) and _instante(t.get("fecha")) == salida]
    quedan = [t for t in lista if not (isinstance(t, dict) and _instante(t.get("fecha")) == salida)]
    return quedan, del_cierre
