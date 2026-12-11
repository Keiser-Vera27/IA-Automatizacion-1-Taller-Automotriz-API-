"""
Esquemas de las órdenes de trabajo, gastos, inventario y de los mensajes
que llegan desde la app (incluida la clasificación que devuelve la IA).
"""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from backend.core.normalizacion import normalizar_placa

# ==============================================================================
# ESTRUCTURAS DE DATOS (PYDANTIC)
# ==============================================================================

# Topes de sentido común para lo que extrae la IA de un mensaje
MAXIMO_MONTO = 100000.0        # dólares en un solo registro
MAXIMO_UNIDADES = 1000         # unidades de un repuesto en un solo registro


def _numero_limpio(v) -> float:
    """'$30,50' -> 30.5; vacío o ilegible -> 0."""
    if v is None or v == "":
        return 0.0
    if isinstance(v, str):
        v = v.replace("$", "").replace(",", ".").strip()
        numeros = re.findall(r"[-+]?\d*\.\d+|[-+]?\d+", v)
        v = numeros[0] if numeros else 0
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.0
    return n if n == n and abs(n) != float("inf") else 0.0       # NaN / infinito -> 0


def _monto_seguro(v) -> float:
    """Dinero: nunca negativo; por encima del tope se descarta (0) para que se pida de nuevo."""
    n = abs(_numero_limpio(v))
    return round(n, 2) if n <= MAXIMO_MONTO else 0.0


def _unidades_seguras(v, minimo: int = 0) -> int:
    """Unidades: enteras, sin signo ('-1 unidades' = 1) y con tope."""
    n = int(round(abs(_numero_limpio(v))))
    return min(max(n, minimo), MAXIMO_UNIDADES)

class RepuestoUsado(BaseModel):
    codigo: str = Field(description="Código exacto del repuesto usado (ej: vss005)")
    cantidad: int = Field(description="Cantidad de unidades utilizadas")

    @field_validator("cantidad", mode="before")
    @classmethod
    def _cantidad_usada(cls, v):
        # Un repuesto usado es al menos 1; "-1" no puede devolver stock por la puerta de atrás
        return _unidades_seguras(v, minimo=1)
    # Precio unitario NEGOCIADO con el cliente (ej. "el TPS se le dejó en 30").
    # None = se cobra el precio de venta del inventario. 0 es válido (regalado).
    precio_unitario: float | None = Field(default=None, description="Precio unitario acordado si el mensaje lo menciona")

    @field_validator("precio_unitario", mode="before")
    @classmethod
    def _precio_negociado(cls, v):
        """Acepta '30', '30$', '$30,50'. Vacío, inválido o negativo = sin precio negociado."""
        if v is None or str(v).strip() == "":
            return None
        try:
            n = float(str(v).replace("$", "").replace(",", ".").strip())
        except (TypeError, ValueError):
            return None
        return round(n, 2) if 0 <= n <= 100000 else None



class TrabajoLinea(BaseModel):
    """Un trabajo/servicio dentro de una orden (se van agregando mientras está abierta)."""
    descripcion: str = ""
    precio: float = 0.0
    # Servicio del catálogo que coincide (lo pone el backend, no la IA): sirve
    # para descontar sus materiales. int o uuid según la tabla servicios.
    servicio_id: int | str | None = None

    @field_validator("precio", mode="before")
    @classmethod
    def _precio_numero(cls, v):
        try:
            return max(0.0, float(str(v).replace("$", "").replace(",", ".").strip() or 0))
        except (TypeError, ValueError):
            return 0.0


