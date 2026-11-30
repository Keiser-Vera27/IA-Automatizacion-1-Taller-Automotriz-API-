"""
Rutas del catálogo de servicios, sus garantías y materiales.
"""

import re
from fastapi import APIRouter, HTTPException, Request
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.seguridad import obtener_cliente_seguro
from backend.modelos.servicios import (
    ConfigMaterialesServicio,
    GarantiaServicio,
    GarantiaTaller,
    NuevoMaterialServicio,
    NuevoServicio,
)
from backend.servicios.catalogo import _error_migracion_materiales, _servicio_del_taller
from backend.servicios.garantias import obtener_garantia_taller
from backend.servicios.modulos import exigir_modulo, modulo_activo

router = APIRouter()

@router.get("/servicios")
def listar_servicios(request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    data = cliente_seguro.table("servicios").select("*").eq("taller_id", taller_id).order("nombre_servicio").execute().data
    dias, km = obtener_garantia_taller(taller_id)
    try:
        if not modulo_activo(taller_id, "materiales_servicio"):
            raise LookupError("módulo de materiales no incluido")
        conteo: dict[str, int] = {}
        for f in (supabase.table("servicio_materiales").select("servicio_id").eq("taller_id", taller_id).execute().data or []):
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
    cliente_seguro.table("servicios").insert(fila).execute()
    return {"status": "ok", "mensaje": "Servicio agregado exitosamente"}

@router.put("/garantia-taller")
def actualizar_garantia_taller(datos: GarantiaTaller, request: Request):
    """El dueño define la garantía por defecto de SU taller."""
    _, taller_id = obtener_cliente_seguro(request)
    try:
        # Cliente admin filtrado por el taller del JWT (talleres puede no tener política de UPDATE)
        supabase.table("talleres").update({"garantia_dias_defecto": datos.dias, "garantia_km_defecto": datos.km}).eq("id", taller_id).execute()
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
        filas = (supabase.table("servicio_materiales").select("*, inventario(codigo, nombre, cantidad)")
                 .eq("taller_id", taller_id).eq("servicio_id", servicio_id).order("id").execute()).data or []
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
    inv = (supabase.table("inventario").select("id").eq("taller_id", taller_id)
           .eq("codigo", datos.codigo.strip()).limit(1).execute()).data
    if not inv:
        raise HTTPException(status_code=400, detail=f"El código '{datos.codigo.strip()}' no existe en el inventario de este taller.")
    try:
        supabase.table("servicio_materiales").insert({
            "taller_id": taller_id, "servicio_id": servicio_id, "inventario_id": inv[0]["id"],
            "cantidad": datos.cantidad, "por_cilindro": datos.por_cilindro,
            "modelo": re.sub(r"\s+", " ", datos.modelo).strip() or None,
        }).execute()
    except APIError as e:
        if e.code == "23505":
            raise HTTPException(status_code=409, detail="Ese material ya está en esta variante del servicio.")
        _error_migracion_materiales(e)
    return {"status": "ok"}

@router.delete("/servicios/{servicio_id}/materiales/{material_id}")
def eliminar_material_servicio(servicio_id: str, material_id: str, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    res = (supabase.table("servicio_materiales").delete().eq("id", material_id)
           .eq("servicio_id", servicio_id).eq("taller_id", taller_id).execute()).data
    if not res:
        raise HTTPException(status_code=404, detail="No se encontró el material en este servicio.")
    return {"status": "ok"}

@router.patch("/servicios/{servicio_id}/materiales-config")
def configurar_materiales_servicio(servicio_id: str, datos: ConfigMaterialesServicio, request: Request):
    _, taller_id = obtener_cliente_seguro(request)
    exigir_modulo(taller_id, "materiales_servicio")
    _servicio_del_taller(servicio_id, taller_id)
    try:
        supabase.table("servicios").update({"materiales_incluidos": datos.materiales_incluidos}) \
            .eq("id", servicio_id).eq("taller_id", taller_id).execute()
    except APIError as e:
        _error_migracion_materiales(e)
    return {"status": "ok"}

@router.patch("/servicios/{servicio_id}/garantia")
def actualizar_garantia_servicio(servicio_id: str, datos: GarantiaServicio, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    res = (cliente_seguro.table("servicios")
           .update({"garantia_dias": datos.garantia_dias, "garantia_km": datos.garantia_km})
           .eq("id", servicio_id).eq("taller_id", taller_id).execute())
    if not res.data:
        raise HTTPException(status_code=404, detail="No se encontró el servicio en este taller.")
    return {"status": "ok"}

@router.delete("/servicios/{servicio_id}")
def eliminar_servicio(servicio_id: str, request: Request):
    cliente_seguro, taller_id = obtener_cliente_seguro(request)
    cliente_seguro.table("servicios").delete().eq("id", servicio_id).eq("taller_id", taller_id).execute()
    return {"status": "ok", "mensaje": "Servicio eliminado"}
