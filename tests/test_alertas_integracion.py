"""
Integración de punta a punta del módulo de alertas: rutas de FastAPI ->
servicio -> repositorio -> funciones reales de la base, contra un Postgres
LOCAL con el entorno de Supabase simulado y las dos migraciones aplicadas.

Nunca se ejecuta contra producción. Se activa solo con la variable PGURL:
    PGURL="postgresql://postgres@%2Ftmp:54329" python -m pytest tests/test_alertas_integracion.py
Sin PGURL (o sin psycopg) estas pruebas se omiten.
"""
import contextlib
import io
import os
import pathlib
from types import SimpleNamespace

import pytest

PGURL = os.environ.get("PGURL")
psycopg = pytest.importorskip("psycopg") if PGURL else None
pytestmark = pytest.mark.skipif(not PGURL, reason="Sin PGURL: pruebas de integración con Postgres local omitidas")

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BASE = "prueba_backend_alertas"

TALLER_A = "11111111-1111-1111-1111-111111111111"
TALLER_B = "22222222-2222-2222-2222-222222222222"
USUARIOS = {   # token -> usuario (mismos ids que tests/sql/00_entorno_supabase_simulado.sql)
    "jefe_a": ("a0000000-0000-0000-0000-00000000000a", "jefe.a@taller.com", {"taller_id": TALLER_A, "rol": "jefe"}),
    "sup_a": ("a0000000-0000-0000-0000-00000000000b", "sup.a@taller.com", {"taller_id": TALLER_A, "rol": "supervisor"}),
    "pers_a": ("a0000000-0000-0000-0000-00000000000c", "pers.a@taller.com", {"taller_id": TALLER_A, "rol": "personal"}),
    "raro_a": ("a0000000-0000-0000-0000-00000000000d", "raro.a@taller.com", {"taller_id": TALLER_A, "rol": "mecanico"}),
    "jefe_b": ("b0000000-0000-0000-0000-00000000000a", "jefe.b@taller.com", {"taller_id": TALLER_B, "rol": "jefe"}),
    "admin": ("c0000000-0000-0000-0000-00000000000a", "admin@plataforma.com", {"rol": "superadmin"}),
}
CEDULA, TELEFONO, PLACA = "0912345675", "0991234567", "GSA1234"
# Datos personales que NUNCA deben aparecer en los logs del módulo
DATOS_PERSONALES = (CEDULA, TELEFONO, "Juan Perez", "juan perez", "1710034065")


def _sql(url, comando):
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(comando)


@pytest.fixture(scope="module")
def db():
    """Base desechable con el entorno simulado y las migraciones (como en tests/sql)."""
    _sql(f"{PGURL}/postgres", f"drop database if exists {BASE}")
    _sql(f"{PGURL}/postgres", f"create database {BASE}")
    url = f"{PGURL}/{BASE}"
    with psycopg.connect(url, autocommit=True) as c:
        for archivo in ("tests/sql/00_entorno_supabase_simulado.sql", "sql/2026-12-08_alertas_clientes.sql"):
            c.execute((RAIZ / archivo).read_text())
        c.execute("create index if not exists reparaciones_taller_telefono_idx "
                  "on public.reparaciones (taller_id, telefono) where telefono is not null")
    yield url
    _sql(f"{PGURL}/postgres", f"drop database if exists {BASE} with (force)")


