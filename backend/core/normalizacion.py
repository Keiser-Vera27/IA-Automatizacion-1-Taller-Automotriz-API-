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

# Valor que se guarda cuando el cliente no quiso dar su cédula (casilla del
# cierre de orden). Así el campo no queda vacío y se distingue de "olvidado".
SIN_CEDULA = "0000000000"


def es_sin_cedula(valor) -> bool:
    """True si el valor es la marca de 'cliente no quiso dar cédula'."""
    return re.sub(r"[\s.\-]", "", str(valor or "")) == SIN_CEDULA


def _provincia_valida(texto: str) -> bool:
    """Dos primeros dígitos: provincia 01-24, o 30 (ecuatorianos registrados en el exterior)."""
    provincia = int(texto[:2])
    return 1 <= provincia <= 24 or provincia == 30


def _cedula_valida(texto: str) -> str:
    """Cédula de 10 dígitos: provincia, 3.er dígito 0-5 y dígito verificador módulo 10.
    Devuelve el mensaje de error ('' si es válida)."""
    if not _provincia_valida(texto):
        return f"cédula no válida: empieza con {texto[:2]} y los dos primeros dígitos deben ser la provincia (01 a 24 o 30)"
    if int(texto[2]) >= 6:
        return "cédula no válida: el tercer dígito de una cédula va de 0 a 5"
    suma = 0
    for i, coef in enumerate([2, 1, 2, 1, 2, 1, 2, 1, 2]):
        prod = int(texto[i]) * coef
        suma += prod - 9 if prod > 9 else prod
    verificador = (10 - suma % 10) % 10
    return "" if verificador == int(texto[9]) else "cédula no válida (el último dígito no coincide; revisa los dígitos)"


def _ruc_valido(texto: str) -> str:
    """RUC de 13 dígitos según el SRI. Devuelve el mensaje de error ('' si es válido).
    - Persona natural (3.er dígito 0-5): los 10 primeros son su cédula + establecimiento (001...).
    - Sociedad pública (3.er dígito 6): establecimiento de 4 dígitos (0001...).
    - Sociedad privada / extranjeros (3.er dígito 9): establecimiento de 3 dígitos (001...).
    En sociedades NO se exige el dígito verificador módulo 11: el SRI emite RUC
    reales que no lo cumplen, y rechazarlos impediría cerrar órdenes legítimas."""
    if not _provincia_valida(texto):
        return f"RUC no válido: empieza con {texto[:2]} y los dos primeros dígitos deben ser la provincia (01 a 24 o 30)"
    tercero = int(texto[2])
    if tercero <= 5:
        if texto[10:] == "000":
            return "RUC no válido: los 3 últimos dígitos (establecimiento) no pueden ser 000; suelen ser 001"
        error = _cedula_valida(texto[:10])
        return f"RUC de persona natural no válido: sus 10 primeros dígitos no son una cédula válida" if error else ""
    if tercero == 6:
        return "RUC no válido: los 4 últimos dígitos no pueden ser 0000" if texto[9:] == "0000" else ""
    if tercero == 9:
        return "RUC no válido: los 3 últimos dígitos (establecimiento) no pueden ser 000; suelen ser 001" if texto[10:] == "000" else ""
    return "RUC no válido: el tercer dígito debe ser 0-5 (persona natural), 6 (sector público) o 9 (sociedad)"


