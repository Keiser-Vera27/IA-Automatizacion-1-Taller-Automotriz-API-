"""
Pruebas de seguridad: acceso a las rutas, aislamiento por taller, encabezados,
CORS, archivos subidos y exportaciones a Excel.
"""
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from backend.repositorios import talleres as repo_talleres
from backend.repositorios import usuarios as repo_usuarios
from backend.servicios import legal as servicio_legal
from backend.servicios import modulos as servicio_modulos
from backend.servicios.inventario import texto_seguro_para_excel

cliente = TestClient(main.app, raise_server_exceptions=False)
PUBLICAS = {"/login", "/publico/cotizaciones/{token}", "/publico/cotizaciones/{token}/responder"}


def rutas_de_la_api():
    for ruta, metodos in main.app.openapi()["paths"].items():
        for metodo in metodos:
            yield metodo.upper(), ruta


def url(ruta):
    return re.sub(r"\{[^}]+\}", "1", ruta)


API = main.app.openapi()


def ejemplo(esquema):
    """Cuerpo mínimo válido según el esquema, para que la petición llegue a la
    ruta (si no, FastAPI responde 422 antes de revisar la sesión)."""
    defs = API.get("components", {}).get("schemas", {})
    if "$ref" in esquema:
        return ejemplo(defs[esquema["$ref"].split("/")[-1]])
    if "anyOf" in esquema:
        return ejemplo([s for s in esquema["anyOf"] if s.get("type") != "null"][0])
    if "enum" in esquema:
        return esquema["enum"][0]
    if "default" in esquema:
        return esquema["default"]
    tipo = esquema.get("type")
    if tipo == "object":
        return {k: ejemplo(v) for k, v in esquema.get("properties", {}).items() if k in esquema.get("required", [])}
    if tipo == "array":
        return [ejemplo(esquema.get("items", {}))] * esquema.get("minItems", 0)
    if tipo in ("integer", "number"):
        return max(1, esquema.get("minimum", 1))
    if tipo == "boolean":
        return True
    if esquema.get("format") == "email":
        return "a@b.com"
    return "x" * max(1, esquema.get("minLength", 1))


def cuerpo(metodo, ruta):
    operacion = API["paths"][ruta][metodo.lower()]
    extra = {"params": {p["name"]: "2026-01-01" for p in operacion.get("parameters", [])
                        if p["in"] == "query" and p.get("required")}}
    contenido = operacion.get("requestBody", {}).get("content", {})
    if "application/json" in contenido:
        extra["json"] = ejemplo(contenido["application/json"]["schema"])
    if "multipart/form-data" in contenido:
        extra["files"] = {"archivo": ("a.xlsx", b"x", "application/octet-stream")}
    return extra


@pytest.mark.parametrize("metodo, ruta", [r for r in rutas_de_la_api() if r[1] not in PUBLICAS])
def test_toda_ruta_privada_exige_sesion(metodo, ruta):
    r = cliente.request(metodo, url(ruta), **cuerpo(metodo, ruta))
    assert r.status_code == 401, f"{metodo} {ruta} respondió {r.status_code} sin token"


@pytest.fixture
def usuario(monkeypatch):
    """Simula el usuario dueño del token (sin llamar a Supabase)."""
    def configurar(rol="jefe", taller_id="t1", email="jefe@taller.com", acepto_legales=True):
        meta = {"rol": rol, **({"taller_id": taller_id} if taller_id else {})}
        monkeypatch.setattr(repo_usuarios, "obtener_usuario",
                            lambda token: SimpleNamespace(id="u1", app_metadata=meta, email=email))
        monkeypatch.setattr(servicio_legal, "esta_al_dia", lambda uid: acepto_legales)
        monkeypatch.setattr(repo_usuarios, "cliente_del_usuario", lambda token: object())
        monkeypatch.setattr(repo_talleres, "estado_suscripcion",
                            lambda t: [{"estado_pago": "activo", "fecha_vencimiento": "2099-01-01"}])
    return configurar


@pytest.mark.parametrize("metodo, ruta", [r for r in rutas_de_la_api() if r[1].startswith("/admin")])
def test_un_jefe_de_taller_no_entra_al_panel_admin(usuario, metodo, ruta):
    usuario(rol="jefe")
    r = cliente.request(metodo, url(ruta), headers={"Authorization": "Bearer x"}, **cuerpo(metodo, ruta))
    assert r.status_code == 403


def test_el_taller_sale_solo_del_token_nunca_del_correo(usuario, monkeypatch):
    """Una cuenta sin taller asignado no entra aunque su correo sea el de un taller."""
    usuario(taller_id=None, email="correo-del-taller@ejemplo.com")
    monkeypatch.setattr(repo_talleres, "buscar_por_email", lambda e: [{"id": "t1"}], raising=False)
    r = cliente.get("/mi-taller", headers={"Authorization": "Bearer x"})
    assert r.status_code == 403


def test_suscripcion_vencida_bloquea(usuario, monkeypatch):
    usuario()
    monkeypatch.setattr(repo_talleres, "estado_suscripcion",
                        lambda t: [{"estado_pago": "activo", "fecha_vencimiento": "2020-01-01"}])
    assert cliente.get("/mi-taller", headers={"Authorization": "Bearer x"}).status_code == 402


def test_sin_aceptar_terminos_no_hay_datos(usuario):
    """Términos y Privacidad sin aceptar: la API no entrega datos (428)."""
    usuario(acepto_legales=False)
    assert cliente.get("/mi-taller", headers={"Authorization": "Bearer x"}).status_code == 428


def test_la_pantalla_de_aceptacion_funciona_antes_de_aceptar(usuario, monkeypatch):
    usuario(acepto_legales=False)
    monkeypatch.setattr(servicio_legal, "pendientes", lambda uid: ["terminos", "privacidad"])
    r = cliente.get("/legal/estado", headers={"Authorization": "Bearer x"})
    assert r.status_code == 200 and r.json()["pendientes"] == ["terminos", "privacidad"]


def test_encabezados_de_seguridad():
    r = cliente.get("/web/")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "no-referrer"


def test_cors_no_acepta_cualquier_sitio():
    r = cliente.options("/login", headers={"Origin": "https://sitio-malicioso.com",
                                           "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") != "https://sitio-malicioso.com"
    assert r.headers.get("access-control-allow-origin") != "*"


def test_excel_de_mas_de_5_mb_se_rechaza(usuario, monkeypatch):
    usuario()
    monkeypatch.setattr(servicio_modulos, "exigir_modulo", lambda *a: None)
    monkeypatch.setattr("backend.api.inventario.exigir_modulo", lambda *a: None)
    grande = b"0" * (5 * 1024 * 1024 + 10)
    r = cliente.post("/importar-inventario", headers={"Authorization": "Bearer x"},
                     files={"archivo": ("inv.xlsx", grande, "application/octet-stream")})
    assert r.status_code == 413


@pytest.mark.parametrize("valor, esperado", [
    ("=HYPERLINK(\"http://x\")", "'=HYPERLINK(\"http://x\")"),
    ("+593 99", "'+593 99"),
    ("@SUMA(A1)", "'@SUMA(A1)"),
    ("Filtro de aceite", "Filtro de aceite"),
    (-5, -5),                                   # los números no cambian
])
def test_texto_de_excel_no_se_abre_como_formula(valor, esperado):
    assert texto_seguro_para_excel(valor) == esperado
