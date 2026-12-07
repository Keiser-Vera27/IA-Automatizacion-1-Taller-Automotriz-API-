-- ==============================================================================
-- 2026-12-07 · Alertas internas de clientes ("lista negra")
-- ==============================================================================
-- Objetivo: que el taller recuerde a los clientes con antecedentes (no pagan,
-- discuten el precio, incumplen acuerdos, conflictivos) y que el personal sea
-- advertido cuando vuelvan, SIN bloquear el trabajo.
--
-- Contexto (auditoría): el sistema NO tiene tabla de clientes; los datos del
-- cliente viven copiados en cada fila de "reparaciones". Por eso una alerta se
-- reconoce por IDENTIFICADORES normalizados (cédula, teléfono, placa, nombre),
-- no por un id de cliente. Si mañana existe una tabla "clientes", basta con
-- agregar una columna cliente_id a alertas_cliente; nada de esto se rompe.
--
-- Tablas:
--   alertas_cliente          estado de la alerta (activa/inactiva) y su motivo
--   alerta_identificadores   cómo se reconoce al cliente (cédula, teléfono...)
--   alerta_incidentes        antecedentes; NUNCA se editan ni se borran:
--                            una corrección es una fila nueva (corrige_a)
--   alerta_confirmaciones    quién decidió continuar pese a la alerta
--   alerta_eventos           bitácora de todo lo que pasó con la alerta
--
-- Privacidad y seguridad:
--   * RLS activo y SIN políticas para anon/authenticated: desde el navegador no
--     se puede leer ni escribir nada. Solo el backend (service_role).
--   * Toda escritura pasa por funciones (RPC) que validan taller, rol y datos y
--     dejan el evento en la bitácora dentro de la MISMA transacción.
--   * Los triggers impiden borrar o reescribir antecedentes, incluso con
--     service_role. Única excepción deliberada: un procedimiento manual de
--     borrado (derecho de eliminación de datos o baja de un taller) que activa
--     la bandera de sesión  SET LOCAL app.permitir_borrado_alertas = 'si';
--
-- Roles (vienen del token, verificados por el backend y re-validados aquí):
--   jefe        crea, activa, desactiva, cambia nivel, corrige y registra pagos
--   supervisor  consulta, registra incidentes, agrega identificadores, confirma
--   Una alerta de nivel 'requiere_jefe' solo la puede confirmar un jefe.
--
-- Es seguro ejecutarlo más de una vez. No modifica tablas existentes.
-- Reversión: ver el bloque comentado al final.
-- ==============================================================================

begin;

-- ------------------------------------------------------------------------------
-- 1. TABLAS
-- ------------------------------------------------------------------------------

-- 1.1 Alerta: una por cliente problemático dentro de un taller
create table if not exists public.alertas_cliente (
    id                    bigint generated always as identity primary key,
    taller_id             uuid not null references public.talleres(id) on delete cascade,
    nombre_referencia     text not null check (char_length(btrim(nombre_referencia)) between 2 and 120),
    estado                text not null default 'activa' check (estado in ('activa', 'inactiva')),
    -- advertencia: cualquier usuario confirma; requiere_jefe: solo un jefe confirma
    nivel                 text not null default 'advertencia' check (nivel in ('advertencia', 'requiere_jefe')),
    motivo_general        text not null check (char_length(btrim(motivo_general)) between 3 and 300),
    activada_por          uuid not null,
    activada_por_email    text,
    activada_en           timestamptz not null default now(),
    desactivada_por       uuid,
    desactivada_por_email text,
    desactivada_en        timestamptz,
    motivo_desactivacion  text check (motivo_desactivacion is null or char_length(btrim(motivo_desactivacion)) between 3 and 300),
    creada_en             timestamptz not null default now(),
    actualizada_en        timestamptz not null default now(),
    -- Coherencia: una alerta inactiva siempre dice quién, cuándo y por qué
    constraint alertas_cliente_desactivacion_ck check (
        (estado = 'activa'   and desactivada_por is null and desactivada_en is null and motivo_desactivacion is null)
     or (estado = 'inactiva' and desactivada_por is not null and desactivada_en is not null and motivo_desactivacion is not null)
    ),
    -- Permite que las tablas hijas exijan el MISMO taller (FK compuesta)
    constraint alertas_cliente_id_taller_uk unique (id, taller_id)
);

create index if not exists alertas_cliente_taller_estado_idx
    on public.alertas_cliente (taller_id, estado);

