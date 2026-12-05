"""
Rutas de inicio de sesión.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.core import limites
from backend.modelos.auth import LoginRequest
from backend.repositorios import usuarios as repo_usuarios

router = APIRouter()

# Fuerza bruta: intentos FALLIDOS permitidos en 15 minutos
VENTANA_LOGIN = 15 * 60
FALLOS_POR_CORREO = 5      # contra una cuenta concreta
FALLOS_POR_IP = 20         # desde una misma conexión, probando varias cuentas


@router.post("/login")
def login(credenciales: LoginRequest, request: Request):
    clave_correo = f"login:correo:{credenciales.email.strip().lower()}"
    clave_ip = f"login:ip:{limites.ip_de(request)}"
    espera = max(limites.excedido(clave_correo, FALLOS_POR_CORREO, VENTANA_LOGIN),
                 limites.excedido(clave_ip, FALLOS_POR_IP, VENTANA_LOGIN))
    if espera:
        minutos = max(1, round(espera / 60))
        # Mismo formato que un login fallido, para que la pantalla lo muestre igual
        return JSONResponse(status_code=429, headers={"Retry-After": str(espera)}, content={
            "status": "error",
            "mensaje": f"Demasiados intentos fallidos. Por seguridad, espera {minutos} min antes de volver a intentar.",
        })
    try:
        token = repo_usuarios.iniciar_sesion(credenciales.email, credenciales.password)
    except Exception:
        limites.anotar(clave_correo)
        limites.anotar(clave_ip)
        return {"status": "error", "mensaje": "Credenciales inválidas o error de red."}
    limites.limpiar(clave_correo)       # entrar bien reinicia el contador de esa cuenta
    return {"status": "success", "mensaje": "Inicio de sesión exitoso", "token": token}
