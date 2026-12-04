"""
Rutas del panel de administración global (solo superadministrador).
"""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from backend.core.tiempo import hoy_ecuador_str
from backend.modelos.admin import (
    ActualizarTallerRequest,
    ModulosTallerRequest,
    NuevoTallerRequest,
    NuevoUsuarioTallerRequest,
    PagoRequest,
    PlanRequest,
)
from backend.repositorios import (
    cola_mensajes as repo_cola,
    modulos as repo_modulos,
    pagos as repo_pagos,
    talleres as repo_talleres,
    usuarios as repo_usuarios,
)
from backend.servicios.acceso import email_del_admin, obtener_superadmin
from backend.servicios.cola import ESTADOS_NO_REPROCESABLES
from backend.servicios.modulos import (
    actualizar_plan,
    calcular_modulos,
    catalogo_modulos,
    error_migracion_planes,
    estado_modulos_taller,
    excepcion_vigente,
    guardar_modulos_taller,
    leer_planes,
    MIGRACION_PLANES,
)
from backend.servicios.pagos import falta_tabla_pagos, MIGRACION_PAGOS, registrar_pago
from backend.servicios.panel_admin import ficha_360, metricas_globales, resumen_de_ingresos
from backend.servicios.talleres import actualizar_datos_taller, crear_taller_con_jefe
from backend.trabajadores.cola import trabajador_silencioso

router = APIRouter()

@router.post("/admin/talleres")
def crear_taller(datos: NuevoTallerRequest, request: Request):
    obtener_superadmin(request)

    return crear_taller_con_jefe(datos)


@router.get("/admin/talleres")
def listar_talleres(request: Request):
    obtener_superadmin(request)
    data = repo_talleres.listar_ordenados()
    try:
        # Todo en 3 consultas (no 3 por taller)
        planes = {p["codigo"]: p for p in leer_planes()}
        excepciones_por_taller: dict[str, list] = {}
        for e in repo_modulos.listar_excepciones():
            excepciones_por_taller.setdefault(str(e["taller_id"]), []).append(e)
        hoy = hoy_ecuador_str()
        for t in data:
            plan = planes.get(t.get("plan_codigo") or "pro") or {"nombre": t.get("plan_codigo"), "modulos": []}
            excepciones = excepciones_por_taller.get(str(t["id"]), [])
            t["plan_nombre"] = plan["nombre"]
            t["periodo"] = t.get("periodo_facturacion") or t.get("plan")
            t["modulos"] = sorted(calcular_modulos(plan["modulos"], excepciones, hoy))
            t["n_excepciones"] = sum(1 for e in excepciones if excepcion_vigente(e, hoy))
    except Exception as e:
        print(f"Listado de talleres sin datos de planes (¿falta {MIGRACION_PLANES}?): {e}")
    return {"talleres": data}


@router.patch("/admin/talleres/{taller_id}")
def actualizar_taller(taller_id: str, datos: ActualizarTallerRequest, request: Request):
    obtener_superadmin(request)
    admin_email = email_del_admin(request)
    return actualizar_datos_taller(taller_id, datos, admin_email)


@router.post("/admin/talleres/{taller_id}/usuarios")
def agregar_usuario_taller(taller_id: str, datos: NuevoUsuarioTallerRequest, request: Request):
    obtener_superadmin(request)
    taller = repo_talleres.existe(taller_id)
    if not taller:
        raise HTTPException(status_code=404, detail="Ese taller no existe")

    try:
        repo_usuarios.crear_usuario(datos.email, datos.password, taller_id, datos.rol)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo crear el usuario: {e}")

    return {"status": "éxito", "mensaje": f"Usuario agregado."}

@router.get("/admin/dashboard-metrics")
def get_dashboard_metrics(request: Request):
    obtener_superadmin(request)
    
    return metricas_globales()
# ---------------------------------------------------
@router.get("/admin/talleres/{taller_id}/ficha-360")
def obtener_ficha_360(taller_id: str, request: Request):
    obtener_superadmin(request)
    
    return ficha_360(taller_id)


@router.get("/admin/planes")
def admin_listar_planes(request: Request):
    obtener_superadmin(request)
    try:
        return {"planes": leer_planes(), "modulos": catalogo_modulos()}
    except Exception as e:
        error_migracion_planes(e)


