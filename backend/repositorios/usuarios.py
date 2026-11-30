"""
Repositorio de usuarios (Supabase Auth): inicio de sesión, validación de
tokens, creación de usuarios y cliente con los permisos del usuario.
Es el único lugar del sistema que habla con Supabase Auth.
"""

from supabase import create_client

from backend.core.config import SUPABASE_ANON_KEY, SUPABASE_URL, supabase


def iniciar_sesion(email: str, password: str) -> str:
    """Inicia sesión con correo y contraseña y devuelve el token de acceso."""
    cliente_auth = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    respuesta = cliente_auth.auth.sign_in_with_password({
        "email": email,
        "password": password
    })
    return respuesta.session.access_token


def obtener_usuario(token: str):
    """Usuario dueño del token (lanza excepción si el token no es válido)."""
    return supabase.auth.get_user(token).user


def crear_usuario(email: str, password: str, taller_id, rol: str) -> None:
    """Crea un usuario confirmado y lo asocia a un taller con su rol."""
    supabase.auth.admin.create_user({
        "email": email,
        "password": password,
        "email_confirm": True,
        "app_metadata": {"taller_id": taller_id, "rol": rol}
    })


def cliente_del_usuario(token: str):
    """Cliente de Supabase que actúa con los permisos (RLS) del usuario."""
    cliente_seguro = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    cliente_seguro.postgrest.auth(token)
    return cliente_seguro