@pytest.fixture(scope="module")
def app(db):
    """FastAPI con el cliente de Supabase apuntando al Postgres local."""
    from fastapi.testclient import TestClient

    import main
    from backend.repositorios import alertas as repo_alertas, talleres, usuarios
    from backend.servicios import alertas as servicio_alertas, usuarios_taller
    from tests.pg_supabase_falso import SupabaseFalso

    falso = SupabaseFalso(db)
    parche = pytest.MonkeyPatch()
    parche.setattr(repo_alertas, "supabase", falso)
    parche.setattr(usuarios, "supabase", falso)

    def obtener_usuario(token):
        uid, email, meta = USUARIOS[token]
        return SimpleNamespace(id=uid, email=email, app_metadata=meta)

    parche.setattr(usuarios, "obtener_usuario", obtener_usuario)
    parche.setattr(usuarios, "cliente_del_usuario", lambda token: None)
    parche.setattr(talleres, "estado_suscripcion", lambda t: [])
    parche.setattr(talleres, "existe", lambda t: [{"id": t}])
    parche.setattr(usuarios_taller.repo_talleres, "existe", lambda t: [{"id": t}])
    parche.setattr(servicio_alertas, "modulo_activo", lambda t, m: True)
    parche.setattr(servicio_alertas, "exigir_modulo", lambda t, m: None)
    yield SimpleNamespace(cliente=TestClient(main.app), falso=falso)
    parche.undo()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _uno(falso, sql, *params):
    return falso.conn.execute(sql, params).fetchone()


NUEVA = {
    "nombre_referencia": "Juan Perez",
    "motivo_general": "No pagó el saldo acordado de una reparación",
    "nivel": "confirmacion",
    "motivo_nivel": "Primer incidente, se pide solo confirmación",
    "identificadores": [{"tipo": "cedula", "valor": CEDULA}, {"tipo": "telefono", "valor": "+593 99 123 4567"},
                        {"tipo": "placa", "valor": "gsa-1234"}, {"tipo": "nombre", "valor": "Juan Pérez"}],
    "incidente": {"categoria": "incumplimiento_pago", "fecha_incidente": "2026-11-20",
                  "descripcion": "Se acordaron 120 dólares por la reparación; pagó 50 y no volvió por el saldo.",
                  "monto_acordado": 120, "monto_recibido": 50},
}


@pytest.fixture(scope="module")
def alerta(app):
    r = app.cliente.post("/alertas", json=NUEVA, headers=_h("sup_a"))
    assert r.status_code == 200, r.text
    return r.json()["alerta_id"]


# ------------------------------------------------------------------------------
# Roles, identidad y permisos
# ------------------------------------------------------------------------------
def test_el_personal_no_crea_y_el_jefe_actua_como_supervisor(app, alerta):
    otra = {**NUEVA, "identificadores": [{"tipo": "placa", "valor": "AAA111"}], "incidente": None}
    assert app.cliente.post("/alertas", json=otra, headers=_h("pers_a")).status_code == 403
    assert app.cliente.post("/alertas", json=otra, headers=_h("raro_a")).status_code == 403   # rol desconocido = personal
    r = app.cliente.post("/alertas", json=otra, headers=_h("jefe_a"))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("campo", ["usuario", "email", "rol", "registrado_por", "taller_id"])
def test_el_cuerpo_no_puede_traer_quien_opera(app, alerta, campo):
    cuerpo = {**NUEVA, campo: "a0000000-0000-0000-0000-00000000000b"}
    assert app.cliente.post("/alertas", json=cuerpo, headers=_h("pers_a")).status_code == 422
    r = app.cliente.post(f"/alertas/{alerta}/identidad", json={"decision": "otra", "placa": PLACA, campo: "x"},
                         headers=_h("pers_a"))
    assert r.status_code == 422


def test_quien_registra_es_siempre_el_de_la_sesion(app, alerta):
    fila = _uno(app.falso, "select activada_por::text, activada_por_email from public.alertas_cliente where id = %s", alerta)
    assert fila == (USUARIOS["sup_a"][0], "sup.a@taller.com")


def test_el_personal_no_ve_la_lista_ni_el_detalle(app, alerta):
    assert app.cliente.get("/alertas", headers=_h("pers_a")).status_code == 403
    assert app.cliente.get(f"/alertas/{alerta}", headers=_h("pers_a")).status_code == 403
    assert app.cliente.get("/alertas", headers=_h("sup_a")).status_code == 200


def test_el_superadmin_no_opera_alertas_de_un_taller(app, alerta):
    assert app.cliente.get("/alertas/verificar", params={"cedula": CEDULA}, headers=_h("admin")).status_code == 403
    assert app.cliente.get(f"/alertas/{alerta}", headers=_h("admin")).status_code == 403


