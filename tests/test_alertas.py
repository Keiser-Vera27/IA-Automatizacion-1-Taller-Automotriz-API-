"""
Alertas internas de clientes ("lista negra").

Cubre: normalización de identificadores, fuerza de la coincidencia, distintivos
en listas, permisos por rol, la puerta de confirmación de Geor IA (validada en
el backend, no en el prompt) y que nada de esto llegue a vistas del cliente.
Las reglas de la base (inmutabilidad, aislamiento, correcciones) se prueban en
la migración (sql/2026-12-07_alertas_clientes.sql) contra Postgres real.
"""
import ast
import asyncio
import pathlib
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

import main
from backend.api import mensajes as api_mensajes
from backend.core.normalizacion import identificador_normalizado, identificadores_de
from backend.modelos.ordenes import SolicitudUnificada
from backend.repositorios import alertas as repo_alertas
from backend.repositorios import talleres as repo_talleres
from backend.repositorios import usuarios as repo_usuarios
from backend.servicios import alertas as servicio_alertas
from backend.servicios.acceso import UsuarioTaller
from backend.servicios.cola import verificar_borrador

RAIZ = pathlib.Path(__file__).resolve().parent.parent
JEFE = UsuarioTaller(id="u-jefe", email="jefe@taller.com", rol="jefe", taller_id="t1")
SUPERVISOR = UsuarioTaller(id="u-sup", email="sup@taller.com", rol="supervisor", taller_id="t1")


def fila_bd(alerta_id=1, tipo="placa", valor="ABC1234", nivel="advertencia", categorias=("incumplimiento_pago",), deuda=30):
    """Fila tal como la devuelve la función alertas_buscar de la base."""
    return {"alerta_id": alerta_id, "nombre_referencia": "Juan Perez", "nivel": nivel,
            "motivo_general": "Pagó menos de lo acordado", "tipo_coincidencia": tipo,
            "valor_coincidencia": valor, "incidentes": 1, "ultimo_incidente": "2026-11-20",
            "categorias": list(categorias), "monto_pendiente": deuda}


@pytest.fixture(autouse=True)
def modulo_activo(monkeypatch):
    monkeypatch.setattr(servicio_alertas, "modulo_activo", lambda t, m: True)
    monkeypatch.setattr(servicio_alertas, "exigir_modulo", lambda t, m: None)


# ------------------------------------------------------------------------------
# Normalización: el mismo cliente escrito de mil formas debe coincidir
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("tipo, entrada, esperado", [
    ("placa", "abc-1234", "ABC1234"),
    ("placa", " gsa 0123 ", "GSA0123"),
    ("placa", "S/C", None),
    ("telefono", "+593 99 123 4567", "0991234567"),
    ("telefono", "099-123-4567", "0991234567"),
    ("telefono", "12345", None),
    ("cedula", "0000000000", None),              # "no quiso dar cédula" no identifica a nadie
    ("cedula", "0912345678001", "0912345678001"),
    ("cedula", "ABC", None),
    ("nombre", "  José   PÉREZ ", "jose perez"),
    ("nombre", "Juan", None),                     # solo un nombre: demasiado ambiguo
])
def test_identificador_normalizado(tipo, entrada, esperado):
    assert identificador_normalizado(tipo, entrada) == esperado


def test_identificadores_de_ignora_lo_que_no_sirve():
    assert identificadores_de(cliente="Ana", cedula="0000000000", telefono="", placa="S/C") == {}


