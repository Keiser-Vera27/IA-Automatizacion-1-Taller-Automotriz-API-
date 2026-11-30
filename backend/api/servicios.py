"""
Rutas del catálogo de servicios, sus garantías y materiales.
"""

import re
from fastapi import APIRouter, HTTPException, Request
from postgrest.exceptions import APIError

from backend.servicios.acceso import obtener_cliente_seguro
from backend.modelos.servicios import (
    ConfigMaterialesServicio,
    GarantiaServicio,
    GarantiaTaller,
    NuevoMaterialServicio,
    NuevoServicio,
)
from backend.repositorios import catalogo as repo_catalogo
from backend.repositorios import inventario as repo_inventario
from backend.repositorios import talleres as repo_talleres
from backend.servicios.catalogo import _error_migracion_materiales, _servicio_del_taller
from backend.servicios.garantias import obtener_garantia_taller
from backend.servicios.modulos import exigir_modulo, modulo_activo

router = APIRouter()

@router.get("/servicios")
def listar_servicios(request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    data = repo_catalogo.listar(cliente_seguro, taller_id)
    dias, km = obtener_garantia_taller(taller_id)
    try:
        if not modulo_activo(taller_id, "materiales_servicio"):
            raise LookupError("módulo de materiales no incluido")
        conteo: dict[str, int] = {}
        for f in repo_catalogo.servicios_con_materiales(taller_id):
            conteo[str(f["servicio_id"])] = conteo.get(str(f["servicio_id"]), 0) + 1
        for sv in data:
            sv["n_materiales"] = conteo.get(str(sv["id"]), 0)
    except Exception:
        pass   # migración de materiales aún no ejecutada
    return {"servicios": data, "garantia_defecto": {"dias": dias, "km": km}}

@router.post("/servicios")
def agregar_servicio(datos: NuevoServicio, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    fila = {"taller_id": taller_id, "nombre_servicio": datos.nombre_servicio.strip(), "precio_base": datos.precio_base}
    if datos.garantia_dias is not None:
        fila["garantia_dias"] = datos.garantia_dias
    if datos.garantia_km is not None:
        fila["garantia_km"] = datos.garantia_km
    repo_catalogo.crear(cliente_seguro, fila)
    return {"status": "ok", "mensaje": "Servicio agregado exitosamente"}

@router.put("/garantia-taller")
def actualizar_garantia_taller(datos: GarantiaTaller, request: Request):
    """El dueño define la garantía por defecto de SU taller."""
    _, taller_id = obtener_cliente_seguro(request)
    try:
        # Cliente admin filtrado por el taller del JWT (talleres puede no tener política de UPDATE)
        repo_talleres.actualizar(taller_id, {"garantia_dias_defecto": datos.dias, "garantia_km_defecto": datos.km})
    except APIError as e:
        if "garantia" in str(e):
            raise HTTPException(status_code=500, detail="Falta ejecutar en Supabase la migración sql/2026-09-23e_garantias_kilometraje.sql.")
        raise
    return {"status": "ok"}

@router.get("/servicios/{servicio_id}/materiales")
def listar_materiales_servicio(servicio_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    servicio = _servicio_del_taller(servicio_id, taller_id)
    try:
        filas = repo_catalogo.materiales_del_servicio(taller_id, servicio_id)
    except Exception as e:
        _error_migracion_materiales(e)
    return {
        "servicio": {"id": servicio["id"], "nombre": servicio.get("nombre_servicio"),
                     "materiales_incluidos": servicio.get("materiales_incluidos") is not False},
        "materiales": [{"id": f["id"], "codigo": (f.get("inventario") or {}).get("codigo", ""),
                        "nombre": (f.get("inventario") or {}).get("nombre", ""),
                        "stock": (f.get("inventario") or {}).get("cantidad"),
                        "cantidad": float(f.get("cantidad") or 0), "por_cilindro": bool(f.get("por_cilindro")),
                        "modelo": f.get("modelo") or ""} for f in filas],
    }

@router.post("/servicios/{servicio_id}/materiales")
def agregar_material_servicio(servicio_id: str, datos: NuevoMaterialServicio, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    _servicio_del_taller(servicio_id, taller_id)
    inv = repo_inventario.buscar_por_codigo(taller_id, datos.codigo.strip(), "id")
    if not inv:
        raise HTTPException(status_code=400, detail=f"El código '{datos.codigo.strip()}' no existe en el inventario de este taller.")
    try:
        repo_catalogo.agregar_material({
            "taller_id": taller_id, "servicio_id": servicio_id, "inventario_id": inv["id"],
            "cantidad": datos.cantidad, "por_cilindro": datos.por_cilindro,
            "modelo": re.sub(r"\s+", " ", datos.modelo).strip() or None,
        })
    except APIError as e:
        if e.code == "23505":
            raise HTTPException(status_code=409, detail="Ese material ya está en esta variante del servicio.")
        _error_migracion_materiales(e)
    return {"status": "ok"}

@router.delete("/servicios/{servicio_id}/materiales/{material_id}")
def eliminar_material_servicio(servicio_id: str, material_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    res = repo_catalogo.quitar_material(taller_id, servicio_id, material_id)
    if not res:
        raise HTTPException(status_code=404, detail="No se encontró el material en este servicio.")
    return {"status": "ok"}

@router.patch("/servicios/{servicio_id}/materiales-config")
def configurar_materiales_servicio(servicio_id: str, datos: ConfigMaterialesServicio, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    _servicio_del_taller(servicio_id, taller_id)
    try:
        repo_catalogo.actualizar_materiales_incluidos(taller_id, servicio_id, datos.materiales_incluidos)
    except APIError as e:
        _error_migracion_materiales(e)
    return {"status": "ok"}

@router.patch("/servicios/{servicio_id}/garantia")
def actualizar_garantia_servicio(servicio_id: str, datos: GarantiaServicio, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    res = repo_catalogo.actualizar_garantia(cliente_seguro, taller_id, servicio_id,
                                            datos.garantia_dias, datos.garantia_km)
    if not res:
        raise HTTPException(status_code=404, detail="No se encontró el servicio en este taller.")
    return {"status": "ok"}

@router.delete("/servicios/{servicio_id}")
def eliminar_servicio(servicio_id: str, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    repo_catalogo.eliminar(cliente_seguro, taller_id, servicio_id)
    return {"status": "ok", "mensaje": "Servicio eliminado"}