class TrabajoTaller(BaseModel):
    vehiculo: str = Field(description="OBLIGATORIO: Extrae ÚNICAMENTE la placa del vehículo (ej: PXY9876, GPU340). NUNCA incluyas la marca o color aquí.")
    modelo: str = Field(default="", description="Marca y modelo del vehículo, ej: 'Toyota Corolla'. Vacío si no se menciona.")
    color: str = Field(default="", description="Color, ej: 'blanco'. Vacío si no se menciona.")
    anio: str = Field(default="")
    cilindraje: str = Field(default="")
    kilometraje: str = Field(default="", description="Kilometraje del vehículo, solo números")
    # Cilindros del motor (para materiales "por cilindro", ej. 2 o-rings por inyector)
    cilindros: str = Field(default="")
    # Garantía indicada EXPLÍCITAMENTE en el mensaje (tiene prioridad sobre catálogo y taller)
    garantia_dias: str = Field(default="")
    garantia_km: str = Field(default="")
    cliente: str = ""
    cedula: str = ""
    telefono: str = ""
    motivo: str = ""
    trabajo_realizado: str = ""
    oficial: str = ""
    cobro: float = 0.0
    metodo_pago: str = ""
    banco: str = ""
    repuestos_usados: list[RepuestoUsado] = Field(default=[])
    # Etapa del mensaje: "ingreso" (llega el vehículo), "avance" (se agrega un
    # trabajo/hallazgo a la orden abierta) o "cierre" (trabajo terminado/cobrado).
    etapa: str = ""
    # Trabajos NUEVOS que este mensaje agrega a la orden (con su precio)
    trabajos_nuevos: list[TrabajoLinea] = Field(default=[])
    # Decisión final de cierre: la fija el backend (nunca la IA) después de la
    # doble verificación y la confirmación del usuario. None = no decidido.
    cierra: bool | None = None

    @field_validator("etapa", mode="before")
    @classmethod
    def _etapa_valida(cls, v):
        v = str(v or "").strip().lower()
        return v if v in ("ingreso", "avance", "cierre") else ""

    @field_validator("vehiculo", mode="before")
    @classmethod
    def _limpiar_placa_inteligente(cls, v):
        if not v or str(v).lower() in ["s/c", "n/a", "no especificado", "ninguna", "---"]:
            return ""
        
        # 1. Buscar patrón exacto de placa Ecuatoriana (ej: ABC-1234, GPU340, AB-123)
        patron = re.search(r'[a-zA-Z]{2,3}[-\s]?\d{3,4}[a-zA-Z]?', str(v))
        if patron:
            return normalizar_placa(patron.group(0))
            
        # 2. Si no es una placa estándar pero es corto (menos de 9 caracteres), lo aceptamos
        if len(str(v)) <= 9:
            return normalizar_placa(str(v))
            
        # 3. Si la IA mandó un texto gigante y no hay placa visible, se descarta para no corromper la BD
        return ""

    @field_validator("cobro", mode="before")
    @classmethod
    def _asegurar_numero(cls, v):
        # Limpia '$50', '50,5'; nunca negativo ni por encima del tope
        return _monto_seguro(v)

class GastoTaller(BaseModel):
    monto: float = Field(description="Cantidad de dinero gastada en números decimales")
    motivo: str = Field(description="Motivo o concepto del gasto (ej: compra de repuesto, gasolina, almuerzo, etc.)")
    vehiculo: str = Field(description="Vehículo o placa relacionada al gasto, o 'N/A' si no aplica a un carro específico")
    responsable: str = Field(description="Nombre de la persona que realizó el gasto")

    @field_validator("monto", mode="before")
    @classmethod
    def _monto(cls, v):
        # Un gasto negativo inflaría la caja: se guarda su valor absoluto
        return _monto_seguro(v)

class RepuestoInventario(BaseModel):
    codigo: str = Field(description="Código del repuesto (ej: vss005, cac003); aunque parezca una placa, aquí es el código. Si no tiene, pon 'S/C'")
    nombre: str = Field(description="Nombre de la pieza (ej: sensor vss, pastillas)")
    marca: str = Field(description="Marca del repuesto, no del vehículo (ej: besuto, stark)")
    proveedor: str = Field(description="Nombre del proveedor o distribuidor que vendió o dejó el repuesto", default="General")
    aplicacion: str = Field(description="Vehículos compatibles, completos (ej: 'Chevrolet Spark'); 'General' si no se dice", default="General")
    cantidad: int = Field(description="Cantidad de unidades que ingresan")
    costo: float = Field(description="Precio que le costó al taller comprarlo")
    precio_venta: float = Field(description="Precio sugerido de venta al cliente")

    @field_validator("cantidad", mode="before")
    @classmethod
    def _cantidad_ingreso(cls, v):
        return _unidades_seguras(v)

    @field_validator("costo", "precio_venta", mode="before")
    @classmethod
    def _precio_ingreso(cls, v):
        return _monto_seguro(v)

class DevolucionInventario(BaseModel):
    codigo: str = Field(description="Código exacto del repuesto devuelto (ej: vss005)")
    cantidad: int = Field(description="Cantidad de unidades que reingresan al stock.")
    motivo: str = Field(default="Devolución de cliente", description="Motivo de la devolución")

    @field_validator("cantidad", mode="before")
    @classmethod
    def _cantidad_devuelta(cls, v):
        return _unidades_seguras(v)


