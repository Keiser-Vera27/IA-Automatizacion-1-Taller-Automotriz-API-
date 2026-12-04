"""
Control de mensajes repetidos en el chat de Geor IA.

Si el mismo taller envía EXACTAMENTE el mismo texto (sin contar mayúsculas ni
espacios) varias veces dentro de la ventana de tiempo:

- 1.ª vez: pasa normal.
- 2.ª vez: se detiene y se le pregunta al usuario si está seguro (doble toque
  en "Enviar", o repetir por error un ingreso de repuestos que suma stock).
  Si confirma, pasa.
- 3.ª vez en adelante: se bloquea hasta que termine la ventana (anti-spam).

Se guarda en memoria del servidor (Render corre una sola instancia). Un
reinicio del servidor vacía el registro, lo cual es aceptable: el objetivo es
cortar repeticiones seguidas, no llevar un historial.
"""

import re
import time

VENTANA_SEGUNDOS = 10 * 60          # 10 minutos
MAXIMO_CLAVES = 5000                # tope de memoria (talleres x textos distintos)

PASA, CONFIRMAR, BLOQUEAR = "pasa", "confirmar", "bloquear"

# (taller_id, texto normalizado) -> instantes de los envíos aceptados
_envios: dict[tuple, list[float]] = {}


def _normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", str(texto or "")).strip().lower()


def _limpiar(ahora: float) -> None:
    """Quita envíos fuera de la ventana; si hay demasiadas claves, las más viejas."""
    for clave in list(_envios):
        recientes = [t for t in _envios[clave] if ahora - t < VENTANA_SEGUNDOS]
        if recientes:
            _envios[clave] = recientes
        else:
            del _envios[clave]
    if len(_envios) > MAXIMO_CLAVES:
        for clave in sorted(_envios, key=lambda c: _envios[c][-1])[:len(_envios) - MAXIMO_CLAVES]:
            del _envios[clave]


def revisar_envio(taller_id, texto: str, confirmado: bool = False, ahora: float | None = None) -> tuple[str, int]:
    """Decide qué hacer con un envío. Devuelve (decisión, minutos_de_espera).
    Se llama de forma síncrona antes de cualquier 'await', así dos toques casi
    simultáneos en "Enviar" no pueden pasar los dos."""
    ahora = time.time() if ahora is None else ahora
    _limpiar(ahora)
    clave = (str(taller_id), _normalizar(texto))
    previos = _envios.get(clave, [])

    if len(previos) >= 2:
        espera = VENTANA_SEGUNDOS - (ahora - previos[0])
        return BLOQUEAR, max(1, int(espera // 60) + 1)
    if len(previos) == 1 and not confirmado:
        return CONFIRMAR, 0

    _envios.setdefault(clave, []).append(ahora)
    return PASA, 0