def validar_identificacion_ec(valor) -> tuple[str, str]:
    """Cédula (10 dígitos) o RUC (13 dígitos) ecuatorianos, con su estructura completa.
    - Pasaportes de extranjeros (letras y números) se aceptan tal cual.
    - '0000000000' (SIN_CEDULA) se acepta: es la marca de "cliente no quiso dar cédula".
    - Si llega con 9 o 12 dígitos (se perdió el 0 inicial, típico de provincias
      01-09 cuando el número pasó por un campo numérico) y con ese 0 es válido, se corrige.
    Devuelve (valor_limpio, mensaje_error) — mensaje vacío si es válido."""
    texto = re.sub(r"[\s.\-]", "", str(valor or ""))
    if not texto:
        return "", "falta"
    if not texto.isdigit():
        return texto, "" if re.fullmatch(r"[A-Za-z0-9]{5,15}", texto) else "formato no válido"
    if texto == SIN_CEDULA:
        return texto, ""
    if len(texto) in (9, 12):
        completo = "0" + texto
        if not (_cedula_valida(completo) if len(completo) == 10 else _ruc_valido(completo)):
            return completo, ""
    if len(texto) == 10:
        return texto, _cedula_valida(texto)
    if len(texto) == 13:
        return texto, _ruc_valido(texto)
    return texto, f"tiene {len(texto)} dígitos: la cédula lleva 10 y el RUC 13"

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


# ==============================================================================
# IDENTIFICADORES DE ALERTAS DE CLIENTES
# ==============================================================================
# Una alerta reconoce al cliente por datos normalizados (no hay tabla de
# clientes: los datos viven en cada orden). Aquí se deja cada dato en UN solo
# formato, el mismo que exige la base (alerta_identificadores_formato_ck),
# para que "091-234-5678", "+593 99..." o "ABC-1234" coincidan siempre.
TIPOS_IDENTIFICADOR = ("cedula", "telefono", "placa", "nombre")


def identificador_normalizado(tipo: str, valor) -> str | None:
    """Valor listo para comparar, o None si no sirve para reconocer a nadie.
    - cedula:   10 o 13 dígitos (cédula o RUC); se recupera el 0 inicial perdido.
                La marca "no quiso dar cédula" (0000000000) no identifica a nadie.
    - telefono: celular 09xxxxxxxx o convencional 0Xxxxxxxx (acepta +593).
    - placa:    mayúsculas, sin espacios ni guiones, 3 a 8 caracteres.
    - nombre:   minúsculas sin tildes, al menos nombre y apellido."""
    texto = str(valor or "").strip()
    if not texto:
        return None
    if tipo == "cedula":
        # Solo una cédula o RUC con estructura y dígito verificador válidos
        # identifica a alguien (misma regla que _identificacion_ec_valida en la base).
        limpio, error = validar_identificacion_ec(texto)
        if error or not limpio.isdigit() or len(limpio) not in (10, 13) or limpio == SIN_CEDULA:
            return None
        return limpio
    if tipo == "telefono":
        numero, valido = normalizar_telefono_ec(texto)
        return numero if valido else None
    if tipo == "placa":
        placa = normalizar_placa(texto)
        return placa if re.fullmatch(r"[A-Z0-9]{3,8}", placa or "") else None
    if tipo == "nombre":
        nombre = re.sub(r"[^a-z ]", " ", _sin_tildes(texto))
        nombre = re.sub(r"\s+", " ", nombre).strip()
        if len(nombre.split(" ")) < 2 or not 5 <= len(nombre) <= 120:
            return None
        return nombre
    return None


def sufijo8_de_telefono(valor) -> str | None:
    """Últimos 8 dígitos de un teléfono que NO se pudo normalizar completo
    (p. ej. le falta un dígito o vino con otro prefijo). Es una pista auxiliar:
    nunca atribuye una alerta, solo produce "posible coincidencia"."""
    if identificador_normalizado("telefono", valor):
        return None              # si el número es completo, se busca el completo
    digitos = re.sub(r"\D", "", str(valor or ""))
    return digitos[-8:] if len(digitos) >= 8 else None


def identificadores_de(cliente=None, cedula=None, telefono=None, placa=None) -> dict[str, str]:
    """Identificadores válidos de un cliente/orden: {"placa": "ABC1234", ...}.
    Los que no sirven (vacíos, "S/C", sin cédula) simplemente no aparecen."""
    datos = {"nombre": cliente, "cedula": cedula, "telefono": telefono, "placa": placa}
    salida = {}
    for tipo, valor in datos.items():
        normal = identificador_normalizado(tipo, valor)
        if normal:
            salida[tipo] = normal
    return salida
