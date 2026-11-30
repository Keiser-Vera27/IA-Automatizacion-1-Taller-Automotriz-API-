"""
Lectura de planillas de inventario: encabezados, alias de columnas y
conversión de celdas.
"""

import pandas as pd
import re

# --- IMPORTAR INVENTARIO (carga masiva desde Excel) ---------------------
# Regla de negocio: si el código YA existe, SUMA la cantidad nueva al stock
# y SOBREESCRIBE costo/precio_venta con los del archivo (igual criterio que
# el registro individual por IA). Si no existe, lo crea.

def _normalizar_encabezado(col) -> str:
    """Lleva cualquier encabezado a una forma comparable:
    'Código*' -> 'codigo', 'Costo ($)' -> 'costo', 'Descripción / Repuesto' -> 'descripcion_repuesto'."""
    import unicodedata
    texto = unicodedata.normalize("NFKD", str(col)).encode("ascii", "ignore").decode().lower()
    texto = re.sub(r"\(.*?\)", " ", texto)          # quita '($)', '(opcional)', etc.
    texto = re.sub(r"[^a-z0-9]+", "_", texto)        # espacios, '/', '*', '-' -> '_'
    return texto.strip("_")

# Nombres alternativos que la gente suele usar en sus Excel. Si el archivo
# trae uno de estos (y no trae ya el nombre oficial), se toma como equivalente.
# Así no hace falta acertar el encabezado exacto a prueba y error.
ALIAS_COLUMNAS_INVENTARIO = {
    "codigo":       ["cod", "codigo_repuesto", "codigo_producto", "sku", "referencia", "ref", "numero_parte", "no_parte",
                     "code", "part_number", "part_no"],
    "nombre":       ["descripcion", "descripcion_repuesto", "nombre_descripcion", "repuesto", "nombre_repuesto",
                     "producto", "articulo", "detalle", "item",
                     "name", "description", "product"],
    "cantidad":     ["cant", "stock", "unidades", "existencia", "existencias", "cantidad_ingreso",
                     "qty", "quantity"],
    "costo":        ["costo_unitario", "precio_costo", "precio_compra", "costo_compra", "valor_compra", "cost", "unit_cost"],
    "precio_venta": ["precio", "pvp", "venta", "precio_de_venta", "precio_publico", "valor_venta", "price", "sale_price"],
    "aplicacion":   ["vehiculo_compatible", "vehiculos_compatibles", "compatibilidad", "compatible_con",
                     "vehiculo", "aplica_a", "modelo_compatible", "application", "fits"],
    "marca":        ["marca_repuesto", "fabricante", "brand"],
    "proveedor":    ["distribuidor", "proveedor_repuesto", "supplier", "vendor"],
    "categoria":    ["tipo", "familia", "grupo", "linea", "categoria_repuesto", "tipo_repuesto", "category"],
}

def _mapear_columnas_inventario(columnas: list[str]) -> list[str]:
    """Normaliza encabezados y traduce alias al nombre oficial de la columna."""
    normalizadas = [_normalizar_encabezado(c) for c in columnas]
    presentes = set(normalizadas)
    alias_a_oficial = {alias: oficial for oficial, alias_lista in ALIAS_COLUMNAS_INVENTARIO.items()
                       for alias in alias_lista}
    resultado = []
    for col in normalizadas:
        oficial = alias_a_oficial.get(col)
        if oficial and oficial not in presentes:
            presentes.add(oficial)       # solo el primer alias cuenta
            resultado.append(oficial)
        else:
            resultado.append(col)
    return resultado

def _celda_vacia(valor) -> bool:
    """True si la celda viene vacía (NaN de pandas, None o texto en blanco)."""
    return valor is None or (not isinstance(valor, str) and pd.isna(valor)) or str(valor).strip() == ""

def _a_numero(valor, entero: bool = False, campo: str = "valor"):
    """Convierte una celda a número. Vacío -> 0. Acepta '$12,50' o '1.234,5'.
    Antes: una celda vacía llegaba como NaN -> int(NaN) reventaba o se enviaba
    NaN a Supabase (JSON inválido) y la fila se descartaba en silencio."""
    if _celda_vacia(valor):
        return 0
    if isinstance(valor, str):
        limpio = valor.strip().replace("$", "").replace(" ", "")
        if "," in limpio and "." in limpio:
            limpio = limpio.replace(".", "").replace(",", ".")  # formato 1.234,50
        else:
            limpio = limpio.replace(",", ".")                   # formato 12,50
        try:
            valor = float(limpio)
        except ValueError:
            raise ValueError(f"'{campo}' no es un número válido: '{valor}'")
    try:
        return int(round(float(valor))) if entero else round(float(valor), 2)
    except (TypeError, ValueError):
        raise ValueError(f"'{campo}' no es un número válido: '{valor}'")

def _a_texto(valor, por_defecto: str = "") -> str:
    """Texto limpio; evita guardar la palabra 'nan' en la base."""
    if _celda_vacia(valor):
        return por_defecto
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)  # códigos numéricos: 12345.0 -> '12345'
    return str(valor).strip()

# Hojas que nunca son de datos (se ignoran sin reportar error)
HOJAS_IGNORADAS = {"instrucciones", "instruccion", "leeme", "readme", "ayuda", "notas", "indice"}
# Nombres de hoja "genéricos": no se usan como categoría (se conserva la actual
# del repuesto, o 'General' si es nuevo)
HOJAS_SIN_CATEGORIA = {"inventario", "hoja1", "hoja_1", "sheet1", "sheet_1", "datos", "general", "repuestos"}
TAMANO_LOTE = 1000  # repuestos por llamada a la función SQL


# --- PLANTILLA OFICIAL DE INVENTARIO (Excel listo para llenar) -----------
# Mismos encabezados que entiende /importar-inventario. Cada hoja de datos es
# una categoría; la hoja "Instrucciones" va primero y el importador la ignora.
COLUMNAS_PLANTILLA_INVENTARIO = [
    # (encabezado visible, obligatoria, ancho, formato numérico, ayuda, ejemplo)
    ("Código",               True,  16, "@",           "Código único del repuesto. Si ya existe en el sistema, se suma la cantidad.", "FA-0112"),
    ("Descripción",          True,  38, "@",           "Nombre o descripción del repuesto.",                                            "Filtro de aceite"),
    ("Marca",                False, 16, "@",           "Marca del repuesto (opcional).",                                               "Bosch"),
    ("Vehículo compatible",  False, 30, "@",           "Vehículos donde se usa. Ayuda a la búsqueda por descripción (opcional).",       "Chevrolet Sail 1.4 2013-2020"),
    ("Cantidad",             True,  12, "0",           "Unidades que ingresan. Número entero, 0 o mayor.",                             12),
    ("Costo",                False, 14, '"$"#,##0.00', "Costo unitario de compra en dólares. Vacío = conserva el costo actual.",        3.5),
    ("Precio venta",         False, 14, '"$"#,##0.00', "Precio unitario de venta en dólares. Vacío = conserva el precio actual.",       6.0),
    ("Proveedor",            False, 20, "@",           "Proveedor o distribuidor (opcional). Si se deja vacío se guarda 'General'.",   "Importadora XYZ"),
]
