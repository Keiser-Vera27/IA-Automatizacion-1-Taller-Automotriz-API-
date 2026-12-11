"""
Reglas de búsqueda y límites de la ficha de vehículos.
"""

import re
from datetime import datetime

from fastapi import HTTPException

from backend.core.normalizacion import (
    SIN_CEDULA,
    _primero,
    _sin_tildes,
    es_sin_cedula,
    normalizar_kilometraje,
    normalizar_placa,
    normalizar_telefono_ec,
)
from backend.core.tiempo import _iso, fecha_ecuador, ZONA_ECUADOR
from backend.repositorios import reparaciones as repo_reparaciones
from backend.servicios import alertas as servicio_alertas
from backend.servicios.ordenes import (
    ESTADO_CERRADO_SIN_COBRO,
    MOTIVOS_CIERRE_SIN_COBRO,
    texto_trabajos,
    trabajos_de_orden,
)

# ==============================================================================
# VEHÍCULOS Y CLIENTES: búsqueda y ficha completa de un vehículo
# ==============================================================================
# Búsqueda por placa, cliente, cédula o teléfono (requisito original del sistema).
# La ficha junta todo lo que el taller sabe de un vehículo: datos, dueño actual
# (y anteriores), resumen de visitas y gasto, garantías vigentes e historial
# completo de órdenes con sus trabajos y repuestos. Siempre filtrado por taller.
MAX_ORDENES_FICHA = 500


def _texto_busqueda(q: str) -> str:
    """Deja solo letras (con tildes), números, espacios y guiones: el texto va
    dentro de un patrón ILIKE y no debe poder alterar la consulta."""
    limpio = re.sub(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ \-]", "", str(q or ""))
    return re.sub(r"\s+", " ", limpio).strip()[:40]


# Vista "Vehículos y clientes": cifras de cabecera y lista inicial (solo lectura).
# Se calcula a partir de las órdenes del taller, igual que la búsqueda.
MAX_VEHICULOS_RESUMEN = 300   # la lista inicial muestra los más recientes; el resto se encuentra buscando


def buscar(q: str, taller_id):
    """Busca vehículos por placa, cliente, cédula o teléfono (una fila por placa)."""
    texto = _texto_busqueda(q)
    if len(texto) < 2:
        return {"resultados": []}

    digitos = re.sub(r"\D", "", texto)
    consultas = [("vehiculo", normalizar_placa(texto)), ("cliente", texto)]
    if len(digitos) >= 4:
        # Solo ceros no busca por cédula: coincidiría con todos los "no quiso dar cédula"
        if digitos.strip("0"):
            consultas.append(("cedula", digitos))
        # Teléfono: se buscan los últimos 8 dígitos ("+593 99..." y "099..." coinciden)
        consultas.append(("telefono", digitos[-8:]))

    filas = []
    for campo, valor in consultas:
        filas += repo_reparaciones.buscar_por_campo(taller_id, campo, valor, 200)

    # Una fila por placa, con los datos de su visita más reciente
    por_placa: dict[str, dict] = {}
    for f in sorted(filas, key=lambda x: str(x.get("fecha_hora") or ""), reverse=True):
        placa = str(f.get("vehiculo") or "").strip()
        if not placa or placa == "S/C":
            continue
        r = por_placa.setdefault(placa, {"placa": placa, "modelo": "", "cliente": "", "telefono": "",
                                         "ultima_visita": fecha_ecuador(f.get("fecha_hora")), "en_taller": False})
        for k in ("modelo", "cliente", "telefono"):
            if not r[k] and f.get(k):
                r[k] = f[k]
        if f.get("estado") == "Pendiente":
            r["en_taller"] = True
    resultados = sorted(por_placa.values(), key=lambda r: str(r["ultima_visita"] or ""), reverse=True)[:20]
    for r in resultados:
        r["ultima_visita"] = r["ultima_visita"].isoformat() if r["ultima_visita"] else None
    # Distintivo de alerta del cliente (una consulta para todos los resultados)
    servicio_alertas.marcar_filas(taller_id, resultados)
    return {"resultados": resultados}


