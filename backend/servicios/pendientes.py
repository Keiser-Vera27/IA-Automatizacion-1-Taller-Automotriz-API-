"""
Vehículos en el taller: órdenes pendientes y las cerradas hoy, con sus
garantías y cotizaciones, para el panel principal.
"""

from backend.core.normalizacion import normalizar_kilometraje
from backend.core.tiempo import limites_dia_ecuador
from backend.repositorios import reparaciones as repo_reparaciones
from backend.servicios import alertas as servicio_alertas
from backend.servicios.cotizaciones import resumen_cotizaciones_de_ordenes
from backend.servicios.garantias import _evaluar_garantia, buscar_garantias_lote
from backend.servicios.modulos import modulo_activo
from backend.servicios.ordenes import ESTADO_CERRADO_SIN_COBRO


def vehiculos_en_taller(taller_id):
    """Órdenes pendientes y cerradas hoy, con garantías y cotizaciones."""
    hoy_inicio, hoy_fin = limites_dia_ecuador()

    pendientes = repo_reparaciones.pendientes_con_detalles(taller_id)

    terminados_hoy = repo_reparaciones.terminadas_con_detalles(taller_id, hoy_inicio, hoy_fin)

    # Cerrados sin cobro hoy (se muestran en la pestaña "Terminados hoy").
    # Consulta aparte: si la migración aún no se ejecutó, simplemente no hay.
    try:
        sin_cobro_hoy = repo_reparaciones.cerradas_sin_cobro(
            taller_id, ESTADO_CERRADO_SIN_COBRO, hoy_inicio, hoy_fin,
            "id, vehiculo, cliente, modelo, color, anio, cilindraje, telefono, motivo, oficial, "
            "estado, fecha_hora, fecha_salida, motivo_cierre, detalle_cierre")
    except Exception:
        sin_cobro_hoy = []

    # Pendientes con garantía de un trabajo anterior (se marca en la tarjeta).
    # Una sola consulta para todos los vehículos del taller.
    previas = buscar_garantias_lote(taller_id, [v.get("vehiculo") for v in pendientes])
    for v in pendientes:
        g = _evaluar_garantia(previas.get(v.get("vehiculo")), normalizar_kilometraje(v.get("kilometraje")))
        if g and g["orden_id"] != v.get("id"):
            v["garantia_previa"] = g

    # Cotización más reciente de cada orden abierta (una sola consulta)
    if modulo_activo(taller_id, "cotizaciones"):
        cotizaciones = resumen_cotizaciones_de_ordenes(taller_id, [v["id"] for v in pendientes])
        for v in pendientes:
            if str(v["id"]) in cotizaciones:
                v["cotizacion"] = cotizaciones[str(v["id"])]

    vehiculos = pendientes + terminados_hoy + sin_cobro_hoy
    # Distintivo de cliente con alerta en cada tarjeta (una sola consulta)
    servicio_alertas.marcar_filas(taller_id, vehiculos, campo_placa="vehiculo")
    return {"vehiculos": vehiculos}
