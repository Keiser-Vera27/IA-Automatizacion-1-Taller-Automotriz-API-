"""
Alertas internas de clientes ("lista negra"): pruebas sin base de datos.

Cubre: normalización de identificadores, el resultado de la identificación
(atribuida / vehículo / posible / ambigua / descartada), la minimización de lo
que se muestra, los distintivos, las capacidades (personal / supervisor), los
roles de las cuentas, el contenido de los incidentes, la puerta de Geor IA
(validada en el backend y ligada al usuario) y que nada de esto llegue a
vistas del cliente ni a los logs.

Las reglas de la base se prueban en tests/sql (Postgres local) y la
integración de punta a punta en tests/test_alertas_integracion.py.
"""
import ast
import asyncio
import copy
import pathlib
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

import main
from backend.api import mensajes as api_mensajes
from backend.core.normalizacion import identificador_normalizado, identificadores_de, sufijo8_de_telefono
from backend.modelos.admin import CambioRolRequest, NuevoTallerRequest, NuevoUsuarioTallerRequest
from backend.modelos.alertas import (
    ActualizacionAlerta,
    CambioEstadoAlerta,
    IncidenteEntrada,
    MovimientoDeuda,
    NuevaAlerta,
    PoliticaConservacion,
    RetiroIdentificador,
)
from backend.modelos.ordenes import SolicitudUnificada
from backend.repositorios import alertas as repo_alertas
from backend.repositorios import talleres as repo_talleres
from backend.repositorios import usuarios as repo_usuarios
from backend.servicios import alertas as servicio_alertas
from backend.servicios import talleres as servicio_talleres
from backend.servicios.acceso import UsuarioTaller, capacidad_de_rol
from backend.servicios.cola import verificar_borrador

RAIZ = pathlib.Path(__file__).resolve().parent.parent
JEFE = UsuarioTaller(id="u-jefe", email="jefe@taller.com", rol="jefe", taller_id="t1")
SUPERVISOR = UsuarioTaller(id="u-sup", email="sup@taller.com", rol="supervisor", taller_id="t1")
PERSONAL = UsuarioTaller(id="u-pers", email="pers@taller.com", rol="personal", taller_id="t1")
CEDULA, OTRA_CEDULA, TELEFONO = "0912345675", "1710034065", "0991234567"


def fila_bd(alerta_id=1, tipo="placa", valor="ABC1234", nivel="confirmacion", categorias=("incumplimiento_pago",),
            saldo=30, compartido=False, cedulas=(CEDULA,)):
    """Fila tal como la devuelve la función alertas_buscar de la base."""
    return {"alerta_id": alerta_id, "nombre_referencia": "Juan Perez", "nivel": nivel,
            "motivo_general": "Pagó menos de lo acordado", "tipo_coincidencia": tipo,
            "valor_coincidencia": valor, "telefono_compartido": compartido, "cedulas_alerta": list(cedulas),
            "incidentes": 1, "ultimo_incidente": "2026-11-20", "categorias": list(categorias),
            "saldo_pendiente": saldo, "saldo_en_disputa": 0, "revision_vencida": False}


@pytest.fixture(autouse=True)
def modulo_activo(monkeypatch):
    monkeypatch.setattr(servicio_alertas, "modulo_activo", lambda t, m: True)
    monkeypatch.setattr(servicio_alertas, "exigir_modulo", lambda t, m: None)
    monkeypatch.setattr(repo_alertas, "cedulas_por_telefono", lambda t, tels: {})


def con_filas(monkeypatch, *filas):
    monkeypatch.setattr(repo_alertas, "buscar_activas", lambda *a, **k: list(filas))