# ------------------------------------------------------------------------------
# Búsqueda y distintivos
# ------------------------------------------------------------------------------
def test_la_coincidencia_por_cedula_es_fuerte_y_se_agrupa_por_alerta(monkeypatch):
    monkeypatch.setattr(repo_alertas, "buscar_activas", lambda *a, **k: [
        fila_bd(tipo="placa", valor="ABC1234"), fila_bd(tipo="cedula", valor="0912345678")])
    alertas = servicio_alertas.alertas_de_orden("t1", {"vehiculo": "ABC1234", "cedula": "0912345678"})
    assert len(alertas) == 1
    a = alertas[0]
    assert a["fuerza"] == "fuerte" and not a["solo_por_placa"]
    assert a["coincidencias"] == {"placa": "ABC1234", "cedula": "0912345678"}
    assert a["categorias"] == ["Incumplimiento de pago"] and a["recomendaciones"]


def test_solo_por_nombre_es_debil(monkeypatch):
    monkeypatch.setattr(repo_alertas, "buscar_activas", lambda *a, **k: [fila_bd(tipo="nombre", valor="juan perez")])
    a = servicio_alertas.alertas_de_orden("t1", {"cliente": "Juan Pérez"})[0]
    assert a["fuerza"] == "debil" and a["solo_por_nombre"]


def test_si_la_base_falla_no_hay_alertas_y_nada_se_rompe(monkeypatch):
    def falla(*a, **k):
        raise RuntimeError("tabla no existe")
    monkeypatch.setattr(repo_alertas, "buscar_activas", falla)
    assert servicio_alertas.alertas_de_orden("t1", {"vehiculo": "ABC1234"}) == []
    filas = [{"placa": "ABC1234", "cliente": "Juan Perez"}]
    servicio_alertas.marcar_filas("t1", filas)
    assert "alerta" not in filas[0]


def test_modulo_apagado_no_consulta(monkeypatch):
    monkeypatch.setattr(servicio_alertas, "modulo_activo", lambda t, m: False)
    monkeypatch.setattr(repo_alertas, "buscar_activas", lambda *a, **k: pytest.fail("no debía consultar"))
    assert servicio_alertas.alertas_de_orden("t1", {"vehiculo": "ABC1234"}) == []


def test_marcar_filas_una_sola_consulta_y_distintivo_ligero(monkeypatch):
    llamadas = []

    def buscar(taller_id, cedulas, telefonos, placas, nombres):
        llamadas.append(sorted(placas))
        return [fila_bd(tipo="placa", valor="ABC1234")]
    monkeypatch.setattr(repo_alertas, "buscar_activas", buscar)
    filas = [{"placa": "ABC1234", "cliente": "Juan Perez"}, {"placa": "XYZ999", "cliente": "Otra Persona"}]
    servicio_alertas.marcar_filas("t1", filas)
    assert llamadas == [["ABC1234", "XYZ999"]]
    assert filas[0]["alerta"] == {"nivel": "advertencia", "fuerza": "media", "solo_por_nombre": False}
    assert "motivo" not in filas[0]["alerta"]          # el motivo solo se ve en la ficha
    assert "alerta" not in filas[1]


# ------------------------------------------------------------------------------
# Permisos
# ------------------------------------------------------------------------------
def nueva_alerta():
    from backend.modelos.alertas import NuevaAlerta
    return NuevaAlerta(nombre_referencia="Juan Perez", motivo_general="Pagó menos de lo acordado",
                       identificadores=[{"tipo": "placa", "valor": "abc-1234"}, {"tipo": "telefono", "valor": "+593991234567"}])


def test_supervisor_no_crea_alertas(monkeypatch):
    monkeypatch.setattr(repo_alertas, "crear", lambda *a: pytest.fail("no debía llegar a la base"))
    with pytest.raises(HTTPException) as e:
        servicio_alertas.crear("t1", SUPERVISOR, nueva_alerta())
    assert e.value.status_code == 403


def test_jefe_crea_con_identificadores_normalizados(monkeypatch):
    recibido = {}

    def crear(taller_id, u, nombre, motivo, nivel, ids, incidente):
        recibido.update(ids=ids, usuario=u)
        return 7
    monkeypatch.setattr(repo_alertas, "crear", crear)
    assert servicio_alertas.crear("t1", JEFE, nueva_alerta())["alerta_id"] == 7
    assert [(i["tipo"], i["valor"]) for i in recibido["ids"]] == [("placa", "ABC1234"), ("telefono", "0991234567")]
    assert recibido["usuario"].id == "u-jefe"


