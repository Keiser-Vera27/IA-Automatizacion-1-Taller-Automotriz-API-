"""
Reglas del negocio del taller. Las consultas a Supabase se reemplazan por datos
de prueba (monkeypatch sobre los repositorios), así que estas pruebas no usan
la red. Gracias a la capa de repositorios, cada regla se prueba sola.
"""
from datetime import date, datetime, timedelta

import pytest

from backend.core.tiempo import ZONA_ECUADOR
from backend.repositorios import catalogo as repo_catalogo
from backend.repositorios import inventario as repo_inventario
from backend.repositorios import reparaciones as repo_reparaciones
from backend.repositorios import talleres as repo_talleres
from backend.servicios import caja, garantias, materiales, ordenes, registros

HOY = datetime.now(ZONA_ECUADOR).date()


# ==============================================================================
# GARANTÍAS
# ==============================================================================
@pytest.fixture
def taller_con_garantia(monkeypatch):
    """Taller con garantía por defecto de 30 días / 1000 km y dos servicios en el catálogo."""
    monkeypatch.setattr(repo_talleres, "garantia_por_defecto",
                        lambda t: [{"garantia_dias_defecto": 30, "garantia_km_defecto": 1000}])
    monkeypatch.setattr(repo_catalogo, "todos", lambda t: [
        {"nombre_servicio": "Cambio de aceite", "garantia_dias": 15, "garantia_km": 500},
        {"nombre_servicio": "Frenos", "garantia_dias": 90, "garantia_km": 5000},
    ])


def test_garantia_general_del_taller(taller_con_garantia):
    g = garantias.calcular_garantia("t1", "Revisión general", "50000")
    assert g["garantia_dias"] == 30
    assert g["garantia_vence"] == (HOY + timedelta(days=30)).isoformat()
    assert g["garantia_km_limite"] == 51000
    assert g["garantia_servicio"] == "Garantía general del taller"


def test_si_hay_varios_servicios_gana_la_garantia_mas_amplia(taller_con_garantia):
    g = garantias.calcular_garantia("t1", "Cambio de aceite y frenos", "10000")
    assert (g["garantia_dias"], g["garantia_km"]) == (90, 5000)


def test_lo_que_dice_el_mensaje_de_cierre_manda(taller_con_garantia):
    g = garantias.calcular_garantia("t1", "Frenos", "10000", dias_mensaje="60", km_mensaje=None)
    assert g["garantia_dias"] == 60 and g["garantia_servicio"] == "Indicada al cerrar el trabajo"


def test_cero_dias_es_sin_garantia(taller_con_garantia):
    g = garantias.calcular_garantia("t1", "Frenos", "10000", dias_mensaje=0)
    assert g["garantia_dias"] == 0 and g["garantia_vence"] is None


def test_garantia_vencida_por_kilometraje():
    orden = {"id": 7, "garantia_vence": (HOY + timedelta(days=10)).isoformat(), "garantia_km_limite": 51000}
    estado = garantias._evaluar_garantia(orden, km_actual=52000)
    assert estado["vigente"] is False and estado["motivo_vencida"] == "por kilometraje"


def test_garantia_vencida_hace_mucho_ya_no_se_avisa():
    orden = {"garantia_vence": (HOY - timedelta(days=61)).isoformat()}
    assert garantias._evaluar_garantia(orden, None) is None


# ==============================================================================
# ÓRDENES DE TRABAJO
# ==============================================================================
@pytest.mark.parametrize("texto, esperado", [
    ("Ya terminamos el cambio de aceite", True),
    ("Se cobró 25 dólares", True),
    ("El cliente pagó y se llevó el carro", True),
    ("Ingresa el Spark por ruido en la suspensión", False),
])
def test_senal_de_cierre(texto, esperado):
    assert ordenes.hay_senal_cierre(texto) is esperado


def test_unir_trabajos_no_repite_aunque_cambien_tildes_o_mayusculas():
    existentes = [{"descripcion": "Alineación", "precio": 20}]
    nuevos = [{"descripcion": "alineacion", "precio": 20}, {"descripcion": "Balanceo", "precio": 15}]
    lista = ordenes.unir_trabajos(existentes, nuevos)
    assert ordenes.texto_trabajos(lista) == "Alineación | Balanceo"
    assert ordenes.total_trabajos(lista) == 35.0


