-- ==============================================================================
-- 2026-11-30 · Endurecimiento de seguridad (avisos del linter de Supabase)
-- ==============================================================================
-- 1. [ERROR] La tabla "servicios" no tenía RLS: con la clave anónima (pública por
--    diseño) se podía leer y modificar el catálogo de TODOS los talleres.
--    Se activa RLS con la misma regla que ya usan reparaciones, gastos,
--    inventario y cola_mensajes: cada usuario solo ve las filas de su taller
--    (taller_id del token). El backend con service_role no se ve afectado.
--    Verificado antes de aplicar: todos los usuarios jefe tienen taller_id en
--    app_metadata, así que nadie pierde acceso a su catálogo.
-- 2. [WARN] Funciones con search_path variable: se fija para que nadie pueda
--    "suplantar" una tabla creando otra con el mismo nombre en otro esquema.
-- 3. Permisos de ejecución: reclamar_mensajes_pendientes solo la usa el
--    trabajador del backend (service_role). Las funciones analíticas no deben
--    poder llamarse sin sesión (anon). Las versiones antiguas sin p_taller_id
--    quedan sin permisos para usuarios (se pueden borrar más adelante).
-- Se puede ejecutar más de una vez.
-- ==============================================================================

begin;

-- 1. RLS en servicios ----------------------------------------------------------
alter table public.servicios enable row level security;

drop policy if exists "Aislamiento JWT Servicios" on public.servicios;
create policy "Aislamiento JWT Servicios" on public.servicios
    for all
    using (taller_id = ((((current_setting('request.jwt.claims', true))::json -> 'app_metadata') ->> 'taller_id'))::uuid)
    with check (taller_id = ((((current_setting('request.jwt.claims', true))::json -> 'app_metadata') ->> 'taller_id'))::uuid);

-- 2. search_path fijo ----------------------------------------------------------
alter function public.buscar_repuestos_flexible(uuid, text, integer)      set search_path = public, pg_temp;
alter function public.cliente_top_gasto(uuid, date, date)                 set search_path = public, pg_temp;
alter function public.cliente_top_gasto(date, date)                       set search_path = public, pg_temp;
alter function public.cliente_top_visitas(uuid, integer)                  set search_path = public, pg_temp;
alter function public.cliente_top_visitas(integer)                        set search_path = public, pg_temp;
alter function public.rendimiento_tecnico(uuid, integer, integer, text)   set search_path = public, pg_temp;
alter function public.rendimiento_tecnico(integer, integer, text)         set search_path = public, pg_temp;
alter function public.reclamar_mensajes_pendientes(integer, integer)      set search_path = public, pg_temp;
alter function public.reclamar_mensajes_pendientes(integer)               set search_path = public, pg_temp;

-- 3. Quién puede ejecutar cada función -----------------------------------------
-- Cola: solo el backend
revoke all on function public.reclamar_mensajes_pendientes(integer, integer) from public, anon, authenticated;
revoke all on function public.reclamar_mensajes_pendientes(integer)          from public, anon, authenticated;
grant execute on function public.reclamar_mensajes_pendientes(integer, integer) to service_role;

-- Analíticas (las usa el gerente IA con la sesión del usuario): sin anon
revoke all on function public.buscar_repuestos_flexible(uuid, text, integer)    from public, anon;
revoke all on function public.cliente_top_gasto(uuid, date, date)               from public, anon;
revoke all on function public.cliente_top_visitas(uuid, integer)                from public, anon;
revoke all on function public.rendimiento_tecnico(uuid, integer, integer, text) from public, anon;
grant execute on function public.buscar_repuestos_flexible(uuid, text, integer)    to authenticated, service_role;
grant execute on function public.cliente_top_gasto(uuid, date, date)               to authenticated, service_role;
grant execute on function public.cliente_top_visitas(uuid, integer)                to authenticated, service_role;
grant execute on function public.rendimiento_tecnico(uuid, integer, integer, text) to authenticated, service_role;

-- Versiones antiguas sin p_taller_id (ya no las usa el backend)
revoke all on function public.cliente_top_gasto(date, date)               from public, anon, authenticated;
revoke all on function public.cliente_top_visitas(integer)                from public, anon, authenticated;
revoke all on function public.rendimiento_tecnico(integer, integer, text) from public, anon, authenticated;

commit;
