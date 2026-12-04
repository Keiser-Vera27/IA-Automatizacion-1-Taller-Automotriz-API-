"""
Comisiones de los técnicos: ranking anual y liquidación (quincena o rango
de fechas). Calcula lo que corresponde a cada técnico según sus órdenes.
"""

from datetime import datetime

from backend.core.normalizacion import normalizar_nombre_tecnico
from backend.core.tiempo import limites_dia_ecuador, ZONA_ECUADOR
from backend.repositorios import reparaciones as repo_reparaciones, tecnicos as repo_tecnicos
from backend.servicios.tecnicos import canonizar_tecnico


def ranking_del_ano(anio: int | None, taller_id):
    """Ranking anual de técnicos: órdenes, mano de obra y comisión de cada uno."""
    if not anio:
        anio = datetime.now(ZONA_ECUADOR).year

    inicio_ano = f"{anio}-01-01 00:00:00"
    fin_ano = f"{anio}-12-31 23:59:59"

    # Consultamos las órdenes terminadas del año trayendo los repuestos
    # (cliente admin: reparacion_detalles no tiene política RLS de SELECT)
    ordenes = repo_reparaciones.terminadas_para_comisiones(
        taller_id, inicio_ano, fin_ano, "oficial, cobro, reparacion_detalles(cantidad, precio_unitario)")

    tecnicos_bd = repo_tecnicos.con_comision(taller_id)
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}

    # SOLO técnicos registrados. Los nombres se cruzan normalizados ("jordy" =
    # "Jordy") y se muestran con el nombre oficial. Los registrados sin trabajos
    # aparecen con 0. Lo que no tiene técnico válido no entra al ranking.
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    acumulado: dict[str, dict] = {
        nombre: {"trabajos": 0, "total_generado": 0.0, "mano_de_obra_total": 0.0, "comision_acumulada": 0.0}
        for nombre in nombres_oficiales.values()
    }
    excluidos = {"trabajos": 0, "monto": 0.0}
    for o in ordenes:
        cobro = o.get("cobro", 0) or 0
        tecnico = canonizar_tecnico(o.get("oficial"), nombres_oficiales)
        if not tecnico:
            excluidos["trabajos"] += 1
            excluidos["monto"] += cobro
            continue
        reg = acumulado[tecnico]
        detalles = o.get("reparacion_detalles", [])
        total_repuestos = sum((r.get("cantidad", 0) * r.get("precio_unitario", 0)) for r in detalles)

        # Restamos los repuestos para calcular la mano de obra real
        mano_de_obra = max(0.0, cobro - total_repuestos)

        reg["trabajos"] += 1
        reg["total_generado"] += cobro
        reg["mano_de_obra_total"] += mano_de_obra

        porcentaje = mapa_comisiones.get(normalizar_nombre_tecnico(tecnico), 0)
        reg["comision_acumulada"] += mano_de_obra * (porcentaje / 100.0)

    ranking = [
        {
            "posicion": i + 1,
            "tecnico": nombre,
            "trabajos_totales": datos["trabajos"],
            "facturacion_anual": round(datos["total_generado"], 2),
            "mano_de_obra_acumulada": round(datos["mano_de_obra_total"], 2),
            "comision_acumulada": round(datos["comision_acumulada"], 2)
        }
        for i, (nombre, datos) in enumerate(sorted(
            acumulado.items(), key=lambda x: (x[1]["mano_de_obra_total"], x[1]["trabajos"]), reverse=True
        ))
    ]

    return {
        "anio": anio,
        "leaderboard": ranking,
        # Informativo: trabajos del año sin técnico registrado (no cuentan en el ranking)
        "excluidos": {"trabajos": excluidos["trabajos"], "monto": round(excluidos["monto"], 2)}
    }


def liquidacion(fecha_inicio: str, fecha_fin: str, taller_id):
    """Liquidación de técnicos (quincena o rango): detalle de órdenes y comisión por técnico."""
    # Usar los límites del día en Ecuador para asegurar precisión exacta de horario
    inicio_utc, _ = limites_dia_ecuador(fecha_inicio)
    _, fin_utc = limites_dia_ecuador(fecha_fin)

    # Consultar las órdenes terminadas dentro del rango de corte seleccionado
    # (cliente admin: reparacion_detalles no tiene política RLS de SELECT)
    ordenes = repo_reparaciones.terminadas_para_comisiones(
        taller_id, inicio_utc, fin_utc,
        "vehiculo, cliente, modelo, oficial, trabajo_realizado, cobro, fecha_salida, reparacion_detalles(cantidad, precio_unitario)")

    # Descargar los porcentajes actuales de comisión de los técnicos
    tecnicos_bd = repo_tecnicos.con_comision(taller_id)
    mapa_comisiones = {normalizar_nombre_tecnico(t["nombre"]): float(t.get("porcentaje_comision") or 0) for t in tecnicos_bd}

    # SOLO técnicos registrados (con su nombre oficial); los demás no se liquidan
    nombres_oficiales = {normalizar_nombre_tecnico(t["nombre"]): t["nombre"].strip() for t in tecnicos_bd if t.get("nombre")}
    liquidacion: dict[str, dict] = {
        nombre: {"trabajos": 0, "total_generado": 0.0, "mano_de_obra_total": 0.0, "comision_total": 0.0}
        for nombre in nombres_oficiales.values()
    }
    for o in ordenes:
        tecnico = canonizar_tecnico(o.get("oficial"), nombres_oficiales)
        if not tecnico:
            continue
        reg = liquidacion[tecnico]

        cobro = o.get("cobro", 0) or 0
        detalles = o.get("reparacion_detalles", [])
        total_repuestos = sum((r.get("cantidad", 0) * r.get("precio_unitario", 0)) for r in detalles)
        
        # Restamos los repuestos para calcular la mano de obra real del periodo
        mano_de_obra = max(0.0, cobro - total_repuestos)

        reg["trabajos"] += 1
        reg["total_generado"] += cobro
        reg["mano_de_obra_total"] += mano_de_obra
        
        porcentaje = mapa_comisiones.get(normalizar_nombre_tecnico(tecnico), 0)
        reg["comision_total"] += mano_de_obra * (porcentaje / 100.0)

    resultado = [
        {
            "tecnico": nombre,
            "trabajos_realizados": datos["trabajos"],
            "facturacion_total": round(datos["total_generado"], 2),
            "mano_de_obra_acumulada": round(datos["mano_de_obra_total"], 2),
            "comision_a_pagar": round(datos["comision_total"], 2)
        }
        for nombre, datos in sorted(liquidacion.items(), key=lambda x: x[1]["comision_total"], reverse=True)
    ]

    return {
        "periodo": f"Desde {fecha_inicio} hasta {fecha_fin}",
        "liquidacion_tecnicos": resultado
    }
