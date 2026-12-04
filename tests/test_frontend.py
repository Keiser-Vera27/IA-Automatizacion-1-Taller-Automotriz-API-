"""
Reglas del frontend: cada página carga un solo módulo de entrada y ningún
módulo publica cosas en window por su cuenta (solo main.js, de forma explícita).
"""
import pathlib
import re

STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"


def test_cada_pagina_carga_solo_su_modulo_de_entrada():
    for html, carpeta in (("index.html", "js"), ("admin.html", "admin")):
        texto = (STATIC / html).read_text(encoding="utf-8")
        # Las librerías de terceros servidas localmente (static/vendor/) no cuentan
        propios = re.findall(r'<script[^>]*src="(?!https?:|vendor/)([^"]+)"', texto)
        assert len(propios) == 1 and propios[0].startswith(f"{carpeta}/main.js"), propios
        assert 'type="module"' in texto


def test_los_modulos_no_publican_en_window_por_su_cuenta():
    # onload es un evento; los otros dos guardan datos de una ventana abierta
    permitidos = {"window.onload", "window._planesModal", "window._cotizacionesOrden"}
    fuera = []
    for archivo in list((STATIC / "js").glob("*.js")) + list((STATIC / "admin").glob("*.js")):
        if archivo.name == "main.js":
            continue
        for n, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"window\.([A-Za-z_]\w*)\s*=(?!=)", linea):
                if f"window.{m.group(1)}" not in permitidos:
                    fuera.append(f"{archivo.relative_to(STATIC)}:{n}: {linea.strip()}")
    assert not fuera, "Solo main.js expone funciones en window:\n" + "\n".join(fuera)


def test_cada_modulo_declara_sus_dependencias():
    """Ningún archivo usa 'import' implícito: si importa algo, viene de un archivo que existe."""
    for carpeta in ("js", "admin"):
        nombres = {p.name for p in (STATIC / carpeta).glob("*.js")}
        for archivo in (STATIC / carpeta).glob("*.js"):
            for origen in re.findall(r"from '\./([^']+)'", archivo.read_text(encoding="utf-8")):
                assert origen in nombres, f"{archivo.name} importa {origen}, que no existe"