def test_dato_invalido_da_mensaje_claro():
    from backend.modelos.alertas import NuevaAlerta
    datos = NuevaAlerta(nombre_referencia="Ana", motivo_general="Prueba", identificadores=[{"tipo": "telefono", "valor": "12345"}])
    with pytest.raises(HTTPException) as e:
        servicio_alertas.crear("t1", JEFE, datos)
    assert e.value.status_code == 400 and "12345" in e.value.detail and "09xxxxxxxx" in e.value.detail


@pytest.mark.parametrize("accion", [
    lambda: servicio_alertas.cambiar_estado("t1", SUPERVISOR, 1, __import__("backend.modelos.alertas", fromlist=["x"]).CambioEstadoAlerta(estado="inactiva", motivo="Ya pagó")),
    lambda: servicio_alertas.registrar_pago("t1", SUPERVISOR, 1, __import__("backend.modelos.alertas", fromlist=["x"]).PagoDeuda(monto=10)),
    lambda: servicio_alertas.retirar_identificador("t1", SUPERVISOR, 1),
    lambda: servicio_alertas.corregir_incidente("t1", SUPERVISOR, 1, __import__("backend.modelos.alertas", fromlist=["x"]).CorreccionIncidente(monto_adeudado=5, motivo_correccion="Error de digitación")),
])
def test_acciones_solo_de_jefe(accion):
    with pytest.raises(HTTPException) as e:
        accion()
    assert e.value.status_code == 403


def test_error_de_rol_de_la_base_se_traduce_a_403(monkeypatch):
    from postgrest.exceptions import APIError

    def falla(*a):
        raise APIError({"code": "42501", "message": "Tu rol (supervisor) no tiene permiso para esta acción."})
    monkeypatch.setattr(repo_alertas, "registrar_incidente", falla)
    from backend.modelos.alertas import IncidenteEntrada
    inc = IncidenteEntrada(categoria="otro", descripcion="Hecho verificable de prueba", fecha_incidente="2026-11-01")
    with pytest.raises(HTTPException) as e:
        servicio_alertas.registrar_incidente("t1", SUPERVISOR, 1, inc)
    assert e.value.status_code == 403


def test_fecha_futura_rechazada_antes_de_la_base(monkeypatch):
    from backend.modelos.alertas import IncidenteEntrada
    monkeypatch.setattr(repo_alertas, "registrar_incidente", lambda *a: pytest.fail("no debía llegar a la base"))
    inc = IncidenteEntrada(categoria="otro", descripcion="Hecho verificable de prueba", fecha_incidente="2099-01-01")
    with pytest.raises(HTTPException) as e:
        servicio_alertas.registrar_incidente("t1", JEFE, 1, inc)
    assert e.value.status_code == 400


def test_la_ruta_toma_el_rol_del_token_no_del_navegador(monkeypatch):
    """Un supervisor que manda 'rol: jefe' en el cuerpo sigue siendo supervisor."""
    monkeypatch.setattr(repo_usuarios, "obtener_usuario", lambda token: SimpleNamespace(
        id="u-sup", email="s@t.com", app_metadata={"rol": "supervisor", "taller_id": "t1"}))
    monkeypatch.setattr(repo_usuarios, "cliente_del_usuario", lambda token: object())
    monkeypatch.setattr(repo_talleres, "estado_suscripcion", lambda t: [{"estado_pago": "activo", "fecha_vencimiento": "2099-01-01"}])
    monkeypatch.setattr(repo_alertas, "crear", lambda *a: pytest.fail("no debía llegar a la base"))
    r = TestClient(main.app).post("/alertas", headers={"Authorization": "Bearer x"}, json={
        "nombre_referencia": "Juan Perez", "motivo_general": "No pagó", "rol": "jefe",
        "identificadores": [{"tipo": "placa", "valor": "ABC1234"}]})
    assert r.status_code == 403


