"""
Limpieza de datos escritos a mano o por la IA: placas, nombres,
teléfonos, cédula/RUC, kilometraje y métodos de pago. Funciones puras, sin base de datos.
"""

import re

def normalizar_placa(texto: str) -> str:
    """
    Deja la placa en un formato único: mayúsculas, sin espacios ni guiones.
    """
    if not texto:
        return texto
    return re.sub(r"[\s\-]", "", texto).upper().strip()


def normalizar_nombre_tecnico(nombre: str) -> str:
    """
    Normaliza el nombre de un técnico para poder cruzarlo entre tablas
    (reparaciones.oficial vs tecnicos.nombre) sin que un espacio extra,
    mayúscula distinta o tilde perdida haga que la comisión salga en 0.0
    aunque el técnico sí exista en la tabla.
    """
    return re.sub(r"\s+", " ", str(nombre or "")).strip().casefold()

def normalizar_telefono_ec(telefono) -> tuple[str, bool]:
    """Celular ecuatoriano: '+593 99 123 4567' / '0991234567' -> ('0991234567', True).
    También acepta convencional de 9 dígitos (02xxxxxxx). Devuelve (valor, es_valido)."""
    digitos = re.sub(r"\D", "", str(telefono or ""))
    if digitos.startswith("593"):
        digitos = "0" + digitos[3:]
    if re.fullmatch(r"09\d{8}", digitos) or re.fullmatch(r"0[2-7]\d{7}", digitos):
        return digitos, True
    return str(telefono or "").strip(), False

def validar_identificacion_ec(valor) -> tuple[str, str]:
    """Cédula (10 dígitos, con dígito verificador) o RUC (13 dígitos).
    Pasaportes de extranjeros (letras y números) se aceptan tal cual.
    Devuelve (valor_limpio, mensaje_error) — mensaje vacío si es válido."""
    texto = re.sub(r"[\s.\-]", "", str(valor or ""))
    if not texto:
        return "", "falta"
    if not texto.isdigit():
        return texto, "" if re.fullmatch(r"[A-Za-z0-9]{5,15}", texto) else "formato no válido"
    if len(texto) == 13:
        return texto, ""
    if len(texto) != 10:
        return texto, "debe tener 10 dígitos (cédula) o 13 (RUC)"
    provincia, tercero = int(texto[:2]), int(texto[2])
    if not (1 <= provincia <= 24 or provincia == 30) or tercero >= 6:
        return texto, "cédula no válida"
    suma = 0
    for i, coef in enumerate([2, 1, 2, 1, 2, 1, 2, 1, 2]):
        prod = int(texto[i]) * coef
        suma += prod - 9 if prod > 9 else prod
    verificador = (10 - suma % 10) % 10
    return (texto, "") if verificador == int(texto[9]) else (texto, "cédula no válida (revisa los dígitos)")

def normalizar_kilometraje(valor) -> int | None:
    """'85.400 km' / '85,400' / '85400' -> 85400. None si no es un kilometraje válido."""
    digitos = re.sub(r"[^\d]", "", str(valor or ""))
    if not digitos:
        return None
    km = int(digitos)
    return km if 0 < km < 2_000_000 else None

def _entero_o_none(valor) -> int | None:
    digitos = re.sub(r"[^\d]", "", str(valor if valor is not None else ""))
    return int(digitos) if digitos else None

def _sin_tildes(texto) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()

# ==============================================================================
# CUADRE DE CAJA DIARIO
# ==============================================================================

# --- Normalización de métodos de pago y bancos (texto libre escrito por la IA) ---
# La IA guarda lo que el empleado escribió ("efectivo", "Transf.", "tarjeta de
# crédito", "deuna"...). Para cuadrar caja hay que agruparlo en categorías fijas.
_CLAVES_METODO_PAGO = [
    ("Transferencia", ("transf", "deposito", "depósito", "deuna", "payphone", "banco")),
    ("Tarjeta",       ("tarjeta", "credito", "crédito", "debito", "débito", "datafast", "visa", "mastercard")),
    ("Efectivo",      ("efectivo", "cash", "contado", "billete")),
]
_BANCOS_CONOCIDOS = {
    "pichincha": "Pichincha", "guayaquil": "Guayaquil", "produbanco": "Produbanco",
    "pacifico": "Pacífico", "pacífico": "Pacífico", "bolivariano": "Bolivariano",
    "internacional": "Internacional", "austro": "Austro", "loja": "Loja", "machala": "Machala",
    "jep": "JEP", "jardin azuayo": "Jardín Azuayo", "jardín azuayo": "Jardín Azuayo",
    "bgr": "BGR", "general ruminahui": "BGR", "rumiñahui": "BGR", "solidario": "Solidario",
    "procredit": "ProCredit", "citibank": "Citibank", "deuna": "Pichincha",  # DeUna deposita en cuentas Pichincha: así cuadra con el estado de cuenta
}

def normalizar_metodo_pago(metodo: str | None, banco: str | None) -> tuple[str, str]:
    """Devuelve (categoría, banco). Categoría: Efectivo | Transferencia | Tarjeta |
    Otro | Sin especificar. Si hay banco pero no método, se asume Transferencia."""
    texto = str(metodo or "").strip().lower()
    banco_txt = str(banco or "").strip()
    categoria = "Sin especificar"
    if texto:
        categoria = "Otro"
        for nombre, claves in _CLAVES_METODO_PAGO:
            if any(c in texto for c in claves):
                categoria = nombre
                break
    elif banco_txt:
        categoria = "Transferencia"

    banco_norm = ""
    if categoria in ("Transferencia", "Tarjeta"):
        base = (banco_txt or texto).lower()
        for clave, nombre in _BANCOS_CONOCIDOS.items():
            if clave in base:
                banco_norm = nombre
                break
        if not banco_norm and banco_txt:
            # Banco no reconocido: se muestra tal cual, sin la palabra "banco"
            banco_norm = re.sub(r"(?i)^banco\s+(del?\s+)?", "", banco_txt).strip().title()
    return categoria, banco_norm


def _primero(ordenes: list[dict], campo: str):
    """Valor más reciente no vacío de un campo (las órdenes vienen de la más nueva a la más vieja)."""
    for o in ordenes:
        v = o.get(campo)
        if v not in (None, "", "None", "S/C", "N/A"):
            return v
    return None


def _num(v) -> str:
    """1.0 -> '1', 2.5 -> '2.5' (para mostrar cantidades)."""
    v = float(v or 0)
    return str(int(v)) if v.is_integer() else f"{v:g}"