@router.put("/admin/planes/{codigo}")
def admin_actualizar_plan(codigo: str, datos: PlanRequest, request: Request):
    obtener_superadmin(request)
    admin_email = email_del_admin(request)
    return actualizar_plan(codigo, datos, admin_email)


@router.get("/admin/talleres/{taller_id}/modulos")
def admin_modulos_taller(taller_id: str, request: Request):
    obtener_superadmin(request)
    try:
        return estado_modulos_taller(taller_id)
    except HTTPException:
        raise
    except Exception as e:
        error_migracion_planes(e)


@router.put("/admin/talleres/{taller_id}/modulos")
def admin_guardar_modulos_taller(taller_id: str, datos: ModulosTallerRequest, request: Request):
    obtener_superadmin(request)
    admin_email = email_del_admin(request)
    return guardar_modulos_taller(taller_id, datos, admin_email)


@router.post("/admin/talleres/{taller_id}/pagos")
def registrar_pago_taller(taller_id: str, datos: PagoRequest, request: Request):
    """Registra un cobro y renueva el taller: queda activo hasta 'cubre_hasta'."""
    obtener_superadmin(request)
    admin_email = email_del_admin(request)
    return registrar_pago(taller_id, datos, admin_email)


@router.get("/admin/talleres/{taller_id}/pagos")
def listar_pagos_taller(taller_id: str, request: Request):
    """Historial de pagos de un taller (el más reciente primero)."""
    obtener_superadmin(request)
    try:
        pagos = repo_pagos.del_taller(taller_id)
    except Exception as e:
        if falta_tabla_pagos(e):
            return {"pagos": [], "total": 0, "falta_migracion": MIGRACION_PAGOS}
        raise HTTPException(status_code=500, detail=str(e))
    return {"pagos": pagos, "total": round(sum(float(p["monto"]) for p in pagos), 2)}


@router.get("/admin/resumen")
def resumen_admin(request: Request, meses: int = 6):
    """Todo lo que muestra el Resumen del panel admin en una sola respuesta.
    meses = 6 o 12 (0 = desde el primer pago)."""
    obtener_superadmin(request)
    return resumen_de_ingresos(meses)


@router.get("/admin/cola")
def obtener_cola_ia(request: Request, limite: int = 50, filtro: str = "todos"):
    """Últimos mensajes de la cola de Geor IA. filtro: todos | errores | bloqueados | pendientes.
    Devuelve también cuántos hay de cada grupo en toda la cola (para los filtros del panel)."""
    obtener_superadmin(request)
    limite = min(max(limite, 1), 200)
    try:
        mensajes = repo_cola.listar_para_panel(filtro, limite)

        conteos = {}
        for clave in repo_cola.FILTROS_COLA:
            try:
                conteos[clave] = repo_cola.contar_por_filtro(clave)
            except Exception:
                conteos[clave] = None   # el filtro sigue funcionando aunque falle el conteo
        return {"mensajes": mensajes, "conteos": conteos, "filtro": filtro if filtro in repo_cola.FILTROS_COLA else "todos"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al leer la cola: {str(e)}")

@router.post("/admin/cola/{mensaje_id}/reprocesar")
def reprocesar_mensaje(mensaje_id: str, background_tasks: BackgroundTasks, request: Request):
    obtener_superadmin(request)
    fila = repo_cola.obtener_estado(mensaje_id)
    if not fila:
        raise HTTPException(status_code=404, detail="Ese mensaje ya no existe en la cola")
    estado = fila[0].get("estado") or ""
    if estado in ESTADOS_NO_REPROCESABLES:
        raise HTTPException(status_code=409, detail=f"Este mensaje está \"{estado}\": no se reprocesa para no duplicar el registro.")
    try:
        # 1. Regresamos el estado a "Pendiente"
        repo_cola.actualizar(mensaje_id, {"estado": "Pendiente"})

        # 2. ¡Despertamos al trabajador silencioso inmediatamente!
        background_tasks.add_task(trabajador_silencioso)

        return {"status": "éxito", "mensaje": "Mensaje enviado a reprocesamiento"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