@pytest.fixture
def sin_historial(monkeypatch):
    """Vehículo sin órdenes previas, catálogo vacío, sin materiales ni garantías."""
    monkeypatch.setattr(repo_reparaciones, "ultima_de_placa", lambda t, p: [])
    monkeypatch.setattr(repo_catalogo, "con_precio", lambda t: [])
    monkeypatch.setattr(ordenes, "materiales_segun_modulos", lambda *a, **k: {"items": [], "avisos": []})
    monkeypatch.setattr(ordenes, "buscar_garantia", lambda *a: None)


TECNICOS = {"jordy perez": "Jordy Perez"}


def test_ingreso_solo_exige_lo_minimo(sin_historial):
    d = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan Perez", "motivo": "Ruido", "etapa": "ingreso"}
    _, faltantes, contexto = ordenes.validar_orden_trabajo(d, "t1", TECNICOS, "Ingresa el Spark")
    assert faltantes == []
    assert contexto["es_cierre"] is False
    # Lo que se pedirá al cerrar
    assert set(contexto["pendientes_cierre"]) == {"Kilometraje actual", "Cédula o RUC del cliente",
                                                  "Número de celular", "Técnico asignado"}


def test_ingreso_pide_nombre_y_apellido(sin_historial):
    d = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan", "motivo": "Ruido", "etapa": "ingreso"}
    _, faltantes, _ = ordenes.validar_orden_trabajo(d, "t1", TECNICOS, "")
    assert [f["campo"] for f in faltantes] == ["cliente"]


def test_cierre_sin_senal_en_el_texto_no_cierra(sin_historial):
    """Doble candado: la IA dice 'cierre' pero el texto no lo confirma."""
    d = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan Perez", "motivo": "Ruido",
         "etapa": "cierre", "cobro": 30}
    orden, _, contexto = ordenes.validar_orden_trabajo(d, "t1", TECNICOS, "Cambio de aceite al Spark")
    assert contexto["es_cierre"] is False and contexto["cierre_descartado"] is True
    assert orden["cobro"] == 0.0          # un ingreso nunca registra cobro


def test_cierre_exige_todos_los_datos_y_el_metodo_de_pago(sin_historial):
    d = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan Perez", "motivo": "Ruido",
         "etapa": "cierre", "cobro": 30, "trabajos_nuevos": [{"descripcion": "Cambio de aceite", "precio": 30}],
         "oficial": "jordy perez", "telefono": "0991234567", "cedula": "1710034065", "kilometraje": "50000"}
    orden, faltantes, contexto = ordenes.validar_orden_trabajo(d, "t1", TECNICOS, "Terminado y cobrado")
    assert contexto["es_cierre"] is True
    assert [f["campo"] for f in faltantes] == ["metodo_pago"]
    assert orden["oficial"] == "Jordy Perez"      # se guarda el nombre oficial del técnico


def test_cierre_completo_no_pide_nada(sin_historial):
    d = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan Perez", "motivo": "Ruido",
         "etapa": "cierre", "cobro": 30, "trabajos_nuevos": [{"descripcion": "Cambio de aceite", "precio": 30}],
         "oficial": "Jordy Perez", "telefono": "+593 99 123 4567", "cedula": "1710034065",
         "kilometraje": "50.000", "metodo_pago": "efectivo"}
    orden, faltantes, contexto = ordenes.validar_orden_trabajo(d, "t1", TECNICOS, "Listo, pagó en efectivo")
    assert faltantes == [] and contexto["total"] == 30.0
    assert orden["telefono"] == "0991234567" and orden["kilometraje"] == "50000"


CIERRE_SIN_CEDULA = {"vehiculo": "ABC1234", "modelo": "Spark", "cliente": "Juan Perez", "motivo": "Ruido",
                     "etapa": "cierre", "cobro": 30, "trabajos_nuevos": [{"descripcion": "Cambio de aceite", "precio": 30}],
                     "oficial": "Jordy Perez", "telefono": "0991234567", "kilometraje": "50000", "metodo_pago": "efectivo"}


def test_cliente_no_quiso_dar_cedula_permite_cerrar(sin_historial):
    """Casilla 'Cliente no quiso dar cédula': llega 0000000000 y la orden se cierra."""
    orden, faltantes, _ = ordenes.validar_orden_trabajo({**CIERRE_SIN_CEDULA, "cedula": "0000000000"},
                                                        "t1", TECNICOS, "Listo, pagó en efectivo")
    assert faltantes == [] and orden["cedula"] == "0000000000"


