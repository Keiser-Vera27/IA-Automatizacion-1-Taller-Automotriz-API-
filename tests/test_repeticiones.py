"""
Mensajes repetidos en el chat: 1.ª pasa, 2.ª pide confirmación, 3.ª se bloquea.
Caso real: un doble toque en "Enviar" sumó dos veces 3 cuerpos de aceleración.
"""
import pytest
from fastapi.testclient import TestClient

import main
from backend.api import mensajes as api_mensajes
from backend.servicios import repeticiones
from backend.servicios.repeticiones import BLOQUEAR, CONFIRMAR, PASA, VENTANA_SEGUNDOS, revisar_envio

TEXTO = "Ingresa 3 cuerpos de aceleración a inventario código cac003 para chev spark"


@pytest.fixture(autouse=True)
def limpio():
    repeticiones._envios.clear()
    yield
    repeticiones._envios.clear()


def test_primera_pasa_segunda_pregunta_tercera_bloquea():
    assert revisar_envio("t1", TEXTO, ahora=1000)[0] == PASA
    assert revisar_envio("t1", TEXTO, ahora=1001)[0] == CONFIRMAR        # doble toque
    assert revisar_envio("t1", TEXTO, confirmado=True, ahora=1005)[0] == PASA
    decision, minutos = revisar_envio("t1", TEXTO, confirmado=True, ahora=1010)
    assert decision == BLOQUEAR and minutos >= 1


def test_mayusculas_y_espacios_cuentan_como_el_mismo_mensaje():
    revisar_envio("t1", TEXTO, ahora=1000)
    assert revisar_envio("t1", "  " + TEXTO.upper().replace(" ", "   ") + " ", ahora=1001)[0] == CONFIRMAR


def test_otro_taller_u_otro_texto_no_se_afectan():
    revisar_envio("t1", TEXTO, ahora=1000)
    assert revisar_envio("t2", TEXTO, ahora=1001)[0] == PASA
    assert revisar_envio("t1", TEXTO + " y 2 filtros", ahora=1001)[0] == PASA


def test_pasada_la_ventana_vuelve_a_pasar():
    revisar_envio("t1", TEXTO, ahora=1000)
    revisar_envio("t1", TEXTO, confirmado=True, ahora=1001)
    assert revisar_envio("t1", TEXTO, ahora=1000 + VENTANA_SEGUNDOS + 1)[0] == PASA


def test_la_ruta_pide_confirmar_y_luego_bloquea(monkeypatch):
    llamadas = []
    monkeypatch.setattr(api_mensajes, "obtener_cliente_seguro", lambda request: (object(), "t1"))

    async def accion(*a):
        llamadas.append(1)
        return "ordenes_dia", "", ""
    monkeypatch.setattr(api_mensajes, "_detectar_accion", accion)
    monkeypatch.setattr(api_mensajes, "_ordenes_del_dia", lambda *a: {"status": "ordenes_dia"})
    cliente = TestClient(main.app)
    enviar = lambda **extra: cliente.post("/procesar-mensaje", json={"texto": TEXTO, **extra},
                                          headers={"Authorization": "Bearer x"})

    assert enviar().json()["status"] == "ordenes_dia"
    assert enviar().json()["status"] == "confirmar_repetido"
    assert len(llamadas) == 1                                  # la 2.ª no gastó IA ni guardó nada
    assert enviar(confirmar_repetido=True).json()["status"] == "ordenes_dia"
    assert enviar(confirmar_repetido=True).status_code == 429
