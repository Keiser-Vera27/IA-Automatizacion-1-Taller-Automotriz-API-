"""
Rutas de alertas internas de clientes ("lista negra").

Todas exigen sesión del taller y el módulo "alertas_clientes". Los permisos por
rol (jefe / supervisor) se aplican en el servicio y otra vez en la base.
Ninguna de estas rutas es pública ni alimenta vistas del cliente.
"""

from fastapi import APIRouter, Depends, Request

from backend.modelos.alertas import (
    ActualizacionAlerta,
    CambioEstadoAlerta,
    ConfirmacionAlerta,
    CorreccionIncidente,
    IncidenteEntrada,
    NuevaAlerta,
    NuevosIdentificadores,
    PagoDeuda,
)
from backend.core.normalizacion import identificadores_de
from backend.servicios import alertas
from backend.servicios.acceso import obtener_sesion
from backend.servicios.modulos import exigir_modulo

# La sesión se valida como dependencia del router: así una petición sin token
# recibe 401 ANTES de validar el cuerpo (y no un 422 que revela el esquema).
# Dentro de cada ruta obtener_sesion() reutiliza la sesión ya validada.
router = APIRouter(dependencies=[Depends(obtener_sesion)])


@router.get("/alertas")
def listar_alertas(request: Request, estado: str = ""):
    """Alertas del taller (todas, o solo 'activa' / 'inactiva')."""
    _, taller_id, _ = obtener_sesion(request)
    return alertas.listar(taller_id, estado)


@router.get("/alertas/verificar")
def verificar_cliente(request: Request, placa: str = "", cedula: str = "", telefono: str = "", nombre: str = ""):
    """¿Este cliente/vehículo tiene una alerta activa? (para avisar antes de atenderlo)."""
    _, taller_id, _ = obtener_sesion(request)
    exigir_modulo(taller_id, alertas.MODULO)
    ids = identificadores_de(cliente=nombre, cedula=cedula, telefono=telefono, placa=placa)
    return {"alertas": alertas.alertas_de(taller_id, ids)}


@router.post("/alertas")
def crear_alerta(datos: NuevaAlerta, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.crear(taller_id, usuario, datos)


@router.post("/alertas/confirmaciones")
def confirmar_alerta(datos: ConfirmacionAlerta, request: Request):
    """El usuario vio la advertencia y decidió continuar: queda registrado quién y cuándo."""
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.confirmar(taller_id, usuario, datos)


@router.post("/alertas/incidentes/{incidente_id}/correccion")
def corregir_incidente(incidente_id: int, datos: CorreccionIncidente, request: Request):
    """Corrige o anula un incidente creando una versión nueva; la original se conserva."""
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.corregir_incidente(taller_id, usuario, incidente_id, datos)


@router.post("/alertas/identificadores/{identificador_id}/retirar")
def retirar_identificador(identificador_id: int, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.retirar_identificador(taller_id, usuario, identificador_id)


@router.get("/alertas/{alerta_id}")
def detalle_alerta(alerta_id: int, request: Request):
    _, taller_id, _ = obtener_sesion(request)
    return alertas.detalle(taller_id, alerta_id)


@router.patch("/alertas/{alerta_id}")
def actualizar_alerta(alerta_id: int, datos: ActualizacionAlerta, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.actualizar(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/estado")
def cambiar_estado_alerta(alerta_id: int, datos: CambioEstadoAlerta, request: Request):
    """Desactivar (no borra antecedentes) o reactivar, siempre con motivo."""
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.cambiar_estado(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/incidentes")
def registrar_incidente(alerta_id: int, datos: IncidenteEntrada, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.registrar_incidente(taller_id, usuario, alerta_id, datos)


@router.post("/alertas/{alerta_id}/identificadores")
def agregar_identificadores(alerta_id: int, datos: NuevosIdentificadores, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.agregar_identificadores(taller_id, usuario, alerta_id, datos.identificadores)


@router.post("/alertas/{alerta_id}/pagos")
def registrar_pago(alerta_id: int, datos: PagoDeuda, request: Request):
    _, taller_id, usuario = obtener_sesion(request)
    return alertas.registrar_pago(taller_id, usuario, alerta_id, datos)
