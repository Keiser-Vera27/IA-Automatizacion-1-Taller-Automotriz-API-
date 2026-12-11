"""
Esquemas de entrada del panel de administración: talleres, usuarios,
planes, módulos y pagos.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# ==============================================================================
# PANEL DE ADMINISTRACIÓN GLOBAL
# ==============================================================================

class NuevoTallerRequest(BaseModel):
    nombre_taller: str
    email_jefe: EmailStr
    password_jefe: str = Field(min_length=6)
    # 'plan' es el nombre antiguo del periodo (mensual/trimestral/anual); se acepta
    # para no romper clientes viejos del panel.
    plan: str = "mensual"
    plan_codigo: str = "pro"
    periodo_facturacion: Literal["mensual", "trimestral", "anual"] | None = None
    # La cuenta del dueño nace como "personal". Solo si el superadmin marca esta
    # casilla se crea como "supervisor" (nunca como jefe ni superadmin).
    cuenta_supervisora: bool = False

class ActualizarTallerRequest(BaseModel):
    plan: str | None = None
    estado_pago: str | None = None
    fecha_vencimiento: str | None = None
    plan_codigo: str | None = None
    periodo_facturacion: Literal["mensual", "trimestral", "anual"] | None = None

# Roles que el panel puede asignar a una cuenta de taller. "jefe" (cuentas
# antiguas) y "superadmin" NO se asignan desde aquí.
RolTaller = Literal["personal", "supervisor"]


class NuevoUsuarioTallerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=6)
    rol: RolTaller = "personal"


class CambioRolRequest(BaseModel):
    """Cambio de rol de una cuenta de taller (solo superadmin, con motivo)."""
    model_config = ConfigDict(extra="forbid")
    rol: RolTaller
    motivo: str = Field(min_length=5, max_length=300)


class PlanRequest(BaseModel):
    nombre: str = Field(min_length=2, max_length=40)
    precio_mensual: float = Field(ge=0, le=100000)
    precio_trimestral: float = Field(ge=0, le=100000)
    precio_anual: float = Field(ge=0, le=100000)
    modulos: list[str] = Field(default_factory=list)


class AjusteModulo(BaseModel):
    modulo: str
    # plan = sin excepción (manda el plan); activado / desactivado = excepción
    estado: Literal["plan", "activado", "desactivado"]
    hasta: date | None = None          # vacío = sin fecha de fin
    nota: str = Field(default="", max_length=300)


class ModulosTallerRequest(BaseModel):
    plan_codigo: str | None = None
    ajustes: list[AjusteModulo] = Field(default_factory=list)


class PagoRequest(BaseModel):
    monto: float = Field(ge=0, le=100000)
    fecha_pago: date | None = None                     # vacío = hoy en Ecuador
    periodo: Literal["mensual", "trimestral", "anual"]
    metodo: Literal["efectivo", "transferencia", "deposito", "tarjeta", "otro"] = "transferencia"
    nota: str = Field(default="", max_length=300)
    cubre_hasta: date | None = None                    # vacío = se calcula con el periodo
