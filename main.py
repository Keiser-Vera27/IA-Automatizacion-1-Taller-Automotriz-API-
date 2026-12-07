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
    alertas,
    auth,
    cotizaciones,
    inventario,
    mensajes,
    ordenes,
    publico,
    reportes,
    servicios,
    taller,
    vehiculos,
)
from backend.core.config import ORIGENES_PERMITIDOS
from backend.trabajadores.cola import iniciar_vigilancia_de_cola

app = FastAPI(title="API del Taller Automotriz - Cloud Edition")

# CORS: antes aceptaba cualquier sitio ("*") con credenciales. La app se sirve
# desde el mismo dominio, así que solo se permiten los dominios configurados.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGENES_PERMITIDOS,
    allow_credentials=False,          # la sesión viaja en el encabezado Authorization
    allow_methods=["*"],
    allow_headers=["*"],
)

# Encabezados de seguridad en todas las respuestas
ENCABEZADOS_SEGURIDAD = {
    "X-Content-Type-Options": "nosniff",              # el navegador no adivina tipos de archivo
    "X-Frame-Options": "DENY",                        # nadie puede meter la app en un iframe (clickjacking)
    "Referrer-Policy": "no-referrer",                 # el token de la cotización pública no se filtra a otros sitios
    "Strict-Transport-Security": "max-age=31536000",  # solo HTTPS (Render ya sirve HTTPS)
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


# Encabezados de seguridad y, para el frontend, sin caché (cada despliegue llega de inmediato).
@app.middleware("http")
async def no_cachear_frontend(request: Request, call_next):
    respuesta = await call_next(request)
    for clave, valor in ENCABEZADOS_SEGURIDAD.items():
        respuesta.headers.setdefault(clave, valor)
    if request.url.path.startswith(("/web", "/landing")) or request.url.path == "/":
        respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta

app.mount("/web", StaticFiles(directory="static", html=True), name="static")
# Página pública: la landing vive en static/landing/ y se sirve en "/" (backend/api/publico.py)
app.mount("/landing", StaticFiles(directory="static/landing"), name="landing")

# Rutas por área del negocio (el orden se conserva del archivo original).
for modulo in (auth, admin, mensajes, taller, reportes, ordenes, vehiculos,
               cotizaciones, inventario, servicios, alertas, publico):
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