# ------------------------------------------------------------------------------
# Identificación y minimización
# ------------------------------------------------------------------------------
def _verificar(app, token="pers_a", **datos):
    r = app.cliente.get("/alertas/verificar", params=datos, headers=_h(token))
    assert r.status_code == 200, r.text
    return r.json()["alertas"]


def test_cedula_valida_atribuye_y_muestra_los_hechos(app, alerta):
    [a] = _verificar(app, cedula=CEDULA)
    assert a["resultado"] == "atribuida" and a["saldo_pendiente"] == 70.0
    assert a["incidentes"] == 1 and "puntaje" not in a and "fuerza" not in a


def test_solo_la_placa_es_vehiculo_sin_montos(app, alerta):
    [a] = _verificar(app, placa=PLACA, cedula="1710034065")
    assert a["resultado"] == "vehiculo"
    assert set(a) == {"alerta_id", "nombre", "resultado", "mensaje", "datos_coincidentes"}


def test_telefono_usado_por_dos_cedulas_no_es_confiable(app, alerta):
    # Las órdenes 90 y 91 del taller A tienen ese teléfono con dos cédulas válidas
    [a] = _verificar(app, telefono=TELEFONO)
    assert a["resultado"] == "posible" and "saldo_pendiente" not in a


def test_telefono_con_otra_cedula_es_ambigua(app, alerta):
    [a] = _verificar(app, telefono=TELEFONO, cedula="1710034065")
    assert a["resultado"] == "ambigua"


def test_nombre_solo_es_posible_y_con_otra_cedula_se_descarta(app, alerta):
    [a] = _verificar(app, nombre="JUAN PEREZ")
    assert a["resultado"] == "posible"
    assert _verificar(app, nombre="Juan Perez", cedula="1710034065") == []


def test_ultimos_8_digitos_solo_dan_posible(app, alerta):
    [a] = _verificar(app, telefono="91234567 ext")
    assert a["resultado"] == "posible" and a["datos_coincidentes"] == ["últimos 8 dígitos del teléfono"]


def test_cedula_con_digito_verificador_invalido_no_coincide_ni_se_guarda(app, alerta):
    assert _verificar(app, cedula="0912345678") == []
    mala = {**NUEVA, "identificadores": [{"tipo": "cedula", "valor": "0912345678"}], "incidente": None}
    assert app.cliente.post("/alertas", json=mala, headers=_h("sup_a")).status_code == 400


def test_aislamiento_entre_talleres(app, alerta):
    assert _verificar(app, token="jefe_b", cedula=CEDULA, placa=PLACA, telefono=TELEFONO) == []
    assert app.cliente.get(f"/alertas/{alerta}", headers=_h("jefe_b")).status_code == 404


def test_verificacion_de_identidad_en_la_ficha(app, alerta):
    r = app.cliente.post(f"/alertas/{alerta}/identidad", json={"decision": "misma", "placa": PLACA},
                         headers=_h("pers_a"))
    assert r.status_code == 200, r.text
    assert r.json()["alerta"]["resultado"] == "atribuida" and r.json()["alerta"]["saldo_pendiente"] == 70.0
    fila = _uno(app.falso, "select tipo, origen, resultado_identificacion, usuario::text from public.alerta_confirmaciones "
                           "where alerta_id = %s order by id desc limit 1", alerta)
    assert fila == ("identidad_confirmada", "ficha", "vehiculo", USUARIOS["pers_a"][0])
    # Con una cédula atribuida no hay nada que verificar: no sirve para revelar alertas
    r = app.cliente.post(f"/alertas/{alerta}/identidad", json={"decision": "misma", "cedula": CEDULA},
                         headers=_h("pers_a"))
    assert r.status_code == 404