-- 1.2 Identificadores: cómo se reconoce al cliente cuando vuelve
create table if not exists public.alerta_identificadores (
    id              bigint generated always as identity primary key,
    alerta_id       bigint not null,
    taller_id       uuid not null,
    tipo            text not null check (tipo in ('cedula', 'telefono', 'placa', 'nombre')),
    valor           text not null,          -- normalizado (lo que se compara)
    valor_original  text,                   -- como lo escribió el usuario (solo referencia)
    activo          boolean not null default true,
    agregado_por    uuid not null,
    agregado_en     timestamptz not null default now(),
    retirado_por    uuid,
    retirado_en     timestamptz,
    constraint alerta_identificadores_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    -- Formato normalizado obligatorio (el backend normaliza; la base lo garantiza)
    constraint alerta_identificadores_formato_ck check (
        (tipo = 'cedula'   and valor ~ '^[0-9]{10}([0-9]{3})?$' and valor <> '0000000000')
     or (tipo = 'telefono' and valor ~ '^0[0-9]{8,9}$')
     or (tipo = 'placa'    and valor ~ '^[A-Z0-9]{3,8}$')
     or (tipo = 'nombre'   and valor ~ '^[a-z]+( [a-z]+)+$' and char_length(valor) between 5 and 120)
    ),
    constraint alerta_identificadores_retiro_ck check (
        (activo and retirado_por is null and retirado_en is null)
     or (not activo and retirado_por is not null and retirado_en is not null)
    )
);

-- Búsqueda rápida (también en lote): taller + tipo + valor, solo los vigentes
create index if not exists alerta_identificadores_busqueda_idx
    on public.alerta_identificadores (taller_id, tipo, valor) where activo;
create index if not exists alerta_identificadores_alerta_idx
    on public.alerta_identificadores (alerta_id);
-- Una cédula o un teléfono no pueden estar vigentes en dos alertas del mismo taller
create unique index if not exists alerta_identificadores_unico_fuerte_uk
    on public.alerta_identificadores (taller_id, tipo, valor)
    where activo and tipo in ('cedula', 'telefono');
-- El mismo dato no se repite dentro de una alerta
create unique index if not exists alerta_identificadores_unico_en_alerta_uk
    on public.alerta_identificadores (alerta_id, tipo, valor) where activo;

-- 1.3 Incidentes: antecedentes inmutables con corrección versionada
create table if not exists public.alerta_incidentes (
    id                   bigint generated always as identity primary key,
    alerta_id            bigint not null,
    taller_id            uuid not null,
    categoria            text not null check (categoria in (
                             'incumplimiento_pago', 'disputa_precio', 'comportamiento_conflictivo',
                             'incumplimiento_acuerdo', 'otro')),
    descripcion          text not null check (char_length(btrim(descripcion)) between 10 and 1000),
    fecha_incidente      date not null check (fecha_incidente >= date '2000-01-01'),
    monto_adeudado       numeric(10,2) check (monto_adeudado is null or (monto_adeudado > 0 and monto_adeudado <= 100000)),
    reparacion_id        integer references public.reparaciones(id) on delete set null,
    registrado_por       uuid not null,
    registrado_por_email text,
    registrado_en        timestamptz not null default now(),
    -- Corrección: esta fila reemplaza a otra; la original se conserva intacta
    corrige_a            bigint references public.alerta_incidentes(id),
    motivo_correccion    text,
    -- anulado = la corrección deja sin efecto el incidente (registrado por error)
    anulado              boolean not null default false,
    constraint alerta_incidentes_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_incidentes_correccion_ck check (
        (corrige_a is null and motivo_correccion is null and not anulado)
     or (corrige_a is not null and char_length(btrim(motivo_correccion)) between 5 and 300)
    )
);

create index if not exists alerta_incidentes_alerta_idx on public.alerta_incidentes (alerta_id);
create index if not exists alerta_incidentes_reparacion_idx on public.alerta_incidentes (reparacion_id) where reparacion_id is not null;
-- Cadena lineal: cada versión se corrige como mucho una vez
create unique index if not exists alerta_incidentes_corrige_a_uk
    on public.alerta_incidentes (corrige_a) where corrige_a is not null;

-- 1.4 Confirmaciones: el usuario vio la alerta y decidió continuar
create table if not exists public.alerta_confirmaciones (
    id                     bigint generated always as identity primary key,
    alerta_id              bigint not null,
    taller_id              uuid not null,
    confirmado_por         uuid not null,
    confirmado_por_email   text,
    rol_confirmante        text not null check (rol_confirmante in ('jefe', 'supervisor')),
    confirmado_en          timestamptz not null default now(),
    origen                 text not null check (origen in ('ficha', 'ingreso_geor', 'cierre')),
    -- Identificadores que dispararon la alerta (ej. {"placa":"ABC1234"})
    coincidencia           jsonb not null default '{}'::jsonb,
    reparacion_id          integer references public.reparaciones(id) on delete set null,
    mensaje_id             bigint,          -- id en cola_mensajes (se enlaza la orden luego)
    constraint alerta_confirmaciones_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade
);

create index if not exists alerta_confirmaciones_alerta_idx on public.alerta_confirmaciones (alerta_id, confirmado_en desc);
create index if not exists alerta_confirmaciones_mensaje_idx on public.alerta_confirmaciones (mensaje_id) where mensaje_id is not null;

