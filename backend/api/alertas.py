"""
Rutas de alertas internas de clientes ("lista negra").

Todas exigen sesión del taller y el módulo "alertas_clientes". Quién opera sale
siempre de la sesión verificada; los cuerpos rechazan campos no previstos.
Las capacidades (personal / supervisor) se aplican en el servicio y otra vez
en la base. Ninguna de estas rutas es pública ni alimenta vistas del cliente.

Las rutas del superadmin (conteos, política, eliminaciones) están en
backend/api/admin.py y nunca devuelven contenido de alertas.
"""

from fastapi import APIRouter, Depends, Request

from backend.modelos.alertas import (
    ActualizacionAlerta,
    ActualizacionSolicitud,
    CambioEstadoAlerta,
    CorreccionIncidente,
    DecisionIdentidad,
    ExportacionTitular,
    IncidenteEntrada,
    MovimientoDeuda,
    NuevaAlerta,
    NuevaSolicitudTitular,
    NuevosIdentificadores,
    RetiroIdentificador,
    RevisionAlerta,
    TelefonoCompartido,
)
from backend.servicios import alertas
from backend.servicios.acceso import obtener_sesion
from backend.servicios.modulos import exigir_modulo

# La sesión se valida como dependencia del router: así una petición sin token
# recibe 401 ANTES de validar el cuerpo (y no un 422 que revela el esquema).
# Dentro de cada ruta obtener_sesion() reutiliza la sesión ya validada.
router = APIRouter(dependencies=[Depends(obtener_sesion)])


def _sesion(request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return taller_id, usuario


# --- Consulta (personal y supervisor) ------------------------------------------
@router.get("/alertas/verificar")
def verificar_cliente(request: Request, placa: str = "", cedula: str = "", telefono: str = "", nombre: str = ""):
    """¿Este cliente/vehículo coincide con una alerta? Sin atribución solo se ve el
    nombre de referencia y qué dato coincidió."""
    taller_id, _ = _sesion(request)
    exigir_modulo(taller_id, alertas.MODULO)
    return {"alertas": alertas.alertas_para_mostrar(
        taller_id, {"placa": placa, "cedula": cedula, "telefono": telefono, "cliente": nombre})}


@router.post("/alertas/{alerta_id}/identidad")
def decidir_identidad(alerta_id: int, datos: DecisionIdentidad, request: Request):
    """Ficha del vehículo: "Es la misma persona" / "Es otra persona"."""
    taller_id, usuario = _sesion(request)
    return alertas.decidir_identidad_ficha(taller_id, usuario, alerta_id, datos)


# --- Gestión (supervisor) --------------------------------------------------------
@router.get("/alertas")
def listar_alertas(request: Request, estado: str = ""):
    taller_id, usuario = _sesion(request)
    return alertas.listar(taller_id, usuario, estado)


@router.post("/alertas")
def crear_alerta(datos: NuevaAlerta, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.crear(taller_id, usuario, datos)


# Rutas con prefijo fijo ANTES de /alertas/{alerta_id} para que no se confundan
@router.get("/alertas/solicitudes")
def listar_solicitudes(request: Request, abiertas: bool = False):
    taller_id, usuario = _sesion(request)
    return alertas.listar_solicitudes(taller_id, usuario, abiertas)


@router.get("/alertas/titular")
def buscar_titular(request: Request, cedula: str = "", telefono: str = ""):
    taller_id, usuario = _sesion(request)
    return alertas.buscar_titular(taller_id, usuario, cedula, telefono)


@router.post("/alertas/solicitudes")
def registrar_solicitud(datos: NuevaSolicitudTitular, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.registrar_solicitud(taller_id, usuario, datos)


@router.post("/alertas/solicitudes/{solicitud_id}/estado")
def actualizar_solicitud(solicitud_id: int, datos: ActualizacionSolicitud, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.actualizar_solicitud(taller_id, usuario, solicitud_id, datos)


@router.post("/alertas/solicitudes/{solicitud_id}/reporte")
def reporte_acceso(solicitud_id: int, datos: ExportacionTitular, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.exportar_titular(taller_id, usuario, solicitud_id, datos.alerta_ids)


@router.post("/alertas/incidentes/{incidente_id}/correccion")
def corregir_incidente(incidente_id: int, datos: CorreccionIncidente, request: Request):
    """Corrige o anula un incidente creando una versión nueva; la original se conserva."""
    taller_id, usuario = _sesion(request)
    return alertas.corregir_incidente(taller_id, usuario, incidente_id, datos)


@router.post("/alertas/identificadores/{identificador_id}/retirar")
def retirar_identificador(identificador_id: int, datos: RetiroIdentificador, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.retirar_identificador(taller_id, usuario, identificador_id, datos)


@router.post("/alertas/identificadores/{identificador_id}/compartido")
def telefono_compartido(identificador_id: int, datos: TelefonoCompartido, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.marcar_telefono_compartido(taller_id, usuario, identificador_id, datos)


@router.post("/alertas/deudas/{origen_id}/movimientos")
def movimiento_deuda(origen_id: int, datos: MovimientoDeuda, request: Request):
    """Abono, disputa, fin de disputa, condonación o reapertura. Nunca edita el incidente."""
    taller_id, usuario = _sesion(request)
    return alertas.movimiento_deuda(taller_id, usuario, origen_id, datos)


@router.get("/alertas/{alerta_id}")
def detalle_alerta(alerta_id: int, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.detalle(taller_id, usuario, alerta_id)


@router.patch("/alertas/{alerta_id}")
def actualizar_alerta(alerta_id: int, datos: ActualizacionAlerta, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.actualizar(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/estado")
def cambiar_estado_alerta(alerta_id: int, datos: CambioEstadoAlerta, request: Request):
    """Desactivar (no borra antecedentes) o reactivar, siempre con motivo."""
    taller_id, usuario = _sesion(request)
    return alertas.cambiar_estado(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/revision")
def revisar_alerta(alerta_id: int, datos: RevisionAlerta, request: Request):
    """Revisión anual: confirma que sigue vigente y fija la próxima fecha."""
    taller_id, usuario = _sesion(request)
    return alertas.revisar(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/incidentes")
def registrar_incidente(alerta_id: int, datos: IncidenteEntrada, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.registrar_incidente(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/identificadores")
def agregar_identificadores(alerta_id: int, datos: NuevosIdentificadores, request: Request):
    taller_id, usuario = _sesion(request)
    return alertas.agregar_identificadores(taller_id, usuario, alerta_id, datos.identificadores)
