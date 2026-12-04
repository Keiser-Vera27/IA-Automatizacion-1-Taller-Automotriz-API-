"""
Autenticación y aislamiento multi-taller: valida el token, obtiene el
taller del usuario, revisa la suscripción y entrega un cliente con sus permisos.
"""

from fastapi import HTTPException, Request

from backend.core.tiempo import hoy_ecuador_str
from backend.repositorios import talleres, usuarios
from backend.servicios import legal

# ==============================================================================
# DEPENDENCIA DE SEGURIDAD (ESCUDO MULTI-TENANT)
# ==============================================================================

def obtener_cliente_seguro(request: Request):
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

    # Términos y privacidad: sin aceptar la versión vigente no se usa la app.
    # 428 = "falta una condición previa"; el frontend muestra la pantalla de aceptación.
    if not legal.esta_al_dia(str(usuario.id)):
        raise HTTPException(status_code=428, detail="Debes aceptar los Términos y condiciones y la Política de privacidad.")

    cliente_seguro = usuarios.cliente_del_usuario(token)

    return cliente_seguro, taller_id


def obtener_usuario_del_taller(request: Request):
    """Usuario autenticado y su taller, sin revisar suscripción ni aceptación legal.
    Solo para la pantalla de aceptación (que debe funcionar justamente antes de aceptar)."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Falta el Pase VIP (Token)")
    try:
        usuario = usuarios.obtener_usuario(auth_header.split(" ")[1])
        taller_id = usuario.app_metadata.get("taller_id") if usuario.app_metadata else None
    except Exception:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    if not taller_id:
        raise HTTPException(status_code=403, detail="Usuario sin taller asignado")
    return usuario, taller_id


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

    # Para el historial de cambios de módulos (quién hizo cada cambio)
    request.state.admin_email = email_admin
    return token


def email_del_admin(request: Request) -> str | None:
    """Correo del superadmin autenticado (lo guarda obtener_superadmin)."""
    return getattr(request.state, "admin_email", None)