# ------------------------------------------------------------------------------
# Niveles y Geor IA (revisar_ingreso con las alertas reales)
# ------------------------------------------------------------------------------
def test_cambiar_nivel_exige_justificacion(app, alerta):
    r = app.cliente.patch(f"/alertas/{alerta}", json={"nivel": "autorizacion_supervisor"}, headers=_h("sup_a"))
    assert r.status_code == 400


def test_ingreso_nivel_2_con_personal_y_supervisor(app, alerta):
    from backend.servicios import alertas as servicio_alertas
    from backend.servicios.acceso import UsuarioTaller

    r = app.cliente.patch(f"/alertas/{alerta}", json={"nivel": "autorizacion_supervisor",
                                                       "motivo_nivel": "Reincidente: segunda deuda sin pagar"},
                          headers=_h("sup_a"))
    assert r.status_code == 200, r.text
    orden = {"vehiculo": PLACA, "cedula": CEDULA, "cliente": "Juan Perez"}
    alertas = servicio_alertas.alertas_de_orden(TALLER_A, orden)
    personal = UsuarioTaller(USUARIOS["pers_a"][0], "pers.a@taller.com", "personal", TALLER_A)
    supervisor = UsuarioTaller(USUARIOS["sup_a"][0], "sup.a@taller.com", "supervisor", TALLER_A)

    resp, _, constancias = servicio_alertas.revisar_ingreso(alertas, personal, None, None, None)
    assert resp["status"] == "requiere_autorizacion" and constancias == []

    resp, estado, _ = servicio_alertas.revisar_ingreso(alertas, supervisor, None, None, None)
    assert resp["status"] == "confirmar_alerta" and resp["alertas"][0]["paso"] == "autorizacion"
    resp, estado, constancias = servicio_alertas.revisar_ingreso(alertas, supervisor, estado, None, [alerta])
    assert resp is None
    servicio_alertas.registrar_constancias(TALLER_A, supervisor, constancias, 7001)
    fila = _uno(app.falso, "select tipo, capacidad, mensaje_id from public.alerta_confirmaciones "
                           "where alerta_id = %s order by id desc limit 1", alerta)
    assert fila == ("autorizacion", "supervisor", 7001)

    # Si la base no aceptara la autorización (p. ej. un personal), no se guarda nada
    with pytest.raises(Exception):
        servicio_alertas.registrar_constancias(TALLER_A, personal, constancias, 7002)
    assert _uno(app.falso, "select count(*) from public.alerta_confirmaciones where mensaje_id = 7002")[0] == 0

    # Volver a nivel 1 para el resto de pruebas
    app.cliente.patch(f"/alertas/{alerta}", json={"nivel": "confirmacion",
                                                   "motivo_nivel": "Se volvió a nivel 1 tras el pago acordado"},
                      headers=_h("sup_a"))


# ------------------------------------------------------------------------------
# Deudas, teléfonos e inmutabilidad
# ------------------------------------------------------------------------------
def test_abonos_y_deuda_saldada(app, alerta):
    origen = _uno(app.falso, "select origen_id from public.alerta_incidentes where alerta_id = %s", alerta)[0]
    r = app.cliente.post(f"/alertas/deudas/{origen}/movimientos", json={"tipo": "abono", "monto": 100}, headers=_h("sup_a"))
    assert r.status_code == 400            # supera el saldo de 70
    assert app.cliente.post(f"/alertas/deudas/{origen}/movimientos", json={"tipo": "abono", "monto": 20},
                            headers=_h("pers_a")).status_code == 403
    r = app.cliente.post(f"/alertas/deudas/{origen}/movimientos", json={"tipo": "abono", "monto": 70}, headers=_h("sup_a"))
    assert r.status_code == 200 and r.json()["estado"] == "saldado"
    assert _uno(app.falso, "select count(*) from public.alerta_eventos where alerta_id = %s and tipo = 'deuda_saldada'",
                alerta)[0] == 1
    d = app.cliente.get(f"/alertas/{alerta}", headers=_h("sup_a")).json()
    assert d["deudas"][0]["estado"] == "saldado" and d["deudas"][0]["saldo"] == 0