# ------------------------------------------------------------------------------
# Normalización
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("tipo, entrada, esperado", [
    ("placa", "abc-1234", "ABC1234"),
    ("placa", "S/C", None),
    ("telefono", "+593 99 123 4567", "0991234567"),
    ("telefono", "12345", None),
    ("cedula", "0000000000", None),              # "no quiso dar cédula" no identifica a nadie
    ("cedula", CEDULA, CEDULA),
    ("cedula", "912345675", CEDULA),             # se recupera el 0 inicial perdido
    ("cedula", "0912345678", None),              # dígito verificador inválido: no identifica
    ("cedula", "0912345675001", "0912345675001"),
    ("nombre", "  José   PÉREZ ", "jose perez"),
    ("nombre", "Juan", None),
])
def test_identificador_normalizado(tipo, entrada, esperado):
    assert identificador_normalizado(tipo, entrada) == esperado


def test_ultimos_8_digitos_solo_si_el_telefono_no_es_completo():
    assert sufijo8_de_telefono("0991234567") is None
    assert sufijo8_de_telefono("+1 991234567") == "91234567"
    assert sufijo8_de_telefono("1234") is None


def test_identificadores_de_ignora_lo_que_no_sirve():
    assert identificadores_de(cliente="Ana", cedula="0000000000", telefono="", placa="S/C") == {}


# ------------------------------------------------------------------------------
# Identificación: resultado y minimización
# ------------------------------------------------------------------------------
def resultado(monkeypatch, orden, *filas):
    con_filas(monkeypatch, *filas)
    return servicio_alertas.alertas_de_orden("t1", orden)


def test_cedula_atribuye(monkeypatch):
    [r] = resultado(monkeypatch, {"cedula": CEDULA, "vehiculo": "ABC1234"},
                    fila_bd(tipo="cedula", valor=CEDULA), fila_bd(tipo="placa"))
    assert r["resultado"] == "atribuida" and set(r["coincidencias"]) == {"cedula", "placa"}


def test_telefono_confiable_atribuye_y_compartido_no(monkeypatch):
    [r] = resultado(monkeypatch, {"telefono": TELEFONO}, fila_bd(tipo="telefono", valor=TELEFONO))
    assert r["resultado"] == "atribuida"
    [r] = resultado(monkeypatch, {"telefono": TELEFONO}, fila_bd(tipo="telefono", valor=TELEFONO, compartido=True))
    assert r["resultado"] == "posible"


def test_telefono_con_dos_cedulas_en_ordenes_no_es_confiable(monkeypatch):
    monkeypatch.setattr(repo_alertas, "cedulas_por_telefono", lambda t, tels: {TELEFONO: [CEDULA, OTRA_CEDULA]})
    [r] = resultado(monkeypatch, {"telefono": TELEFONO}, fila_bd(tipo="telefono", valor=TELEFONO))
    assert r["resultado"] == "posible"


def test_telefono_convencional_no_atribuye(monkeypatch):
    [r] = resultado(monkeypatch, {"telefono": "042345678"}, fila_bd(tipo="telefono", valor="042345678"))
    assert r["resultado"] == "posible"


def test_mismo_telefono_otra_cedula_es_ambigua(monkeypatch):
    [r] = resultado(monkeypatch, {"telefono": TELEFONO, "cedula": OTRA_CEDULA}, fila_bd(tipo="telefono", valor=TELEFONO))
    assert r["resultado"] == "ambigua"


def test_solo_placa_es_vehiculo(monkeypatch):
    [r] = resultado(monkeypatch, {"vehiculo": "ABC1234", "cedula": OTRA_CEDULA}, fila_bd())
    assert r["resultado"] == "vehiculo"


def test_nombre_es_posible_y_con_otra_cedula_se_descarta(monkeypatch):
    nombre = fila_bd(tipo="nombre", valor="juan perez")
    assert resultado(monkeypatch, {"cliente": "Juan Pérez"}, nombre)[0]["resultado"] == "posible"
    assert resultado(monkeypatch, {"cliente": "Juan Pérez", "cedula": OTRA_CEDULA}, nombre) == []


