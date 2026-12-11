"""
Alta y edición de talleres desde el panel de administración.
"""

from fastapi import HTTPException

from backend.modelos.admin import ActualizarTallerRequest, NuevoTallerRequest
from backend.repositorios import talleres as repo_talleres, usuarios as repo_usuarios
from backend.servicios.modulos import (
    error_migracion_planes,
    es_error_migracion_planes,
    invalidar_cache_modulos,
    leer_config_modulos,
    leer_planes,
    PERIODOS_FACTURACION,
    registrar_historial_modulos,
)


def crear_taller_con_jefe(datos: NuevoTallerRequest, admin_id: str | None = None):
    """Crea el taller con su plan y la cuenta del dueño. La cuenta nace como
    "personal"; solo si el superadmin marcó "cuenta supervisora" se crea como
    "supervisor". Nunca se asigna "jefe" a una cuenta nueva."""
    periodo = datos.periodo_facturacion or (datos.plan if datos.plan in PERIODOS_FACTURACION else "mensual")
    fila_taller = {
        "nombre": datos.nombre_taller,
        "email": datos.email_jefe,
        "plan": periodo,                 # columna antigua: se mantiene como copia del periodo
        "estado_pago": "activo",
    }
    try:
        if datos.plan_codigo not in {p["codigo"] for p in leer_planes()}:
            raise HTTPException(status_code=400, detail=f"El plan '{datos.plan_codigo}' no existe")
        taller_creado = repo_talleres.crear(
            {**fila_taller, "plan_codigo": datos.plan_codigo, "periodo_facturacion": periodo})
    except HTTPException:
        raise
    except Exception as e:
        if not es_error_migracion_planes(e):
            raise
        # Migración de planes aún no ejecutada: se crea como antes
        taller_creado = repo_talleres.crear(fila_taller)

    if not taller_creado:
        raise HTTPException(status_code=500, detail="No se pudo crear el registro del taller")

    taller_id = taller_creado[0]["id"]

    rol = "supervisor" if datos.cuenta_supervisora else "personal"
    try:
        usuario_id = repo_usuarios.crear_usuario(datos.email_jefe, datos.password_jefe, taller_id, rol)
    except Exception as e:
        return {
            "status": "parcial",
            "taller_id": taller_id,
            "mensaje": f"Taller creado, pero la cuenta del dueño falló: {e}."
        }

    # Import local: evita un ciclo (usuarios_taller importa repositorios de talleres)
    from backend.servicios.usuarios_taller import registrar_creacion
    aviso = registrar_creacion(admin_id, usuario_id, taller_id, f"Cuenta del dueño al crear el taller, como {rol}")
    return {"status": "éxito", "taller_id": taller_id, "rol": rol, "aviso": aviso,
            "mensaje": f"Taller '{datos.nombre_taller}' creado."}


def actualizar_datos_taller(taller_id: str, datos: ActualizarTallerRequest, admin_email):
    """Actualiza los datos del taller (nombre, contacto, suscripción, plan)."""
    cambios = {k: v for k, v in datos.model_dump().items() if v is not None}
    if not cambios:
        raise HTTPException(status_code=400, detail="No enviaste ningún campo para actualizar")

    # 'plan' antiguo = periodo. Ambas columnas se mantienen iguales.
    if cambios.get("plan") in PERIODOS_FACTURACION and "periodo_facturacion" not in cambios:
        cambios["periodo_facturacion"] = cambios["plan"]
    if "periodo_facturacion" in cambios:
        cambios["plan"] = cambios["periodo_facturacion"]

    plan_anterior = None
    if "plan_codigo" in cambios:
        try:
            if cambios["plan_codigo"] not in {p["codigo"] for p in leer_planes()}:
                raise HTTPException(status_code=400, detail=f"El plan '{cambios['plan_codigo']}' no existe")
            plan_anterior = leer_config_modulos(taller_id)[0]
        except HTTPException:
            raise
        except Exception as e:
            error_migracion_planes(e)

    try:
        repo_talleres.actualizar(taller_id, cambios)
    except Exception as e:
        error_migracion_planes(e)

    if plan_anterior is not None and plan_anterior != cambios["plan_codigo"]:
        registrar_historial_modulos(admin_email, [{"taller_id": taller_id, "accion": "cambio_plan",
                                               "detalle": f"{plan_anterior} -> {cambios['plan_codigo']}"}])
        invalidar_cache_modulos(taller_id)
    return {"status": "éxito", "mensaje": "Taller actualizado", "cambios": cambios}
