"""
Esquemas de entrada de las alertas internas de clientes ("lista negra").

Todo lo que llega del navegador se valida aquí antes de tocar la base. La base
vuelve a validar (CHECK, triggers y funciones), así que esto es la primera de
dos barreras, no la única.

Identidad: ningún modelo acepta quién hace la acción. Todos rechazan campos no
previstos (extra="forbid"): si el cuerpo trae usuario, email, rol,
registrado_por o taller_id, la petición se rechaza. Quién opera sale SIEMPRE
de la sesión verificada (backend/servicios/acceso.py).
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TipoIdentificador = Literal["cedula", "telefono", "placa", "nombre"]
CategoriaIncidente = Literal[
    "incumplimiento_pago", "disputa_precio", "comportamiento_conflictivo",
    "incumplimiento_acuerdo", "otro",
]
# 1 = confirmación de cualquier usuario; 2 = solo un supervisor puede continuar
NivelAlerta = Literal["confirmacion", "autorizacion_supervisor"]
CausaRetiro = Literal["cambio_propietario", "compartido", "dato_erroneo", "otro"]
TipoMovimientoDeuda = Literal["abono", "disputa", "fin_disputa", "condonacion", "reapertura"]
TipoSolicitud = Literal["acceso", "rectificacion", "eliminacion", "oposicion"]
EstadoSolicitud = Literal["en_curso", "aprobada", "atendida", "rechazada"]
MAX_MONTO = 100000


def _texto(valor: str) -> str:
    """Quita espacios repetidos y saltos de línea sobrantes."""
    return " ".join(str(valor or "").split())


def _texto_opcional(valor):
    return None if valor is None else _texto(valor)


class _Entrada(BaseModel):
    """Base común: rechaza cualquier campo no previsto (p. ej. un usuario o un taller)."""
    model_config = ConfigDict(extra="forbid")


class IdentificadorEntrada(_Entrada):
    tipo: TipoIdentificador
    valor: str = Field(min_length=2, max_length=120)


class IncidenteEntrada(_Entrada):
    categoria: CategoriaIncidente
    # Hechos verificables: qué se acordó, qué se pagó, qué pasó y cuándo.
    # El servicio además rechaza insultos, números de identificación y datos sensibles.
    descripcion: str = Field(min_length=10, max_length=1000)
    fecha_incidente: date
    # Incidente económico: lo acordado y lo recibido en ese momento (saldo = diferencia)
    monto_acordado: float | None = Field(default=None, gt=0, le=MAX_MONTO)
    monto_recibido: float | None = Field(default=None, ge=0, le=MAX_MONTO)
    reparacion_id: int | None = Field(default=None, gt=0)

    _limpiar = field_validator("descripcion")(_texto)

    @model_validator(mode="after")
    def _montos_coherentes(self):
        if self.monto_recibido is not None and self.monto_acordado is None:
            raise ValueError("Indica el monto acordado si registras un monto recibido.")
        if self.monto_acordado is not None and (self.monto_recibido or 0) > self.monto_acordado:
            raise ValueError("Lo recibido no puede ser mayor que lo acordado.")
        return self


class NuevaAlerta(_Entrada):
    nombre_referencia: str = Field(min_length=2, max_length=120)
    motivo_general: str = Field(min_length=3, max_length=300)
    nivel: NivelAlerta
    # Justificación escrita del nivel elegido (el sistema nunca lo sugiere)
    motivo_nivel: str = Field(min_length=10, max_length=300)
    identificadores: list[IdentificadorEntrada] = Field(min_length=1, max_length=12)
    incidente: IncidenteEntrada | None = None

    _limpiar = field_validator("nombre_referencia", "motivo_general", "motivo_nivel")(_texto)


class ActualizacionAlerta(_Entrada):
    nivel: NivelAlerta | None = None
    motivo_nivel: str | None = Field(default=None, min_length=10, max_length=300)
    motivo_general: str | None = Field(default=None, min_length=3, max_length=300)

    _limpiar = field_validator("motivo_nivel", "motivo_general")(_texto_opcional)


class CambioEstadoAlerta(_Entrada):
    estado: Literal["activa", "inactiva"]
    motivo: str = Field(min_length=3, max_length=300)

    _limpiar = field_validator("motivo")(_texto)


class RevisionAlerta(_Entrada):
    """Revisión anual: el supervisor confirma que la alerta sigue vigente."""
    nota: str = Field(min_length=5, max_length=300)

    _limpiar = field_validator("nota")(_texto)


class NuevosIdentificadores(_Entrada):
    identificadores: list[IdentificadorEntrada] = Field(min_length=1, max_length=12)


class RetiroIdentificador(_Entrada):
    causa: CausaRetiro
    motivo: str = Field(min_length=5, max_length=300)

    _limpiar = field_validator("motivo")(_texto)


class TelefonoCompartido(_Entrada):
    compartido: bool
    motivo: str = Field(min_length=5, max_length=300)

    _limpiar = field_validator("motivo")(_texto)


class CorreccionIncidente(_Entrada):
    """Solo se envían los campos que cambian; el resto se copia de la versión anterior."""
    categoria: CategoriaIncidente | None = None
    descripcion: str | None = Field(default=None, min_length=10, max_length=1000)
    fecha_incidente: date | None = None
    monto_acordado: float | None = Field(default=None, ge=0, le=MAX_MONTO)   # 0 = deja de ser económico
    monto_recibido: float | None = Field(default=None, ge=0, le=MAX_MONTO)
    motivo_correccion: str = Field(min_length=5, max_length=300)
    anular: bool = False

    _limpiar = field_validator("descripcion")(_texto_opcional)


class MovimientoDeuda(_Entrada):
    tipo: TipoMovimientoDeuda
    monto: float | None = Field(default=None, gt=0, le=MAX_MONTO)
    nota: str = Field(default="", max_length=300)

    _limpiar = field_validator("nota")(_texto)

    @model_validator(mode="after")
    def _reglas(self):
        if self.tipo == "abono" and self.monto is None:
            raise ValueError("Indica el monto del abono.")
        if self.tipo != "abono" and self.monto is not None:
            raise ValueError("Solo un abono lleva monto.")
        if self.tipo in ("disputa", "condonacion", "reapertura") and len(self.nota) < 5:
            raise ValueError("Explica el motivo en la nota (al menos 5 caracteres).")
        return self


class DecisionIdentidad(_Entrada):
    """Verificación de identidad desde la ficha: "es la misma persona" u "otra".
    Lleva los datos de la ficha para que el backend compruebe la coincidencia."""
    decision: Literal["misma", "otra"]
    placa: str = Field(default="", max_length=20)
    cedula: str = Field(default="", max_length=20)
    telefono: str = Field(default="", max_length=30)
    nombre: str = Field(default="", max_length=120)


class NuevaSolicitudTitular(_Entrada):
    tipo: TipoSolicitud
    recibida_en: date
    # Referencia mínima (canal y fecha). Sin números de documento ni copias.
    referencia: str = Field(min_length=3, max_length=200)
    alerta_id: int | None = Field(default=None, gt=0)

    _limpiar = field_validator("referencia")(_texto)


class ActualizacionSolicitud(_Entrada):
    estado: EstadoSolicitud
    resolucion: str | None = Field(default=None, min_length=10, max_length=1000)
    alerta_id: int | None = Field(default=None, gt=0)

    _limpiar = field_validator("resolucion")(_texto_opcional)


class ExportacionTitular(_Entrada):
    alerta_ids: list[int] = Field(min_length=1, max_length=20)


# --- Superadmin -----------------------------------------------------------------
class PoliticaConservacion(_Entrada):
    """Nueva versión de la política. Activar la purga exige la validación legal
    documentada (la base lo vuelve a exigir)."""
    dias_revision: int = Field(ge=30, le=1095)
    dias_gracia_revision: int = Field(ge=0, le=180)
    meses_inactiva: int = Field(ge=1, le=120)
    anios_tope_deuda: int = Field(ge=1, le=10)
    validada_legalmente: bool = False
    purga_activa: bool = False
    nota_validacion: str | None = Field(default=None, min_length=10, max_length=1000)

    _limpiar = field_validator("nota_validacion")(_texto_opcional)

    @model_validator(mode="after")
    def _purga_validada(self):
        if self.purga_activa and not self.validada_legalmente:
            raise ValueError("La purga no se puede activar sin la validación legal.")
        if self.validada_legalmente and not self.nota_validacion:
            raise ValueError("La validación legal necesita una nota (quién la hizo, fecha y referencia).")
        return self