def test_dos_alertas_con_datos_fuertes_son_ambiguas(monkeypatch):
    rs = resultado(monkeypatch, {"cedula": CEDULA, "telefono": TELEFONO},
                   fila_bd(alerta_id=1, tipo="cedula", valor=CEDULA),
                   fila_bd(alerta_id=2, tipo="telefono", valor=TELEFONO, cedulas=()))
    assert {r["resultado"] for r in rs} == {"ambigua"}


def test_sin_atribucion_no_se_muestran_hechos(monkeypatch):
    con_filas(monkeypatch, fila_bd())
    [a] = servicio_alertas.alertas_para_mostrar("t1", {"vehiculo": "ABC1234"})
    assert set(a) == {"alerta_id", "nombre", "resultado", "mensaje", "datos_coincidentes"}
    con_filas(monkeypatch, fila_bd(tipo="cedula", valor=CEDULA))
    [a] = servicio_alertas.alertas_para_mostrar("t1", {"cedula": CEDULA})
    assert a["saldo_pendiente"] == 30 and a["recomendaciones"]


def test_ninguna_respuesta_lleva_puntaje(monkeypatch):
    con_filas(monkeypatch, fila_bd(tipo="cedula", valor=CEDULA))
    texto = str(servicio_alertas.alertas_para_mostrar("t1", {"cedula": CEDULA})).lower()
    assert "puntaje" not in texto and "fuerza" not in texto and "riesgo" not in texto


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


def test_distintivo_una_sola_consulta_y_sin_motivo(monkeypatch):
    llamadas = []

    def buscar(taller_id, cedulas, telefonos, placas, nombres, sufijos8):
        llamadas.append(sorted(placas))
        return [fila_bd(), fila_bd(alerta_id=2, tipo="cedula", valor=CEDULA)]
    monkeypatch.setattr(repo_alertas, "buscar_activas", buscar)
    filas = [{"placa": "ABC1234", "cliente": "Juan Perez"}, {"placa": "XYZ999", "cedula": CEDULA},
             {"placa": "QQQ111"}]
    servicio_alertas.marcar_filas("t1", filas)
    assert llamadas == [["ABC1234", "QQQ111", "XYZ999"]]
    assert filas[0]["alerta"] == {"atribuida": False, "texto": "Verificar identidad"}
    assert filas[1]["alerta"] == {"atribuida": True, "texto": "Cliente con alerta"}
    assert "alerta" not in filas[2]


# ------------------------------------------------------------------------------
# Roles y capacidades
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("rol, capacidad", [("jefe", "supervisor"), ("supervisor", "supervisor"),
                                            ("personal", "personal"), ("mecanico", "personal"),
                                            (None, "personal"), ("", "personal")])
def test_capacidad_de_rol(rol, capacidad):
    assert capacidad_de_rol(rol) == capacidad


def test_cuenta_nueva_nace_como_personal_y_no_acepta_otros_roles():
    assert NuevoUsuarioTallerRequest(email="a@b.com", password="secreta").rol == "personal"
    for rol in ("jefe", "superadmin", "mecanico"):
        with pytest.raises(ValueError):
            NuevoUsuarioTallerRequest(email="a@b.com", password="secreta", rol=rol)
    with pytest.raises(ValueError):
        CambioRolRequest(rol="superadmin", motivo="Prueba de rol")
    with pytest.raises(ValueError):
        CambioRolRequest(rol="supervisor", motivo="x")          # el motivo es obligatorio


@pytest.mark.parametrize("supervisora, rol", [(False, "personal"), (True, "supervisor")])
def test_crear_taller_crea_al_dueno_como_personal_salvo_que_se_marque(monkeypatch, supervisora, rol):
    creados, historial = [], []
    monkeypatch.setattr(servicio_talleres, "leer_planes", lambda: [{"codigo": "pro"}])
    monkeypatch.setattr(repo_talleres, "crear", lambda fila: [{"id": "t9"}])
    monkeypatch.setattr(repo_usuarios, "crear_usuario", lambda e, p, t, r: creados.append(r) or "u9")
    monkeypatch.setattr(repo_usuarios, "registrar_creacion", lambda *a: historial.append(a))
    datos = NuevoTallerRequest(nombre_taller="T", email_jefe="d@t.com", password_jefe="secreta",
                               cuenta_supervisora=supervisora)
    r = servicio_talleres.crear_taller_con_jefe(datos, "admin-1")
    assert creados == [rol] and r["rol"] == rol
    assert historial and historial[0][:3] == ("admin-1", "u9", "t9")


