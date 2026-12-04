"""
Aceptación de los Términos y condiciones y de la Política de privacidad.

Cada usuario del taller debe aceptar la versión vigente de ambos documentos
(backend/core/legal.py) antes de usar la app. Cada aceptación queda registrada
con quién, cuándo, qué versión, el texto exacto de la casilla, desde qué IP y
navegador, y por qué medio (art. 8 LOPDP: el consentimiento debe poder probarse).
"""

import logging

from fastapi import HTTPException

from backend.core.legal import ENLACES_LEGALES, MEDIO_PANTALLA_INGRESO, TEXTOS_CASILLAS, VERSIONES_LEGALES
from backend.repositorios import aceptaciones as repo_aceptaciones

log = logging.getLogger(__name__)

# Usuarios que ya aceptaron las versiones vigentes (evita consultar la base en
# cada petición). Se vacía solo al reiniciar el servidor, y como la clave incluye
# las versiones, subir una versión obliga a aceptar de nuevo.
_al_dia: set[tuple] = set()


def _clave(usuario_id: str) -> tuple:
    return (usuario_id, *sorted(VERSIONES_LEGALES.items()))


def pendientes(usuario_id: str) -> list[str]:
    """Documentos cuya versión vigente el usuario todavía no aceptó."""
    aceptadas = {(f.get("documento"), f.get("version")) for f in repo_aceptaciones.del_usuario(usuario_id)}
    return [doc for doc, version in VERSIONES_LEGALES.items() if (doc, version) not in aceptadas]


def esta_al_dia(usuario_id: str) -> bool:
    """True si el usuario aceptó las versiones vigentes. Si la tabla no existe o la
    base falla, deja pasar (no bloquea el trabajo del taller por un error nuestro)."""
    if _clave(usuario_id) in _al_dia:
        return True
    try:
        al_dia = not pendientes(usuario_id)
    except Exception as e:
        log.warning("No se pudo revisar la aceptación legal de %s: %s", usuario_id, e)
        return True
    if al_dia:
        _al_dia.add(_clave(usuario_id))
    return al_dia


def estado(usuario_id: str) -> dict:
    """Lo que la pantalla de aceptación necesita mostrar."""
    try:
        faltan = pendientes(usuario_id)
    except Exception as e:
        log.warning("No se pudo leer el registro de aceptaciones: %s", e)
        faltan = []          # sin la tabla no se muestra la pantalla
    return {
        "pendientes": faltan,
        "documentos": [
            {"documento": doc, "version": VERSIONES_LEGALES[doc], "texto": TEXTOS_CASILLAS[doc],
             "enlace": ENLACES_LEGALES[doc]}
            for doc in VERSIONES_LEGALES
        ],
    }


def aceptar(usuario, taller_id, aceptados: dict, ip: str | None, navegador: str | None) -> dict:
    """Registra la aceptación de los documentos marcados.
    aceptados: {"terminos": "2026-12-04", "privacidad": "2026-12-04"} (documento -> versión vista).
    Exige las dos casillas y que la versión vista sea la vigente."""
    faltan = [doc for doc in VERSIONES_LEGALES if doc not in aceptados]
    if faltan:
        raise HTTPException(status_code=422, detail="Debes marcar las dos casillas para continuar.")
    desactualizados = [doc for doc, version in aceptados.items()
                       if doc in VERSIONES_LEGALES and version != VERSIONES_LEGALES[doc]]
    if desactualizados:
        raise HTTPException(status_code=409, detail="Los documentos cambiaron mientras los leías. Recarga la página.")

    filas = [{
        "usuario_id": str(usuario.id),
        "email": usuario.email,
        "taller_id": taller_id,
        "documento": doc,
        "version": VERSIONES_LEGALES[doc],
        "texto_aceptado": TEXTOS_CASILLAS[doc],
        "medio": MEDIO_PANTALLA_INGRESO,
        "ip": (ip or "")[:64] or None,
        "user_agent": (navegador or "")[:400] or None,
    } for doc in VERSIONES_LEGALES]
    repo_aceptaciones.registrar(filas)
    _al_dia.add(_clave(str(usuario.id)))
    return {"status": "success", "aceptados": list(VERSIONES_LEGALES)}
