"""
Aceptación de Términos y Privacidad: dos casillas obligatorias, versión vigente
y registro con quién, cuándo, texto, IP y navegador. Sin red: el repositorio
se reemplaza por una lista en memoria.
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.legal import TEXTOS_CASILLAS, VERSIONES_LEGALES
from backend.repositorios import aceptaciones as repo_aceptaciones
from backend.servicios import legal

USUARIO = SimpleNamespace(id="u-1", email="dueno@taller.com")


@pytest.fixture
def registro(monkeypatch):
    filas = []
    monkeypatch.setattr(repo_aceptaciones, "registrar", lambda nuevas: filas.extend(nuevas) or nuevas)
    monkeypatch.setattr(repo_aceptaciones, "del_usuario",
                        lambda uid: [f for f in filas if f["usuario_id"] == uid])
    legal._al_dia.clear()
    return filas


def test_usuario_nuevo_tiene_ambos_documentos_pendientes(registro):
    assert legal.estado("u-1")["pendientes"] == ["terminos", "privacidad"]
    assert legal.esta_al_dia("u-1") is False


def test_aceptar_guarda_una_fila_por_documento_con_su_prueba(registro):
    legal.aceptar(USUARIO, "t-1", dict(VERSIONES_LEGALES), "190.1.2.3", "Mozilla/5.0")
    assert {f["documento"] for f in registro} == {"terminos", "privacidad"}
    for f in registro:
        assert f["version"] == VERSIONES_LEGALES[f["documento"]]
        assert f["texto_aceptado"] == TEXTOS_CASILLAS[f["documento"]]
        assert f["ip"] == "190.1.2.3" and f["user_agent"] == "Mozilla/5.0" and f["taller_id"] == "t-1"
    assert legal.esta_al_dia("u-1") and legal.estado("u-1")["pendientes"] == []


def test_una_sola_casilla_no_alcanza(registro):
    with pytest.raises(HTTPException) as e:
        legal.aceptar(USUARIO, "t-1", {"terminos": VERSIONES_LEGALES["terminos"]}, None, None)
    assert e.value.status_code == 422 and registro == []


def test_version_vieja_se_rechaza(registro):
    with pytest.raises(HTTPException) as e:
        legal.aceptar(USUARIO, "t-1", {d: "2020-01-01" for d in VERSIONES_LEGALES}, None, None)
    assert e.value.status_code == 409 and registro == []


def test_nueva_version_pide_aceptar_de_nuevo(registro, monkeypatch):
    legal.aceptar(USUARIO, "t-1", dict(VERSIONES_LEGALES), None, None)
    monkeypatch.setitem(VERSIONES_LEGALES, "privacidad", "2099-01-01")
    assert legal.estado("u-1")["pendientes"] == ["privacidad"]
    assert legal.esta_al_dia("u-1") is False


def test_si_la_tabla_no_existe_no_bloquea_al_taller(monkeypatch):
    def falla(uid):
        raise RuntimeError("relation aceptaciones_legales does not exist")
    monkeypatch.setattr(repo_aceptaciones, "del_usuario", falla)
    legal._al_dia.clear()
    assert legal.esta_al_dia("u-9") is True
    assert legal.estado("u-9")["pendientes"] == []