def test_la_cuenta_de_plataforma_no_opera_en_un_taller(monkeypatch):
    monkeypatch.setattr(repo_usuarios, "obtener_usuario", lambda token: SimpleNamespace(
        id="adm", email="a@p.com", app_metadata={"rol": "superadmin", "taller_id": "t1"}))
    monkeypatch.setattr(repo_talleres, "estado_suscripcion", lambda t: [])
    r = TestClient(main.app).get("/alertas/verificar", params={"placa": "ABC1234"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 403


# ------------------------------------------------------------------------------
# Permisos y validaciones del servicio
# ------------------------------------------------------------------------------
def nueva_alerta(**cambios):
    datos = {"nombre_referencia": "Juan Perez", "motivo_general": "Pagó menos de lo acordado",
             "nivel": "confirmacion", "motivo_nivel": "Primer incidente registrado",
             "identificadores": [{"tipo": "placa", "valor": "abc-1234"}, {"tipo": "telefono", "valor": "+593991234567"}]}
    return NuevaAlerta(**{**datos, **cambios})


def test_el_personal_no_crea_alertas(monkeypatch):
    monkeypatch.setattr(repo_alertas, "crear", lambda *a: pytest.fail("no debía llegar a la base"))
    with pytest.raises(HTTPException) as e:
        servicio_alertas.crear("t1", PERSONAL, nueva_alerta())
    assert e.value.status_code == 403


@pytest.mark.parametrize("usuario", [SUPERVISOR, JEFE])
def test_supervisor_y_jefe_crean_con_identificadores_normalizados(monkeypatch, usuario):
    recibido = {}

    def crear(taller_id, u, nombre, motivo, nivel, motivo_nivel, ids, incidente):
        recibido.update(ids=ids, usuario=u, nivel=nivel, motivo_nivel=motivo_nivel)
        return 7
    monkeypatch.setattr(repo_alertas, "crear", crear)
    assert servicio_alertas.crear("t1", usuario, nueva_alerta())["alerta_id"] == 7
    assert [(i["tipo"], i["valor"]) for i in recibido["ids"]] == [("placa", "ABC1234"), ("telefono", "0991234567")]
    assert recibido["usuario"] is usuario and recibido["nivel"] == "confirmacion"


def test_crear_exige_nivel_y_justificacion():
    with pytest.raises(ValueError):
        NuevaAlerta(nombre_referencia="Juan Perez", motivo_general="No pagó",
                    identificadores=[{"tipo": "placa", "valor": "ABC1234"}])
    with pytest.raises(ValueError):
        nueva_alerta(motivo_nivel="corta")


def test_cambiar_nivel_sin_justificacion_se_rechaza(monkeypatch):
    monkeypatch.setattr(repo_alertas, "actualizar", lambda *a: pytest.fail("no debía llegar a la base"))
    with pytest.raises(HTTPException) as e:
        servicio_alertas.actualizar("t1", SUPERVISOR, 1, ActualizacionAlerta(nivel="autorizacion_supervisor"))
    assert e.value.status_code == 400


def test_dato_invalido_da_mensaje_claro_sin_repetir_el_dato():
    datos = nueva_alerta(identificadores=[{"tipo": "telefono", "valor": "12345"}])
    with pytest.raises(HTTPException) as e:
        servicio_alertas.crear("t1", SUPERVISOR, datos)
    assert e.value.status_code == 400 and "09xxxxxxxx" in e.value.detail and "12345" not in e.value.detail


@pytest.mark.parametrize("accion", [
    lambda: servicio_alertas.cambiar_estado("t1", PERSONAL, 1, CambioEstadoAlerta(estado="inactiva", motivo="Ya pagó")),
    lambda: servicio_alertas.movimiento_deuda("t1", PERSONAL, 1, MovimientoDeuda(tipo="abono", monto=10)),
    lambda: servicio_alertas.retirar_identificador("t1", PERSONAL, 1, RetiroIdentificador(causa="otro", motivo="Dato viejo")),
    lambda: servicio_alertas.listar("t1", PERSONAL, ""),
    lambda: servicio_alertas.detalle("t1", PERSONAL, 1),
])
def test_acciones_solo_de_supervisor(accion):
    with pytest.raises(HTTPException) as e:
        accion()
    assert e.value.status_code == 403


def test_error_de_capacidad_de_la_base_se_traduce_a_403(monkeypatch):
    from postgrest.exceptions import APIError

    def falla(*a):
        raise APIError({"code": "42501", "message": "Esta acción requiere un supervisor del taller."})
    monkeypatch.setattr(repo_alertas, "registrar_incidente", falla)
    inc = IncidenteEntrada(categoria="otro", descripcion="Hecho verificable de prueba", fecha_incidente="2026-11-01")
    with pytest.raises(HTTPException) as e:
        servicio_alertas.registrar_incidente("t1", SUPERVISOR, 1, inc)
    assert e.value.status_code == 403


def test_montos_incoherentes_se_rechazan():
    with pytest.raises(ValueError):
        IncidenteEntrada(categoria="otro", descripcion="Hecho verificable", fecha_incidente="2026-11-01",
                         monto_acordado=50, monto_recibido=80)
    with pytest.raises(ValueError):
        MovimientoDeuda(tipo="condonacion", nota="")


@pytest.mark.parametrize("texto", [
    "El cliente es un estafador y no pagó",
    "No pagó; llamar al 099 123 4567 para cobrar",
    "Escribir a cliente@correo.com para cobrar",
    "No pagó porque es evangélico y no trabaja sábados",
])
def test_descripcion_con_insultos_datos_o_sensibles_se_rechaza(texto):
    with pytest.raises(HTTPException) as e:
        servicio_alertas.validar_descripcion(texto)
    assert e.value.status_code == 400


@pytest.mark.parametrize("texto", [
    "Se acordaron $120 por el cambio de transmisión; pagó $50 el 3 de noviembre.",
    "Retiró el carro negro sin firmar la orden de salida.",
])
def test_descripcion_de_hechos_pasa(texto):
    assert servicio_alertas.validar_descripcion(texto) == texto


def test_politica_no_activa_purga_sin_validacion():
    with pytest.raises(ValueError):
        PoliticaConservacion(dias_revision=365, dias_gracia_revision=30, meses_inactiva=24, anios_tope_deuda=5,
                             purga_activa=True)


@pytest.mark.parametrize("campo", ["usuario", "email", "rol", "registrado_por", "taller_id"])
def test_la_ruta_rechaza_cuerpos_con_quien_opera(monkeypatch, campo):
    monkeypatch.setattr(repo_usuarios, "obtener_usuario", lambda token: SimpleNamespace(
        id="u-pers", email="p@t.com", app_metadata={"rol": "personal", "taller_id": "t1"}))
    monkeypatch.setattr(repo_usuarios, "cliente_del_usuario", lambda token: object())
    monkeypatch.setattr(repo_talleres, "estado_suscripcion", lambda t: [])
    monkeypatch.setattr(repo_alertas, "crear", lambda *a: pytest.fail("no debía llegar a la base"))
    cuerpo = {**nueva_alerta().model_dump(), campo: "otro"}
    r = TestClient(main.app).post("/alertas", headers={"Authorization": "Bearer x"}, json=cuerpo)
    assert r.status_code == 422


# ------------------------------------------------------------------------------
# Geor IA: una sola ventana con verificación de identidad y confirmación del nivel
# ------------------------------------------------------------------------------
REPARACION = {"tipo": "reparacion", "reparacion": {"vehiculo": "ABC1234", "cliente": "Juan Perez",
                                                  "cedula": "", "telefono": TELEFONO, "modelo": "Spark",
                                                  "motivo": "Cambio de aceite"}}


@pytest.fixture
def geor(monkeypatch):
    """/procesar-mensaje sin IA ni base: guarda lo que se encoló y las constancias."""
    estado = {"encolados": [], "constancias": [], "abierta": False, "usuario": SUPERVISOR,
              "alertas": [fila_bd(tipo="telefono", valor=TELEFONO)]}

    async def extraer(*a):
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
        estado["encolados"].append(copy.deepcopy(resultado))
        return 99
    monkeypatch.setattr(api_mensajes, "encolar_registro", encolar)
    monkeypatch.setattr(repo_alertas, "confirmar", lambda t, alerta_id, u, tipo, origen, coinc, res, msj, rep:
                        estado["constancias"].append((alerta_id, u.id, tipo, res, msj)))

    def enviar(**extra):
        solicitud = SolicitudUnificada(texto="Llegó Juan Perez con el Spark ABC1234", **extra)
        return asyncio.run(api_mensajes._registro(solicitud, solicitud.texto, object(), "t1",
                                                  "2026-12-07T15:00:00", BackgroundTasks(), request=object()))
    estado["enviar"] = enviar
    return estado


def test_ingreso_atribuido_pide_confirmacion_y_no_guarda(geor):
    r = geor["enviar"]()
    assert r["status"] == "confirmar_alerta" and r["alertas"][0]["paso"] == "confirmacion"
    assert geor["encolados"] == [] and geor["constancias"] == []


def test_al_confirmar_se_encola_sin_datos_de_alertas_y_queda_constancia(geor):
    geor["usuario"] = PERSONAL
    borrador = geor["enviar"]()["borrador"]
    r = geor["enviar"](borrador=borrador, alertas_confirmadas=[1])
    assert r["status"] == "éxito"
    assert geor["constancias"] == [(1, "u-pers", "confirmacion", "atribuida", 99)]
    assert "_alertas" not in geor["encolados"][0]


def test_confirmar_otra_alerta_no_sirve(geor):
    borrador = geor["enviar"]()["borrador"]
    r = geor["enviar"](borrador=borrador, alertas_confirmadas=[2])
    assert r["status"] == "confirmar_alerta" and geor["encolados"] == []


def test_posible_coincidencia_primero_verifica_y_no_muestra_hechos(geor):
    geor["alertas"] = [fila_bd(tipo="nombre", valor="juan perez")]
    r = geor["enviar"]()
    a = r["alertas"][0]
    assert a["paso"] == "identidad" and "saldo_pendiente" not in a and "motivo" not in a
    # "Es otra persona": se registra sin alerta y queda la constancia
    r2 = geor["enviar"](borrador=r["borrador"], alertas_identidad={1: "otra"})
    assert r2["status"] == "éxito"
    assert geor["constancias"] == [(1, "u-sup", "identidad_descartada", "posible", 99)]


def test_misma_persona_muestra_los_hechos_y_luego_se_confirma(geor):
    geor["alertas"] = [fila_bd(tipo="nombre", valor="juan perez")]
    r = geor["enviar"]()
    r2 = geor["enviar"](borrador=r["borrador"], alertas_identidad={1: "misma"})
    assert r2["status"] == "confirmar_alerta" and r2["alertas"][0]["paso"] == "confirmacion"
    assert r2["alertas"][0]["saldo_pendiente"] == 30
    r3 = geor["enviar"](borrador=r2["borrador"], alertas_confirmadas=[1])
    assert r3["status"] == "éxito"
    assert [c[2] for c in geor["constancias"]] == ["identidad_confirmada", "confirmacion"]


def test_nivel_2_con_personal_requiere_autorizacion_y_no_guarda(geor):
    geor["alertas"] = [fila_bd(tipo="telefono", valor=TELEFONO, nivel="autorizacion_supervisor")]
    geor["usuario"] = PERSONAL
    r = geor["enviar"]()
    assert r["status"] == "requiere_autorizacion" and "borrador" not in r
    assert geor["encolados"] == [] and geor["constancias"] == []


def test_nivel_2_lo_autoriza_un_supervisor(geor):
    geor["alertas"] = [fila_bd(tipo="telefono", valor=TELEFONO, nivel="autorizacion_supervisor")]
    r = geor["enviar"]()
    assert r["alertas"][0]["paso"] == "autorizacion"
    assert geor["enviar"](borrador=r["borrador"], alertas_confirmadas=[1])["status"] == "éxito"
    assert geor["constancias"][0][2] == "autorizacion"


def test_un_borrador_decidido_por_otra_persona_se_rechaza(geor):
    geor["alertas"] = [fila_bd(tipo="nombre", valor="juan perez")]
    r = geor["enviar"]()
    r2 = geor["enviar"](borrador=r["borrador"], alertas_identidad={1: "misma"})
    geor["usuario"] = PERSONAL
    with pytest.raises(HTTPException) as e:
        geor["enviar"](borrador=r2["borrador"], alertas_confirmadas=[1])
    assert e.value.status_code == 403 and geor["encolados"] == []


def test_la_decision_viaja_en_el_borrador_firmado(geor, monkeypatch):
    """Si después de confirmar faltan datos, la siguiente ventana no vuelve a pedir la alerta."""
    respuestas = iter([({"status": "faltan_datos"}, {}),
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
    estado = verificar_borrador(faltan["borrador"], "t1")["resultado"]["_alertas"]
    assert estado["u"] == "u-sup" and estado["d"]["1"]["ok"] is True
    final = geor["enviar"](borrador=faltan["borrador"], datos_confirmados={"cedula": CEDULA})
    assert final["status"] == "éxito" and len(geor["encolados"]) == 1


def test_avance_o_cierre_no_interrumpe_y_da_una_linea(geor):
    geor["abierta"] = True
    r = geor["enviar"]()
    assert r["status"] == "éxito" and geor["encolados"]
    assert "cobrar antes de entregar" in r["alerta_aviso"][0]["linea"]
    assert geor["constancias"] == []


def test_avance_sin_atribucion_no_muestra_montos(geor):
    geor["abierta"] = True
    geor["alertas"] = [fila_bd(tipo="nombre", valor="juan perez")]
    assert geor["enviar"]()["alerta_aviso"] == []


def test_cliente_sin_alerta_pasa_igual_que_antes(geor):
    geor["alertas"] = []
    r = geor["enviar"]()
    assert r["status"] == "éxito" and r["alerta_aviso"] == []


# ------------------------------------------------------------------------------
# Privacidad: nada de alertas en lo que ve el cliente, en exportaciones ni en logs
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


@pytest.mark.parametrize("archivo", ["backend/servicios/alertas.py", "backend/repositorios/alertas.py",
                                     "backend/servicios/usuarios_taller.py"])
def test_los_logs_del_modulo_no_imprimen_datos_ni_excepciones_completas(archivo):
    """Los print del módulo solo llevan ids, códigos o el tipo de la excepción,
    nunca el objeto de la excepción (que puede traer cédulas o teléfonos)."""
    codigo = (RAIZ / archivo).read_text(encoding="utf-8")
    for llamada in [n for n in ast.walk(ast.parse(codigo)) if isinstance(n, ast.Call)
                    and getattr(n.func, "id", "") in ("print", "_log")]:
        texto = ast.unparse(llamada)
        assert "{e}" not in texto and "{e!r}" not in texto and "detalle" not in texto, texto
        assert not any(x in texto for x in ("valor", "nombre_referencia", "descripcion", "cedula", "telefono")), texto