def test_sin_cedula_de_una_visita_anterior_se_vuelve_a_pedir(sin_historial, monkeypatch):
    """La marca heredada de una orden YA cerrada no cuenta: en la nueva visita se pide otra vez."""
    monkeypatch.setattr(repo_reparaciones, "ultima_de_placa",
                        lambda t, p: [{"estado": "Terminado", "cedula": "0000000000", "cliente": "Juan Perez"}])
    _, faltantes, _ = ordenes.validar_orden_trabajo(dict(CIERRE_SIN_CEDULA), "t1", TECNICOS, "Listo, pagó en efectivo")
    assert [(f["campo"], f["problema"]) for f in faltantes] == [("cedula", "falta")]


def test_sin_cedula_de_la_misma_orden_abierta_se_respeta(sin_historial, monkeypatch):
    """Si se marcó en esta misma orden (sigue abierta, p. ej. reabierta), no se vuelve a pedir."""
    monkeypatch.setattr(repo_reparaciones, "ultima_de_placa",
                        lambda t, p: [{"estado": "Pendiente", "cedula": "0000000000", "cliente": "Juan Perez"}])
    _, faltantes, _ = ordenes.validar_orden_trabajo(dict(CIERRE_SIN_CEDULA), "t1", TECNICOS, "Listo, pagó en efectivo")
    assert faltantes == []


def test_ruc_de_sociedad_permite_cerrar(sin_historial):
    orden, faltantes, _ = ordenes.validar_orden_trabajo({**CIERRE_SIN_CEDULA, "cedula": "0995696136001"},
                                                        "t1", TECNICOS, "Listo, pagó en efectivo")
    assert faltantes == [] and orden["cedula"] == "0995696136001"


# ==============================================================================
# CUADRE DE CAJA Y COMISIONES
# ==============================================================================
def test_comision_solo_sobre_mano_de_obra_y_tecnicos_registrados():
    ordenes_cerradas = [
        {"vehiculo": "A1", "cobro": 100, "metodo_pago": "efectivo", "oficial": "jordy perez",
         "reparacion_detalles": [{"cantidad": 2, "precio_unitario": 10}]},       # 20 de repuestos
        {"vehiculo": "B2", "cobro": 50, "metodo_pago": "transferencia", "banco": "Pichincha", "oficial": "Desconocido"},
    ]
    alertas = []
    r = caja._resumir_ingresos(ordenes_cerradas, {"jordy perez": 10.0}, {"jordy perez": "Jordy Perez"}, alertas)
    assert r["total"] == 150 and r["repuestos"] == 20
    jordy = r["rendimiento"]["Jordy Perez"]
    assert jordy["mano_de_obra"] == 80 and jordy["comision_a_pagar"] == pytest.approx(8.0)
    assert "Desconocido" not in r["rendimiento"]
    assert any("no está registrado" in a for a in alertas)


def test_alertas_que_impiden_cuadrar_caja():
    alertas = caja._alertas_de_orden({"oficial": ""}, "A1", 0, "Transferencia", "", None)
    assert alertas == ["A1: transferencia de $0.00 sin banco indicado.",
                       "A1: orden cerrada con cobro $0.00.",
                       "A1: orden sin técnico asignado (no genera comisión)."]


def test_ingresos_por_metodo_en_orden_fijo_con_porcentaje():
    por_metodo = {"Tarjeta": {"ordenes": 1, "total": 25.0, "bancos": {}},
                  "Efectivo": {"ordenes": 3, "total": 75.0, "bancos": {}}}
    lista = caja._ingresos_por_metodo(por_metodo, 100.0)
    assert [(m["metodo"], m["porcentaje"]) for m in lista] == [("Efectivo", 75.0), ("Tarjeta", 25.0)]


def test_egresos_por_responsable():
    alertas = []
    r = caja._resumir_egresos([{"monto": 5, "responsable": "Ana"}, {"monto": 3, "responsable": "Ana"},
                               {"monto": 2, "responsable": "", "motivo": "agua"}], alertas)
    assert r["total"] == 10 and r["por_responsable"][0] == {"responsable": "Ana", "cantidad": 2, "total": 8.0}
    assert alertas == ["Egreso 'agua' de $2.00 sin responsable."]


# ==============================================================================
# MATERIALES POR SERVICIO
# ==============================================================================
def test_la_variante_de_modelo_mas_especifica_gana():
    filas = [
        {"inventario_id": 1, "modelo": "", "cantidad": 4},
        {"inventario_id": 1, "modelo": "Spark", "cantidad": 3},
        {"inventario_id": 1, "modelo": "Spark GT", "cantidad": 2},
    ]
    elegidas = materiales._elegir_materiales_del_kit(filas, "chevrolet spark gt")
    assert elegidas["1"]["cantidad"] == 2