def resumen(taller_id):
    """Resumen de todos los vehículos atendidos por el taller."""
    filas = repo_reparaciones.todas_para_busqueda(taller_id)

    hoy = datetime.now(ZONA_ECUADOR).date()
    inicio_mes = hoy.replace(day=1)
    visitas_mes = 0
    por_placa: dict[str, dict] = {}
    for f in sorted(filas, key=lambda x: str(x.get("fecha_hora") or ""), reverse=True):
        dia = fecha_ecuador(f.get("fecha_hora"))
        if dia and dia >= inicio_mes:
            visitas_mes += 1
        placa = str(f.get("vehiculo") or "").strip()
        if not placa or placa == "S/C":
            continue
        r = por_placa.setdefault(placa, {"placa": placa, "modelo": "", "cliente": "", "telefono": "",
                                         "ultima_visita": dia, "en_taller": False, "visitas": 0})
        r["visitas"] += 1
        for k in ("modelo", "cliente", "telefono"):
            if not r[k] and f.get(k):
                r[k] = f[k]
        if f.get("estado") == "Pendiente":
            r["en_taller"] = True

    # Garantías activas: trabajos terminados cuya garantía aún no vence por fecha
    try:
        garantias = repo_reparaciones.contar_garantias_vigentes(taller_id, hoy.isoformat())
    except Exception as e:
        print(f"Resumen de vehículos sin garantías (¿faltan migraciones?): {e}")
        garantias = None

    vehiculos = sorted(por_placa.values(), key=lambda r: str(r["ultima_visita"] or ""), reverse=True)
    for r in vehiculos[:MAX_VEHICULOS_RESUMEN]:
        r["ultima_visita"] = r["ultima_visita"].isoformat() if r["ultima_visita"] else None
    servicio_alertas.marcar_filas(taller_id, vehiculos[:MAX_VEHICULOS_RESUMEN])
    return {
        "cifras": {"vehiculos": len(por_placa), "en_taller": sum(1 for r in vehiculos if r["en_taller"]),
                   "garantias_activas": garantias, "visitas_mes": visitas_mes},
        "vehiculos": vehiculos[:MAX_VEHICULOS_RESUMEN],
        "truncado": len(vehiculos) > MAX_VEHICULOS_RESUMEN,
    }


