"""
Esquemas de entrada de las alertas internas de clientes ("lista negra").

Todo lo que llega del navegador se valida aquí antes de tocar la base. La base
vuelve a validar (CHECK, triggers y funciones), así que esto es la primera de
dos barreras, no la única.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

TipoIdentificador = Literal["cedula", "telefono", "placa", "nombre"]
CategoriaIncidente = Literal[
    "incumplimiento_pago", "disputa_precio", "comportamiento_conflictivo",
    "incumplimiento_acuerdo", "otro",
]
NivelAlerta = Literal["advertencia", "requiere_jefe"]


def _texto(valor: str) -> str:
    """Quita espacios repetidos y saltos de línea sobrantes."""
    return " ".join(str(valor or "").split())


class IdentificadorEntrada(BaseModel):
    tipo: TipoIdentificador
    valor: str = Field(min_length=2, max_length=120)


class IncidenteEntrada(BaseModel):
    categoria: CategoriaIncidente
    # Hechos verificables: qué pasó, cuánto, cuándo. Sin insultos ni opiniones.
    descripcion: str = Field(min_length=10, max_length=1000)
    fecha_incidente: date
    monto_adeudado: float | None = Field(default=None, gt=0, le=100000)
    reparacion_id: int | None = Field(default=None, gt=0)

    _limpiar = field_validator("descripcion")(_texto)


class NuevaAlerta(BaseModel):
    nombre_referencia: str = Field(min_length=2, max_length=120)
    motivo_general: str = Field(min_length=3, max_length=300)
    nivel: NivelAlerta = "advertencia"
    identificadores: list[IdentificadorEntrada] = Field(min_length=1, max_length=12)
    incidente: IncidenteEntrada | None = None

    _limpiar = field_validator("nombre_referencia", "motivo_general")(_texto)


class ActualizacionAlerta(BaseModel):
    nivel: NivelAlerta | None = None
    motivo_general: str | None = Field(default=None, min_length=3, max_length=300)


class CambioEstadoAlerta(BaseModel):
    estado: Literal["activa", "inactiva"]
    motivo: str = Field(min_length=3, max_length=300)

    _limpiar = field_validator("motivo")(_texto)


class NuevosIdentificadores(BaseModel):
    identificadores: list[IdentificadorEntrada] = Field(min_length=1, max_length=12)


class CorreccionIncidente(BaseModel):
    """Solo se envían los campos que cambian; el resto se copia de la versión anterior."""
    categoria: CategoriaIncidente | None = None
    descripcion: str | None = Field(default=None, min_length=10, max_length=1000)
    fecha_incidente: date | None = None
    monto_adeudado: float | None = Field(default=None, ge=0, le=100000)   # 0 = sin deuda
    motivo_correccion: str = Field(min_length=5, max_length=300)
    anular: bool = False


class PagoDeuda(BaseModel):
    monto: float = Field(gt=0, le=100000)
    nota: str = Field(default="", max_length=300)


class ConfirmacionAlerta(BaseModel):
    """El usuario vio la advertencia en la ficha o al cerrar y decidió continuar."""
    alerta_ids: list[int] = Field(min_length=1, max_length=10)
    origen: Literal["ficha", "cierre"] = "ficha"
    reparacion_id: int | None = Field(default=None, gt=0)
    coincidencia: dict[str, str] = Field(default_factory=dict)