-- 1.5 Bitácora: todo cambio deja rastro (append-only)
create table if not exists public.alerta_eventos (
    id            bigint generated always as identity primary key,
    alerta_id     bigint not null,
    taller_id     uuid not null,
    tipo          text not null check (tipo in (
                      'creada', 'desactivada', 'reactivada', 'nivel_cambiado', 'motivo_cambiado',
                      'identificador_agregado', 'identificador_retirado',
                      'incidente_registrado', 'incidente_corregido', 'pago_registrado')),
    detalle       jsonb not null default '{}'::jsonb,
    monto         numeric(10,2) check (monto is null or (monto > 0 and monto <= 100000)),
    usuario       uuid not null,
    usuario_email text,
    rol           text not null check (rol in ('jefe', 'supervisor')),
    creado_en     timestamptz not null default now(),
    constraint alerta_eventos_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade
);

create index if not exists alerta_eventos_alerta_idx on public.alerta_eventos (alerta_id, creado_en desc);

-- ------------------------------------------------------------------------------
-- 2. TRIGGERS DE INTEGRIDAD E INMUTABILIDAD
-- ------------------------------------------------------------------------------

-- 2.1 ¿Está habilitado el borrado deliberado en esta transacción?
create or replace function public._alertas_borrado_permitido()
returns boolean language sql stable set search_path = public, pg_temp as $$
    select coalesce(current_setting('app.permitir_borrado_alertas', true), '') = 'si';
$$;

-- 2.2 Antecedentes y bitácora: nunca se editan; se borran solo con la bandera
create or replace function public._alertas_solo_insertar()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
    if tg_op = 'DELETE' and public._alertas_borrado_permitido() then
        return old;
    end if;
    -- Única actualización permitida: la que hace la base sola cuando se borra la
    -- orden enlazada (ON DELETE SET NULL). Todo lo demás queda igual.
    -- (se lee con to_jsonb porque este trigger también lo usa alerta_eventos,
    --  que no tiene esa columna; PL/pgSQL no corta el AND a tiempo)
    if tg_op = 'UPDATE'
       and (to_jsonb(old) ->> 'reparacion_id') is not null
       and (to_jsonb(new) ->> 'reparacion_id') is null
       and (to_jsonb(new) - 'reparacion_id') = (to_jsonb(old) - 'reparacion_id') then
        return new;
    end if;
    raise exception 'Los registros de % no se pueden % (son historial auditable).',
        tg_table_name, case tg_op when 'UPDATE' then 'modificar' else 'borrar' end
        using errcode = 'check_violation';
end $$;

drop trigger if exists alerta_incidentes_inmutables on public.alerta_incidentes;
create trigger alerta_incidentes_inmutables
    before update or delete on public.alerta_incidentes
    for each row execute function public._alertas_solo_insertar();

drop trigger if exists alerta_eventos_inmutables on public.alerta_eventos;
create trigger alerta_eventos_inmutables
    before update or delete on public.alerta_eventos
    for each row execute function public._alertas_solo_insertar();

-- 2.3 Alertas, identificadores y confirmaciones: no se borran (salvo bandera).
--     Updates restringidos a lo que el flujo necesita.
create or replace function public._alertas_proteger_cambios()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
    if tg_op = 'DELETE' then
        if public._alertas_borrado_permitido() then
            return old;
        end if;
        raise exception 'Los registros de % no se borran: desactívalos.', tg_table_name
            using errcode = 'check_violation';
    end if;

    -- Nunca cambian de dueño ni de taller
    if new.id <> old.id or new.taller_id <> old.taller_id then
        raise exception 'No se puede cambiar el taller ni el id.' using errcode = 'check_violation';
    end if;

    if tg_table_name = 'alertas_cliente' then
        if new.activada_por <> old.activada_por or new.activada_en <> old.activada_en
           or new.creada_en <> old.creada_en then
            raise exception 'Los datos de creación de la alerta no se modifican.' using errcode = 'check_violation';
        end if;
        new.actualizada_en := now();

    elsif tg_table_name = 'alerta_identificadores' then
        -- Solo se permite retirar (activo -> false); el valor no se reescribe
        if new.alerta_id <> old.alerta_id or new.tipo <> old.tipo or new.valor <> old.valor
           or new.agregado_por <> old.agregado_por or new.agregado_en <> old.agregado_en
           or (old.activo = false) then
            raise exception 'Un identificador solo puede retirarse, no modificarse.' using errcode = 'check_violation';
        end if;

    elsif tg_table_name = 'alerta_confirmaciones' then
        -- Solo se permite enlazar la orden creada después (de vacío a un valor)
        -- o soltarla si la orden se borra (ON DELETE SET NULL)
        if (to_jsonb(new) - 'reparacion_id') <> (to_jsonb(old) - 'reparacion_id')
           or (old.reparacion_id is not null and new.reparacion_id is not null) then
            raise exception 'Una confirmación no se modifica (solo se enlaza su orden una vez).'
                using errcode = 'check_violation';
        end if;
    end if;
    return new;
end $$;

drop trigger if exists alertas_cliente_proteger on public.alertas_cliente;
create trigger alertas_cliente_proteger
    before update or delete on public.alertas_cliente
    for each row execute function public._alertas_proteger_cambios();

drop trigger if exists alerta_identificadores_proteger on public.alerta_identificadores;
create trigger alerta_identificadores_proteger
    before update or delete on public.alerta_identificadores
    for each row execute function public._alertas_proteger_cambios();

