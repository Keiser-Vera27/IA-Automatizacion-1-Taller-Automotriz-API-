"""
Configuración común de las pruebas: variables de entorno falsas para que los
módulos se puedan importar sin conectarse a Supabase ni a la IA.
"""
import os
import sys

os.environ.setdefault("SUPABASE_URL", "https://pruebas.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "clave-de-prueba-" + "x" * 30)
os.environ.setdefault("SUPABASE_ANON_KEY", "clave-anonima-" + "y" * 30)
os.environ.setdefault("GROQ_API_KEY", "groq-prueba")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
