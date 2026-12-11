"""
Autenticación y aislamiento multi-taller: valida el token, obtiene el
taller del usuario, revisa la suscripción y entrega un cliente con sus permisos.
"""

from dataclasses import dataclass

from fastapi import HTTPException, Request

from backend.core.tiempo import hoy_ecuador_str
from backend.repositorios import talleres, usuarios

# ==============================================================================
# DEPENDENCIA DE SEGURIDAD (ESCUDO MULTI-TENANT)
# ==============================================================================

# Roles dentro de un taller (app_metadata.rol, que solo escribe el superadmin).
# Se traducen a DOS capacidades; un rol desconocido o ausente recibe la menor.
#   supervisor, jefe (cuentas antiguas) -> "supervisor"
#   personal, otro valor o vacío        -> "personal"
# Las cuentas nuevas solo pueden nacer como "personal" o "supervisor".
ROLES_SUPERVISOR = ("supervisor", "jefe")
ROLES_ASIGNABLES = ("personal", "supervisor")


def capacidad_de_rol(rol) -> str:
    """Misma regla que la función _capacidad_de_rol de la base."""
    return "supervisor" if rol in ROLES_SUPERVISOR else "personal"


@dataclass(frozen=True)
class UsuarioTaller:
    """Quién hace la petición. Sale del token verificado, nunca del navegador."""
    id: str
    email: str | None
    rol: str            # rol tal como está en app_metadata (solo para mostrar)
    taller_id: str

    @property
    def capacidad(self) -> str:
        return capacidad_de_rol(self.rol)

    @property
    def es_supervisor(self) -> bool:
        return self.capacidad == "supervisor"


def obtener_cliente_seguro(request: Request):
    cliente, taller_id, _ = obtener_sesion(request)
    return cliente, taller_id


def obtener_sesion(request: Request):
    """Como obtener_cliente_seguro, y además devuelve el usuario (id, correo y rol)
    para las acciones que registran quién hizo qué. Se valida una sola vez por petición."""
    guardada = getattr(request.state, "sesion_taller", None)
    if guardada:
        return guardada
    sesion = _validar_sesion(request)
    request.state.sesion_taller = sesion
    return sesion


def exigir_supervisor(usuario: UsuarioTaller, accion: str = "hacer esto") -> None:
    if not usuario.es_supervisor:
        raise HTTPException(status_code=403, detail=f"Solo un supervisor del taller puede {accion}.")


def _validar_sesion(request: Request):
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Falta el Pase VIP (Token)")

    token = auth_header.split(" ")[1]

    try:
        usuario = usuarios.obtener_usuario(token)
        # El taller viene SOLO de app_metadata, que únicamente el administrador puede
        # escribir (al crear el usuario). Nunca se deduce del correo: una cuenta nueva
        # con el mismo correo de un taller no debe poder entrar a sus datos.
        taller_id = usuario.app_metadata.get("taller_id") if usuario.app_metadata else None
    except Exception:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")

    if not taller_id:
        raise HTTPException(status_code=403, detail="Usuario sin taller asignado")

    try:
        taller_info = talleres.estado_suscripcion(taller_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error interno verificando la suscripción del taller")

    if taller_info:
        estado_pago = taller_info[0].get("estado_pago")
        fecha_vencimiento = taller_info[0].get("fecha_vencimiento")
        
        mensaje_amable = (
            "Tu acceso está suspendido actualmente por falta de pago."
            "Por favor, comunícate con Keiser para gestionar la reactivación de tu cuenta"
        )

        # Fecha de Ecuador (no la del servidor, que está en UTC y adelantaba el corte 5 horas)
        if estado_pago == "suspendido" or (fecha_vencimiento and hoy_ecuador_str() > str(fecha_vencimiento)[:10]):
            raise HTTPException(status_code=402, detail=mensaje_amable)

    cliente_seguro = usuarios.cliente_del_usuario(token)
    rol = (usuario.app_metadata or {}).get("rol")
    if rol == "superadmin":
        # La cuenta de plataforma no opera dentro de un taller (ni ve antecedentes)
        raise HTTPException(status_code=403, detail="La cuenta de plataforma no opera dentro de un taller")
    usuario_taller = UsuarioTaller(id=str(getattr(usuario, "id", "") or ""), email=getattr(usuario, "email", None),
                                   rol=str(rol or "personal"), taller_id=str(taller_id))
    return cliente_seguro, taller_id, usuario_taller


def obtener_superadmin(request: Request) -> str:
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Falta el Pase VIP (Token)")

    token = auth_header.split(" ")[1]

    try:
        usuario = usuarios.obtener_usuario(token)
        rol = usuario.app_metadata.get("rol")
        email_admin = usuario.email
    except Exception as e:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")

    if rol != "superadmin":
        raise HTTPException(status_code=403, detail="No tienes permisos de administrador")

    # Para el historial de cambios de módulos y de roles (quién hizo cada cambio).
    # El id se pasa a las funciones de la base, que lo vuelven a validar.
    request.state.admin_email = email_admin
    request.state.admin_id = str(getattr(usuario, "id", "") or "")
    return token


def email_del_admin(request: Request) -> str | None:
    """Correo del superadmin autenticado (lo guarda obtener_superadmin)."""
    return getattr(request.state, "admin_email", None)


def id_del_admin(request: Request) -> str:
    """Id del superadmin autenticado (lo guarda obtener_superadmin)."""
    admin_id = getattr(request.state, "admin_id", None)
    if not admin_id:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    return admin_id