drop trigger if exists alerta_confirmaciones_proteger on public.alerta_confirmaciones;
create trigger alerta_confirmaciones_proteger
    before update or delete on public.alerta_confirmaciones
    for each row execute function public._alertas_proteger_cambios();

-- 2.4 Una orden enlazada debe ser del MISMO taller (reparaciones no tiene
--     (id, taller_id) único, así que no sirve una FK compuesta)
create or replace function public._alertas_validar_orden()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
    if new.reparacion_id is not null and not exists (
        select 1 from public.reparaciones r where r.id = new.reparacion_id and r.taller_id = new.taller_id
    ) then
        raise exception 'La orden % no pertenece a este taller.', new.reparacion_id using errcode = 'foreign_key_violation';
    end if;
    return new;
end $$;

drop trigger if exists alerta_incidentes_orden on public.alerta_incidentes;
create trigger alerta_incidentes_orden
    before insert on public.alerta_incidentes
    for each row execute function public._alertas_validar_orden();

drop trigger if exists alerta_confirmaciones_orden on public.alerta_confirmaciones;
create trigger alerta_confirmaciones_orden
    before insert or update on public.alerta_confirmaciones
    for each row execute function public._alertas_validar_orden();

-- 2.5 Una corrección debe ser de la MISMA alerta y corregir la versión vigente
create or replace function public._alertas_validar_correccion()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
    if new.corrige_a is not null and not exists (
        select 1 from public.alerta_incidentes o
         where o.id = new.corrige_a and o.alerta_id = new.alerta_id and o.taller_id = new.taller_id
    ) then
        raise exception 'La corrección debe referirse a un incidente de la misma alerta.' using errcode = 'foreign_key_violation';
    end if;
    return new;
end $$;

drop trigger if exists alerta_incidentes_correccion on public.alerta_incidentes;
create trigger alerta_incidentes_correccion
    before insert on public.alerta_incidentes
    for each row execute function public._alertas_validar_correccion();

-- ------------------------------------------------------------------------------
-- 3. VISTA: incidentes vigentes (última versión de cada cadena, sin anulados)
-- ------------------------------------------------------------------------------
-- security_invoker: la vista respeta los permisos de quien consulta (anon y
-- authenticated no tienen acceso a la tabla, así que tampoco a la vista).
create or replace view public.alerta_incidentes_vigentes
with (security_invoker = true) as
select i.*
  from public.alerta_incidentes i
 where not i.anulado
   and not exists (select 1 from public.alerta_incidentes s where s.corrige_a = i.id);

-- ------------------------------------------------------------------------------
-- 4. RLS Y PERMISOS: solo el backend
-- ------------------------------------------------------------------------------
alter table public.alertas_cliente        enable row level security;
alter table public.alerta_identificadores enable row level security;
alter table public.alerta_incidentes      enable row level security;
alter table public.alerta_confirmaciones  enable row level security;
alter table public.alerta_eventos         enable row level security;

revoke all on public.alertas_cliente, public.alerta_identificadores, public.alerta_incidentes,
              public.alerta_confirmaciones, public.alerta_eventos, public.alerta_incidentes_vigentes
    from public, anon, authenticated;
grant select, insert, update, delete on public.alertas_cliente, public.alerta_identificadores,
              public.alerta_incidentes, public.alerta_confirmaciones, public.alerta_eventos
    to service_role;
grant select on public.alerta_incidentes_vigentes to service_role;

-- ------------------------------------------------------------------------------
-- 5. FUNCIONES (RPC) — una acción = una transacción con su evento
-- ------------------------------------------------------------------------------
-- Todas reciben taller, usuario, correo y rol desde el backend (ya verificados
-- contra el token) y vuelven a validar el rol aquí (defensa en profundidad).

-- 5.0 Ayudantes
create or replace function public._alerta_exigir_rol(p_rol text, p_permitidos text[])
returns void language plpgsql immutable set search_path = public, pg_temp as $$
begin
    if p_rol is null or not (p_rol = any (p_permitidos)) then
        raise exception 'Tu rol (%) no tiene permiso para esta acción.', coalesce(p_rol, 'sin rol')
            using errcode = 'insufficient_privilege';
    end if;
end $$;

-- Bloquea la fila de la alerta (evita carreras) y verifica que sea del taller
create or replace function public._alerta_de_taller(p_taller_id uuid, p_alerta_id bigint)
returns public.alertas_cliente language plpgsql set search_path = public, pg_temp as $$
declare
    v public.alertas_cliente;
begin
    select * into v from public.alertas_cliente
     where id = p_alerta_id and taller_id = p_taller_id
     for update;
    if not found then
        raise exception 'Alerta no encontrada.' using errcode = 'no_data_found';
    end if;
    return v;
end $$;

-- Inserta los identificadores recibidos como [{"tipo":"cedula","valor":"...","original":"..."}]
create or replace function public._alerta_insertar_identificadores(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text, p_identificadores jsonb)
returns integer language plpgsql set search_path = public, pg_temp as $$
declare
    v_item jsonb;
    v_n    integer := 0;
