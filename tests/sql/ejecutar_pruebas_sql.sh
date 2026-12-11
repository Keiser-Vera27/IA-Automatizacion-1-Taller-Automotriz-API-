#!/usr/bin/env bash
# Prueba las migraciones de alertas en un Postgres LOCAL (nunca en producción).
# Uso: PGURL="postgresql://postgres@localhost:5432" tests/sql/ejecutar_pruebas_sql.sh
# Crea una base desechable "prueba_alertas", aplica el entorno simulado de
# Supabase, las dos migraciones (dos veces, para comprobar que son repetibles)
# y las pruebas, que se ejecutan dentro de una transacción revertida.
set -euo pipefail
cd "$(dirname "$0")/../.."
PGURL="${PGURL:-postgresql://postgres@localhost:5432}"
psql "$PGURL/postgres" -v ON_ERROR_STOP=1 -q -c "drop database if exists prueba_alertas" -c "create database prueba_alertas"
DB="$PGURL/prueba_alertas"
correr() { psql "$DB" -v ON_ERROR_STOP=1 -q -f "$1" > /dev/null 2>&1 || { psql "$DB" -v ON_ERROR_STOP=1 -q -f "$1"; exit 1; }; }
correr tests/sql/00_entorno_supabase_simulado.sql
correr sql/2026-12-08_alertas_clientes.sql
correr sql/2026-12-08_alertas_clientes.sql            # repetible
correr sql/2026-12-08b_indice_telefono_reparaciones.sql
correr sql/2026-12-08b_indice_telefono_reparaciones.sql   # repetible
psql "$DB" -v ON_ERROR_STOP=1 -q -f tests/sql/10_pruebas_alertas.sql 2>&1 | grep -E "OK |FALLO|ERROR|PASARON"
psql "$PGURL/postgres" -q -c "drop database prueba_alertas"
