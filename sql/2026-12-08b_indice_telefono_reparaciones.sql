-- ==============================================================================
-- 2026-12-08b · Alertas internas de clientes · MIGRACIÓN 2 de 2
-- Índice para detectar teléfonos que aparecen en órdenes con otra cédula
-- (función alerta_telefonos_en_conflicto). Es el ÚNICO cambio sobre una tabla
-- existente: no modifica columnas ni datos de reparaciones.
--
-- IMPORTANTE: CREATE INDEX CONCURRENTLY no puede ir dentro de una transacción.
-- Ejecutar este archivo SOLO, después de la migración 1 (en el SQL Editor de
-- Supabase, sin envolverlo en begin/commit). CONCURRENTLY no bloquea las
-- escrituras en reparaciones mientras se construye.
-- Es seguro ejecutarlo más de una vez.
-- ==============================================================================

create index concurrently if not exists reparaciones_taller_telefono_idx
    on public.reparaciones (taller_id, telefono)
    where telefono is not null;

-- Si quedara un índice inválido por una ejecución interrumpida, se ve así:
--   select indexrelid::regclass from pg_index where not indisvalid;
-- y se corrige con: drop index concurrently reparaciones_taller_telefono_idx; y volver a ejecutar.

-- ==============================================================================
-- REVERSIÓN
-- ==============================================================================
-- drop index concurrently if exists public.reparaciones_taller_telefono_idx;
