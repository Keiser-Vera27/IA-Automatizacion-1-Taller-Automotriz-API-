"""
Reglas de búsqueda y límites de la ficha de vehículos.
"""

import re

# ==============================================================================
# VEHÍCULOS Y CLIENTES: búsqueda y ficha completa de un vehículo
# ==============================================================================
# Búsqueda por placa, cliente, cédula o teléfono (requisito original del sistema).
# La ficha junta todo lo que el taller sabe de un vehículo: datos, dueño actual
# (y anteriores), resumen de visitas y gasto, garantías vigentes e historial
# completo de órdenes con sus trabajos y repuestos. Siempre filtrado por taller.
MAX_ORDENES_FICHA = 500
COLUMNAS_BUSQUEDA = "id, vehiculo, modelo, cliente, cedula, telefono, fecha_hora, estado"


def _texto_busqueda(q: str) -> str:
    """Deja solo letras (con tildes), números, espacios y guiones: el texto va
    dentro de un patrón ILIKE y no debe poder alterar la consulta."""
    limpio = re.sub(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ \-]", "", str(q or ""))
    return re.sub(r"\s+", " ", limpio).strip()[:40]


# Vista "Vehículos y clientes": cifras de cabecera y lista inicial (solo lectura).
# Se calcula a partir de las órdenes del taller, igual que la búsqueda.
MAX_VEHICULOS_RESUMEN = 300   # la lista inicial muestra los más recientes; el resto se encuentra buscando
