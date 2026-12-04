"""
Esquema de entrada de la aceptación de documentos legales.
"""

from pydantic import BaseModel


class Aceptacion(BaseModel):
    # Documento -> versión que la persona vio al marcar su casilla
    aceptados: dict[str, str]