def test_telefono_compartido_y_retiro_con_motivo(app, alerta):
    ident = _uno(app.falso, "select id from public.alerta_identificadores where alerta_id = %s and tipo = 'telefono'", alerta)[0]
    assert app.cliente.post(f"/alertas/identificadores/{ident}/compartido", json={"compartido": True, "motivo": "x"},
                            headers=_h("sup_a")).status_code == 422
    r = app.cliente.post(f"/alertas/identificadores/{ident}/compartido",
                         json={"compartido": True, "motivo": "Lo usa toda la familia"}, headers=_h("sup_a"))
    assert r.status_code == 200
    r = app.cliente.post(f"/alertas/identificadores/{ident}/retirar",
                         json={"causa": "cambio_propietario", "motivo": "El número ahora es de otra persona"},
                         headers=_h("sup_a"))
    assert r.status_code == 200
    assert _verificar(app, telefono=TELEFONO) == []


def test_correccion_conserva_la_version_original(app, alerta):
    inc = _uno(app.falso, "select id from public.alerta_incidentes where alerta_id = %s order by id limit 1", alerta)[0]
    r = app.cliente.post(f"/alertas/incidentes/{inc}/correccion",
                         json={"descripcion": "Se acordaron 120 dólares; pagó 50 en efectivo el mismo día.",
                               "motivo_correccion": "Se aclara la forma de pago"}, headers=_h("sup_a"))
    assert r.status_code == 200, r.text
    d = app.cliente.get(f"/alertas/{alerta}", headers=_h("sup_a")).json()
    assert [v["vigente"] for v in d["incidentes"]] == [False, True]


def test_descripciones_con_insultos_o_datos_se_rechazan(app, alerta):
    base = {"categoria": "otro", "fecha_incidente": "2026-11-01"}
    for texto in ("El cliente es un ladrón y no pagó nada", "No pagó, su cédula es 0912345675 y no contesta",
                  "No pagó porque dice que está enfermo de diabetes"):
        r = app.cliente.post(f"/alertas/{alerta}/incidentes", json={**base, "descripcion": texto}, headers=_h("sup_a"))
        assert r.status_code == 400, texto
    r = app.cliente.post(f"/alertas/{alerta}/incidentes",
                         json={**base, "descripcion": "Retiró el vehículo sin firmar la orden de salida."},
                         headers=_h("sup_a"))
    assert r.status_code == 200


# ------------------------------------------------------------------------------
# Revisión anual, solicitudes del titular y funciones del superadmin
# ------------------------------------------------------------------------------
def test_revision_anual(app, alerta):
    r = app.cliente.post(f"/alertas/{alerta}/revision", json={"nota": "Sigue vigente"}, headers=_h("sup_a"))
    assert r.status_code == 200 and r.json()["proxima_revision"]


def test_superadmin_solo_ve_conteos_y_la_purga_esta_bloqueada(app, alerta):
    r = app.cliente.get("/admin/alertas/conteos", headers=_h("admin"))
    assert r.status_code == 200
    fila = next(t for t in r.json()["talleres"] if t["taller_id"] == TALLER_A)
    assert set(fila) == {"taller_id", "activas", "inactivas", "revision_vencida", "solicitudes_abiertas"}
    assert app.cliente.get("/admin/alertas/conteos", headers=_h("sup_a")).status_code == 403
    assert app.cliente.post("/admin/alertas/purga", headers=_h("admin")).status_code == 403
    r = app.cliente.post("/admin/alertas/politica", json={"dias_revision": 365, "dias_gracia_revision": 30,
                                                          "meses_inactiva": 24, "anios_tope_deuda": 5,
                                                          "purga_activa": True}, headers=_h("admin"))
    assert r.status_code == 422            # sin validación legal no se activa