begin
    for v_item in select * from jsonb_array_elements(coalesce(p_identificadores, '[]'::jsonb)) loop
        -- Si ya existe vigente en esta alerta, se ignora (idempotente)
        if exists (select 1 from public.alerta_identificadores
                    where alerta_id = p_alerta_id and tipo = v_item->>'tipo'
                      and valor = v_item->>'valor' and activo) then
            continue;
        end if;
        insert into public.alerta_identificadores (alerta_id, taller_id, tipo, valor, valor_original, agregado_por)
        values (p_alerta_id, p_taller_id, v_item->>'tipo', v_item->>'valor',
                left(nullif(btrim(v_item->>'original'), ''), 120), p_usuario);
        insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
        values (p_alerta_id, p_taller_id, 'identificador_agregado',
                jsonb_build_object('tipo', v_item->>'tipo', 'valor', v_item->>'valor'), p_usuario, p_email, p_rol);
        v_n := v_n + 1;
    end loop;
    return v_n;
end $$;

-- 5.1 Crear alerta (solo jefe) con identificadores y primer incidente
create or replace function public.alerta_crear(
    p_taller_id uuid, p_usuario uuid, p_email text, p_rol text,
    p_nombre text, p_motivo text, p_nivel text,
    p_identificadores jsonb, p_incidente jsonb)
returns bigint language plpgsql set search_path = public, pg_temp as $$
declare
    v_id bigint;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    if jsonb_array_length(coalesce(p_identificadores, '[]'::jsonb)) = 0 then
        raise exception 'La alerta necesita al menos un identificador (cédula, teléfono, placa o nombre).'
            using errcode = 'check_violation';
    end if;

    insert into public.alertas_cliente (taller_id, nombre_referencia, nivel, motivo_general, activada_por, activada_por_email)
    values (p_taller_id, btrim(p_nombre), coalesce(p_nivel, 'advertencia'), btrim(p_motivo), p_usuario, p_email)
    returning id into v_id;

    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
    values (v_id, p_taller_id, 'creada',
            jsonb_build_object('nivel', coalesce(p_nivel, 'advertencia'), 'motivo', btrim(p_motivo)),
            p_usuario, p_email, p_rol);

    perform public._alerta_insertar_identificadores(p_taller_id, v_id, p_usuario, p_email, p_rol, p_identificadores);

    if p_incidente is not null and p_incidente <> 'null'::jsonb then
        perform public.alerta_registrar_incidente(p_taller_id, v_id, p_usuario, p_email, p_rol, p_incidente);
    end if;
    return v_id;
end $$;

-- 5.2 Registrar incidente (jefe o supervisor), en alertas activas o inactivas
create or replace function public.alerta_registrar_incidente(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text, p_incidente jsonb)
returns bigint language plpgsql set search_path = public, pg_temp as $$
declare
    v_id bigint;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe', 'supervisor']);
    perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    if (p_incidente->>'fecha_incidente')::date > (now() at time zone 'America/Guayaquil')::date then
        raise exception 'La fecha del incidente no puede ser futura.' using errcode = 'check_violation';
    end if;

    insert into public.alerta_incidentes (alerta_id, taller_id, categoria, descripcion, fecha_incidente,
                                          monto_adeudado, reparacion_id, registrado_por, registrado_por_email)
    values (p_alerta_id, p_taller_id, p_incidente->>'categoria', btrim(p_incidente->>'descripcion'),
            (p_incidente->>'fecha_incidente')::date, (p_incidente->>'monto_adeudado')::numeric,
            (p_incidente->>'reparacion_id')::integer, p_usuario, p_email)
    returning id into v_id;

    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
    values (p_alerta_id, p_taller_id, 'incidente_registrado',
            jsonb_build_object('incidente_id', v_id, 'categoria', p_incidente->>'categoria'), p_usuario, p_email, p_rol);
    return v_id;
end $$;

-- 5.3 Corregir o anular un incidente (solo jefe): nueva versión, la original queda
create or replace function public.alerta_corregir_incidente(
    p_taller_id uuid, p_incidente_id bigint, p_usuario uuid, p_email text, p_rol text,
    p_cambios jsonb, p_motivo text, p_anular boolean default false)
