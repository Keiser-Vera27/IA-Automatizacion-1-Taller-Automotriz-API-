"""
Proveedores de IA (Groq principal, DeepSeek respaldo). El resto del sistema
no sabe qué proveedor responde: solo llama a las funciones de este módulo.
"""

import json

from openai import OpenAI as ClienteOpenAICompatible

from backend.core.config import DEEPSEEK_API_KEY, GROQ_API_KEY

# ==============================================================================
# PROVEEDORES DE IA — Groq (principal) + DeepSeek (respaldo)
# ==============================================================================
# Ambos hablan el mismo formato compatible con OpenAI, así que comparten
# el mismo código de llamada — solo cambia la URL base, la key y el modelo.
# Si DEEPSEEK_API_KEY no está configurada, el sistema sigue funcionando
# solo con Groq (respaldo desactivado, no roto).

# Límite de espera por llamada: una IA colgada no debe bloquear la petición.
TIMEOUT_IA_SEG = 20

groq_client = ClienteOpenAICompatible(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1",
                                      timeout=TIMEOUT_IA_SEG)
deepseek_client = ClienteOpenAICompatible(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com",
                                          timeout=TIMEOUT_IA_SEG) if DEEPSEEK_API_KEY else None

MODELO_GROQ = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile fue descontinuado por Groq el 16-ago-2026
MODELO_DEEPSEEK = "deepseek-v4-flash"  # deepseek-chat quedó retirado el 24-jul-2026


def hay_respaldo() -> bool:
    """True si el proveedor de respaldo (DeepSeek) está configurado."""
    return deepseek_client is not None


def _con_respaldo(operacion, tarea: str):
    """
    Único lugar con la regla "Groq primero, DeepSeek si Groq falla".
    'operacion(cliente, modelo)' hace la llamada y devuelve el resultado.
    Devuelve (resultado, "groq" | "deepseek"). Si no hay respaldo, relanza el
    error de Groq; si el respaldo también falla, se propaga su error.
    """
    try:
        return operacion(groq_client, MODELO_GROQ), "groq"
    except Exception as e_groq:
        print(f"Groq falló {tarea}, probando respaldo con DeepSeek: {e_groq}")
        if not deepseek_client:
            raise
    return operacion(deepseek_client, MODELO_DEEPSEEK), "deepseek"


def generar_json_con_respaldo(prompt: str, temperature: float = 0.0) -> tuple[dict, str]:
    """
    Pide una respuesta JSON. Intenta primero con Groq; si falla por
    cualquier motivo (incluido un JSON inválido), reintenta con DeepSeek
    (si está configurado) antes de lanzar la excepción.
    Devuelve (json_parseado, "groq" o "deepseek").
    """
    prompt_json = prompt + "\n\nResponde ÚNICAMENTE con JSON válido, sin explicación."

    def operacion(cliente, modelo):
        resp = cliente.chat.completions.create(
            model=modelo,
            temperature=temperature,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt_json}],
        )
        return json.loads(resp.choices[0].message.content)

    return _con_respaldo(operacion, "generando JSON")


def elegir_herramienta_con_respaldo(mensajes: list[dict], herramientas: list[dict]):
    """
    Deja que la IA elija qué herramienta (función) usar para responder.
    Devuelve el mensaje del modelo (con tool_calls o con texto directo).
    """
    def operacion(cliente, modelo):
        resp = cliente.chat.completions.create(
            model=modelo, messages=mensajes, tools=herramientas, tool_choice="auto",
        )
        return resp.choices[0].message

    mensaje, _ = _con_respaldo(operacion, "eligiendo la herramienta")
    return mensaje


def redactar_con_respaldo(mensajes: list[dict]) -> str:
    """Pide a la IA un texto libre (sin JSON ni herramientas)."""
    def operacion(cliente, modelo):
        resp = cliente.chat.completions.create(model=modelo, messages=mensajes)
        return resp.choices[0].message.content

    texto, _ = _con_respaldo(operacion, "redactando la respuesta")
    return texto
