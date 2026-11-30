"""
Trabajador en segundo plano: procesa la cola de mensajes con la IA y
se revisa solo cada 3 minutos para recuperarse de fallos.
"""

import asyncio
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import _sin_tildes, normalizar_kilometraje
from backend.core.tiempo import ahora_utc_str
from backend.ia.prompts import construir_prompt_extraccion
from backend.ia.proveedores import generar_json_con_respaldo
from backend.modelos.ordenes import ClasificacionMensaje
from backend.servicios.cola import ESTADO_COLA_INCOMPLETO, obtener_datos_pre_extraidos
from backend.servicios.garantias import calcular_garantia
from backend.servicios.materiales import (
    materiales_segun_modulos,
    normalizar_cilindros,
    registrar_materiales_en_orden,
    total_materiales_cobrables,
)
from backend.servicios.modulos import modulo_activo
from backend.servicios.ordenes import (
    guardar_reparacion,
    normalizar_trabajos_nuevos,
    texto_trabajos,
    total_trabajos,
    trabajos_de_orden,
    unir_trabajos,
    validar_orden_trabajo,
)
from backend.servicios.tecnicos import canonizar_tecnico, obtener_tecnicos_registrados

# ==============================================================================
# TRABAJADOR SILENCIOSO (CORREGIDO: CÉDULA Y BANCO)
# ==============================================================================