returns bigint language plpgsql set search_path = public, pg_temp as $$
declare
    o    public.alerta_incidentes;
    v_id bigint;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    select * into o from public.alerta_incidentes where id = p_incidente_id and taller_id = p_taller_id;
    if not found then
        raise exception 'Incidente no encontrado.' using errcode = 'no_data_found';
    end if;
    perform public._alerta_de_taller(p_taller_id, o.alerta_id);   -- bloqueo
    if exists (select 1 from public.alerta_incidentes where corrige_a = o.id) then
        raise exception 'Ese incidente ya fue corregido: corrige su versión más reciente.' using errcode = 'check_violation';
    end if;

    -- Lo que no se envía en p_cambios se copia de la versión anterior
    insert into public.alerta_incidentes (alerta_id, taller_id, categoria, descripcion, fecha_incidente,
                                          monto_adeudado, reparacion_id, registrado_por, registrado_por_email,
                                          corrige_a, motivo_correccion, anulado)
    values (o.alerta_id, p_taller_id,
            coalesce(p_cambios->>'categoria', o.categoria),
            coalesce(btrim(p_cambios->>'descripcion'), o.descripcion),
            coalesce((p_cambios->>'fecha_incidente')::date, o.fecha_incidente),
            case when p_cambios ? 'monto_adeudado' then (p_cambios->>'monto_adeudado')::numeric else o.monto_adeudado end,
            case when p_cambios ? 'reparacion_id'  then (p_cambios->>'reparacion_id')::integer  else o.reparacion_id end,
            p_usuario, p_email, o.id, btrim(p_motivo), coalesce(p_anular, false))
    returning id into v_id;

    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
    values (o.alerta_id, p_taller_id, 'incidente_corregido',
            jsonb_build_object('incidente_original', o.id, 'incidente_nuevo', v_id,
                               'anulado', coalesce(p_anular, false), 'motivo', btrim(p_motivo)),
            p_usuario, p_email, p_rol);
    return v_id;
end $$;

-- 5.4 Desactivar / reactivar (solo jefe). Desactivar no borra antecedentes.
create or replace function public.alerta_cambiar_estado(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text,
    p_estado text, p_motivo text)
returns void language plpgsql set search_path = public, pg_temp as $$
declare
    v public.alertas_cliente;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    v := public._alerta_de_taller(p_taller_id, p_alerta_id);
    if v.estado = p_estado then
        return;   -- idempotente
    end if;
    if char_length(btrim(coalesce(p_motivo, ''))) < 3 then
        raise exception 'Indica el motivo del cambio.' using errcode = 'check_violation';
    end if;

    if p_estado = 'inactiva' then
        update public.alertas_cliente
           set estado = 'inactiva', desactivada_por = p_usuario, desactivada_por_email = p_email,
               desactivada_en = now(), motivo_desactivacion = btrim(p_motivo)
         where id = p_alerta_id;
    elsif p_estado = 'activa' then
        -- Al reactivar se vuelven a validar las cédulas/teléfonos únicos
        update public.alertas_cliente
           set estado = 'activa', desactivada_por = null, desactivada_por_email = null,
               desactivada_en = null, motivo_desactivacion = null
         where id = p_alerta_id;
    else
        raise exception 'Estado no válido: %', p_estado using errcode = 'check_violation';
    end if;

    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
    values (p_alerta_id, p_taller_id, case p_estado when 'inactiva' then 'desactivada' else 'reactivada' end,
            jsonb_build_object('motivo', btrim(p_motivo)), p_usuario, p_email, p_rol);
end $$;

-- 5.5 Cambiar nivel o motivo general (solo jefe)
create or replace function public.alerta_actualizar(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text,
    p_nivel text default null, p_motivo text default null)
returns void language plpgsql set search_path = public, pg_temp as $$
declare
    v public.alertas_cliente;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    v := public._alerta_de_taller(p_taller_id, p_alerta_id);

    if p_nivel is not null and p_nivel <> v.nivel then
        update public.alertas_cliente set nivel = p_nivel where id = p_alerta_id;
        insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
        values (p_alerta_id, p_taller_id, 'nivel_cambiado',
                jsonb_build_object('antes', v.nivel, 'despues', p_nivel), p_usuario, p_email, p_rol);
    end if;
    if p_motivo is not null and btrim(p_motivo) <> v.motivo_general then
        update public.alertas_cliente set motivo_general = btrim(p_motivo) where id = p_alerta_id;
        insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
        values (p_alerta_id, p_taller_id, 'motivo_cambiado',
                jsonb_build_object('antes', v.motivo_general, 'despues', btrim(p_motivo)), p_usuario, p_email, p_rol);
    end if;
end $$;

-- 5.6 Agregar / retirar identificadores (agregar: jefe o supervisor; retirar: jefe)
create or replace function public.alerta_agregar_identificadores(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text, p_identificadores jsonb)
returns integer language plpgsql set search_path = public, pg_temp as $$
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe', 'supervisor']);
    perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    return public._alerta_insertar_identificadores(p_taller_id, p_alerta_id, p_usuario, p_email, p_rol, p_identificadores);
end $$;

create or replace function public.alerta_retirar_identificador(
    p_taller_id uuid, p_identificador_id bigint, p_usuario uuid, p_email text, p_rol text)
returns void language plpgsql set search_path = public, pg_temp as $$
declare
    i public.alerta_identificadores;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    select * into i from public.alerta_identificadores
     where id = p_identificador_id and taller_id = p_taller_id and activo;
    if not found then
        raise exception 'Identificador no encontrado o ya retirado.' using errcode = 'no_data_found';
    end if;
    perform public._alerta_de_taller(p_taller_id, i.alerta_id);
    if (select count(*) from public.alerta_identificadores where alerta_id = i.alerta_id and activo) <= 1 then
        raise exception 'La alerta debe conservar al menos un identificador.' using errcode = 'check_violation';
    end if;
    update public.alerta_identificadores
       set activo = false, retirado_por = p_usuario, retirado_en = now()
     where id = p_identificador_id;
    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, usuario, usuario_email, rol)
    values (i.alerta_id, p_taller_id, 'identificador_retirado',
            jsonb_build_object('tipo', i.tipo, 'valor', i.valor), p_usuario, p_email, p_rol);