def test_solicitud_de_eliminacion_de_punta_a_punta(app, alerta):
    h = _h("sup_a")
    r = app.cliente.post("/alertas/solicitudes", json={"tipo": "eliminacion", "recibida_en": "2026-12-01",
                                                       "referencia": "Presencial en el taller, cédula verificada",
                                                       "alerta_id": alerta}, headers=h)
    assert r.status_code == 200, r.text
    sid = r.json()["solicitud_id"]
    assert app.cliente.post("/alertas/solicitudes", json={"tipo": "acceso", "recibida_en": "2026-12-01",
                                                          "referencia": "Llamó desde el 0991234567"},
                            headers=h).status_code == 400
    assert app.cliente.get("/alertas/titular", params={"cedula": CEDULA}, headers=h).json()["alertas"][0]["id"] == alerta
    # Aprobar sin resolución se rechaza; el superadmin no puede ejecutar algo no aprobado
    assert app.cliente.post(f"/alertas/solicitudes/{sid}/estado", json={"estado": "aprobada"}, headers=h).status_code == 400
    assert app.cliente.post(f"/admin/alertas/solicitudes/{sid}/eliminar", headers=_h("admin")).status_code == 400
    r = app.cliente.post(f"/alertas/solicitudes/{sid}/estado",
                         json={"estado": "aprobada", "resolucion": "Procede: no hay reclamo pendiente"}, headers=h)
    assert r.status_code == 200, r.text
    r = app.cliente.post(f"/admin/alertas/solicitudes/{sid}/eliminar", headers=_h("admin"))
    assert r.status_code == 200 and r.json()["filas_borradas"] > 0
    assert _uno(app.falso, "select count(*) from public.alertas_cliente where id = %s", alerta)[0] == 0
    assert _uno(app.falso, "select causa from public.alertas_eliminadas where alerta_id = %s", alerta)[0] == "solicitud_titular"
    s = app.cliente.get("/alertas/solicitudes", headers=h).json()["solicitudes"]
    assert next(x for x in s if x["id"] == sid)["estado"] == "atendida"


# ------------------------------------------------------------------------------
# Cambio de rol
# ------------------------------------------------------------------------------
def test_cambio_de_rol_revoca_sesiones_y_deja_historial(app):
    personal = USUARIOS["pers_a"][0]
    url = f"/admin/talleres/{TALLER_A}/usuarios/{personal}/rol"
    assert app.cliente.post(url, json={"rol": "superadmin", "motivo": "Prueba de rol"}, headers=_h("admin")).status_code == 422
    assert app.cliente.post(url, json={"rol": "supervisor", "motivo": "Prueba"}, headers=_h("sup_a")).status_code == 403
    r = app.cliente.post(url, json={"rol": "supervisor", "motivo": "Ahora coordina el turno"}, headers=_h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["sesiones_revocadas"] == 2
    fila = _uno(app.falso, "select rol_anterior, rol_nuevo, cambiado_por::text from public.usuarios_roles_historial "
                           "where usuario_id = %s", personal)
    assert fila == ("personal", "supervisor", USUARIOS["admin"][0])
    admin_id = USUARIOS["admin"][0]
    r = app.cliente.post(f"/admin/talleres/{TALLER_A}/usuarios/{admin_id}/rol",
                         json={"rol": "personal", "motivo": "Intento indebido"}, headers=_h("admin"))
    assert r.status_code == 400          # una cuenta no cambia su propio rol (y nunca un superadmin)


def test_los_logs_no_contienen_datos_personales(app, capsys):
    """Repite operaciones que escriben en el log y revisa todo lo impreso en el módulo."""
    from backend.servicios import alertas as servicio_alertas
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        servicio_alertas.tarea_diaria()
        app.cliente.get("/alertas/verificar", params={"cedula": CEDULA, "telefono": TELEFONO, "nombre": "Juan Perez"},
                        headers=_h("pers_a"))
        app.cliente.post("/alertas", json={**NUEVA, "identificadores": [{"tipo": "cedula", "valor": CEDULA}] * 2},
                         headers=_h("sup_a"))
    texto = salida.getvalue() + capsys.readouterr().out
    assert not any(d in texto for d in DATOS_PERSONALES), texto