def ficha(placa: str, taller_id):
    """Ficha completa de un vehículo: datos, dueños, visitas, gasto, garantías e historial."""
    placa = normalizar_placa(placa)
    if not placa or placa == "S/C" or not re.fullmatch(r"[A-Z0-9]{3,10}", placa):
        raise HTTPException(status_code=400, detail="Placa inválida.")

    # Cliente admin: el JOIN a reparacion_detalles/inventario no tiene política
    # RLS de SELECT. Sigue aislado por .eq("taller_id", ...).
    ordenes = repo_reparaciones.ficha_de_placa(taller_id, placa, maximo=MAX_ORDENES_FICHA)
    if not ordenes:
        raise HTTPException(status_code=404, detail=f"No hay registros de la placa {placa} en este taller.")
    ordenes.sort(key=lambda o: (str(o.get("fecha_hora") or ""), str(o.get("id"))), reverse=True)

    # ---- Datos del vehículo y del dueño actual (lo más reciente que se registró)
    vehiculo = {"placa": placa, **{k: _primero(ordenes, k) for k in ("modelo", "color", "anio", "cilindraje", "cilindros")}}
    cliente_actual = _primero(ordenes, "cliente")
    # La marca "cliente no quiso dar cédula" no tapa una cédula real de otra visita
    cedula_real = _primero([o for o in ordenes if not es_sin_cedula(o.get("cedula"))], "cedula")
    dueno = {"nombre": cliente_actual, "cedula": cedula_real or (SIN_CEDULA if any(es_sin_cedula(o.get("cedula")) for o in ordenes) else None),
             "telefono": _primero(ordenes, "telefono")}
    telefono, valido = normalizar_telefono_ec(dueno["telefono"])
    dueno["whatsapp"] = ("593" + telefono[1:]) if valido and telefono.startswith("09") else None

    # Dueños anteriores (el carro se vendió o lo trajo otra persona)
    anteriores: dict[str, dict] = {}
    for o in ordenes:
        nombre = str(o.get("cliente") or "").strip()
        clave = _sin_tildes(nombre).lower()
        if nombre and clave != _sin_tildes(str(cliente_actual or "")).lower() and clave not in anteriores:
            anteriores[clave] = {"nombre": nombre, "ultima_vez": _iso(fecha_ecuador(o.get("fecha_hora")))}
    dueno["anteriores"] = list(anteriores.values())[:5]

    # ---- Kilometraje: actual y promedio por mes (con al menos 30 días de historia)
    puntos_km = [(fecha_ecuador(o.get("fecha_hora")), normalizar_kilometraje(o.get("kilometraje"))) for o in ordenes]
    puntos_km = sorted((d, k) for d, k in puntos_km if d and k)
    km_actual = puntos_km[-1][1] if puntos_km else None
    km_mes = None
    if len(puntos_km) >= 2:
        dias = (puntos_km[-1][0] - puntos_km[0][0]).days
        if dias >= 30 and puntos_km[-1][1] > puntos_km[0][1]:
            km_mes = round((puntos_km[-1][1] - puntos_km[0][1]) / (dias / 30.44))

    # ---- Resumen
    terminadas = [o for o in ordenes if o.get("estado") == "Terminado"]
    con_cobro = [o for o in terminadas if float(o.get("cobro") or 0) > 0]
    total = sum(float(o.get("cobro") or 0) for o in terminadas)
    fechas = [d for d in (fecha_ecuador(o.get("fecha_hora")) for o in ordenes) if d]
    abierta = next((o for o in ordenes if o.get("estado") == "Pendiente"), None)
    resumen = {
        "visitas": len(ordenes),
        "total_gastado": round(total, 2),
        "promedio_visita": round(total / len(con_cobro), 2) if con_cobro else 0.0,
        "primera_visita": min(fechas).isoformat() if fechas else None,
        "ultima_visita": max(fechas).isoformat() if fechas else None,
        "km_actual": km_actual,
        "km_por_mes": km_mes,
        "orden_abierta": abierta["id"] if abierta else None,
    }

    # ---- Garantías vigentes (de cualquier orden, no solo la última)
    hoy = datetime.now(ZONA_ECUADOR).date().isoformat()
    garantias = []
    for o in terminadas:
        vence = str(o.get("garantia_vence") or "")[:10]
        km_limite = o.get("garantia_km_limite")
        if vence and vence >= hoy and not (km_actual and km_limite and km_actual > int(km_limite)):
            garantias.append({"orden_id": o["id"], "trabajo": o.get("trabajo_realizado") or texto_trabajos(trabajos_de_orden(o)),
                              "vence": vence, "km_limite": km_limite, "tecnico": o.get("oficial") or ""})

    # ---- Historial: la orden completa (sirve para volver a descargar su PNG)
    # más campos ya listos para mostrar
    for o in ordenes:
        o["_ingreso"] = _iso(fecha_ecuador(o.get("fecha_hora")))
        o["_salida"] = _iso(fecha_ecuador(o.get("fecha_salida")))
        trabajos = trabajos_de_orden(o)
        if len(trabajos) == 1 and not o.get("trabajos") and " | " in trabajos[0]["descripcion"]:
            trabajos = [{"descripcion": t.strip(), "precio": 0.0} for t in trabajos[0]["descripcion"].split(" | ") if t.strip()]
        o["_trabajos"] = trabajos
        o["_motivo_cierre"] = MOTIVOS_CIERRE_SIN_COBRO.get(o.get("motivo_cierre") or "", "") if o.get("estado") == ESTADO_CERRADO_SIN_COBRO else ""

    # ---- Alertas internas del cliente (solo personal del taller; nunca en comprobantes)
    # Se busca por la placa y por los datos del dueño ACTUAL. Sin atribución
    # (solo placa, nombre, teléfono no confiable...) solo viaja el nombre de
    # referencia y qué dato coincidió: la ficha pide verificar la identidad.
    alertas = servicio_alertas.alertas_para_mostrar(taller_id, {
        "vehiculo": placa, "cliente": dueno["nombre"], "cedula": dueno["cedula"], "telefono": dueno["telefono"]})

    return {"vehiculo": vehiculo, "dueno": dueno, "resumen": resumen, "garantias": garantias, "ordenes": ordenes,
            "truncado": len(ordenes) >= MAX_ORDENES_FICHA, "alertas": alertas}
