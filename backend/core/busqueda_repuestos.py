"""
Búsqueda tolerante de repuestos (sin red: funciones puras).

La búsqueda de texto completo de la base (buscar_repuestos_flexible) exige que
TODAS las palabras coincidan y no entiende tildes ni abreviaturas: con
"cuerpos de aceleracion para chev spark" no encuentra nada aunque el repuesto
esté en stock. Cuando esa búsqueda no devuelve nada, se usa esta:

- Sin tildes ni mayúsculas ("aceleracion" = "aceleración").
- Plurales y raíces ("cuerpos" = "cuerpo") por prefijo común.
- Abreviaturas por prefijo ("chev" = "chevrolet").
- Coincidencia parcial: gana el repuesto que coincide con más palabras, y se
  informa qué palabras no aparecieron en ningún lado.
"""

import re
import unicodedata

# Palabras de la pregunta que no describen al repuesto
PALABRAS_VACIAS = {
    "a", "al", "algun", "alguna", "con", "cual", "cuales", "cuanto", "cuanta", "cuantos", "cuantas",
    "de", "del", "dame", "disponemos", "disponible", "disponibles", "el", "en", "es", "esta", "estan",
    "existe", "existen", "hay", "la", "las", "lo", "los", "me", "mi", "nos", "o", "para", "por",
    "precio", "que", "queda", "quedan", "repuesto", "repuestos", "se", "stock", "inventario",
    "tenemos", "tengo", "tiene", "tienes", "un", "una", "unas", "unos", "y", "busca", "buscar",
    "ver", "cuesta", "vale", "sirve", "sirven", "compatible", "compatibles",
}

# Valores que significan "no se sabe para qué vehículo es"
APLICACIONES_VACIAS = {"", "general", "n/a", "na", "s/a", "varios", "universal"}


def _normalizar(texto) -> str:
    sin_tildes = unicodedata.normalize("NFD", str(texto or "").lower())
    sin_tildes = "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9.]+", " ", sin_tildes).strip()


def palabras_de_busqueda(termino: str) -> list[str]:
    """Palabras útiles de la búsqueda, sin repetir y sin palabras vacías."""
    vistas, salida = set(), []
    for p in _normalizar(termino).split():
        p = p.strip(".")
        if len(p) >= 2 and p not in PALABRAS_VACIAS and p not in vistas:
            vistas.add(p)
            salida.append(p)
    return salida


def _coinciden(buscada: str, palabra: str) -> bool:
    """'cuerpos'~'cuerpo', 'chev'~'chevrolet', 'aceleracion'~'aceleracion'."""
    if buscada == palabra:
        return True
    if len(buscada) >= 3 and palabra.startswith(buscada):          # abreviatura: chev -> chevrolet
        return True
    comun = 0
    for a, b in zip(buscada, palabra):
        if a != b:
            break
        comun += 1
    # Misma raíz (plural, género): largo parecido y solo difiere la última letra o dos.
    # "cuerpos"~"cuerpo", "bujias"~"bujia"; pero "bomba" NO ~ "bombillo".
    corta = min(len(buscada), len(palabra))
    return corta >= 4 and abs(len(buscada) - len(palabra)) <= 2 and comun >= corta - 1


def es_aplicacion_vacia(aplicacion) -> bool:
    return _normalizar(aplicacion).replace(" ", "") in {a.replace(" ", "") for a in APLICACIONES_VACIAS}


def ordenar_por_parecido(repuestos: list[dict], termino: str, limite: int = 15) -> dict:
    """Repuestos que más se parecen a la búsqueda.
    Devuelve {"resultados": [...], "palabras_sin_coincidencia": [...]}: solo los que
    coinciden con el máximo de palabras, y las palabras que no aparecieron en ellos."""
    buscadas = palabras_de_busqueda(termino)
    if not buscadas:
        return {"resultados": [], "palabras_sin_coincidencia": []}

    puntuados = []
    for r in repuestos:
        codigo = _normalizar(r.get("codigo")).replace(" ", "")
        palabras = _normalizar(" ".join(str(r.get(c) or "") for c in ("nombre", "marca", "aplicacion", "codigo"))).split()
        acertadas = [b for b in buscadas if b == codigo or any(_coinciden(b, p) for p in palabras)]
        if acertadas:
            # El código exacto pesa más que cualquier palabra suelta
            puntos = len(acertadas) + (len(buscadas) if codigo in buscadas else 0)
            puntuados.append((puntos, acertadas, r))
    if not puntuados:
        return {"resultados": [], "palabras_sin_coincidencia": buscadas}

    mejor = max(p for p, _, _ in puntuados)
    ganadores = [(a, r) for p, a, r in puntuados if p == mejor]
    ganadores.sort(key=lambda x: str(x[1].get("nombre") or ""))
    acertadas_por_todos = set(buscadas).intersection(*(set(a) for a, _ in ganadores))
    return {
        "resultados": [r for _, r in ganadores[:limite]],
        "palabras_sin_coincidencia": [b for b in buscadas if b not in acertadas_por_todos],
    }
