"""
Lectura de planillas de inventario: encabezados, alias de columnas y
conversión de celdas.
"""

import io
import zipfile
import re
from datetime import datetime

import pandas as pd
from fastapi import HTTPException, UploadFile

from backend.core.tiempo import ahora_utc_str, ZONA_ECUADOR
from backend.repositorios import inventario as repo_inventario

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
        numero = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"'{campo}' no es un número válido: '{valor}'")
    if numero != numero or abs(numero) == float("inf"):
        raise ValueError(f"'{campo}' no es un número válido: '{valor}'")
    # Una fila con "-5" restaba stock al importar; montos absurdos tampoco pasan
    if numero < 0:
        raise ValueError(f"'{campo}' no puede ser negativo: '{valor}'")
    if numero > 1_000_000:
        raise ValueError(f"'{campo}' es demasiado grande: '{valor}'")
    return int(round(numero)) if entero else round(numero, 2)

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


def importar_planilla(archivo: UploadFile, taller_id):
    """Importa una planilla de Excel (cada hoja es una categoría) al inventario."""
    hojas = _leer_excel(archivo)

    resumen_hojas = []   # lo que se muestra al usuario, hoja por hoja
    errores = []         # errores de fila, con el nombre de la hoja
    items = {}           # codigo -> datos agrupados listos para la BD
    hoja_de_codigo = {}  # codigo -> resumen de la hoja donde se cuenta (para el resumen)
    total_filas = 0
    for nombre_hoja, df in hojas.items():
        if _normalizar_encabezado(nombre_hoja) in HOJAS_IGNORADAS:
            continue
        info = {"hoja": str(nombre_hoja), "filas": 0, "nuevos": 0, "actualizados": 0, "errores": 0, "omitida": None}
        resumen_hojas.append(info)
        total_filas += _leer_hoja(nombre_hoja, df, info, items, hoja_de_codigo, errores)

    hojas_validas = [h for h in resumen_hojas if not h["omitida"]]
    if not hojas_validas:
        detalle = "; ".join(f"{h['hoja']}: {h['omitida']}" for h in resumen_hojas) or "el archivo no tiene hojas con datos"
        raise HTTPException(
            status_code=400,
            detail=(f"Ninguna hoja se pudo importar ({detalle}). Cada hoja necesita las columnas "
                    f"Código, Descripción y Cantidad. Descarga la plantilla oficial con el botón "
                    f"'Descargar Plantilla de Inventario'.")
        )

    _guardar_por_lotes(taller_id, list(items.values()), hoja_de_codigo, resumen_hojas)

    nuevos = sum(h["nuevos"] for h in resumen_hojas)
    actualizados = sum(h["actualizados"] for h in resumen_hojas)
    print(f"[importar-inventario] taller={taller_id} hojas={len(hojas_validas)} filas={total_filas} "
          f"nuevos={nuevos} actualizados={actualizados} errores={len(errores)}")

    return {"status": "ok", "nuevos": nuevos, "actualizados": actualizados,
            "total_filas": total_filas, "errores": errores, "hojas": resumen_hojas}


def _leer_excel(archivo: UploadFile) -> dict:
    """Todas las hojas del archivo: {nombre_hoja: DataFrame}."""
    contenido = archivo.file.read(TAMANO_MAXIMO_EXCEL + 1)
    if len(contenido) > TAMANO_MAXIMO_EXCEL:
        raise HTTPException(status_code=413, detail="El archivo pasa de 5 MB. Divide el inventario en varios archivos.")
    _exigir_xlsx_real(contenido)
    try:
        # sheet_name=None -> diccionario {nombre_hoja: DataFrame} con TODAS las hojas.
        # dtype=object: no convertir códigos como '0012' en 12.
        return pd.read_excel(io.BytesIO(contenido), sheet_name=None, dtype=object, engine="openpyxl")
    except Exception as e:
        print(f"[importar-inventario] Excel ilegible: {e}")
        raise HTTPException(status_code=400, detail="No se pudo leer el Excel. Descarga la plantilla y vuelve a intentarlo.")


