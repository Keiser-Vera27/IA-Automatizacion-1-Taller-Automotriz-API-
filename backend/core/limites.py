"""
Límites de frecuencia en memoria (ventana deslizante).

Frenan la fuerza bruta (adivinar contraseñas o códigos) y el abuso de rutas
caras (cada mensaje a Geor IA cuesta una llamada a la IA). Viven en la memoria
del servidor: Render corre una sola instancia, y un reinicio solo vacía los
contadores, lo cual es aceptable para este propósito.
"""

import time
from collections import deque

from fastapi import HTTPException, Request

_MAXIMO_CLAVES = 20000
_registros: dict[str, deque] = {}


def _podar(clave: str, ventana: float, ahora: float) -> deque:
    cola = _registros.setdefault(clave, deque())
    while cola and ahora - cola[0] >= ventana:
        cola.popleft()
    return cola


def _controlar_memoria() -> None:
    if len(_registros) > _MAXIMO_CLAVES:
        for clave in [c for c, cola in _registros.items() if not cola][: len(_registros) // 2]:
            del _registros[clave]
        if len(_registros) > _MAXIMO_CLAVES:      # todas activas: se descarta la mitad más vieja
            for clave in sorted(_registros, key=lambda c: _registros[c][-1] if _registros[c] else 0)[: len(_registros) // 2]:
                del _registros[clave]


def excedido(clave: str, maximo: int, ventana: float, ahora: float | None = None) -> int:
    """Segundos que faltan para poder reintentar (0 si todavía no llegó al máximo).
    No cuenta nada: solo consulta."""
    ahora = time.time() if ahora is None else ahora
    cola = _podar(clave, ventana, ahora)
    return int(ventana - (ahora - cola[0])) + 1 if len(cola) >= maximo else 0


def anotar(clave: str, ahora: float | None = None) -> None:
    _registros.setdefault(clave, deque()).append(time.time() if ahora is None else ahora)
    _controlar_memoria()


def limpiar(clave: str) -> None:
    _registros.pop(clave, None)


def exigir(clave: str, maximo: int, ventana: float, mensaje: str) -> None:
    """Cuenta un uso y responde 429 si se pasó del máximo en la ventana."""
    espera = excedido(clave, maximo, ventana)
    if espera:
        minutos = max(1, round(espera / 60))
        raise HTTPException(status_code=429, detail=f"{mensaje} Intenta de nuevo en {minutos} min.",
                            headers={"Retry-After": str(espera)})
    anotar(clave)


def ip_de(request: Request) -> str:
    """IP real del cliente (Render pone la original al inicio de X-Forwarded-For)."""
    reenviada = request.headers.get("x-forwarded-for", "")
    return reenviada.split(",")[0].strip() or (request.client.host if request.client else "desconocida")
