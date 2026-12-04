"""
Comportamiento del respaldo de IA: Groq primero, DeepSeek si Groq falla.
Se usan clientes falsos, así que no se llama a ningún servicio real.
"""
from types import SimpleNamespace

import pytest

from backend.ia import proveedores


class ClienteFalso:
    """Imita al cliente compatible con OpenAI: responde un texto fijo o falla."""

    def __init__(self, contenido=None, error=None):
        self.llamadas = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._crear))
        self._contenido, self._error = contenido, error

    def _crear(self, **_):
        self.llamadas += 1
        if self._error:
            raise self._error
        mensaje = SimpleNamespace(content=self._contenido, tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje)])


@pytest.fixture
def con_clientes(monkeypatch):
    def configurar(groq, deepseek):
        monkeypatch.setattr(proveedores, "groq_client", groq)
        monkeypatch.setattr(proveedores, "deepseek_client", deepseek)
    return configurar


def test_usa_groq_si_responde(con_clientes):
    groq, deepseek = ClienteFalso('{"ok": 1}'), ClienteFalso('{"ok": 2}')
    con_clientes(groq, deepseek)
    assert proveedores.generar_json_con_respaldo("x") == ({"ok": 1}, "groq")
    assert deepseek.llamadas == 0


def test_pasa_a_deepseek_si_groq_falla(con_clientes):
    con_clientes(ClienteFalso(error=RuntimeError("caído")), ClienteFalso('{"ok": 2}'))
    assert proveedores.generar_json_con_respaldo("x") == ({"ok": 2}, "deepseek")


def test_json_invalido_de_groq_tambien_activa_el_respaldo(con_clientes):
    con_clientes(ClienteFalso("esto no es json"), ClienteFalso('{"ok": 2}'))
    assert proveedores.generar_json_con_respaldo("x")[1] == "deepseek"


def test_sin_respaldo_relanza_el_error_de_groq(con_clientes):
    con_clientes(ClienteFalso(error=RuntimeError("cuota agotada")), None)
    with pytest.raises(RuntimeError, match="cuota agotada"):
        proveedores.generar_json_con_respaldo("x")


def test_redactar_usa_el_mismo_respaldo(con_clientes):
    con_clientes(ClienteFalso(error=TimeoutError()), ClienteFalso("Hola"))
    assert proveedores.redactar_con_respaldo([{"role": "user", "content": "x"}]) == "Hola"


def test_los_clientes_reales_tienen_limite_de_espera():
    assert proveedores.groq_client.timeout == proveedores.TIMEOUT_IA_SEG


def test_analista_avisa_si_no_hay_ia_disponible(con_clientes):
    from backend.ia.analista import responder_consulta_analitica

    con_clientes(ClienteFalso(error=RuntimeError("caído")), None)
    respuesta = responder_consulta_analitica(None, "¿cuánto vendimos?", "taller-1")
    assert respuesta.startswith("El asistente de IA no está disponible")
