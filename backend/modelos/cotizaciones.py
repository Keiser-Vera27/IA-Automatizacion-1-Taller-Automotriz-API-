"""
Esquemas de cotizaciones y de los avisos de respuesta del cliente.
"""

from typing import Literal

from pydantic import BaseModel, Field

class ItemCotizacion(BaseModel):
    tipo: Literal["servicio", "repuesto", "otro"] = "otro"
    descripcion: str = Field(default="", max_length=200)
    servicio_id: int | str | None = None
    codigo: str | None = Field(default=None, max_length=60)      # repuesto del inventario
    cantidad: float = Field(gt=0, le=1000)
    precio_unitario: float = Field(ge=0, le=100000)
    prioridad: Literal["urgente", "recomendado", "opcional"] = "recomendado"


class NuevaCotizacion(BaseModel):
    items: list[ItemCotizacion] = Field(min_length=1, max_length=40)
    nota: str = Field(default="", max_length=500)
    validez_dias: int = Field(default=7, ge=1, le=60)


class RespuestaCotizacion(BaseModel):
    # id de cada línea -> "aprobado" | "rechazado" (todas deben tener respuesta)
    decisiones: dict[str, Literal["aprobado", "rechazado"]]
    comentario: str = Field(default="", max_length=500)
MAX_AVISOS_COTIZACION = 20


class AvisosVistos(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_AVISOS_COTIZACION)
