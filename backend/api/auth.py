"""
Rutas de inicio de sesión.
"""

from fastapi import APIRouter

from backend.repositorios import usuarios as repo_usuarios
from backend.modelos.auth import LoginRequest

router = APIRouter()

@router.post("/login")
def login(credenciales: LoginRequest):
    try:
        token = repo_usuarios.iniciar_sesion(credenciales.email, credenciales.password)
        return {"status": "success", "mensaje": "Inicio de sesión exitoso", "token": token}
    except Exception:
        return {"status": "error", "mensaje": "Credenciales inválidas o error de red."}
