"""
Rutas de inventario: importación, plantilla, opciones y exportación.
"""

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response

from backend.repositorios import inventario as repo_inventario
from backend.servicios.acceso import obtener_cliente_seguro
from backend.servicios.inventario import exportar, generar_plantilla, importar_planilla
from backend.servicios.modulos import exigir_modulo

router = APIRouter()

@router.post("/importar-inventario")
def importar_inventario(request: Request, archivo: UploadFile = File(...)):
    """Importa TODAS las hojas del Excel en una sola operación.

    - Cada hoja válida es una categoría (Sensores, Filtros, Frenos...) que se
      asigna a los repuestos NUEVOS. Los repuestos que ya existen conservan su
      categoría, salvo que la fila traiga una columna 'Categoría' con valor
      (así una hoja tipo "Pedido de la semana" no desordena el inventario).
    - Hojas sin las columnas obligatorias se omiten y se reportan.
    - Códigos repetidos (en la misma hoja o entre hojas) se agrupan: se suman
      las cantidades, gana el último costo/precio con valor y la categoría es
      la de la primera hoja donde aparece (o la de una columna explícita).
    - La escritura va por lotes a la función SQL importar_inventario_lote
      (una transacción por lote), no fila por fila.
    """
    # 'def' (no 'async def'): las llamadas a Supabase son bloqueantes; así FastAPI
    # usa el threadpool y no congela el servidor mientras se importa.
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "inventario")

    return importar_planilla(archivo, taller_id)

@router.get("/plantilla-inventario")
def plantilla_inventario(request: Request):
    _, taller_id = obtener_cliente_seguro(request)  # solo usuarios autenticados
    exigir_modulo(taller_id, "inventario")
    return Response(
        content=generar_plantilla(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Plantilla_Inventario.xlsx"'},
    )

@router.get("/inventario/opciones")
def opciones_inventario(request: Request):
    """Códigos del inventario del taller (para elegir materiales)."""
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "inventario")
    filas = repo_inventario.opciones(taller_id)
    return {"repuestos": filas}

@router.get("/exportar-inventario")
def exportar_inventario(request: Request):
    try:
        cliente_seguro, taller_id = obtener_cliente_seguro(request)
        exigir_modulo(taller_id, "inventario")

        contenido, nombre_archivo = exportar(cliente_seguro, taller_id)
        return Response(
            content=contenido,
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
        )

    except HTTPException:
        raise
    except Exception as e:
        # El detalle técnico queda en el registro del servidor, no en la respuesta
        print(f"[exportar-inventario] error: {e}")
        return {"status": "error_critico", "motivo_exacto": "No se pudo generar el archivo de inventario."}
