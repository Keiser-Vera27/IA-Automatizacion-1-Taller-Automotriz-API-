"""
Esquemas de entrada del inicio de sesión.
"""

from pydantic import BaseModel

# ==============================================================================
# SISTEMA DE AUTENTICACIÓN (LOGIN)
# ==============================================================================
class LoginRequest(BaseModel):
    email: str
    password: str
