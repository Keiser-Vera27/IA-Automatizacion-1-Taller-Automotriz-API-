"""
Ajustes de inventario desde el chat de Geor IA: corregir el stock ("deja el
cac003 en 3", "quita 2 bujías NGK"), cambiar precios, nombre, marca,
aplicación o proveedor de un repuesto que ya existe.

Flujo, siempre con confirmación del usuario:
1. La IA interpreta el mensaje como tipo "ajuste".
2. vista_previa() arma la lista "antes -> después" y el servidor la devuelve
   con un borrador firmado (status "confirmar_ajuste"). No se guarda nada.
3. El usuario pulsa "Sí, aplicar cambios": el borrador vuelve, el servidor
   verifica la firma, lo marca como confirmado y lo encola.
4. aplicar() lo guarda. Sin la marca de confirmación, no se aplica nunca.
"""

from fastapi import HTTPException

from backend.repositorios import inventario as repo_inventario

COLUMNAS = "id, codigo, nombre, marca, aplicacion, proveedor, cantidad, costo, precio_venta"

# Campo -> (etiqueta para el usuario, es dinero)
CAMPOS_EDITABLES = {
    "nombre": ("Nombre", False),
    "marca": ("Marca", False),
    "aplicacion": ("Aplicación", False),
    "proveedor": ("Proveedor", False),
    "costo": ("Costo", True),
    "precio_venta": ("Precio de venta", True),
}


def _texto_valor(valor, dinero: bool) -> str:
    if dinero:
        return f"${float(valor or 0):,.2f}"
    return str(valor) if valor not in (None, "") else "—"


def calcular_cambios(actual: dict, ajuste: dict) -> tuple[dict, list[dict]]:
    """Compara el repuesto actual con lo pedido.
    Devuelve (cambios para la base, lista legible [{campo, antes, despues}]).
    Lanza HTTPException 400 si el pedido no tiene sentido (stock negativo, precio 0...)."""
    cambios, legibles = {}, []

    operacion, cantidad = ajuste.get("cantidad_operacion"), ajuste.get("cantidad")
    if operacion and cantidad is not None:
        stock = int(actual.get("cantidad") or 0)
        cantidad = int(cantidad)
        if cantidad < 0:
            raise HTTPException(status_code=400, detail="La cantidad del ajuste no puede ser negativa.")
        nuevo = {"fijar": cantidad, "restar": stock - cantidad, "sumar": stock + cantidad}[operacion]
        if nuevo < 0:
            raise HTTPException(status_code=400, detail=(
                f"No se pueden quitar {cantidad} unidades: el {actual.get('codigo')} solo tiene {stock} en stock."))
        if nuevo != stock:
            cambios["cantidad"] = nuevo
            legibles.append({"campo": "Stock", "antes": f"{stock} u.", "despues": f"{nuevo} u."})

    for campo, (etiqueta, dinero) in CAMPOS_EDITABLES.items():
        valor = ajuste.get(campo)
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            continue
        if dinero:
            valor = round(float(valor), 2)
            if valor <= 0:
                raise HTTPException(status_code=400, detail=f"El {etiqueta.lower()} debe ser mayor a 0.")
            if round(float(actual.get(campo) or 0), 2) == valor:
                continue
        else:
            valor = valor.strip()
            if str(actual.get(campo) or "").strip() == valor:
                continue
        cambios[campo] = valor
        legibles.append({"campo": etiqueta, "antes": _texto_valor(actual.get(campo), dinero),
                         "despues": _texto_valor(valor, dinero)})
    return cambios, legibles


def vista_previa(taller_id, ajuste: dict) -> dict:
    """Repuesto encontrado y cambios propuestos, para mostrarlos antes de confirmar."""
    codigo = str(ajuste.get("codigo") or "").strip()
    if not codigo:
        raise HTTPException(status_code=400, detail=(
            "No identifiqué qué repuesto quieres modificar. Escribe su código, por ejemplo: "
            "\"deja el cac003 en 3 unidades\"."))
    actual = repo_inventario.buscar_por_codigo_sin_mayusculas(taller_id, codigo, COLUMNAS)
    if not actual:
        raise HTTPException(status_code=400, detail=f"No encontré ningún repuesto con el código {codigo} en tu inventario.")
    cambios, legibles = calcular_cambios(actual, ajuste)
    if not cambios:
        raise HTTPException(status_code=400, detail=(
            f"El {actual['codigo']} ya tiene esos datos: no hay nada que cambiar."))
    return {
        "repuesto": {k: actual.get(k) for k in ("codigo", "nombre", "marca", "aplicacion", "cantidad")},
        "cambios": legibles,
    }


def aplicar(taller_id, ajuste: dict, fecha: str) -> tuple[bool, str]:
    """Guarda el ajuste YA confirmado. Recalcula contra el stock actual (si entre la
    confirmación y el guardado hubo otro movimiento, 'restar 2' sigue restando 2).
    Devuelve (aplicado, nota)."""
    actual = repo_inventario.buscar_por_codigo_sin_mayusculas(taller_id, ajuste.get("codigo"), COLUMNAS)
    if not actual:
        return False, f"El repuesto {ajuste.get('codigo')} ya no existe."
    try:
        cambios, legibles = calcular_cambios(actual, ajuste)
    except HTTPException as e:
        return False, str(e.detail)
    if not cambios:
        return True, "Sin cambios: el repuesto ya tenía esos datos."
    repo_inventario.actualizar(actual["id"], {**cambios, "fecha_actualizacion": fecha})
    return True, "Ajuste confirmado: " + "; ".join(f"{c['campo']} {c['antes']} -> {c['despues']}" for c in legibles)