# Un .xlsx es un ZIP. Descomprimido, una planilla de inventario real ocupa muy
# poco; más de 60 MB indica un archivo armado para agotar la memoria del servidor.
TAMANO_MAXIMO_DESCOMPRIMIDO = 60 * 1024 * 1024


def _exigir_xlsx_real(contenido: bytes) -> None:
    """Rechaza lo que no es un Excel .xlsx de verdad (aunque se llame .xlsx):
    debe ser un ZIP con la estructura de Excel y de tamaño razonable al abrirlo."""
    no_es_excel = HTTPException(status_code=400, detail="El archivo no es un Excel (.xlsx). Usa la plantilla de inventario.")
    if not contenido.startswith(b"PK\x03\x04"):
        raise no_es_excel
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            nombres = set(z.namelist())
            if "[Content_Types].xml" not in nombres or not any(n.startswith("xl/") for n in nombres):
                raise no_es_excel
            if sum(i.file_size for i in z.infolist()) > TAMANO_MAXIMO_DESCOMPRIMIDO:
                raise HTTPException(status_code=413, detail="El Excel es demasiado grande por dentro. Divide el inventario en varios archivos.")
    except zipfile.BadZipFile:
        raise no_es_excel


def _leer_hoja(nombre_hoja, df, info: dict, items: dict, hoja_de_codigo: dict, errores: list) -> int:
    """Lee las filas de una hoja y las agrega a 'items'. Devuelve cuántas filas leyó."""
    columnas_requeridas = {"codigo", "nombre", "cantidad"}
    clave_hoja = _normalizar_encabezado(nombre_hoja)
    df.columns = _mapear_columnas_inventario(list(df.columns))
    df = df.dropna(how="all")
    if df.empty:
        info["omitida"] = "hoja vacía"
        return 0
    faltantes = columnas_requeridas - set(df.columns)
    if faltantes:
        info["omitida"] = f"faltan columnas: {', '.join(sorted(faltantes))}"
        return 0

    categoria_hoja = None if clave_hoja in HOJAS_SIN_CATEGORIA else str(nombre_hoja).strip()
    info["categoria"] = categoria_hoja or "(sin cambio)"

    filas = 0
    for idx, fila in df.iterrows():
        num_fila = idx + 2  # +1 por encabezado, +1 porque Excel cuenta desde 1
        info["filas"] += 1
        filas += 1
        try:
            _agregar_fila(fila, categoria_hoja, info, items, hoja_de_codigo)
        except Exception as e_fila:
            info["errores"] += 1
            errores.append(f"{nombre_hoja}, fila {num_fila}: {e_fila}")
    return filas


