"""
Configuración: único lugar donde se leen las variables de entorno. También
crea el cliente de Supabase con permisos de servicio.
"""

import os

from dotenv import load_dotenv
from supabase import Client, create_client

# ==============================================================================
# CONFIGURACIÓN DE SUPABASE Y CLIENTE DE IA
# ==============================================================================

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Claves de los proveedores de IA (los clientes se crean en backend/ia/proveedores.py).
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

# Dirección pública fija para los links que se envían al cliente (opcional).
URL_PUBLICA = os.getenv("URL_PUBLICA")

# Otros dominios desde los que el navegador puede llamar a la API (CORS), separados
# por comas. La app y el panel se sirven desde el mismo dominio (/web), así que
# normalmente queda vacío.
ORIGENES_PERMITIDOS = [o.strip() for o in os.getenv("ORIGENES_PERMITIDOS", "").split(",") if o.strip()]

# WhatsApp de ventas del botón "Solicitar acceso o demo" de la landing: solo dígitos con
# código de país. Por defecto el número de Keiser (0997722244, Ecuador -> 593997722244).
# Vacío = el botón no se muestra.
WHATSAPP_DEMO = "".join(c for c in os.getenv("WHATSAPP_DEMO", "593997722244") if c.isdigit())

# Código de verificación de Google Search Console (método "Etiqueta HTML"): solo el valor
# de content="...". Vacío = no se agrega la etiqueta.
GOOGLE_SITE_VERIFICATION = os.getenv("GOOGLE_SITE_VERIFICATION", "").strip()