class AjusteInventario(BaseModel):
    """Corrección de un repuesto que YA existe (stock, precios, nombre...).
    Nunca se aplica sin que el usuario confirme los cambios en la app."""
    codigo: str = Field(default="", description="Código EXACTO del repuesto en el catálogo de inventario")
    cantidad_operacion: Literal["fijar", "restar", "sumar"] | None = Field(
        default=None, description="'fijar' = dejar el stock en 'cantidad'; 'restar'/'sumar' = quitar o agregar 'cantidad' unidades")
    cantidad: int | None = Field(default=None, description="Unidades para la operación de cantidad")
    nombre: str | None = Field(default=None, description="Nombre nuevo, solo si se pide cambiarlo")
    marca: str | None = Field(default=None, description="Marca nueva del repuesto, solo si se pide cambiarla")
    aplicacion: str | None = Field(default=None, description="Vehículos compatibles nuevos, solo si se pide cambiarlos")
    proveedor: str | None = Field(default=None, description="Proveedor nuevo, solo si se pide cambiarlo")
    costo: float | None = Field(default=None, description="Costo nuevo, solo si se pide cambiarlo")
    precio_venta: float | None = Field(default=None, description="Precio de venta nuevo, solo si se pide cambiarlo")
    # Lo pone SOLO el servidor cuando el usuario confirmó en la ventana. Lo que
    # diga la IA en este campo se ignora (ver api/mensajes.py).
    confirmado: bool = False


class ClasificacionMensaje(BaseModel):
    tipo: Literal["reparacion", "gasto", "inventario", "devolucion", "ajuste"] = Field(
        description="Clasifica estrictamente la acción. Las ventas de repuestos sin servicio mecánico son obligatoriamente 'reparacion'."
    )
    reparacion: TrabajoTaller | None = Field(default=None)
    gasto: GastoTaller | None = Field(default=None)
    inventario: RepuestoInventario | None = Field(default=None)
    devolucion: DevolucionInventario | None = Field(default=None)
    ajuste: AjusteInventario | None = Field(default=None)

class SolicitudUnificada(BaseModel):
    texto: str = ""
    # Segundo paso del modal "faltan datos": borrador firmado + datos completados
    borrador: str | None = None
    datos_confirmados: dict[str, str] | None = None
    # Respuesta a la ventana "¿Cerrar la orden?": "cerrar" o "abierta"
    decision_cierre: Literal["cerrar", "abierta"] | None = None
    # Precios corregidos en la ventana de cierre:
    # {"repuestos": {codigo: precio_unitario}, "trabajos": {descripcion: precio}}
    precios: dict[str, dict[str, float]] | None = None
    # El usuario confirmó que quiere enviar otra vez el mismo mensaje (ver servicios/repeticiones.py)
    confirmar_repetido: bool = False
    # Ventana "Cliente con alerta" (ver servicios/alertas.py, revisar_ingreso):
    # ids de las alertas que el usuario confirmó (nivel 1) o autorizó (nivel 2)...
    alertas_confirmadas: list[int] | None = Field(default=None, max_length=10)
    # ...y su verificación de identidad: {alerta_id: "misma" | "otra"}.
    # Quién decide NUNCA viaja aquí: sale de la sesión.
    alertas_identidad: dict[int, Literal["misma", "otra"]] | None = Field(default=None, max_length=10)


class RouterIntencion(BaseModel):
    accion: Literal["registro", "consulta", "generar_orden", "ordenes_dia"] = Field(
        description="Clasificación estricta de la intención del usuario."
    )
    placa: str = Field(
        default="",
        description="Placa del vehículo SOLO si la acción es generar_orden."
    )
    # Solo para 'ordenes_dia': día pedido en formato YYYY-MM-DD (hora de Ecuador).
    # Es un respaldo: primero se intenta leer la fecha del texto sin IA.
    fecha: str = Field(
        default="",
        description="Fecha YYYY-MM-DD SOLO si la acción es ordenes_dia."
    )

class CierreSinCobro(BaseModel):
    motivo: str
    detalle: str = ""
    # Solo para motivo "garantia" (etapa 2): de qué orden es la garantía,
    # por qué falló y cuánto le costó al taller atenderla.
    orden_origen_id: str | None = None
    causa: str | None = None                      # mano_obra | repuesto | otra
    costo: float = Field(default=0, ge=0, le=100000)
    proveedor: str = ""


class ActualizacionReclamoProveedor(BaseModel):
    estado: Literal["Pendiente", "Aprobado", "Rechazado"]
    monto: float = Field(default=0, ge=0, le=100000)   # lo que devolvió/abonó el proveedor
