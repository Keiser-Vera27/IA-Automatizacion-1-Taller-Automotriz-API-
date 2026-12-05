"""
Esquemas del catálogo de servicios del taller, sus garantías y sus materiales.
"""

from pydantic import BaseModel, Field

# ==============================================================================
# CATÁLOGO DE SERVICIOS
# ==============================================================================
class NuevoServicio(BaseModel):
    nombre_servicio: str = Field(min_length=1, max_length=120)
    precio_base: float = Field(ge=0, le=100000)
    # None = usar la garantía por defecto del taller; 0 días = sin garantía
    garantia_dias: int | None = Field(default=None, ge=0, le=3650)
    garantia_km: int | None = Field(default=None, ge=0, le=500000)

class GarantiaServicio(BaseModel):
    garantia_dias: int | None = Field(default=None, ge=0, le=3650)
    garantia_km: int | None = Field(default=None, ge=0, le=500000)

class GarantiaTaller(BaseModel):
    dias: int = Field(ge=0, le=3650)
    km: int = Field(ge=0, le=500000)

# --- MATERIALES POR SERVICIO (configuración desde el Catálogo de Servicios) ---
class NuevoMaterialServicio(BaseModel):
    codigo: str = Field(min_length=1, max_length=60)          # código del inventario
    cantidad: int = Field(ge=1, le=1000)                       # unidades enteras (el inventario cuenta unidades)
    por_cilindro: bool = False
    modelo: str = Field(default="", max_length=60)             # vacío = todos los vehículos

class ConfigMaterialesServicio(BaseModel):
    materiales_incluidos: bool
