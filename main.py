# ==============================================================================
# Proyecto: API del Taller Automotriz con IA, Supabase (Nube), y Proveedores
# Autor: Keiser Vera
# ==============================================================================
# Punto de arranque. Este archivo solo arma la aplicación: middleware, archivos
# estáticos, rutas y tareas de inicio. La lógica vive en el paquete backend/:
#
#   backend/core/          configuración, seguridad, fechas y normalización
#   backend/modelos/       esquemas de entrada (Pydantic)
#   backend/ia/            proveedores de IA, prompts y gerente analítico
#   backend/servicios/     reglas del negocio (órdenes, garantías, caja...)
#   backend/trabajadores/  procesos en segundo plano (cola de mensajes)
#   backend/api/           rutas HTTP, una por área del negocio
#
# Cada capa solo importa de las capas inferiores: api -> servicios -> core.
# ==============================================================================

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api import (
    admin,
    auth,
    cotizaciones,
    inventario,
    mensajes,
    ordenes,
    reportes,
    servicios,
    taller,
    vehiculos,
)
from backend.trabajadores.cola import iniciar_vigilancia_de_cola

app = FastAPI(title="API del Taller Automotriz - Cloud Edition")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# El frontend se sirve sin caché para que cada despliegue llegue de inmediato.
@app.middleware("http")
async def no_cachear_frontend(request: Request, call_next):
    respuesta = await call_next(request)
    if request.url.path.startswith("/web"):
        respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta

app.mount("/web", StaticFiles(directory="static", html=True), name="static")

# Rutas por área del negocio (el orden se conserva del archivo original).
for modulo in (auth, admin, mensajes, taller, reportes, ordenes, vehiculos,
               cotizaciones, inventario, servicios):
    app.include_router(modulo.router)

# Auto-recuperación de la cola: se revisa sola cada 3 minutos.
app.on_event("startup")(iniciar_vigilancia_de_cola)


# ==============================================================================
# CONFIGURACIÓN DE ARRANQUE PARA LA NUBE
# ==============================================================================
if __name__ == "__main__":
    import uvicorn
    puerto = int(os.environ.get("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=puerto, reload=False)
