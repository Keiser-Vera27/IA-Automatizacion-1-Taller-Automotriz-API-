"""
Rutas de inicio de sesión.
"""

from fastapi import APIRouter
from supabase import create_client

from backend.core.config import SUPABASE_ANON_KEY, SUPABASE_URL
from backend.modelos.auth import LoginRequest

router = APIRouter()

@router.post("/login")
def login(credenciales: LoginRequest):
    cliente_auth = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    try:
        respuesta = cliente_auth.auth.sign_in_with_password({
            "email": credenciales.email,
            "password": credenciales.password
        })
        token = respuesta.session.access_token
        return {"status": "success", "mensaje": "Inicio de sesión exitoso", "token": token}
    except Exception:
        return {"status": "error", "mensaje": "Credenciales inválidas o error de red."}
