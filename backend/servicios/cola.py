"""
Cola de mensajes: borradores firmados, encolado de registros y estados
de reproceso.
"""

import base64
import hashlib
import hmac
import json
import os
import time
from fastapi import HTTPException
from postgrest.exceptions import APIError

from backend.core.config import supabase
from backend.core.normalizacion import _sin_tildes

# Estados de la cola agrupados para el monitor del panel
FILTROS_COLA = {
    "errores": lambda q: q.ilike("estado", "Error%"),
    "bloqueados": lambda q: q.ilike("estado", "Bloqueado%"),
    "pendientes": lambda q: q.in_("estado", ["Pendiente", "Procesando"]),
}
# Solo se reprocesan mensajes que fallaron o se bloquearon: reprocesar uno ya
# procesado (o que está en curso) podría registrar la misma orden dos veces.
ESTADOS_NO_REPROCESABLES = ("Procesado", "Pendiente", "Procesando")

# --- Borrador firmado: el backend devuelve lo que extrajo la IA junto con una
# firma HMAC. Al completar los datos en el modal, el navegador lo reenvía y el
# backend verifica la firma: así no se vuelve a llamar a la IA y nadie puede
# alterar los datos extraídos ni usarlos en otro taller.
_CLAVE_BORRADOR = hashlib.sha256(f"borrador-orden:{os.getenv('SUPABASE_SERVICE_ROLE_KEY', '')}".encode()).digest()
VIGENCIA_BORRADOR_SEG = 30 * 60

def firmar_borrador(taller_id, texto: str, resultado: dict) -> str:
    cuerpo = json.dumps({"t": str(taller_id), "ts": int(time.time()), "texto": texto, "resultado": resultado},
                        ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    firma = hmac.new(_CLAVE_BORRADOR, cuerpo, hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(cuerpo).decode() + "." + firma

def verificar_borrador(token: str, taller_id) -> dict:
    try:
        cuerpo_b64, firma = token.rsplit(".", 1)
        cuerpo = base64.urlsafe_b64decode(cuerpo_b64.encode())
        esperada = hmac.new(_CLAVE_BORRADOR, cuerpo, hashlib.sha256).hexdigest()
        datos = json.loads(cuerpo)
    except Exception:
        raise HTTPException(status_code=400, detail="El borrador de la orden no es válido. Vuelve a escribir el registro.")
    if not hmac.compare_digest(firma, esperada) or datos.get("t") != str(taller_id):
        raise HTTPException(status_code=400, detail="El borrador de la orden no es válido. Vuelve a escribir el registro.")
    if time.time() - datos.get("ts", 0) > VIGENCIA_BORRADOR_SEG:
        raise HTTPException(status_code=400, detail="El borrador expiró (más de 30 minutos). Vuelve a escribir el registro.")
    return datos

def encolar_registro(cliente, taller_id, texto: str, tiempo: str, resultado: dict | None):
    """Guarda el mensaje en la cola. Si ya viene validado, se guarda también lo
    extraído (el trabajador no vuelve a llamar a la IA). Si la columna
    datos_extraidos aún no existe (migración sin ejecutar), se guarda sin ella."""
    fila = {"taller_id": taller_id, "texto": texto, "fecha_hora": tiempo, "estado": "Pendiente"}
    if resultado is not None:
        try:
            cliente.table("cola_mensajes").insert({**fila, "datos_extraidos": resultado}).execute()
            return
        except APIError as e:
            if "datos_extraidos" not in str(e):
                raise
            print("Aviso: falta la columna cola_mensajes.datos_extraidos; se encola sin datos pre-extraídos.")
    cliente.table("cola_mensajes").insert(fila).execute()

def obtener_datos_pre_extraidos(msj: dict) -> dict | None:
    """Datos ya validados que vienen con el mensaje de la cola (o None)."""
    if "datos_extraidos" in msj:
        return msj.get("datos_extraidos") or None
    try:  # la función RPC de la cola puede no devolver esta columna
        fila = supabase.table("cola_mensajes").select("datos_extraidos").eq("id", msj["id"]).limit(1).execute().data
        return (fila[0].get("datos_extraidos") if fila else None) or None
    except Exception:
        return None

def aplicar_precios_corregidos(rep: dict, precios: dict | None):
    """Aplica al borrador los precios que el usuario corrigió en la ventana.
    - Solo afecta lo que trae ESTE mensaje (repuestos_usados y trabajos_nuevos):
      el borrador está firmado, así que no se pueden agregar ítems nuevos.
    - Repuestos: precio unitario >= 0 (0 = regalado). Trabajos: precio > 0
      (un trabajo en 0 vuelve al precio del catálogo al normalizar)."""
    if not precios:
        return
    def numero(v, minimo):
        try:
            n = round(float(v), 2)
        except (TypeError, ValueError):
            return None
        return n if minimo <= n <= 100000 else None

    por_codigo = {str(k): numero(v, 0) for k, v in (precios.get("repuestos") or {}).items()}
    for r in rep.get("repuestos_usados") or []:
        nuevo = por_codigo.get(str(r.get("codigo")))
        if nuevo is not None:
            r["precio_unitario"] = nuevo

    por_trabajo = {_sin_tildes(k).strip(): numero(v, 0.01) for k, v in (precios.get("trabajos") or {}).items()}
    for t in rep.get("trabajos_nuevos") or []:
        nuevo = por_trabajo.get(_sin_tildes(t.get("descripcion")).strip())
        if nuevo is not None:
            t["precio"] = nuevo
    # Con precios corregidos manda la suma: un monto total dicho en el mensaje ya no aplica
    if any(v is not None for v in (*por_codigo.values(), *por_trabajo.values())):
        rep["cobro"] = 0.0

# Estado de la cola para un cierre rechazado por datos faltantes (no se reintenta:
# el usuario debe reenviar el mensaje con los datos completos)
ESTADO_COLA_INCOMPLETO = "Incompleto (faltan datos para cerrar)"
