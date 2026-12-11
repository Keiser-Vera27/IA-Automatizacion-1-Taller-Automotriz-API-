-- ==============================================================================
-- Entorno SIMULADO de Supabase para probar las migraciones en un Postgres local.
-- NUNCA se ejecuta en producción. Crea solo lo que las migraciones de alertas
-- necesitan: los roles de Supabase, auth.users / auth.sessions /
-- auth.refresh_tokens y las tablas existentes que se referencian
-- (talleres, reparaciones, planes, plan_modulos), con datos de prueba.
-- Uso: ver tests/sql/ejecutar_pruebas_sql.sh
-- ==============================================================================

do $$ begin
    if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
    if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
    if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;

-- Supabase da a anon y authenticated permisos por defecto sobre lo que se crea
-- en public: se replica para comprobar que la migración los quita.
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;

create schema if not exists auth;
create table if not exists auth.users (
    id uuid primary key,
    email text,
    raw_app_meta_data jsonb not null default '{}'::jsonb
);
create table if not exists auth.sessions (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade
);
create table if not exists auth.refresh_tokens (
    id bigserial primary key,
    session_id uuid references auth.sessions(id) on delete cascade,
    token text
);

create table if not exists public.talleres (id uuid primary key, nombre text);
create table if not exists public.reparaciones (
    id serial primary key,
    taller_id uuid references public.talleres(id),
    vehiculo text, cliente text, cedula text, telefono text,
    fecha_hora timestamptz default now()
);
create table if not exists public.planes (codigo text primary key);
create table if not exists public.plan_modulos (
    plan_codigo text references public.planes(codigo),
    modulo text,
    primary key (plan_codigo, modulo)
);

-- Datos de prueba: dos talleres, sus cuentas y órdenes
insert into public.planes values ('basico'), ('pro') on conflict do nothing;
insert into public.talleres values
    ('11111111-1111-1111-1111-111111111111', 'Taller A'),
    ('22222222-2222-2222-2222-222222222222', 'Taller B')
on conflict do nothing;
insert into auth.users (id, email, raw_app_meta_data) values
    ('a0000000-0000-0000-0000-00000000000a', 'jefe.a@taller.com',  '{"taller_id":"11111111-1111-1111-1111-111111111111","rol":"jefe"}'),
    ('a0000000-0000-0000-0000-00000000000b', 'sup.a@taller.com',   '{"taller_id":"11111111-1111-1111-1111-111111111111","rol":"supervisor"}'),
    ('a0000000-0000-0000-0000-00000000000c', 'pers.a@taller.com',  '{"taller_id":"11111111-1111-1111-1111-111111111111","rol":"personal"}'),
    ('a0000000-0000-0000-0000-00000000000d', 'raro.a@taller.com',  '{"taller_id":"11111111-1111-1111-1111-111111111111","rol":"mecanico"}'),
    ('b0000000-0000-0000-0000-00000000000a', 'jefe.b@taller.com',  '{"taller_id":"22222222-2222-2222-2222-222222222222","rol":"jefe"}'),
    ('c0000000-0000-0000-0000-00000000000a', 'admin@plataforma.com', '{"rol":"superadmin"}')
on conflict do nothing;
insert into auth.sessions (user_id) values
    ('a0000000-0000-0000-0000-00000000000c'), ('a0000000-0000-0000-0000-00000000000c');
insert into auth.refresh_tokens (session_id, token)
    select id, 'rt-' || id from auth.sessions;
insert into public.reparaciones (id, taller_id, vehiculo, cliente, cedula, telefono) values
    (90, '11111111-1111-1111-1111-111111111111', 'GSA1234', 'Juan Perez', '0912345675', '0991234567'),
    (91, '11111111-1111-1111-1111-111111111111', 'PBX0456', 'Maria Lopez', '1710034065', '0991234567'),
    (95, '22222222-2222-2222-2222-222222222222', 'XYZ9999', 'Otro Cliente', '0102030400', '0987654321')
on conflict do nothing;

-- Como en Supabase: service_role puede usar las tablas y secuencias existentes
grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;
alter default privileges in schema public grant all on sequences to service_role;
