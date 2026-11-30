"""
Configuración: lee las variables de entorno y crea el cliente de Supabase
con permisos de servicio. Es el único lugar donde se leen estas claves.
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
