"""
Versiones vigentes de los documentos legales y textos exactos de las casillas
de aceptación.

Cuando cambies un documento de static/legal/ de forma importante, sube aquí su
versión (la fecha del cambio): en el siguiente ingreso, cada usuario verá otra
vez la pantalla de aceptación y quedará registrada la nueva versión.

Los textos de las casillas viven solo aquí: el frontend los recibe de
/legal/estado y la base guarda exactamente el texto que la persona marcó.
"""

# Documento -> versión vigente (AAAA-MM-DD de la última modificación importante)
VERSIONES_LEGALES = {
    "terminos": "2026-12-04",
    "privacidad": "2026-12-04",
}

# Documento -> texto de su casilla (dos casillas separadas, sin marcar por defecto)
TEXTOS_CASILLAS = {
    "terminos": "He leído y acepto los Términos y condiciones de Oficial de Registros, "
                "incluidas las cláusulas de encargo del tratamiento de datos de los clientes del taller.",
    "privacidad": "He leído la Política de privacidad y autorizo el tratamiento de mis datos "
                  "personales para las finalidades que allí se describen, incluido su envío a los "
                  "proveedores en el exterior que allí se indican.",
}

# Dirección pública de cada documento (servidos como archivos estáticos)
ENLACES_LEGALES = {
    "terminos": "/web/legal/terminos.html",
    "privacidad": "/web/legal/privacidad.html",
    "cookies": "/web/legal/cookies.html",
    "reembolsos": "/web/legal/reembolsos.html",
}

# Cómo se obtuvo la aceptación (queda en cada registro)
MEDIO_PANTALLA_INGRESO = "pantalla_aceptacion_al_ingresar"