async def trabajador_silencioso():
    print("==================================================")
    print("EL TRABAJADOR SILENCIOSO SE HA DESPERTADO")
    
    try:
        response = supabase.rpc("reclamar_mensajes_pendientes", {"cantidad": 20, "max_intentos": 3}).execute()
        pendientes = response.data
        print(f"Mensajes atrapados en la BD: {len(pendientes) if pendientes else 0}")
    except Exception as e:
        print(f"ERROR AL HABLAR CON SUPABASE: {e}")
        return

    print("==================================================")

    if not pendientes:
        return

    for msj in pendientes:
        id_msj = msj["id"]
        texto_msj = msj["texto"]
        taller_id = msj["taller_id"]
        tiempo_actual = ahora_utc_str()

        # Técnicos registrados del taller (normalizado -> nombre oficial)
        mapa_tecnicos = obtener_tecnicos_registrados(taller_id)

        # Si el mensaje ya viene validado desde /procesar-mensaje, se usan esos
        # datos tal cual (no se vuelve a llamar a la IA). Si no, se extrae aquí.
        resultado = obtener_datos_pre_extraidos(msj)
        # Si ya pasó por el modal de validación, no se vuelve a revisar aquí
        venia_validado = resultado is not None
        if resultado is None:
            prompt = construir_prompt_extraccion(taller_id, texto_msj, list(mapa_tecnicos.values()))

        try:
            if resultado is None:
                resultado, proveedor_usado = await asyncio.to_thread(generar_json_con_respaldo, prompt)
            resultado = ClasificacionMensaje.model_validate(resultado).model_dump()
            tipo = resultado.get("tipo")

        except Exception as e:
            tipo_error = str(type(e))
            if "ValidationError" in tipo_error:
                detalle_error = "Error de Formato. IA envió un dato incompleto o inválido."
            elif "JSONDecodeError" in tipo_error or "Expecting value" in str(e):
                detalle_error = "Error. La respuesta de la IA fue ilegible."
            else:
                detalle_error = "Error (IA no disponible o tiempo agotado)."

            print(f"Error procesando mensaje {id_msj}: {e}")

            intentos_usados = msj.get("intentos", 1)
            estado_final = "Error permanente (máx. reintentos alcanzado)" if intentos_usados >= 5 else "Error"

            supabase.table("cola_mensajes").update({
                "estado": estado_final,
                "ultimo_error": detalle_error
            }).eq("id", id_msj).execute()
            await asyncio.sleep(2)
            continue

        # Estado final del mensaje en la cola (puede cambiar si queda algo pendiente)
        estado_cola_final, nota_cola = "Procesado", None

        # Plan sin inventario: un ingreso/devolución de repuestos no se aplica
        if tipo in ("inventario", "devolucion") and not modulo_activo(taller_id, "inventario"):
            supabase.table("cola_mensajes").update({
                "estado": "Omitido (módulo no incluido)",
                "ultimo_error": "El plan del taller no incluye Inventario de repuestos.",
            }).eq("id", id_msj).execute()
            continue

        if tipo == "reparacion" and resultado.get("reparacion"):
            d = resultado["reparacion"]
            placa = str(d.get("vehiculo", "")).strip()
            es_venta_mostrador = not placa or placa == "S/C"

            # ¿Se cierra la orden? SOLO si el usuario lo confirmó en la ventana
            # de cierre (d["cierra"] True). Un mensaje que no pasó por la
            # validación previa (la IA no respondía al enviarlo) NUNCA cierra:
            # se aplica como avance y queda marcado para confirmar el cierre.
            cierra = d.get("cierra") is True
            if not venia_validado:
                _, _, ctx_msj = validar_orden_trabajo(d, taller_id, mapa_tecnicos, texto_msj)
                if ctx_msj.get("es_cierre"):
                    estado_cola_final = ESTADO_COLA_INCOMPLETO
                    nota_cola = "El mensaje pedía cerrar la orden, pero llegó sin confirmar: se registró como avance. Vuelve a enviar el cierre."
                d = {**d, "trabajos_nuevos": normalizar_trabajos_nuevos(d, taller_id)}
                if d.get("etapa") == "ingreso":
                    d["trabajos_nuevos"], d["trabajo_realizado"] = [], ""
                cierra = False
            if not cierra:
                d["cobro"] = 0.0     # un ingreso/avance nunca registra cobro

            # Solo se guarda un técnico REGISTRADO, con su nombre oficial
            # (evita "Ninguno registrado", "jordy" vs "Jordy", nombres inventados)
            d["oficial"] = canonizar_tecnico(d.get("oficial"), mapa_tecnicos)
            nuevos = [{"descripcion": t["descripcion"], "precio": float(t.get("precio") or 0),
                       "mensaje_id": str(id_msj), "fecha": tiempo_actual,
                       **({"servicio_id": t["servicio_id"]} if t.get("servicio_id") is not None else {})}
                      for t in (d.get("trabajos_nuevos") or []) if str(t.get("descripcion") or "").strip()]
            # Trabajos que ESTE mensaje agrega de verdad (sus materiales se descuentan)
            lineas_para_kit, lista_final = [], []

            ultima_orden = None
            if placa and placa != "S/C":
                res_rep = supabase.table("reparaciones").select("*").eq("vehiculo", placa).eq("taller_id", taller_id).order("id", desc=True).limit(1).execute()
                ultima_orden = res_rep.data[0] if res_rep.data else None

            # Cierre duplicado: el mismo vehículo ya se cerró hoy y no hay orden abierta
            if cierra and ultima_orden and ultima_orden["estado"] == 'Terminado':
                if str(ultima_orden.get("fecha_salida") or "")[:10] == tiempo_actual[:10]:
                    supabase.table("cola_mensajes").update({"estado": "Bloqueado (Duplicado)"}).eq("id", id_msj).execute()
                    continue

            # Normalización estricta de Cédula y Banco a string plano
            cedula_extraida = str(d.get("cedula") or "").strip()
            banco_extraido = str(d.get("banco") or "").strip()

            # id real de la reparación ya guardada (para ligar los repuestos usados)
            reparacion_id_actual = None

            if ultima_orden and ultima_orden["estado"] == 'Pendiente':
                # ---- Orden ABIERTA: se agregan trabajos (y se cierra solo si se confirmó) ----
                # Idempotencia: si este mensaje ya se aplicó (reintento), no se duplican trabajos
                existentes = trabajos_de_orden(ultima_orden)
                ya_aplicado = any(str(t.get("mensaje_id")) == str(id_msj) for t in existentes)
                lista_trabajos = existentes if ya_aplicado else unir_trabajos(existentes, nuevos)
                claves_previas = {_sin_tildes(t["descripcion"]).strip() for t in existentes}
                lineas_para_kit = [] if ya_aplicado else [t for t in nuevos if _sin_tildes(t["descripcion"]).strip() not in claves_previas]
                lista_final = lista_trabajos
                trabajo_final = texto_trabajos(lista_trabajos)

                motivo_bd = ultima_orden.get("motivo", "") or ""
                motivo_ia = d.get("motivo", "") or ""
                motivo_final = f"{motivo_bd} | {motivo_ia}".strip(" |") if motivo_bd and motivo_ia and motivo_ia not in motivo_bd else (motivo_ia or motivo_bd)

                # FUNCIÓN DE HERENCIA (prioriza el dato nuevo válido)
                def _heredar_o_actualizar(campo, valor_nuevo):
                    val_str = str(valor_nuevo or "").strip()
                    val_antiguo = str(ultima_orden.get(campo) or "").strip()
                    return val_str if val_str and val_str.lower() != "none" else val_antiguo

                datos_actualizar = {
                    "motivo": motivo_final,
                    "trabajos": lista_trabajos,
                    "trabajo_realizado": trabajo_final,
                    "cliente": _heredar_o_actualizar("cliente", d.get("cliente")),
                    "cedula": _heredar_o_actualizar("cedula", cedula_extraida),
                    "telefono": _heredar_o_actualizar("telefono", d.get("telefono")),
                    "oficial": _heredar_o_actualizar("oficial", d.get("oficial")),
                    "modelo": _heredar_o_actualizar("modelo", d.get("modelo")),
                    "color": _heredar_o_actualizar("color", d.get("color")),
                    "anio": _heredar_o_actualizar("anio", d.get("anio")),
                    "cilindraje": _heredar_o_actualizar("cilindraje", d.get("cilindraje")),
                    "kilometraje": normalizar_kilometraje(d.get("kilometraje")) or ultima_orden.get("kilometraje"),
                    "cilindros": normalizar_cilindros(d.get("cilindros")) or ultima_orden.get("cilindros"),
                    "metodo_pago": _heredar_o_actualizar("metodo_pago", d.get("metodo_pago")),
                    "banco": _heredar_o_actualizar("banco", banco_extraido),
                }

                if cierra:
                    datos_actualizar["estado"] = "Terminado"
                    datos_actualizar["fecha_salida"] = tiempo_actual
                    # Motivo tal como estaba antes de este cierre: si se reabre la
                    # orden, se restaura (lo que agregó el mensaje de cierre se descarta)
                    datos_actualizar["motivo_antes_cierre"] = motivo_bd
                    # Cobro: el dicho en el cierre o, si no, la suma de los trabajos
                    datos_actualizar["cobro"] = float(d.get("cobro") or 0) or total_trabajos(lista_trabajos)
                    # Garantía que se entrega con este trabajo
                    datos_actualizar.update(calcular_garantia(taller_id, trabajo_final, datos_actualizar["kilometraje"],
                                                              d.get("garantia_dias"), d.get("garantia_km")))
                else:
                    datos_actualizar["estado"] = "Pendiente"

                guardar_reparacion("update", datos_actualizar, ultima_orden["id"])
                reparacion_id_actual = ultima_orden["id"]
                modelo_final, cilindros_final = datos_actualizar["modelo"], datos_actualizar["cilindros"]
            else:
                # ---- No hay orden abierta: se crea una nueva ----
                estado_nuevo = 'Terminado' if cierra else 'Pendiente'
                fecha_sal = tiempo_actual if cierra else None
                trabajo_final = texto_trabajos(nuevos) or (str(d.get("trabajo_realizado") or "") if cierra else "")
                cobro_final = (float(d.get("cobro") or 0) or total_trabajos(nuevos)) if cierra else 0.0
                lineas_para_kit, lista_final = nuevos, nuevos

                def _heredar(campo, valor_nuevo):
                    val_str = str(valor_nuevo or "").strip()
                    if val_str and val_str.lower() != "none":
                        return val_str
                    return str(ultima_orden.get(campo) or "").strip() if ultima_orden else ""

                garantia_nueva = (calcular_garantia(taller_id, trabajo_final, d.get("kilometraje"),
                                                    d.get("garantia_dias"), d.get("garantia_km"))
                                  if cierra and not es_venta_mostrador else {})
                try:
                    insertada = guardar_reparacion("insert", {
                        "taller_id": taller_id,
                        "vehiculo": placa if placa else "S/C",
                        "modelo": _heredar("modelo", d.get("modelo")),
                        "color": _heredar("color", d.get("color")),
                        "anio": _heredar("anio", d.get("anio")),
                        "cilindraje": _heredar("cilindraje", d.get("cilindraje")),
                        "kilometraje": normalizar_kilometraje(d.get("kilometraje")),
                        "cilindros": normalizar_cilindros(d.get("cilindros")) or (ultima_orden or {}).get("cilindros"),
                        "cliente": _heredar("cliente", d.get("cliente")),
                        "cedula": _heredar("cedula", cedula_extraida),
                        "telefono": _heredar("telefono", d.get("telefono")),
                        "motivo": d.get("motivo", ""),
                        "trabajos": nuevos,
                        "trabajo_realizado": trabajo_final,
                        "oficial": d.get("oficial", ""),
                        "cobro": cobro_final,
                        "metodo_pago": d.get("metodo_pago", "") if cierra else "",
                        "banco": banco_extraido if cierra else "",
                        "fecha_hora": tiempo_actual,
                        "fecha_salida": fecha_sal,
                        "estado": estado_nuevo,
                        "mensaje_id": id_msj,
                        **garantia_nueva
                    })
                    if insertada.data:
                        reparacion_id_actual = insertada.data[0]["id"]
                except APIError as e:
                    if e.code == "23505":
                        print(f"Mensaje {id_msj} ya había creado esta reparación antes, no se duplica.")
                    else:
                        raise

            # Descuento de inventario + detalle de repuestos usados en esta orden.
            # Se hace aquí (no antes) porque recién ahora tenemos el id real de la
            # reparación para poder dejar el detalle en reparacion_detalles, con
            # el precio de venta de cada repuesto al momento de usarlo. Ese detalle
            # es lo que alimenta el PNG de la orden y el descuento de repuestos al
            # calcular comisión (antes de esto, reparacion_detalles nunca se llenaba).
            # Materiales y repuestos: se descuentan en cualquier etapa (cuando se
            # registra el trabajo), ligados a esta orden:
            #   - kits del catálogo de los trabajos que agrega este mensaje
            #   - repuestos nombrados en el mensaje (si nombra uno del kit, manda el mensaje)
            if reparacion_id_actual:
                if not ultima_orden or ultima_orden.get("estado") != "Pendiente":
                    modelo_final = d.get("modelo") or (ultima_orden or {}).get("modelo") or ""
                    cilindros_final = normalizar_cilindros(d.get("cilindros")) or (ultima_orden or {}).get("cilindros")
                materiales = materiales_segun_modulos(taller_id, lineas_para_kit, modelo_final, cilindros_final,
                                                      [r for r in (d.get("repuestos_usados") or []) if isinstance(r, dict)])
                registrar_materiales_en_orden(taller_id, reparacion_id_actual, materiales["items"],
                                              registrado_en=tiempo_actual)

                # Al cerrar sin monto dicho: cobro = trabajos + materiales que se cobran aparte
                if cierra and not float(d.get("cobro") or 0):
                    try:
                        detalles = supabase.table("reparacion_detalles").select("*").eq("reparacion_id", reparacion_id_actual).execute().data or []
                        cobro_total = round(total_trabajos(lista_final) + total_materiales_cobrables(
                            [{**x, "incluido": bool(x.get("incluido"))} for x in detalles]), 2)
                        if cobro_total > 0:
                            supabase.table("reparaciones").update({"cobro": cobro_total}).eq("id", reparacion_id_actual).eq("taller_id", taller_id).execute()
                    except Exception as e_cobro:
                        print(f"No se pudo recalcular el cobro de la orden {reparacion_id_actual}: {e_cobro}")


        elif tipo == "gasto" and resultado.get("gasto"):
            d = resultado["gasto"]
            try:
                supabase.table("gastos").insert({
                    "taller_id": taller_id,
                    "monto": d.get("monto", 0.0),
                    "motivo": d.get("motivo", ""),
                    "vehiculo": d.get("vehiculo", "N/A"),
                    "responsable": d.get("responsable", ""),
                    "fecha_hora": tiempo_actual,
                    "mensaje_id": id_msj
                }).execute()
            except APIError as e:
                if e.code == "23505":
                    print(f"Mensaje {id_msj} ya había creado este gasto antes, no se duplica.")
                else:
                    raise

        elif tipo == "inventario" and resultado.get("inventario"):
            d = resultado["inventario"]
            inv_res = supabase.table("inventario").select("id, cantidad").eq("codigo", d.get("codigo", "S/C")).eq("taller_id", taller_id).execute()

            if inv_res.data:
                rep_existente = inv_res.data[0]
                nueva_cantidad = rep_existente["cantidad"] + d.get("cantidad", 0)
                supabase.table("inventario").update({
                    "cantidad": nueva_cantidad,
                    "costo": d.get("costo", 0.0),
                    "precio_venta": d.get("precio_venta", 0.0),
                    "proveedor": d.get("proveedor", "General"),
                    "fecha_actualizacion": tiempo_actual
                }).eq("id", rep_existente["id"]).execute()
            else:
                try:
                    supabase.table("inventario").insert({
                        "taller_id": taller_id,
                        "codigo": d.get("codigo", "S/C"),
                        "nombre": d.get("nombre", ""),
                        "marca": d.get("marca", ""),
                        "proveedor": d.get("proveedor", "General"),
                        "aplicacion": d.get("aplicacion", "General"),
                        "cantidad": d.get("cantidad", 0),
                        "costo": d.get("costo", 0.0),
                        "precio_venta": d.get("precio_venta", 0.0),
                        "fecha_actualizacion": tiempo_actual,
                        "mensaje_id": id_msj
                    }).execute()
                except APIError as e:
                    if e.code == "23505":
                        print(f"Mensaje {id_msj} ya había creado este repuesto antes, no se duplica.")
                    else:
                        raise

        elif tipo == "devolucion" and resultado.get("devolucion"):
            d = resultado["devolucion"]
            inv_res = supabase.table("inventario").select("id, cantidad").eq("codigo", d.get("codigo", "S/C")).eq("taller_id", taller_id).execute()
            if inv_res.data:
                rep = inv_res.data[0]
                nueva_cantidad = rep["cantidad"] + d.get("cantidad", 0)
                supabase.table("inventario").update({
                    "cantidad": nueva_cantidad,
                    "fecha_actualizacion": tiempo_actual
                }).eq("id", rep["id"]).execute()
            else:
                supabase.table("cola_mensajes").update({"estado": "Error (Repuesto no encontrado)"}).eq("id", id_msj).execute()
                continue
        else:
            supabase.table("cola_mensajes").update({"estado": "Error (No clasificable)"}).eq("id", id_msj).execute()
            continue

        cambios_cola = {"estado": estado_cola_final}
        if nota_cola:
            cambios_cola["ultimo_error"] = nota_cola
        supabase.table("cola_mensajes").update(cambios_cola).eq("id", id_msj).execute()
        await asyncio.sleep(3)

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