def _agregar_fila(fila, categoria_hoja, info: dict, items: dict, hoja_de_codigo: dict) -> None:
    """Valida una fila y la agrega (o suma) a 'items'. Lanza un error legible si está mal."""
    codigo = _a_texto(fila.get("codigo"))
    if not codigo:
        raise ValueError("sin código, omitida")

    cantidad = _a_numero(fila.get("cantidad"), entero=True, campo="cantidad")
    # None = celda vacía -> la BD conserva el valor actual del repuesto
    costo = None if _celda_vacia(fila.get("costo")) else _a_numero(fila.get("costo"), campo="costo")
    precio = None if _celda_vacia(fila.get("precio_venta")) else _a_numero(fila.get("precio_venta"), campo="precio_venta")
    # Categoría explícita (columna) vs. implícita (nombre de la hoja).
    # Solo la explícita puede cambiar la categoría de un repuesto existente.
    categoria_columna = _a_texto(fila.get("categoria"))
    categoria = categoria_columna or categoria_hoja
    forzar = bool(categoria_columna)

    if codigo in items:
        # Código repetido en el archivo: sumar cantidad, último valor gana
        previo = items[codigo]
        previo["cantidad"] += cantidad
        for campo, valor in (("costo", costo), ("precio_venta", precio)):
            if valor is not None:
                previo[campo] = valor
        # Categoría: una columna explícita siempre gana; si no, se
        # mantiene la de la primera hoja donde apareció el código.
        if forzar:
            previo["categoria"], previo["forzar_categoria"] = categoria, True
            hoja_de_codigo[codigo] = info
        elif not previo["categoria"]:
            previo["categoria"] = categoria
        for campo in ("nombre", "marca", "proveedor", "aplicacion"):
            previo[campo] = previo[campo] or _a_texto(fila.get(campo)) or None
    else:
        items[codigo] = {
            "codigo": codigo,
            "nombre": _a_texto(fila.get("nombre")) or None,
            "marca": _a_texto(fila.get("marca")) or None,
            "proveedor": _a_texto(fila.get("proveedor")) or None,
            "aplicacion": _a_texto(fila.get("aplicacion")) or None,
            "categoria": categoria,
            "forzar_categoria": forzar,  # lo interpreta la función SQL
            "cantidad": cantidad,
            "costo": costo,
            "precio_venta": precio,
        }
        hoja_de_codigo[codigo] = info  # el resumen lo cuenta en su primera hoja


def _guardar_por_lotes(taller_id, lista: list[dict], hoja_de_codigo: dict, resumen_hojas: list[dict]) -> None:
    """
    Escritura por lotes (una transacción por lote). Cliente admin: la función
    solo la puede ejecutar service_role, y el taller_id viene del JWT, nunca
    del navegador. Anota en el resumen de cada hoja los nuevos/actualizados.
    """
    tiempo_actual = ahora_utc_str()
    for inicio in range(0, len(lista), TAMANO_LOTE):
        lote = lista[inicio:inicio + TAMANO_LOTE]
        try:
            resultado = repo_inventario.importar_lote(taller_id, lote, tiempo_actual)
        except Exception as e_lote:
            print(f"[importar-inventario] fallo de lote taller={taller_id}: {e_lote}")
            ya_guardados = sum(h["nuevos"] + h["actualizados"] for h in resumen_hojas)
            raise HTTPException(
                status_code=500,
                detail=(f"Error guardando el inventario en la base de datos. "
                        f"Se guardaron {ya_guardados} repuestos antes del error; "
                        f"puedes volver a importar el archivo sin riesgo de duplicar códigos, "
                        f"pero las cantidades de los ya guardados se sumarían de nuevo.")
                if ya_guardados else
                "Error guardando el inventario en la base de datos. No se guardó ningún repuesto."
            )
        for r in resultado:
            info = hoja_de_codigo.get(r.get("codigo"))
            if info is not None:
                info["nuevos" if r.get("accion") == "nuevo" else "actualizados"] += 1


# ==============================================================================
# PLANTILLA DE EXCEL PARA CARGAR EL INVENTARIO
# ==============================================================================
TAMANO_MAXIMO_EXCEL = 5 * 1024 * 1024   # 5 MB: de sobra para miles de repuestos
FILAS_PREPARADAS = 1000  # filas con formato y validación listas para llenar
_MORADO, _LILA, _TINTA = "7030EF", "EDE7FB", "14102B"
# Ejemplos; el taller puede renombrarlas o duplicarlas (Sensores, Sockets...).
CATEGORIAS_EJEMPLO = ["Filtros", "Frenos", "Sensores"]
REGLAS_PLANTILLA = [
    "El NOMBRE DE LA HOJA es la categoría de los repuestos NUEVOS. Para una categoría nueva: clic derecho en una pestaña > Mover o copiar > Crear una copia, y renómbrala (ej. Sockets, Actuadores).",
    "Los repuestos que YA EXISTEN conservan su categoría aunque estén en otra hoja (ej. una hoja 'Pedido de la semana'). Para cambiarla, agrega una columna 'Categoría' con el nuevo valor.",
    "Puedes borrar las hojas que no uses. Las hojas vacías y esta hoja de Instrucciones se ignoran al importar.",
    "No cambies los nombres de los encabezados de las columnas.",
    "Si el código ya existe, la cantidad se SUMA al stock actual; costo y precio se actualizan solo si vienen llenos.",
    "Si un mismo código aparece en varias filas u hojas, las cantidades se suman antes de guardar.",
    "Las filas sin código se omiten. Al terminar, el sistema muestra un resumen por hoja y qué filas tuvieron problemas.",
    "Los precios van sin el símbolo $ (la plantilla ya les da formato de dólares).",
]


