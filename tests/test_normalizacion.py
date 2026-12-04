"""
Limpieza de datos escritos a mano o por la IA (funciones puras, sin base de datos).
"""
import pytest

from backend.core.normalizacion import (
    normalizar_kilometraje,
    normalizar_metodo_pago,
    normalizar_nombre_tecnico,
    normalizar_placa,
    normalizar_telefono_ec,
    validar_identificacion_ec,
)


@pytest.mark.parametrize("entrada, esperado", [
    ("abc-1234", "ABC1234"),
    (" gsc 8797 ", "GSC8797"),
    ("", ""),
])
def test_placa_queda_en_un_formato_unico(entrada, esperado):
    assert normalizar_placa(entrada) == esperado


def test_nombre_de_tecnico_ignora_espacios_y_mayusculas():
    # Antes un espacio extra hacía que la comisión saliera en $0
    assert normalizar_nombre_tecnico("  Jordy   PEREZ ") == normalizar_nombre_tecnico("jordy perez")


@pytest.mark.parametrize("entrada, esperado", [
    ("+593 99 123 4567", ("0991234567", True)),
    ("0991234567", ("0991234567", True)),
    ("022345678", ("022345678", True)),       # convencional de Quito
    ("12345", ("12345", False)),
    (None, ("", False)),
])
def test_telefono_ecuatoriano(entrada, esperado):
    assert normalizar_telefono_ec(entrada) == esperado


@pytest.mark.parametrize("entrada, error", [
    ("1710034065", ""),                       # cédula válida
    ("1710034060", "cédula no válida (revisa los dígitos)"),
    ("9910034065", "cédula no válida"),       # provincia 99 no existe
    ("1790012345001", ""),                    # RUC (13 dígitos)
    ("12345", "debe tener 10 dígitos (cédula) o 13 (RUC)"),
    ("AB123456", ""),                         # pasaporte
    ("", "falta"),
])
def test_cedula_ruc_y_pasaporte(entrada, error):
    assert validar_identificacion_ec(entrada)[1] == error


@pytest.mark.parametrize("entrada, esperado", [
    ("85.400 km", 85400),
    ("85,400", 85400),
    ("0", None),
    ("sin dato", None),
    ("3000000", None),                         # fuera de rango
])
def test_kilometraje(entrada, esperado):
    assert normalizar_kilometraje(entrada) == esperado


@pytest.mark.parametrize("metodo, banco, esperado", [
    ("efectivo", "", ("Efectivo", "")),
    ("Transf.", "Banco del Pichincha", ("Transferencia", "Pichincha")),
    ("deuna", "", ("Transferencia", "Pichincha")),      # DeUna deposita en Pichincha
    ("tarjeta de crédito", "", ("Tarjeta", "")),
    ("", "Produbanco", ("Transferencia", "Produbanco")),  # banco sin método: transferencia
    ("trueque", "", ("Otro", "")),
    (None, None, ("Sin especificar", "")),
    ("transferencia", "banco de la gente", ("Transferencia", "La Gente")),
])
def test_metodo_de_pago_para_cuadrar_caja(metodo, banco, esperado):
    assert normalizar_metodo_pago(metodo, banco) == esperado