end $$;

-- 5.7 Registrar un pago a la deuda (solo jefe)
create or replace function public.alerta_registrar_pago(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text,
    p_monto numeric, p_nota text)
returns void language plpgsql set search_path = public, pg_temp as $$
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe']);
    perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, monto, usuario, usuario_email, rol)
    values (p_alerta_id, p_taller_id, 'pago_registrado',
            jsonb_build_object('nota', left(btrim(coalesce(p_nota, '')), 300)), p_monto, p_usuario, p_email, p_rol);
end $$;

-- 5.8 Confirmar que se continúa pese a la alerta
create or replace function public.alerta_confirmar(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_rol text,
    p_origen text, p_coincidencia jsonb, p_reparacion_id integer default null, p_mensaje_id bigint default null)
returns bigint language plpgsql set search_path = public, pg_temp as $$
declare
    v    public.alertas_cliente;
    v_id bigint;
begin
    perform public._alerta_exigir_rol(p_rol, array['jefe', 'supervisor']);
    select * into v from public.alertas_cliente where id = p_alerta_id and taller_id = p_taller_id;
    if not found then
        raise exception 'Alerta no encontrada.' using errcode = 'no_data_found';
    end if;
    if v.nivel = 'requiere_jefe' and p_rol <> 'jefe' then
        raise exception 'Este cliente requiere la autorización del jefe del taller para continuar.'
            using errcode = 'insufficient_privilege';
    end if;
    insert into public.alerta_confirmaciones (alerta_id, taller_id, confirmado_por, confirmado_por_email,
                                              rol_confirmante, origen, coincidencia, reparacion_id, mensaje_id)
    values (p_alerta_id, p_taller_id, p_usuario, p_email, p_rol, p_origen,
            coalesce(p_coincidencia, '{}'::jsonb), p_reparacion_id, p_mensaje_id)
    returning id into v_id;
    return v_id;
end $$;

-- 5.9 Enlazar la orden creada por la cola a las confirmaciones de su mensaje
create or replace function public.alerta_enlazar_orden(p_taller_id uuid, p_mensaje_id bigint, p_reparacion_id integer)
returns integer language plpgsql set search_path = public, pg_temp as $$
declare
    v_n integer;
begin
    update public.alerta_confirmaciones
       set reparacion_id = p_reparacion_id
     where taller_id = p_taller_id and mensaje_id = p_mensaje_id and reparacion_id is null;
    get diagnostics v_n = row_count;
    return v_n;
end $$;

-- 5.10 Buscar alertas ACTIVAS por identificadores (en lote, una consulta).
--      Devuelve una fila por (alerta, identificador que coincidió) con un
--      resumen listo para la advertencia. Los valores ya vienen normalizados.
create or replace function public.alertas_buscar(
    p_taller_id uuid,
    p_cedulas text[] default '{}', p_telefonos text[] default '{}',
    p_placas text[] default '{}',  p_nombres text[] default '{}')
returns table (
    alerta_id bigint, nombre_referencia text, nivel text, motivo_general text,
    tipo_coincidencia text, valor_coincidencia text,
    incidentes integer, ultimo_incidente date, categorias text[], monto_pendiente numeric)
language sql stable set search_path = public, pg_temp as $$
    with coincidencias as (
        select i.alerta_id, i.tipo, i.valor
          from public.alerta_identificadores i
         where i.taller_id = p_taller_id and i.activo
           and (   (i.tipo = 'cedula'   and i.valor = any (coalesce(p_cedulas, '{}')))
                or (i.tipo = 'telefono' and i.valor = any (coalesce(p_telefonos, '{}')))
                or (i.tipo = 'placa'    and i.valor = any (coalesce(p_placas, '{}')))
                or (i.tipo = 'nombre'   and i.valor = any (coalesce(p_nombres, '{}'))))
    )
    select a.id, a.nombre_referencia, a.nivel, a.motivo_general,
           c.tipo, c.valor,
           coalesce(r.n, 0)::integer, r.ultimo, coalesce(r.categorias, '{}'),
           greatest(coalesce(r.deuda, 0) - coalesce(p.pagado, 0), 0)
      from coincidencias c
      join public.alertas_cliente a on a.id = c.alerta_id and a.taller_id = p_taller_id and a.estado = 'activa'
      left join lateral (
          select count(*) n, max(v.fecha_incidente) ultimo,
                 array_agg(distinct v.categoria) categorias, sum(v.monto_adeudado) deuda
            from public.alerta_incidentes_vigentes v where v.alerta_id = a.id
      ) r on true
      left join lateral (
          select sum(e.monto) pagado from public.alerta_eventos e
           where e.alerta_id = a.id and e.tipo = 'pago_registrado'
      ) p on true;
$$;

