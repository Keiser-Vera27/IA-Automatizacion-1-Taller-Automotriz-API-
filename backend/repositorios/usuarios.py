"""
Repositorio de usuarios (Supabase Auth): inicio de sesión, validación de
tokens, creación de usuarios y cliente con los permisos del usuario.
Es el único lugar del sistema que habla con Supabase Auth.
"""

from supabase import create_client

from backend.core.config import supabase, SUPABASE_ANON_KEY, SUPABASE_URL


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


def crear_usuario(email: str, password: str, taller_id, rol: str) -> str:
    """Crea un usuario confirmado, lo asocia a un taller con su rol y devuelve su id."""
    respuesta = supabase.auth.admin.create_user({
        "email": email,
        "password": password,
        "email_confirm": True,
        "app_metadata": {"taller_id": taller_id, "rol": rol}
    })
    usuario = getattr(respuesta, "user", None)
    return str(getattr(usuario, "id", "") or "")


def usuarios_del_taller(taller_id) -> list[dict]:
    """Cuentas de un taller (id, correo, rol, último ingreso). Solo para el panel
    del superadmin. Auth no filtra por app_metadata, así que se recorre por páginas."""
    salida, pagina = [], 1
    while pagina <= 20:                       # tope: 20 páginas de 200 cuentas
        lote = supabase.auth.admin.list_users(page=pagina, per_page=200) or []
        for u in lote:
            meta = getattr(u, "app_metadata", None) or {}
            if str(meta.get("taller_id") or "") == str(taller_id):
                salida.append({"id": str(u.id), "email": getattr(u, "email", None),
                               "rol": meta.get("rol") or "personal",
                               "ultimo_ingreso": str(getattr(u, "last_sign_in_at", "") or "") or None})
        if len(lote) < 200:
            break
        pagina += 1
    return sorted(salida, key=lambda u: (u["email"] or ""))


def registrar_creacion(admin_id, usuario_id, taller_id, motivo: str) -> None:
    """Deja en el historial de roles la creación de la cuenta (la base comprueba
    que el rol guardado sea personal o supervisor)."""
    supabase.rpc("usuario_registrar_creacion", {
        "p_admin": str(admin_id), "p_usuario_id": str(usuario_id),
        "p_taller_id": str(taller_id), "p_motivo": motivo,
    }).execute()


def cambiar_rol(admin_id, usuario_id, taller_id, rol: str, motivo: str) -> int:
    """Cambia el rol (personal/supervisor), revoca sesiones y deja historial.
    Devuelve cuántas sesiones se revocaron."""
    return supabase.rpc("usuario_cambiar_rol", {
        "p_admin": str(admin_id), "p_usuario_id": str(usuario_id), "p_taller_id": str(taller_id),
        "p_rol_nuevo": rol, "p_motivo": motivo,
    }).execute().data


def historial_roles(taller_id, limite: int = 100) -> list[dict]:
    return (supabase.table("usuarios_roles_historial")
            .select("usuario_id, tipo, rol_anterior, rol_nuevo, motivo, cambiado_por_email, sesiones_revocadas, cambiado_en")
            .eq("taller_id", str(taller_id)).order("cambiado_en", desc=True).limit(limite)
            .execute().data or [])


def cliente_del_usuario(token: str):
    """Cliente de Supabase que actúa con los permisos (RLS) del usuario."""
    cliente_seguro = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    cliente_seguro.postgrest.auth(token)
    return cliente_seguro
