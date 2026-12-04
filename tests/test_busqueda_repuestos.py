"""
Búsqueda tolerante de repuestos y aplicación del vehículo en el ingreso a
inventario. Caso real: "Ingresa 3 cuerpos de aceleración ... código cac003 para
chev spark" se guardó con aplicación 'General' y luego "¿cuántos cuerpos de
aceleración de spark disponemos?" no encontró nada.
"""
import pytest

from backend.core.busqueda_repuestos import es_aplicacion_vacia, ordenar_por_parecido
from backend.repositorios import inventario as repo_inventario
from backend.servicios import registros

INVENTARIO = [
    {"codigo": "cac003", "nombre": "cuerpo de aceleración", "marca": "stark", "aplicacion": "Chevrolet Spark"},
    {"codigo": "bmb01", "nombre": "bomba de gasolina", "marca": "bosch", "aplicacion": "Chevrolet Aveo"},
    {"codigo": "bb02", "nombre": "bombillo h4", "marca": "philips", "aplicacion": "General"},
]


@pytest.mark.parametrize("pregunta, codigos, sin_coincidencia", [
    ("Cuántos cuerpos de aceleración de spark disponemos", ["cac003"], []),   # plural y tilde
    ("cuerpo aceleracion chev spark", ["cac003"], []),                         # sin tilde y abreviatura
    ("CAC003", ["cac003"], []),                                                # código exacto
    ("bomba", ["bmb01"], []),                                                  # no confunde con "bombillo"
    ("cuerpo de aceleracion sail", ["cac003"], ["sail"]),                      # parcial: avisa lo que falta
    ("filtro de aire", [], ["filtro", "aire"]),
])
def test_busqueda_tolerante(pregunta, codigos, sin_coincidencia):
    r = ordenar_por_parecido(INVENTARIO, pregunta)
    assert [x["codigo"] for x in r["resultados"]] == codigos
    assert r["palabras_sin_coincidencia"] == sin_coincidencia


@pytest.mark.parametrize("valor, vacia", [("General", True), ("", True), (None, True), ("N/A", True),
                                          ("Chevrolet Spark", False)])
def test_aplicacion_vacia(valor, vacia):
    assert es_aplicacion_vacia(valor) is vacia


class _Ctx:
    taller_id, tiempo_actual, id_msj = "t1", "2026-12-04 15:40:00", 331


def test_repuesto_existente_en_general_recibe_la_aplicacion(monkeypatch):
    cambios = {}
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo",
                        lambda t, c: [{"id": 97, "cantidad": 3, "aplicacion": "General"}])
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: cambios.update(c))
    registros.aplicar_ingreso_inventario({"codigo": "cac003", "cantidad": 2, "costo": 103, "precio_venta": 150,
                                          "proveedor": "cialbra", "aplicacion": "Chevrolet Spark"}, _Ctx())
    assert cambios["cantidad"] == 5 and cambios["aplicacion"] == "Chevrolet Spark"


def test_aplicacion_ya_cargada_no_se_pisa(monkeypatch):
    cambios = {}
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo",
                        lambda t, c: [{"id": 97, "cantidad": 3, "aplicacion": "Chevrolet Spark"}])
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: cambios.update(c))
    registros.aplicar_ingreso_inventario({"codigo": "cac003", "cantidad": 1, "aplicacion": "General"}, _Ctx())
    assert "aplicacion" not in cambios


def test_ingreso_sin_precios_no_borra_los_precios_existentes(monkeypatch):
    """'Llegaron 2 cac003 más' sin precios: antes dejaba costo y precio de venta en 0."""
    cambios = {}
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo",
                        lambda t, c: [{"id": 97, "cantidad": 3, "aplicacion": "Chevrolet Spark"}])
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: cambios.update(c))
    registros.aplicar_ingreso_inventario({"codigo": "cac003", "cantidad": 2, "costo": 0.0,
                                          "precio_venta": 0.0, "proveedor": "General"}, _Ctx())
    assert cambios["cantidad"] == 5
    assert "costo" not in cambios and "precio_venta" not in cambios and "proveedor" not in cambios


def test_ingreso_con_cantidad_negativa_no_resta_stock(monkeypatch):
    cambios = {}
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo",
                        lambda t, c: [{"id": 97, "cantidad": 3, "aplicacion": "Chevrolet Spark"}])
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: cambios.update(c))
    registros.aplicar_ingreso_inventario({"codigo": "cac003", "cantidad": -3}, _Ctx())
    assert cambios["cantidad"] == 3