def generar_plantilla() -> bytes:
    """Genera la plantilla de Excel para cargar el inventario (contenido del .xlsx)."""
    from openpyxl import Workbook

    wb = Workbook()
    # ------------- Hojas de categoría (cada hoja = una categoría) -------------
    ws = wb.active
    ws.title = CATEGORIAS_EJEMPLO[0]
    _armar_hoja_categoria(ws)
    hojas_datos = [ws]
    for nombre in CATEGORIAS_EJEMPLO[1:]:
        nueva = wb.create_sheet(nombre)
        _armar_hoja_categoria(nueva)
        hojas_datos.append(nueva)

    ins = _hoja_de_instrucciones(wb)
    # Instrucciones como primera pestaña (es lo primero que se ve al abrir)
    wb.move_sheet(ins, offset=-len(hojas_datos))
    wb.active = 0

    # Impresión: horizontal y ajustada al ancho de una página
    for hoja in hojas_datos + [ins]:
        hoja.page_setup.orientation = "landscape"
        hoja.sheet_properties.pageSetUpPr.fitToPage = True
        hoja.page_setup.fitToWidth = 1
        hoja.page_setup.fitToHeight = 0

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _borde_fila():
    from openpyxl.styles import Border, Side
    return Border(bottom=Side(style="thin", color="C9BEF2"))


