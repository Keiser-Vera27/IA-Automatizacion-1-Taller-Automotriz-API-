"""
Las 14 vulnerabilidades típicas de una app hecha con IA, probadas contra esta.
Cada prueba lleva el número de la lista. Las que ya cubre otro archivo se
indican al final (1, 2, 6, 8 en test_seguridad.py).
"""
import io
import re
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from backend.core import limites
from backend.modelos.ordenes import (DevolucionInventario, GastoTaller, RepuestoInventario,
                                     RepuestoUsado, TrabajoTaller)
from backend.modelos.servicios import NuevoServicio
from backend.repositorios import usuarios as repo_usuarios
from backend.servicios import inventario as servicio_inventario

RAIZ = Path(__file__).resolve().parents[1]
cliente = TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def contadores_limpios():
    limites._registros.clear()
    yield
    limites._registros.clear()


# ---- 3 y 13. Ninguna clave en el navegador ni en el repositorio ---------------
PATRON_CLAVE = re.compile(r"(eyJhbGciOi[\w-]{20,}\.[\w-]{20,}|gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}"
                          r"|AIza[0-9A-Za-z_-]{30,}|service_role\"?\s*[:=]\s*\"ey)")


def test_3_13_no_hay_claves_en_archivos_del_repositorio():
    archivos = [a for a in subprocess.run(["git", "ls-files", "-z"], cwd=RAIZ, capture_output=True,
                                          text=True).stdout.split("\0") if a and (RAIZ / a).is_file()]
    con_clave = [a for a in archivos
                 if a.endswith((".py", ".js", ".html", ".json", ".md", ".yaml", ".yml", ".toml", ".txt", ".env.example"))
                 and PATRON_CLAVE.search((RAIZ / a).read_text(errors="ignore"))]
    assert con_clave == []


def test_13_env_esta_ignorado_por_git():
    for nombre in (".env", ".env.local", ".env.produccion", "llave.pem"):
        assert subprocess.run(["git", "check-ignore", "-q", nombre], cwd=RAIZ).returncode == 0, nombre
    assert subprocess.run(["git", "check-ignore", "-q", ".env.example"], cwd=RAIZ).returncode == 1


# ---- 4 y 5. Precios y cantidades que llegan desde un mensaje -------------------
def test_5_cantidades_negativas_no_mueven_stock_al_reves():
    assert RepuestoUsado(codigo="cac003", cantidad=-1).cantidad == 1          # usado: mínimo 1
    assert RepuestoUsado(codigo="cac003", cantidad=999999).cantidad == 1000   # tope
    assert DevolucionInventario(codigo="cac003", cantidad=-5).cantidad == 5
    ingreso = RepuestoInventario(codigo="x", nombre="x", marca="x", cantidad="-3", costo="-10", precio_venta="$-1")
    assert (ingreso.cantidad, ingreso.costo, ingreso.precio_venta) == (3, 10.0, 1.0)


def test_4_montos_negativos_o_absurdos_no_entran():
    orden = TrabajoTaller(vehiculo="GBA1234", cobro="-50")
    assert orden.cobro == 50.0
    assert TrabajoTaller(vehiculo="GBA1234", cobro=1e12).cobro == 0.0         # absurdo: se vuelve a pedir
    assert GastoTaller(monto="-20", motivo="x", vehiculo="N/A", responsable="x").monto == 20.0
    with pytest.raises(Exception):
        NuevoServicio(nombre_servicio="Cambio de aceite", precio_base=-30)


@pytest.mark.parametrize("valor", ["-5", -1, "1e9", "nan", "inf"])
def test_5_excel_con_numeros_invalidos_se_rechaza(valor):
    with pytest.raises(ValueError):
        servicio_inventario._a_numero(valor, entero=True, campo="cantidad")


# ---- 7 y 9. Fuerza bruta e intentos repetidos -----------------------------------
def test_9_login_se_bloquea_tras_5_intentos_fallidos(monkeypatch):
    def falla(email, password):
        raise Exception("credenciales")
    monkeypatch.setattr(repo_usuarios, "iniciar_sesion", falla)
    cuerpo = {"email": "jefe@taller.com", "password": "adivinando"}
    for _ in range(5):
        assert cliente.post("/login", json=cuerpo).status_code == 200
    bloqueado = cliente.post("/login", json=cuerpo)
    assert bloqueado.status_code == 429 and "Demasiados intentos" in bloqueado.json()["mensaje"]
    # Aunque ahora acierte, sigue bloqueado hasta que pase la ventana
    monkeypatch.setattr(repo_usuarios, "iniciar_sesion", lambda e, p: "token")
    assert cliente.post("/login", json=cuerpo).status_code == 429


def test_9_entrar_bien_reinicia_el_contador(monkeypatch):
    intentos = iter([Exception("x")] * 4 + ["token"] + [Exception("x")] * 4)

    def a_veces(email, password):
        r = next(intentos)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(repo_usuarios, "iniciar_sesion", a_veces)
    cuerpo = {"email": "jefe@taller.com", "password": "x"}
    codigos = [cliente.post("/login", json=cuerpo).status_code for _ in range(9)]
    assert 429 not in codigos


def test_7_9_cotizacion_publica_limita_por_ip():
    for _ in range(60):
        cliente.get("/publico/cotizaciones/no-existe")
    assert cliente.get("/publico/cotizaciones/no-existe").status_code == 429


# ---- 11. Script guardado en un dato (XSS) ----------------------------------------
JS = RAIZ / "static" / "js"


def test_11_escapar_html_escapa_comillas():
    fuente = (JS / "modal-aviso.js").read_text()
    cuerpo = fuente.split("export function escaparHTML", 1)[1].split("\n}", 1)[0]
    for caracter in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
        assert caracter in cuerpo


def test_11_ningun_onclick_lleva_json_sin_escapar():
    inseguros = []
    for archivo in list(JS.glob("*.js")) + list((RAIZ / "static" / "admin").glob("*.js")):
        for atributo in re.findall(r"on[a-z]+='[^']*'", archivo.read_text()):
            if "${JSON.stringify(" in atributo:
                inseguros.append(f"{archivo.name}: {atributo[:80]}")
    assert inseguros == []


# ---- 12. Subir algo que no es un Excel --------------------------------------------
def test_12_archivo_que_no_es_excel_se_rechaza():
    for contenido in (b"<script>alert(1)</script>", b"\x89PNG\r\n\x1a\n" + b"0" * 100, b"PK\x03\x04no-es-un-zip"):
        with pytest.raises(Exception) as e:
            servicio_inventario._exigir_xlsx_real(contenido)
        assert e.value.status_code == 400


def test_12_zip_bomba_se_rechaza(monkeypatch):
    monkeypatch.setattr(servicio_inventario, "TAMANO_MAXIMO_DESCOMPRIMIDO", 1000)
    datos = io.BytesIO()
    with zipfile.ZipFile(datos, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("xl/workbook.xml", "0" * 50000)        # se comprime a casi nada
    with pytest.raises(Exception) as e:
        servicio_inventario._exigir_xlsx_real(datos.getvalue())
    assert e.value.status_code == 413


# ---- 10. Prompt injection: la IA no elige el taller --------------------------------
def test_10_la_ia_no_puede_cambiar_el_taller_de_una_consulta():
    fuente = (RAIZ / "backend" / "ia" / "analista.py").read_text()
    # El taller de la sesión se agrega DESPUÉS de los argumentos de la IA y los pisa
    assert '{**args, "_taller_id": taller_id}' in fuente


# 1, 2, 6 y 8 (admin, ids de otro taller, pagos, rol al registrarse) están en
# test_seguridad.py: test_un_jefe_de_taller_no_entra_al_panel_admin,
# test_el_taller_sale_solo_del_token_nunca_del_correo y test_toda_ruta_privada_exige_sesion.