def test_material_por_cilindro_supone_4_si_no_se_conoce_el_motor():
    kit = [{"servicio_id": 9, "inventario_id": 1, "modelo": "", "cantidad": 1, "por_cilindro": True}]
    inv = {"1": {"id": 1, "codigo": "BUJ", "nombre": "Bujía", "cantidad": 10, "costo": 2, "precio_venta": 5}}
    items, supuesto = materiales._materiales_de_kits([{"servicio_id": 9, "descripcion": "Afinamiento"}],
                                                     kit, {"9": False}, inv, set(), "Spark", None)
    assert supuesto is True
    assert items[0]["cantidad"] == 4 and items[0]["precio_unitario"] == 5   # se cobra aparte: precio de venta


def test_aviso_cuando_no_alcanza_el_stock():
    avisos = materiales._avisos_de_stock([{"inventario_id": 1, "cantidad": 5}],
                                         {"1": {"cantidad": 2, "nombre": "Filtro", "codigo": "F1"}})
    assert avisos == ["Solo quedan 2 de Filtro (F1); se necesitan 5."]


# ==============================================================================
# APLICAR REGISTROS DE LA COLA
# ==============================================================================
def contexto(validado=True):
    return registros.ContextoMensaje(id_msj=77, texto="mensaje", taller_id="t1",
                                     tiempo_actual="2026-11-30T15:00:00+00:00",
                                     mapa_tecnicos=TECNICOS, venia_validado=validado)


def test_sin_modulo_de_inventario_el_ingreso_de_repuestos_se_omite(monkeypatch):
    monkeypatch.setattr(registros, "modulo_activo", lambda t, m: False)
    d = registros.aplicar_registro({"tipo": "inventario", "inventario": {"codigo": "F1"}}, contexto())
    assert d.estado == "Omitido (módulo no incluido)" and d.pausa is False


def test_devolucion_de_un_repuesto_que_no_existe(monkeypatch):
    monkeypatch.setattr(registros, "modulo_activo", lambda t, m: True)
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo", lambda t, c: [])
    d = registros.aplicar_registro({"tipo": "devolucion", "devolucion": {"codigo": "X", "cantidad": 1}}, contexto())
    assert d.estado == "Error (Repuesto no encontrado)"


def test_devolucion_suma_al_stock(monkeypatch):
    cambios = {}
    monkeypatch.setattr(registros, "modulo_activo", lambda t, m: True)
    monkeypatch.setattr(repo_inventario, "existencias_por_codigo", lambda t, c: [{"id": 5, "cantidad": 3}])
    monkeypatch.setattr(repo_inventario, "actualizar", lambda i, c: cambios.update(id=i, **c))
    d = registros.aplicar_registro({"tipo": "devolucion", "devolucion": {"codigo": "F1", "cantidad": 2}}, contexto())
    assert d.estado == "Procesado" and cambios["id"] == 5 and cambios["cantidad"] == 5


def test_no_se_cierra_dos_veces_el_mismo_vehiculo_el_mismo_dia(monkeypatch):
    monkeypatch.setattr(repo_reparaciones, "ultima_de_placa", lambda t, p: [
        {"id": 1, "estado": "Terminado", "fecha_salida": "2026-11-30T10:00:00+00:00"}])
    d = registros.aplicar_registro({"tipo": "reparacion", "reparacion": {
        "vehiculo": "ABC1234", "cierra": True, "trabajos_nuevos": []}}, contexto())
    assert d.estado == "Bloqueado (Duplicado)"


def test_mensaje_sin_validar_nunca_cierra_la_orden(monkeypatch):
    """Si la IA no respondía al enviarlo, el cierre queda pendiente de confirmar."""
    guardado = {}
    monkeypatch.setattr(registros, "validar_orden_trabajo", lambda *a: ({}, [], {"es_cierre": True}))
    monkeypatch.setattr(registros, "normalizar_trabajos_nuevos", lambda d, t: [])
    monkeypatch.setattr(repo_reparaciones, "ultima_de_placa", lambda t, p: [])
    monkeypatch.setattr(repo_reparaciones, "guardar",
                        lambda op, datos, id_orden=None: guardado.update(op=op, **datos) or type("R", (), {"data": []})())
    d = registros.aplicar_registro({"tipo": "reparacion", "reparacion": {
        "vehiculo": "ABC1234", "cobro": 40, "etapa": "cierre"}}, contexto(validado=False))
    assert d.estado.startswith("Incompleto")
    assert guardado["estado"] == "Pendiente" and guardado["cobro"] == 0.0