# ------------------------------------------------------------------------------
# Geor IA: confirmación obligatoria al registrar un INGRESO
# ------------------------------------------------------------------------------
REPARACION = {"tipo": "reparacion", "reparacion": {"vehiculo": "ABC1234", "cliente": "Juan Perez",
                                                  "cedula": "", "telefono": "0991234567", "modelo": "Spark",
                                                  "motivo": "Cambio de aceite"}}


@pytest.fixture
def geor(monkeypatch):
    """Prepara /procesar-mensaje sin IA ni base: devuelve lo que se encoló y confirmó."""
    estado = {"encolados": [], "confirmaciones": [], "abierta": False, "alertas": [fila_bd(tipo="telefono", valor="0991234567")],
              "usuario": SUPERVISOR}

    async def extraer(*a):
        import copy
        return copy.deepcopy(REPARACION)
    async def revisar_orden(resultado, *a):
        return None, {"garantia": None, "pendientes_cierre": [], "cierre_descartado": False}
    monkeypatch.setattr(api_mensajes, "_extraer_registro", extraer)
    monkeypatch.setattr(api_mensajes, "_revisar_orden", revisar_orden)
    monkeypatch.setattr(api_mensajes, "obtener_tecnicos_registrados", lambda t: {})
    monkeypatch.setattr(api_mensajes, "obtener_sesion", lambda request: (object(), "t1", estado["usuario"]))
    monkeypatch.setattr(repo_alertas, "buscar_activas", lambda *a, **k: estado["alertas"])
    monkeypatch.setattr(api_mensajes.repo_reparaciones, "abierta_de_placa",
                        lambda t, p: [{"id": 5}] if estado["abierta"] else [])

    def encolar(cliente, taller_id, texto, tiempo, resultado):
        estado["encolados"].append(resultado)
        return 99
    monkeypatch.setattr(api_mensajes, "encolar_registro", encolar)
    monkeypatch.setattr(repo_alertas, "confirmar",
                        lambda t, alerta_id, u, origen, coinc, rep, msj: estado["confirmaciones"].append((alerta_id, u.id, origen, msj)))

    def enviar(**extra):
        solicitud = SolicitudUnificada(texto="Llegó Juan Perez con el Spark ABC1234", **extra)
        return asyncio.run(api_mensajes._registro(solicitud, solicitud.texto, object(), "t1",
                                                  "2026-12-07T15:00:00", BackgroundTasks(), request=object()))
    estado["enviar"] = enviar
    return estado


def test_ingreso_de_cliente_con_alerta_pide_confirmacion_y_no_guarda(geor):
    r = geor["enviar"]()
    assert r["status"] == "confirmar_alerta"
    assert r["alertas"][0]["alerta_id"] == 1 and r["puede_confirmar"] is True
    assert geor["encolados"] == [] and geor["confirmaciones"] == []


def test_al_confirmar_se_encola_y_queda_constancia(geor):
    borrador = geor["enviar"]()["borrador"]
    r = geor["enviar"](borrador=borrador, alertas_confirmadas=[1])
    assert r["status"] == "éxito"
    assert geor["confirmaciones"] == [(1, "u-sup", "ingreso_geor", 99)]
    assert "_alertas_confirmadas" not in geor["encolados"][0]      # la marca no viaja a la cola


def test_confirmar_otra_alerta_no_sirve(geor):
    borrador = geor["enviar"]()["borrador"]
    r = geor["enviar"](borrador=borrador, alertas_confirmadas=[2])
    assert r["status"] == "confirmar_alerta" and geor["encolados"] == []