-- Solo el backend ejecuta estas funciones
revoke all on function
    public._alertas_borrado_permitido(), public._alertas_solo_insertar(), public._alertas_proteger_cambios(),
    public._alertas_validar_orden(), public._alertas_validar_correccion(),
    public._alerta_exigir_rol(text, text[]), public._alerta_de_taller(uuid, bigint),
    public._alerta_insertar_identificadores(uuid, bigint, uuid, text, text, jsonb),
    public.alerta_crear(uuid, uuid, text, text, text, text, text, jsonb, jsonb),
    public.alerta_registrar_incidente(uuid, bigint, uuid, text, text, jsonb),
    public.alerta_corregir_incidente(uuid, bigint, uuid, text, text, jsonb, text, boolean),
    public.alerta_cambiar_estado(uuid, bigint, uuid, text, text, text, text),
    public.alerta_actualizar(uuid, bigint, uuid, text, text, text, text),
    public.alerta_agregar_identificadores(uuid, bigint, uuid, text, text, jsonb),
    public.alerta_retirar_identificador(uuid, bigint, uuid, text, text),
    public.alerta_registrar_pago(uuid, bigint, uuid, text, text, numeric, text),
    public.alerta_confirmar(uuid, bigint, uuid, text, text, text, jsonb, integer, bigint),
    public.alerta_enlazar_orden(uuid, bigint, integer),
    public.alertas_buscar(uuid, text[], text[], text[], text[])
    from public, anon, authenticated;

grant execute on function
    public.alerta_crear(uuid, uuid, text, text, text, text, text, jsonb, jsonb),
    public.alerta_registrar_incidente(uuid, bigint, uuid, text, text, jsonb),
    public.alerta_corregir_incidente(uuid, bigint, uuid, text, text, jsonb, text, boolean),
    public.alerta_cambiar_estado(uuid, bigint, uuid, text, text, text, text),
    public.alerta_actualizar(uuid, bigint, uuid, text, text, text, text),
    public.alerta_agregar_identificadores(uuid, bigint, uuid, text, text, jsonb),
    public.alerta_retirar_identificador(uuid, bigint, uuid, text, text),
    public.alerta_registrar_pago(uuid, bigint, uuid, text, text, numeric, text),
    public.alerta_confirmar(uuid, bigint, uuid, text, text, text, jsonb, integer, bigint),
    public.alerta_enlazar_orden(uuid, bigint, integer),
    public.alertas_buscar(uuid, text[], text[], text[], text[])
    to service_role;

-- ------------------------------------------------------------------------------
-- 6. MÓDULO POR PLAN: "alertas_clientes" incluido en el plan Pro
-- ------------------------------------------------------------------------------
-- (El código del módulo se agrega en backend/servicios/modulos.py en el módulo 2;
--  mientras no exista en MODULOS, esta fila no tiene efecto.)
insert into public.plan_modulos (plan_codigo, modulo) values ('pro', 'alertas_clientes')
on conflict do nothing;

commit;

-- ==============================================================================
-- REVERSIÓN (solo si se decide quitar la funcionalidad por completo)
-- ==============================================================================
-- begin;
--   set local app.permitir_borrado_alertas = 'si';
--   delete from public.plan_modulos where modulo = 'alertas_clientes';
--   drop function if exists public.alertas_buscar(uuid, text[], text[], text[], text[]);
--   drop function if exists public.alerta_enlazar_orden(uuid, bigint, integer);
--   drop function if exists public.alerta_confirmar(uuid, bigint, uuid, text, text, text, jsonb, integer, bigint);
--   drop function if exists public.alerta_registrar_pago(uuid, bigint, uuid, text, text, numeric, text);
--   drop function if exists public.alerta_retirar_identificador(uuid, bigint, uuid, text, text);
--   drop function if exists public.alerta_agregar_identificadores(uuid, bigint, uuid, text, text, jsonb);
--   drop function if exists public.alerta_actualizar(uuid, bigint, uuid, text, text, text, text);
--   drop function if exists public.alerta_cambiar_estado(uuid, bigint, uuid, text, text, text, text);
--   drop function if exists public.alerta_corregir_incidente(uuid, bigint, uuid, text, text, jsonb, text, boolean);
--   drop function if exists public.alerta_registrar_incidente(uuid, bigint, uuid, text, text, jsonb);
--   drop function if exists public.alerta_crear(uuid, uuid, text, text, text, text, text, jsonb, jsonb);
--   drop function if exists public._alerta_insertar_identificadores(uuid, bigint, uuid, text, text, jsonb);
--   drop function if exists public._alerta_de_taller(uuid, bigint);
--   drop function if exists public._alerta_exigir_rol(text, text[]);
--   drop view  if exists public.alerta_incidentes_vigentes;
--   drop table if exists public.alerta_eventos, public.alerta_confirmaciones, public.alerta_incidentes,
--                        public.alerta_identificadores, public.alertas_cliente;
--   drop function if exists public._alertas_validar_correccion(), public._alertas_validar_orden(),
--                           public._alertas_proteger_cambios(), public._alertas_solo_insertar(),
--                           public._alertas_borrado_permitido();
-- commit;
