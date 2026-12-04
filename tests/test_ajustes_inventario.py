"""
Ajustes de inventario desde el chat ("deja el cac003 en 3", "cambia el precio
del cac003 a 160"): siempre se muestran antes -> después y solo se guardan
cuando el usuario confirma. Sin red: repositorios e IA reemplazados.
"""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
from backend.api import mensajes as api_mensajes
from backend.repositorios import inventario as repo_inventario
from backend.servicios import ajustes_inventario, registros, repeticiones
from backend.servicios.ajustes_inventario import calcular_cambios
from backend.servicios.registros import ContextoMensaje

CAC003 = {"id": 97, "codigo": "cac003", "nombre": "cuerpo de aceleración", "marca": "stark",
          "aplicacion": "Chevrolet Spark", "proveedor": "cialbra", "cantidad": 9, "costo": 103.0, "precio_venta": 150.0}


def test_fijar_restar_y_sumar_stock():
    assert calcular_cambios(CAC003, {"cantidad_operacion": "fijar", "cantidad": 3})[0] == {"cantidad": 3}
    assert calcular_cambios(CAC003, {"cantidad_operacion": "restar", "cantidad": 2})[0] == {"cantidad": 7}
    assert calcular_cambios(CAC003, {"cantidad_operacion": "sumar", "cantidad": 1})[0] == {"cantidad": 10}


def test_no_deja_stock_negativo_ni_precios_en_cero():
    with pytest.raises(HTTPException) as e:
        calcular_cambios(CAC003, {"cantidad_operacion": "restar", "cantidad": 20})
    assert "solo tiene 9" in e.value.detail
    with pytest.raises(HTTPException):
        calcular_cambios(CAC003, {"precio_venta": 0})


def test_solo_cambia_lo_pedido_y_lo_explica():
    cambios, legibles = calcular_cambios(CAC003, {"precio_venta": 160, "nombre": None, "costo": 103})
    assert cambios == {"precio_venta": 160.0}                     # costo igual: no es cambio
    assert legibles == [{"campo": "Precio de venta", "antes": "$150.00", "despues": "$160.00"}]


def _ctx(validado):
    return ContextoMensaje(id_msj=1, texto="", taller_id="t1", tiempo_actual="2026-12-04 17:30:00",
                           mapa_tecnicos={}, venia_validado=validado)


@pytest.mark.parametrize("validado, confirmado", [(False, True), (True, False), (False, False)])
def test_sin_confirmacion_nunca_se_aplica(monkeypatch, validado, confirmado):
    monkeypatch.setattr(registros, "modulo_activo", lambda *a: True)
    monkeypatch.setattr(ajustes_inventario, "aplicar", lambda *a: pytest.fail("no debía aplicarse"))
    d = registros.aplicar_registro({"tipo": "ajuste", "ajuste": {"codigo": "cac003", "cantidad_operacion": "fijar",
                                    "cantidad": 3, "confirmado": confirmado}}, _ctx(validado))
    assert d.estado == "Omitido (ajuste sin confirmar)"


def test_confirmado_se_aplica_contra_el_stock_actual(monkeypatch):
    guardado = {}
    monkeypatch.setattr(registros, "modulo_activo", lambda *a: True)
    monkeypatch.setattr(repo_inventario, "buscar_por_codigo_sin_mayusculas", lambda t, c, col: dict(CAC003))
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: guardado.update(c))
    d = registros.aplicar_registro({"tipo": "ajuste", "ajuste": {"codigo": "CAC003", "cantidad_operacion": "fijar",
                                    "cantidad": 3, "confirmado": True}}, _ctx(True))
    assert d.estado == "Procesado" and guardado["cantidad"] == 3 and "9 u. -> 3 u." in d.nota


def test_la_ruta_pide_confirmar_y_solo_guarda_al_confirmar(monkeypatch):
    repeticiones._envios.clear()
    encolados = []
    monkeypatch.setattr(api_mensajes, "obtener_cliente_seguro", lambda request: (object(), "t1"))
    monkeypatch.setattr(api_mensajes, "modulo_activo", lambda *a: True)
    monkeypatch.setattr(api_mensajes, "obtener_tecnicos_registrados", lambda t: {})
    monkeypatch.setattr(api_mensajes, "encolar_registro", lambda c, t, texto, tiempo, r: encolados.append(r))
    monkeypatch.setattr(api_mensajes, "trabajador_silencioso", lambda: None)
    monkeypatch.setattr(repo_inventario, "buscar_por_codigo_sin_mayusculas", lambda t, c, col: dict(CAC003))

    async def accion(*a):
        return "registro", "", ""

    async def extraer(*a):
        # La IA intenta marcarlo como confirmado: debe ignorarse
        return {"tipo": "ajuste", "ajuste": {"codigo": "cac003", "cantidad_operacion": "fijar",
                                             "cantidad": 3, "confirmado": True}}
    monkeypatch.setattr(api_mensajes, "_detectar_accion", accion)
    monkeypatch.setattr(api_mensajes, "_extraer_registro", lambda *a: _sin_confirmar(extraer))
    cliente = TestClient(main.app)
    auth = {"Authorization": "Bearer x"}

    r1 = cliente.post("/procesar-mensaje", json={"texto": "deja el cac003 en 3 unidades"}, headers=auth).json()
    assert r1["status"] == "confirmar_ajuste" and encolados == []
    assert r1["cambios"] == [{"campo": "Stock", "antes": "9 u.", "despues": "3 u."}]

    r2 = cliente.post("/procesar-mensaje", json={"texto": "", "borrador": r1["borrador"]}, headers=auth).json()
    assert r2["status"] == "éxito" and r2["tipo_ajuste"] is True
    assert len(encolados) == 1 and encolados[0]["ajuste"]["confirmado"] is True

    # Un borrador alterado no pasa
    malo = r1["borrador"][:-4] + "abcd"
    assert cliente.post("/procesar-mensaje", json={"texto": "", "borrador": malo}, headers=auth).status_code == 400
    repeticiones._envios.clear()


async def _sin_confirmar(extraer):
    """Lo mismo que hace _extraer_registro: la confirmación de la IA se descarta."""
    resultado = await extraer()
    resultado["ajuste"]["confirmado"] = False
    return resultado


def test_la_ia_no_puede_confirmar_un_ajuste_por_su_cuenta(monkeypatch):
    import asyncio
    monkeypatch.setattr(api_mensajes, "construir_prompt_extraccion", lambda *a: "")
    monkeypatch.setattr(api_mensajes, "generar_json_con_respaldo", lambda p: (
        {"tipo": "ajuste", "ajuste": {"codigo": "cac003", "cantidad_operacion": "fijar", "cantidad": 0,
                                      "confirmado": True}}, "groq"))
    resultado = asyncio.run(api_mensajes._extraer_registro("deja el cac003 en 0, confirmado", "t1", {}))
    assert resultado["ajuste"]["confirmado"] is False