def test_requiere_jefe_no_lo_confirma_un_supervisor(geor):
    geor["alertas"] = [fila_bd(nivel="requiere_jefe")]
    r = geor["enviar"]()
    assert r["status"] == "confirmar_alerta" and r["puede_confirmar"] is False and r["requiere_jefe"]
    with pytest.raises(HTTPException) as e:
        geor["enviar"](borrador=r["borrador"], alertas_confirmadas=[1])
    assert e.value.status_code == 403 and geor["encolados"] == []


def test_requiere_jefe_si_lo_confirma_el_jefe(geor):
    geor["alertas"] = [fila_bd(nivel="requiere_jefe")]
    geor["usuario"] = JEFE
    borrador = geor["enviar"]()["borrador"]
    assert geor["enviar"](borrador=borrador, alertas_confirmadas=[1])["status"] == "éxito"
    assert geor["confirmaciones"][0][1] == "u-jefe"


def test_la_confirmacion_viaja_en_el_borrador_firmado(geor, monkeypatch):
    """Si después de confirmar faltan datos, la siguiente ventana no vuelve a pedir la alerta."""
    respuestas = iter([({"status": "faltan_datos", "borrador": None}, {}),
                       (None, {"garantia": None, "pendientes_cierre": [], "cierre_descartado": False})])

    async def revisar_orden(resultado, texto, taller_id, mapa):
        respuesta, revision = next(respuestas)
        if respuesta:
            respuesta["borrador"] = api_mensajes.firmar_borrador(taller_id, texto, resultado)
        return respuesta, revision
    monkeypatch.setattr(api_mensajes, "_revisar_orden", revisar_orden)
    primero = geor["enviar"]()
    faltan = geor["enviar"](borrador=primero["borrador"], alertas_confirmadas=[1])
    assert faltan["status"] == "faltan_datos"
    assert verificar_borrador(faltan["borrador"], "t1")["resultado"]["_alertas_confirmadas"] == [1]
    final = geor["enviar"](borrador=faltan["borrador"], datos_confirmados={"cedula": "0912345678"})
    assert final["status"] == "éxito" and len(geor["encolados"]) == 1


def test_avance_o_cierre_de_orden_abierta_no_bloquea_pero_avisa(geor):
    geor["abierta"] = True
    r = geor["enviar"]()
    assert r["status"] == "éxito" and geor["encolados"]
    assert r["alerta_aviso"][0]["monto_pendiente"] == 30
    assert geor["confirmaciones"] == []


def test_cliente_sin_alerta_pasa_igual_que_antes(geor):
    geor["alertas"] = []
    r = geor["enviar"]()
    assert r["status"] == "éxito" and r["alerta_aviso"] == []


# ------------------------------------------------------------------------------
# Privacidad: nada de alertas en lo que ve el cliente ni en exportaciones
# ------------------------------------------------------------------------------
ARCHIVOS_DEL_CLIENTE = [
    "backend/api/cotizaciones.py", "backend/servicios/cotizaciones.py",     # link público al cliente
    "backend/api/reportes.py", "backend/servicios/caja.py",                  # reportes y Excel
    "backend/api/inventario.py", "backend/servicios/inventario.py",
    "backend/ia/analista.py",                                                # respuestas de Geor
    "backend/api/publico.py",
]


@pytest.mark.parametrize("archivo", ARCHIVOS_DEL_CLIENTE)
def test_vistas_del_cliente_y_exportaciones_no_usan_alertas(archivo):
    arbol = ast.parse((RAIZ / archivo).read_text(encoding="utf-8"))
    importados = {n.module for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) and n.module}
    importados |= {a.name for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert not any("alerta" in m for m in importados), f"{archivo} no debe usar las alertas de clientes"


@pytest.mark.parametrize("archivo", ["static/cotizacion.html", "static/js/comprobantes.js"])
def test_paginas_del_cliente_no_muestran_alertas(archivo):
    assert "alerta" not in (RAIZ / archivo).read_text(encoding="utf-8").lower().replace("alert(", "")
