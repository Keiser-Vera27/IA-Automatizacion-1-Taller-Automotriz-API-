"""
Cuentas de los talleres: creación con rol "personal" por defecto y cambio de
rol auditado. Solo lo usa el panel del superadmin.

Reglas (se repiten en la base, funciones usuario_cambiar_rol y
usuario_registrar_creacion):
- Solo se asignan "personal" o "supervisor". "jefe" queda para las cuentas
  antiguas (conservan permisos de supervisor) y "superadmin" nunca se asigna
  ni se modifica desde aquí.
- Cada creación y cada cambio queda en usuarios_roles_historial con el motivo
  y el superadmin responsable. El historial no se edita ni se borra.
- Al cambiar el rol se revocan las sesiones del usuario: debe volver a ingresar.
  Un token de acceso ya emitido sigue válido hasta que expira, pero el backend
  lee el rol del servidor de Auth en cada petición, así que el rol nuevo rige
  desde la siguiente.
"""

from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.repositorios import talleres as repo_talleres, usuarios as repo_usuarios

# Mismos códigos que el módulo de alertas: la base explica el motivo del rechazo
_ERRORES_BD = {"42501": 403, "P0002": 404, "23514": 400}
MIGRACION_ROLES = "sql/2026-12-08_alertas_clientes.sql"


def _taller_existente(taller_id):
    if not repo_talleres.existe(taller_id):
        raise HTTPException(status_code=404, detail="Ese taller no existe")


def registrar_creacion(admin_id, usuario_id, taller_id, motivo: str) -> str | None:
    """Historial de la creación. Si falla (p. ej. la migración aún no se ejecutó)
    la cuenta ya existe: se devuelve un aviso en lugar de perder la creación."""
    if not admin_id or not usuario_id:
        return "La cuenta se creó, pero no se pudo registrar en el historial de roles."
    try:
        repo_usuarios.registrar_creacion(admin_id, usuario_id, taller_id, motivo)
        return None
    except Exception as e:
        # Solo el tipo de error: el mensaje podría incluir datos de la cuenta
        print(f"[roles] Historial de creación no registrado ({type(e).__name__}); ¿falta {MIGRACION_ROLES}?")
        return "La cuenta se creó, pero no se pudo registrar en el historial de roles."


def crear_usuario_taller(admin_id, taller_id, email: str, password: str, rol: str) -> dict:
    _taller_existente(taller_id)
    if rol not in ("personal", "supervisor"):        # el modelo ya lo valida; doble barrera
        raise HTTPException(status_code=400, detail="Rol no permitido: solo personal o supervisor.")
    try:
        usuario_id = repo_usuarios.crear_usuario(email, password, taller_id, rol)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo crear el usuario: {e}")
    aviso = registrar_creacion(admin_id, usuario_id, taller_id, f"Cuenta creada desde el panel como {rol}")
    return {"status": "éxito", "mensaje": "Usuario agregado.", "rol": rol, "aviso": aviso}


def listar_usuarios(taller_id) -> dict:
    _taller_existente(taller_id)
    try:
        historial = repo_usuarios.historial_roles(taller_id)
    except Exception:
        historial = []           # sin la migración, el panel sigue mostrando las cuentas
    return {"usuarios": repo_usuarios.usuarios_del_taller(taller_id), "historial": historial}


def cambiar_rol(admin_id, taller_id, usuario_id: str, rol: str, motivo: str) -> dict:
    _taller_existente(taller_id)
    try:
        revocadas = repo_usuarios.cambiar_rol(admin_id, usuario_id, taller_id, rol, " ".join(motivo.split()))
    except APIError as e:
        estado = _ERRORES_BD.get(str(getattr(e, "code", "")))
        if estado is None:
            print(f"[roles] Error de base no esperado al cambiar rol: {getattr(e, 'code', '')}")
            raise HTTPException(status_code=500, detail="No se pudo cambiar el rol.")
        raise HTTPException(status_code=estado, detail=getattr(e, "message", None) or "No se pudo cambiar el rol.")
    return {"status": "éxito", "rol": rol, "sesiones_revocadas": int(revocadas or 0),
            "mensaje": "Rol actualizado. La persona debe volver a iniciar sesión."}
