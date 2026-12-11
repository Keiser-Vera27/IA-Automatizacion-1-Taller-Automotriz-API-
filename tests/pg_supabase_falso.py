"""
Cliente de Supabase FALSO para las pruebas de integración: traduce las
llamadas que hace el backend (table().select().eq()... y rpc()) a SQL contra
un Postgres LOCAL con las migraciones aplicadas. Nunca toca producción.

Solo implementa lo que usan los repositorios de alertas y usuarios. Ejecuta
todo como el rol service_role, igual que el cliente admin del backend.
"""
import datetime as dt
import decimal
import uuid

import psycopg
from psycopg.types.json import Jsonb
from postgrest.exceptions import APIError


def _a_json(valor):
    """Convierte lo que devuelve Postgres a lo que devolvería PostgREST (JSON)."""
    if isinstance(valor, decimal.Decimal):
        return float(valor)
    if isinstance(valor, (dt.datetime, dt.date)):
        return valor.isoformat()
    if isinstance(valor, uuid.UUID):
        return str(valor)
    if isinstance(valor, list):
        return [_a_json(v) for v in valor]
    if isinstance(valor, dict):
        return {k: _a_json(v) for k, v in valor.items()}
    return valor


class _Resultado:
    def __init__(self, data):
        self.data = data


class _Consulta:
    def __init__(self, cliente, tabla):
        self._c, self._tabla = cliente, tabla
        self._cols, self._filtros, self._params = "*", [], []
        self._orden, self._limite = [], None

    def select(self, columnas="*"):
        self._cols = columnas
        return self

    def eq(self, columna, valor):
        self._filtros.append(f"{columna}::text = %s::text")
        self._params.append(str(valor).lower() if isinstance(valor, bool) else str(valor))
        return self

    def in_(self, columna, valores):
        self._filtros.append(f"{columna}::text = any(%s::text[])")
        self._params.append([str(v) for v in valores])
        return self

    def order(self, columna, desc=False):
        self._orden.append(f"{columna} {'desc' if desc else 'asc'}")
        return self

    def limit(self, n):
        self._limite = int(n)
        return self

    def execute(self):
        sql = f"select {self._cols} from public.{self._tabla}"
        if self._filtros:
            sql += " where " + " and ".join(self._filtros)
        if self._orden:
            sql += " order by " + ", ".join(self._orden)
        if self._limite:
            sql += f" limit {self._limite}"
        return _Resultado(self._c._filas(sql, self._params))


class _Rpc:
    def __init__(self, cliente, nombre, params):
        self._c, self._nombre, self._params = cliente, nombre, params or {}

    def execute(self):
        return _Resultado(self._c._rpc(self._nombre, self._params))


class SupabaseFalso:
    def __init__(self, url_db: str):
        self.conn = psycopg.connect(url_db, autocommit=True)
        self.conn.execute("set role service_role")

    def table(self, nombre):
        return _Consulta(self, nombre)

    def rpc(self, nombre, params=None):
        return _Rpc(self, nombre, params)

    # --- ejecución --------------------------------------------------------------
    def _ejecutar(self, sql, params):
        try:
            cur = self.conn.execute(sql, params)
        except psycopg.Error as e:
            diag = getattr(e, "diag", None)
            raise APIError({"code": getattr(e, "sqlstate", None) or "",
                            "message": getattr(diag, "message_primary", None) or str(e),
                            "details": None, "hint": None})
        return cur

    def _filas(self, sql, params):
        cur = self._ejecutar(sql, params)
        if cur.description is None:
            return []
        nombres = [d.name for d in cur.description]
        return [{n: _a_json(v) for n, v in zip(nombres, fila)} for fila in cur.fetchall()]

    def _rpc(self, nombre, params):
        # Tipos de los parámetros, como hace PostgREST al llamar la función
        fila = self.conn.execute("""
            select p.proargnames, string_to_array(oidvectortypes(p.proargtypes), ', '),
                   p.proretset, p.prorettype = 'void'::regtype
              from pg_proc p join pg_namespace n on n.oid = p.pronamespace
             where n.nspname = 'public' and p.proname = %s""", (nombre,)).fetchone()
        if fila is None:
            raise APIError({"code": "PGRST202", "message": f"función {nombre} no existe", "details": None, "hint": None})
        nombres_args, tipos, devuelve_conjunto, es_void = fila
        tipo_de = dict(zip(nombres_args or [], tipos or []))
        partes, valores = [], []
        for clave, valor in params.items():
            tipo = tipo_de[clave]
            partes.append(f"{clave} => %s::{tipo}")
            valores.append(Jsonb(valor) if tipo == "jsonb" and valor is not None else valor)
        sql = f"select * from public.{nombre}({', '.join(partes)})"
        filas = self._filas(sql, valores)
        if devuelve_conjunto:
            return filas
        if es_void or not filas:
            return None
        return next(iter(filas[0].values()))