def _armar_hoja_categoria(ws) -> None:
    """Encabezados, formatos, validaciones y ayudas de una hoja de categoría."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    borde = _borde_fila()
    for i, (titulo, obligatoria, ancho, formato, ayuda, _) in enumerate(COLUMNAS_PLANTILLA_INVENTARIO, start=1):
        letra = get_column_letter(i)
        celda = ws.cell(row=1, column=i, value=titulo)
        # Obligatorias: morado con texto blanco. Opcionales: lila con texto oscuro.
        celda.fill = PatternFill("solid", fgColor=_MORADO if obligatoria else _LILA)
        celda.font = Font(bold=True, color="FFFFFF" if obligatoria else _TINTA, size=11)
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[letra].width = ancho

        # Formato de las filas de datos (texto para códigos: conserva ceros a la izquierda)
        for fila in range(2, FILAS_PREPARADAS + 2):
            c = ws.cell(row=fila, column=i)
            c.number_format = formato
            c.border = borde

        dv = _validacion_de_columna(titulo, obligatoria, formato, ayuda)
        ws.add_data_validation(dv)
        dv.add(f"{letra}2:{letra}{FILAS_PREPARADAS + 1}")

    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"  # encabezado siempre visible
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNAS_PLANTILLA_INVENTARIO))}1"


def _validacion_de_columna(titulo: str, obligatoria: bool, formato: str, ayuda: str):
    """Mensaje de ayuda al seleccionar la columna + validación de números."""
    from openpyxl.worksheet.datavalidation import DataValidation

    if titulo == "Cantidad":
        dv = DataValidation(type="whole", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
        dv.error = "La cantidad debe ser un número entero (0 o mayor)."
    elif formato.startswith('"$"'):
        dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
        dv.error = "Ingresa un valor en dólares (0 o mayor), sin letras."
    else:
        dv = DataValidation(allow_blank=True)
    dv.errorTitle = "Valor no válido"
    dv.promptTitle = titulo + (" (obligatorio)" if obligatoria else " (opcional)")
    dv.prompt = ayuda
    dv.showInputMessage = True
    dv.showErrorMessage = dv.type is not None
    return dv


def _hoja_de_instrucciones(wb):
    """Hoja con la explicación de cada columna y las reglas de carga."""
    from openpyxl.styles import Alignment, Font, PatternFill

    borde = _borde_fila()
    ins = wb.create_sheet("Instrucciones")
    ins.sheet_view.showGridLines = False
    ins.column_dimensions["A"].width = 24
    ins.column_dimensions["B"].width = 14
    ins.column_dimensions["C"].width = 70
    ins.column_dimensions["D"].width = 30

    ins["A1"] = "Plantilla de carga de inventario"
    ins["A1"].font = Font(bold=True, size=16, color=_MORADO)
    ins["A2"] = ("Cada hoja es una categoría (Filtros, Frenos, Sensores...). Llénalas con una fila por repuesto "
                 "y sube el archivo completo con el botón \"Importar Inventario (Excel)\": se cargan todas las hojas a la vez.")
    ins["A2"].font = Font(color="574F7A")

    encabezados = ["Columna", "¿Obligatoria?", "Qué poner", "Ejemplo"]
    for j, texto in enumerate(encabezados, start=1):
        c = ins.cell(row=4, column=j, value=texto)
        c.fill = PatternFill("solid", fgColor=_MORADO)
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(vertical="center")
    for k, (titulo, obligatoria, _, _, ayuda, ejemplo) in enumerate(COLUMNAS_PLANTILLA_INVENTARIO, start=5):
        # El ejemplo se muestra como texto (alineado a la izquierda, con $ si aplica)
        ejemplo_txt = f"${ejemplo:.2f}" if isinstance(ejemplo, float) else str(ejemplo)
        valores = [titulo, "Sí" if obligatoria else "No", ayuda, ejemplo_txt]
        for j, v in enumerate(valores, start=1):
            c = ins.cell(row=k, column=j, value=v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            c.border = borde
            if j == 2 and obligatoria:
                c.font = Font(bold=True, color=_MORADO)

    fila = 5 + len(COLUMNAS_PLANTILLA_INVENTARIO) + 1
    ins.cell(row=fila, column=1, value="Reglas importantes").font = Font(bold=True, size=12, color=_MORADO)
    for r in REGLAS_PLANTILLA:
        fila += 1
        c = ins.cell(row=fila, column=1, value="•  " + r)
        ins.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ins.row_dimensions[fila].height = 30
    return ins


def exportar(cliente_seguro, taller_id) -> tuple[bytes, str]:
    """Inventario del taller en Excel. Devuelve (contenido del .xlsx, nombre del archivo).
    Se arma en memoria: cada taller recibe siempre su propio archivo."""
    inv = repo_inventario.todo_del_taller(cliente_seguro, taller_id)
    df_inventario = pd.DataFrame(inv)

    if df_inventario.empty:
        df_inventario = pd.DataFrame(columns=[
            "id", "codigo", "nombre", "marca", "proveedor", "aplicacion",
            "cantidad", "costo", "precio_venta", "fecha_actualizacion"
        ])
    df_inventario = df_inventario.apply(lambda col: col.map(texto_seguro_para_excel))

    hoy_archivo = datetime.now(ZONA_ECUADOR).strftime("%d-%m-%Y")
    nombre_archivo = f"Auditoria_Inventario_{hoy_archivo}.xlsx"
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        df_inventario.to_excel(writer, sheet_name='Inventario', index=False)
    return buffer.getvalue(), nombre_archivo


def texto_seguro_para_excel(valor):
    """Un texto que empieza con = + - @ se abriría en Excel como FÓRMULA (podría
    ejecutar algo en la computadora de quien abre el archivo). Se le antepone un
    apóstrofo para que Excel lo muestre como texto. Los números no cambian."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor
