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
