-- ==============================================================================
-- 2026-12-08 · Alertas internas de clientes ("lista negra") · MIGRACIÓN 1 de 2
-- Reemplaza a sql/2026-12-07_alertas_clientes.sql (PR #8, nunca aplicada).
-- Diseño: "Alertas de clientes — Diseño técnico final".
-- ==============================================================================
-- Qué crea (10 tablas, 2 vistas, triggers y funciones):
--   alertas_politica           plazos de conservación (versionados, solo se agregan versiones)
--   alertas_cliente            la alerta y su estado
--   alerta_identificadores     cédula, teléfono, placa o nombre con que se reconoce al cliente
--   alerta_incidentes          antecedentes inmutables; las correcciones son versiones nuevas
--   alerta_deuda_movimientos   abonos, disputas, condonaciones (inmutables)
--   alerta_confirmaciones      quién siguió adelante pese a la alerta
--   alerta_eventos             bitácora de todo (solo se insertan registros)
--   alerta_solicitudes_titular solicitudes de acceso, rectificación, eliminación u oposición
--   alertas_eliminadas         constancia anónima de cada eliminación
--   usuarios_roles_historial   creación y cambios de rol de las cuentas de taller
--
-- Garantías que da la BASE (no dependen del backend, de Render ni del cron):
--   * RLS activo en todo y SIN políticas: anon y authenticated no leen ni escriben.
--     Solo el backend (service_role) ejecuta las funciones.
--   * Quien opera se valida aquí contra auth.users: debe existir, pertenecer al
--     taller y su capacidad (personal / supervisor) se calcula de su rol REAL.
--     El backend no puede "pasar" un rol ni un correo.
--   * Todo lo de un taller lleva taller_id y claves foráneas compuestas
--     (id, taller_id): nada puede colgar de otro taller.
--   * Antecedentes, movimientos, eventos, constancias e historial de roles no se
--     editan ni se borran. Una alerta no se borra salvo por el procedimiento de
--     eliminación (bandera de sesión app.permitir_borrado_alertas = 'si').
--   * La purga por conservación queda BLOQUEADA dentro de su función mientras la
--     política vigente no esté validada legalmente y activada.
--   * El cambio de rol solo acepta personal / supervisor, nunca toca un
--     superadmin y revoca las sesiones del usuario afectado.
--
-- Capacidades (de app_metadata.rol): 'supervisor' y 'jefe' -> supervisor;
-- 'personal', otro valor o vacío -> personal; 'superadmin' -> plataforma.
--
-- Es seguro ejecutarla más de una vez. No modifica tablas existentes.
-- Reversión: bloque comentado al final.
-- ==============================================================================

begin;

-- ------------------------------------------------------------------------------
-- 0. FUNCIONES DE APOYO (sin acceso a datos de clientes)
-- ------------------------------------------------------------------------------

-- 0.1 ¿Está habilitado el borrado deliberado en esta transacción?
create or replace function public._alertas_borrado_permitido()
returns boolean language sql stable set search_path = '' as $$
    select coalesce(current_setting('app.permitir_borrado_alertas', true), '') = 'si';
$$;

-- 0.2 Cédula (10) o RUC (13) ecuatorianos válidos. Misma regla que
--     backend/core/normalizacion.py (_cedula_valida / _ruc_valido).
create or replace function public._identificacion_ec_valida(p text)
returns boolean language plpgsql immutable set search_path = '' as $$
declare
    suma int := 0;
    prod int;
    coef int[] := array[2,1,2,1,2,1,2,1,2];
    provincia int;
    tercero int;
begin
    if p is null or p !~ '^[0-9]{10}([0-9]{3})?$' or p = '0000000000' then
        return false;
    end if;
    provincia := substr(p, 1, 2)::int;
    if not (provincia between 1 and 24 or provincia = 30) then
        return false;
    end if;
    tercero := substr(p, 3, 1)::int;
    if length(p) = 13 then
        if tercero = 6 then return substr(p, 10) <> '0000'; end if;
        if tercero = 9 then return substr(p, 11) <> '000'; end if;
        if tercero > 5 or substr(p, 11) = '000' then return false; end if;
        p := substr(p, 1, 10);       -- persona natural: sus 10 primeros son la cédula
    end if;
    if tercero >= 6 then
        return false;
    end if;
    for i in 1..9 loop
        prod := substr(p, i, 1)::int * coef[i];
        suma := suma + case when prod > 9 then prod - 9 else prod end;
    end loop;
    return (10 - suma % 10) % 10 = substr(p, 10, 1)::int;
end $$;

-- 0.3 Capacidad a partir del rol del token
create or replace function public._capacidad_de_rol(p_rol text)
returns text language sql immutable set search_path = '' as $$
    select case when p_rol in ('supervisor', 'jefe') then 'supervisor'
                when p_rol = 'superadmin' then 'superadmin'
                else 'personal' end;
$$;

-- 0.4 Quién opera: se valida contra auth.users (SECURITY DEFINER solo para leer
--     auth.users; no escribe nada). Devuelve correo y capacidad reales.
create or replace function public._alerta_actor(
    p_taller_id uuid, p_usuario uuid, p_exige text default 'personal',
    out email text, out capacidad text)
language plpgsql stable security definer set search_path = '' as $$
declare
    u record;
begin
    select au.email, au.raw_app_meta_data into u from auth.users au where au.id = p_usuario;
    if not found then
        raise exception 'Usuario no reconocido.' using errcode = 'insufficient_privilege';
    end if;
    if coalesce(u.raw_app_meta_data ->> 'taller_id', '') <> p_taller_id::text then
        raise exception 'El usuario no pertenece a este taller.' using errcode = 'insufficient_privilege';
    end if;
    email := u.email;
    capacidad := public._capacidad_de_rol(u.raw_app_meta_data ->> 'rol');
    if capacidad = 'superadmin' then
        -- el superadmin no opera dentro de un taller ni ve antecedentes
        raise exception 'La cuenta de plataforma no opera alertas de un taller.' using errcode = 'insufficient_privilege';
    end if;
    if p_exige = 'supervisor' and capacidad <> 'supervisor' then
        raise exception 'Esta acción requiere un supervisor del taller.' using errcode = 'insufficient_privilege';
    end if;
end $$;

-- 0.5 ¿Es superadmin? (se valida contra auth.users)
create or replace function public._es_superadmin(p_usuario uuid)
returns boolean language sql stable security definer set search_path = '' as $$
    select exists (select 1 from auth.users au
                    where au.id = p_usuario and au.raw_app_meta_data ->> 'rol' = 'superadmin');
$$;

create or replace function public._exigir_superadmin(p_usuario uuid)
returns text language plpgsql stable security definer set search_path = '' as $$
declare
    v_email text;
begin
    if not public._es_superadmin(p_usuario) then
        raise exception 'Solo la cuenta de plataforma (superadmin) puede hacer esto.' using errcode = 'insufficient_privilege';
    end if;
    select au.email into v_email from auth.users au where au.id = p_usuario;
    return v_email;
end $$;

-- ------------------------------------------------------------------------------
-- 1. TABLAS
-- ------------------------------------------------------------------------------

-- 1.1 Política de conservación. Cada cambio es una VERSIÓN NUEVA (fila nueva);
--     la vigente es la de mayor id. Nunca se edita ni se borra.
create table if not exists public.alertas_politica (
    id                    bigint generated always as identity primary key,
    dias_revision         integer not null default 365 check (dias_revision between 30 and 1095),
    dias_gracia_revision  integer not null default 30  check (dias_gracia_revision between 0 and 180),
    meses_inactiva        integer not null default 24  check (meses_inactiva between 1 and 120),
    anios_tope_deuda      integer not null default 5   check (anios_tope_deuda between 1 and 10),
    purga_activa          boolean not null default false,
    validada_legalmente   boolean not null default false,
    nota_validacion       text check (nota_validacion is null or char_length(btrim(nota_validacion)) between 10 and 1000),
    creada_por            uuid,            -- null solo en la versión inicial de esta migración
    creada_por_email      text,
    creada_en             timestamptz not null default now(),
    -- La purga no se puede activar sin validación legal documentada
    constraint alertas_politica_purga_ck check (
        not purga_activa or (validada_legalmente and nota_validacion is not null and creada_por is not null)),
    constraint alertas_politica_validacion_ck check (
        not validada_legalmente or (nota_validacion is not null and creada_por is not null))
);

-- 1.2 Alertas
create table if not exists public.alertas_cliente (
    id                      bigint generated always as identity primary key,
    taller_id               uuid not null references public.talleres(id) on delete cascade,
    cliente_id              uuid,          -- reservada para una futura tabla clientes (sin FK por ahora)
    nombre_referencia       text not null check (char_length(btrim(nombre_referencia)) between 2 and 120),
    estado                  text not null default 'activa' check (estado in ('activa', 'inactiva')),
    nivel                   text not null check (nivel in ('confirmacion', 'autorizacion_supervisor')),
    motivo_nivel            text not null check (char_length(btrim(motivo_nivel)) between 10 and 300),
    motivo_general          text not null check (char_length(btrim(motivo_general)) between 3 and 300),
    activada_por            uuid not null,
    activada_por_email      text,
    activada_en             timestamptz not null default now(),
    revisar_antes_de        date not null,
    ultima_revision_por     uuid,
    ultima_revision_en      timestamptz,
    desactivada_por         uuid,          -- null si la desactivó el sistema
    desactivada_por_email   text,
    desactivada_por_sistema boolean not null default false,
    desactivada_en          timestamptz,
    motivo_desactivacion    text check (motivo_desactivacion is null or char_length(btrim(motivo_desactivacion)) between 3 and 300),
    creada_en               timestamptz not null default now(),
    actualizada_en          timestamptz not null default now(),
    constraint alertas_cliente_desactivacion_ck check (
        (estado = 'activa' and desactivada_por is null and desactivada_en is null
            and motivo_desactivacion is null and not desactivada_por_sistema)
     or (estado = 'inactiva' and desactivada_en is not null and motivo_desactivacion is not null
            and (desactivada_por is not null) <> desactivada_por_sistema)),
    constraint alertas_cliente_id_taller_uk unique (id, taller_id)
);
create index if not exists alertas_cliente_taller_estado_idx
    on public.alertas_cliente (taller_id, estado, revisar_antes_de);

-- 1.3 Identificadores
create table if not exists public.alerta_identificadores (
    id                 bigint generated always as identity primary key,
    alerta_id          bigint not null,
    taller_id          uuid not null,
    tipo               text not null check (tipo in ('cedula', 'telefono', 'placa', 'nombre')),
    valor              text not null,
    valor_original     text check (valor_original is null or char_length(valor_original) <= 120),
    -- Últimos 8 dígitos del teléfono: pista AUXILIAR, nunca atribuye
    sufijo8            text generated always as (case when tipo = 'telefono' then right(valor, 8) end) stored,
    compartido         boolean not null default false,
    compartido_por     uuid,
    compartido_en      timestamptz,
    compartido_motivo  text,
    activo             boolean not null default true,
    agregado_por       uuid not null,
    agregado_en        timestamptz not null default now(),
    retirado_por       uuid,
    retirado_en        timestamptz,
    causa_retiro       text check (causa_retiro is null or causa_retiro in ('cambio_propietario', 'compartido', 'dato_erroneo', 'otro')),
    motivo_retiro      text,
    constraint alerta_identificadores_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_identificadores_formato_ck check (
        (tipo = 'cedula'   and public._identificacion_ec_valida(valor))
     or (tipo = 'telefono' and valor ~ '^(09[0-9]{8}|0[2-7][0-9]{7})$')
     or (tipo = 'placa'    and valor ~ '^[A-Z0-9]{3,8}$')
     or (tipo = 'nombre'   and valor ~ '^[a-z]+( [a-z]+)+$' and char_length(valor) between 5 and 120)),
    constraint alerta_identificadores_compartido_ck check (
        (not compartido and compartido_por is null and compartido_en is null and compartido_motivo is null)
     or (compartido and tipo = 'telefono' and compartido_por is not null and compartido_en is not null
            and char_length(btrim(compartido_motivo)) between 5 and 300)),
    constraint alerta_identificadores_retiro_ck check (
        (activo and retirado_por is null and retirado_en is null and causa_retiro is null and motivo_retiro is null)
     or (not activo and retirado_por is not null and retirado_en is not null and causa_retiro is not null
            and char_length(btrim(motivo_retiro)) between 5 and 300))
);
create index if not exists alerta_identificadores_busqueda_idx
    on public.alerta_identificadores (taller_id, tipo, valor) where activo;
create index if not exists alerta_identificadores_sufijo_idx
    on public.alerta_identificadores (taller_id, sufijo8) where activo and sufijo8 is not null;
create index if not exists alerta_identificadores_alerta_idx on public.alerta_identificadores (alerta_id);
-- Una cédula o un teléfono vigentes pertenecen a UNA sola alerta del taller
create unique index if not exists alerta_identificadores_unico_fuerte_uk
    on public.alerta_identificadores (taller_id, tipo, valor) where activo and tipo in ('cedula', 'telefono');
create unique index if not exists alerta_identificadores_unico_en_alerta_uk
    on public.alerta_identificadores (alerta_id, tipo, valor) where activo;

-- 1.4 Incidentes (antecedentes). Inmutables; la corrección es una versión nueva.
create table if not exists public.alerta_incidentes (
    id                   bigint generated always as identity primary key,
    alerta_id            bigint not null,
    taller_id            uuid not null,
    origen_id            bigint not null,  -- primera versión de la cadena (la pone un trigger)
    categoria            text not null check (categoria in (
                             'incumplimiento_pago', 'disputa_precio', 'comportamiento_conflictivo',
                             'incumplimiento_acuerdo', 'otro')),
    descripcion          text not null check (char_length(btrim(descripcion)) between 10 and 1000),
    fecha_incidente      date not null check (fecha_incidente >= date '2000-01-01'),
    monto_acordado       numeric(10,2),
    monto_recibido       numeric(10,2),
    reparacion_id        integer references public.reparaciones(id) on delete set null,
    registrado_por       uuid not null,
    registrado_por_email text,
    registrado_en        timestamptz not null default now(),
    corrige_a            bigint references public.alerta_incidentes(id),
    motivo_correccion    text,
    anulado              boolean not null default false,
    constraint alerta_incidentes_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_incidentes_id_taller_uk unique (id, taller_id),
    constraint alerta_incidentes_montos_ck check (
        (monto_acordado is null and monto_recibido is null)
     or (monto_acordado > 0 and monto_acordado <= 100000
            and monto_recibido is not null and monto_recibido >= 0 and monto_recibido <= monto_acordado)),
    constraint alerta_incidentes_correccion_ck check (
        (corrige_a is null and motivo_correccion is null and not anulado)
     or (corrige_a is not null and char_length(btrim(motivo_correccion)) between 5 and 300))
);
create index if not exists alerta_incidentes_alerta_idx on public.alerta_incidentes (alerta_id);
create index if not exists alerta_incidentes_origen_idx on public.alerta_incidentes (origen_id);
create index if not exists alerta_incidentes_reparacion_idx on public.alerta_incidentes (reparacion_id) where reparacion_id is not null;
create unique index if not exists alerta_incidentes_corrige_a_uk on public.alerta_incidentes (corrige_a) where corrige_a is not null;

-- 1.5 Movimientos de deuda (sobre la cadena del incidente: origen_id)
create table if not exists public.alerta_deuda_movimientos (
    id             bigint generated always as identity primary key,
    alerta_id      bigint not null,
    taller_id      uuid not null,
    origen_id      bigint not null,
    tipo           text not null check (tipo in ('abono', 'disputa', 'fin_disputa', 'condonacion', 'reapertura')),
    monto          numeric(10,2),
    nota           text,
    usuario        uuid not null,
    usuario_email  text,
    creado_en      timestamptz not null default now(),
    constraint alerta_deuda_mov_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_deuda_mov_origen_fk foreign key (origen_id, taller_id)
        references public.alerta_incidentes (id, taller_id) on delete cascade,
    constraint alerta_deuda_mov_monto_ck check (
        (tipo = 'abono' and monto > 0 and monto <= 100000) or (tipo <> 'abono' and monto is null)),
    constraint alerta_deuda_mov_nota_ck check (
        tipo not in ('disputa', 'condonacion', 'reapertura') or char_length(btrim(nota)) between 5 and 300)
);
create index if not exists alerta_deuda_mov_origen_idx on public.alerta_deuda_movimientos (origen_id, creado_en);

-- 1.6 Confirmaciones (quién siguió adelante y cómo se resolvió la identidad)
create table if not exists public.alerta_confirmaciones (
    id                        bigint generated always as identity primary key,
    alerta_id                 bigint not null,
    taller_id                 uuid not null,
    tipo                      text not null check (tipo in ('confirmacion', 'autorizacion',
                                                            'identidad_confirmada', 'identidad_descartada')),
    usuario                   uuid not null,
    usuario_email             text,
    capacidad                 text not null check (capacidad in ('personal', 'supervisor')),
    -- ingreso_geor: al registrar un ingreso. ficha: verificación de identidad
    -- desde la ficha del vehículo (ahí no se confirma ni autoriza nada).
    origen                    text not null check (origen in ('ingreso_geor', 'ficha')),
    coincidencia              jsonb not null default '{}'::jsonb,
    resultado_identificacion  text not null check (resultado_identificacion in ('atribuida', 'vehiculo', 'posible', 'ambigua')),
    mensaje_id                bigint,
    reparacion_id             integer references public.reparaciones(id) on delete set null,
    creado_en                 timestamptz not null default now(),
    constraint alerta_confirmaciones_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_confirmaciones_autorizacion_ck check (tipo <> 'autorizacion' or capacidad = 'supervisor'),
    constraint alerta_confirmaciones_ficha_ck check (
        origen <> 'ficha' or tipo in ('identidad_confirmada', 'identidad_descartada'))
);
create index if not exists alerta_confirmaciones_alerta_idx on public.alerta_confirmaciones (alerta_id, creado_en desc);
create index if not exists alerta_confirmaciones_mensaje_idx on public.alerta_confirmaciones (taller_id, mensaje_id) where mensaje_id is not null;

-- 1.7 Bitácora
create table if not exists public.alerta_eventos (
    id            bigint generated always as identity primary key,
    alerta_id     bigint not null,
    taller_id     uuid not null,
    tipo          text not null check (tipo in (
                      'creada', 'desactivada', 'desactivada_por_sistema', 'reactivada', 'revisada',
                      'nivel_cambiado', 'motivo_cambiado',
                      'identificador_agregado', 'identificador_retirado',
                      'telefono_compartido', 'telefono_no_compartido',
                      'incidente_registrado', 'incidente_corregido',
                      'deuda_movimiento', 'deuda_saldada',
                      'solicitud_registrada', 'solicitud_actualizada', 'acceso_entregado')),
    detalle       jsonb not null default '{}'::jsonb,
    monto         numeric(10,2),
    usuario       uuid,                       -- null = el sistema
    usuario_email text,
    capacidad     text not null check (capacidad in ('personal', 'supervisor', 'sistema')),
    creado_en     timestamptz not null default now(),
    constraint alerta_eventos_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete cascade,
    constraint alerta_eventos_sistema_ck check ((usuario is null) = (capacidad = 'sistema'))
);
create index if not exists alerta_eventos_alerta_idx on public.alerta_eventos (alerta_id, creado_en desc);

-- 1.8 Solicitudes del titular (plazo legal: 15 días)
create table if not exists public.alerta_solicitudes_titular (
    id              bigint generated always as identity primary key,
    taller_id       uuid not null references public.talleres(id) on delete cascade,
    alerta_id       bigint,
    tipo            text not null check (tipo in ('acceso', 'rectificacion', 'eliminacion', 'oposicion')),
    recibida_en     date not null,
    vence_en        date generated always as (recibida_en + 15) stored,
    estado          text not null default 'recibida'
                        check (estado in ('recibida', 'en_curso', 'aprobada', 'atendida', 'rechazada')),
    -- Referencia mínima (canal y fecha). Sin copia de documentos ni datos del titular.
    referencia      text not null check (char_length(btrim(referencia)) between 3 and 200
                                         and referencia !~ '[0-9]{7,}'),
    resolucion      text check (resolucion is null or char_length(btrim(resolucion)) between 10 and 1000),
    registrada_por  uuid not null,
    registrada_por_email text,
    registrada_en   timestamptz not null default now(),
    aprobada_por    uuid,
    aprobada_en     timestamptz,
    cerrada_por     uuid,
    cerrada_por_email text,
    cerrada_en      timestamptz,
    -- Si la alerta se elimina, la solicitud queda (es la prueba de que se atendió)
    constraint alerta_solicitudes_alerta_fk foreign key (alerta_id, taller_id)
        references public.alertas_cliente (id, taller_id) on delete set null (alerta_id),
    constraint alerta_solicitudes_id_taller_uk unique (id, taller_id),
    constraint alerta_solicitudes_aprobada_ck check (
        estado <> 'aprobada' or (tipo in ('eliminacion', 'oposicion') and alerta_id is not null
                                 and aprobada_por is not null and resolucion is not null)),
    constraint alerta_solicitudes_cierre_ck check (
        (estado in ('atendida', 'rechazada')) = (cerrada_en is not null)
        and (estado not in ('atendida', 'rechazada') or resolucion is not null))
);
create index if not exists alerta_solicitudes_vence_idx
    on public.alerta_solicitudes_titular (taller_id, estado, vence_en);

-- 1.9 Constancia anónima de eliminaciones (para repetirlas si se restaura un respaldo)
create table if not exists public.alertas_eliminadas (
    id               bigint generated always as identity primary key,
    taller_id        uuid not null,
    alerta_id        bigint not null,
    causa            text not null check (causa in ('solicitud_titular', 'conservacion')),
    solicitud_id     bigint,
    filas_borradas   integer not null check (filas_borradas >= 0),
    ejecutado_por    uuid not null,
    ejecutado_en     timestamptz not null default now(),
    constraint alertas_eliminadas_solicitud_ck check ((causa = 'solicitud_titular') = (solicitud_id is not null))
);
create unique index if not exists alertas_eliminadas_alerta_uk on public.alertas_eliminadas (taller_id, alerta_id);

-- 1.10 Historial de roles de las cuentas de taller
create table if not exists public.usuarios_roles_historial (
    id                bigint generated always as identity primary key,
    usuario_id        uuid not null,
    taller_id         uuid not null,
    tipo              text not null check (tipo in ('creacion', 'cambio')),
    rol_anterior      text check (rol_anterior is null or rol_anterior <> 'superadmin'),
    rol_nuevo         text not null check (rol_nuevo in ('personal', 'supervisor')),
    motivo            text not null check (char_length(btrim(motivo)) between 5 and 300),
    cambiado_por      uuid not null,
    cambiado_por_email text,
    sesiones_revocadas integer not null default 0 check (sesiones_revocadas >= 0),
    cambiado_en       timestamptz not null default now(),
    constraint usuarios_roles_historial_tipo_ck check ((tipo = 'creacion') = (rol_anterior is null))
);
create index if not exists usuarios_roles_historial_usuario_idx
    on public.usuarios_roles_historial (usuario_id, cambiado_en desc);

-- ------------------------------------------------------------------------------
-- 2. VISTAS (security_invoker: respetan los permisos de quien consulta)
-- ------------------------------------------------------------------------------
create or replace view public.alerta_incidentes_vigentes with (security_invoker = true) as
select i.*
  from public.alerta_incidentes i
 where not i.anulado
   and not exists (select 1 from public.alerta_incidentes s where s.corrige_a = i.id);

-- Estado de cada deuda (incidente económico vigente). Prioridad:
-- condonado > disputado > saldado > abonado_parcialmente > pendiente.
create or replace view public.alerta_deudas with (security_invoker = true) as
with abonos as (
    select origen_id, sum(monto) as abonado
      from public.alerta_deuda_movimientos where tipo = 'abono' group by origen_id
), disputa as (
    select distinct on (origen_id) origen_id, tipo
      from public.alerta_deuda_movimientos where tipo in ('disputa', 'fin_disputa')
     order by origen_id, creado_en desc, id desc
), condonacion as (
    select distinct on (origen_id) origen_id, tipo
      from public.alerta_deuda_movimientos where tipo in ('condonacion', 'reapertura')
     order by origen_id, creado_en desc, id desc
)
select v.taller_id, v.alerta_id, v.origen_id, v.id as incidente_id, v.fecha_incidente,
       v.monto_acordado, v.monto_recibido,
       coalesce(a.abonado, 0) as abonado,
       greatest(v.monto_acordado - v.monto_recibido - coalesce(a.abonado, 0), 0) as saldo,
       case
           when c.tipo = 'condonacion' then 'condonado'
           when d.tipo = 'disputa' then 'disputado'
           when v.monto_acordado - v.monto_recibido - coalesce(a.abonado, 0) <= 0 then 'saldado'
           when v.monto_recibido + coalesce(a.abonado, 0) > 0 then 'abonado_parcialmente'
           else 'pendiente'
       end as estado
  from public.alerta_incidentes_vigentes v
  left join abonos a on a.origen_id = v.origen_id
  left join disputa d on d.origen_id = v.origen_id
  left join condonacion c on c.origen_id = v.origen_id
 where v.monto_acordado is not null;

-- ------------------------------------------------------------------------------
-- 3. TRIGGERS DE INTEGRIDAD E INMUTABILIDAD
-- ------------------------------------------------------------------------------

-- 3.1 Solo se insertan registros (antecedentes, movimientos, eventos, constancias,
--     historial de roles, versiones de la política). El borrado solo con la bandera,
--     y la única actualización aceptada es la que hace la base al borrarse una
--     orden enlazada (ON DELETE SET NULL de reparacion_id).
create or replace function public._alertas_solo_insertar()
returns trigger language plpgsql set search_path = '' as $$
begin
    if tg_op = 'DELETE' and public._alertas_borrado_permitido()
       and tg_table_name not in ('usuarios_roles_historial', 'alertas_politica', 'alertas_eliminadas') then
        return old;
    end if;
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

do $$
declare t text;
begin
    foreach t in array array['alerta_incidentes', 'alerta_deuda_movimientos', 'alerta_eventos',
                             'alertas_eliminadas', 'usuarios_roles_historial', 'alertas_politica'] loop
        execute format('drop trigger if exists %I on public.%I', t || '_inmutable', t);
        execute format('create trigger %I before update or delete on public.%I
                        for each row execute function public._alertas_solo_insertar()', t || '_inmutable', t);
    end loop;
end $$;

-- 3.2 Alertas, identificadores, confirmaciones y solicitudes: no se borran (salvo
--     la bandera) y solo cambian los campos que el flujo necesita.
create or replace function public._alertas_proteger_cambios()
returns trigger language plpgsql set search_path = '' as $$
declare
    fijos text[];
begin
    if tg_op = 'DELETE' then
        if public._alertas_borrado_permitido() then
            return old;
        end if;
        raise exception 'Los registros de % no se borran: se desactivan o se retiran.', tg_table_name
            using errcode = 'check_violation';
    end if;

    fijos := case tg_table_name
        when 'alertas_cliente' then array['id', 'taller_id', 'activada_por', 'activada_por_email', 'activada_en', 'creada_en']
        when 'alerta_identificadores' then array['id', 'taller_id', 'alerta_id', 'tipo', 'valor', 'valor_original', 'agregado_por', 'agregado_en']
        when 'alerta_confirmaciones' then array['id', 'taller_id', 'alerta_id', 'tipo', 'usuario', 'usuario_email', 'capacidad',
                                                'origen', 'coincidencia', 'resultado_identificacion', 'mensaje_id', 'creado_en']
        when 'alerta_solicitudes_titular' then array['id', 'taller_id', 'tipo', 'recibida_en', 'referencia',
                                                     'registrada_por', 'registrada_por_email', 'registrada_en']
    end;
    if (select bool_or((to_jsonb(new) -> c) is distinct from (to_jsonb(old) -> c)) from unnest(fijos) c) then
        raise exception 'En % no se pueden cambiar los datos de origen.', tg_table_name using errcode = 'check_violation';
    end if;

    if tg_table_name = 'alertas_cliente' then
        -- cliente_id (reservada) solo se puede llenar una vez, de vacío a un valor
        if old.cliente_id is not null and new.cliente_id is distinct from old.cliente_id then
            raise exception 'El cliente asociado a una alerta no se cambia.' using errcode = 'check_violation';
        end if;
        new.actualizada_en := now();
    elsif tg_table_name = 'alerta_identificadores' then
        if not old.activo then
            raise exception 'Un identificador retirado no se modifica.' using errcode = 'check_violation';
        end if;
    elsif tg_table_name = 'alerta_confirmaciones' then
        -- solo se enlaza la orden una vez (o se suelta si la orden se borra)
        if old.reparacion_id is not null and new.reparacion_id is not null then
            raise exception 'La confirmación ya tiene su orden enlazada.' using errcode = 'check_violation';
        end if;
    elsif tg_table_name = 'alerta_solicitudes_titular' then
        if old.estado in ('atendida', 'rechazada') and new.alerta_id is not distinct from old.alerta_id then
            raise exception 'Una solicitud cerrada no se modifica.' using errcode = 'check_violation';
        end if;
        if old.alerta_id is not null and new.alerta_id is not null and new.alerta_id <> old.alerta_id then
            raise exception 'No se cambia la alerta de una solicitud.' using errcode = 'check_violation';
        end if;
    end if;
    return new;
end $$;

do $$
declare t text;
begin
    foreach t in array array['alertas_cliente', 'alerta_identificadores', 'alerta_confirmaciones',
                             'alerta_solicitudes_titular'] loop
        execute format('drop trigger if exists %I on public.%I', t || '_proteger', t);
        execute format('create trigger %I before update or delete on public.%I
                        for each row execute function public._alertas_proteger_cambios()', t || '_proteger', t);
    end loop;
end $$;

-- 3.3 Una orden enlazada debe ser del MISMO taller
create or replace function public._alertas_validar_orden()
returns trigger language plpgsql set search_path = '' as $$
begin
    if new.reparacion_id is not null and not exists (
        select 1 from public.reparaciones r where r.id = new.reparacion_id and r.taller_id = new.taller_id
    ) then
        raise exception 'La orden % no pertenece a este taller.', new.reparacion_id using errcode = 'foreign_key_violation';
    end if;
    return new;
end $$;

drop trigger if exists alerta_incidentes_orden on public.alerta_incidentes;
create trigger alerta_incidentes_orden before insert on public.alerta_incidentes
    for each row execute function public._alertas_validar_orden();
drop trigger if exists alerta_confirmaciones_orden on public.alerta_confirmaciones;
create trigger alerta_confirmaciones_orden before insert or update on public.alerta_confirmaciones
    for each row execute function public._alertas_validar_orden();

-- 3.4 Cadena de versiones: origen_id y corrección dentro de la misma alerta
create or replace function public._alertas_cadena_incidente()
returns trigger language plpgsql set search_path = '' as $$
declare
    o record;
begin
    if new.corrige_a is null then
        new.origen_id := new.id;
    else
        select alerta_id, taller_id, origen_id into o from public.alerta_incidentes where id = new.corrige_a;
        if not found or o.alerta_id <> new.alerta_id or o.taller_id <> new.taller_id then
            raise exception 'La corrección debe referirse a un incidente de la misma alerta.' using errcode = 'foreign_key_violation';
        end if;
        new.origen_id := o.origen_id;
    end if;
    return new;
end $$;

drop trigger if exists alerta_incidentes_cadena on public.alerta_incidentes;
create trigger alerta_incidentes_cadena before insert on public.alerta_incidentes
    for each row execute function public._alertas_cadena_incidente();

-- 3.5 Un movimiento de deuda debe referirse a la cadena de su misma alerta
create or replace function public._alertas_validar_movimiento()
returns trigger language plpgsql set search_path = '' as $$
begin
    if not exists (select 1 from public.alerta_incidentes i
                    where i.id = new.origen_id and i.origen_id = new.origen_id
                      and i.alerta_id = new.alerta_id and i.taller_id = new.taller_id) then
        raise exception 'El movimiento debe referirse a la primera versión de un incidente de la misma alerta.'
            using errcode = 'foreign_key_violation';
    end if;
    return new;
end $$;

drop trigger if exists alerta_deuda_mov_validar on public.alerta_deuda_movimientos;
create trigger alerta_deuda_mov_validar before insert on public.alerta_deuda_movimientos
    for each row execute function public._alertas_validar_movimiento();

-- ------------------------------------------------------------------------------
-- 4. RLS Y PERMISOS: solo el backend
-- ------------------------------------------------------------------------------
do $$
declare t text;
begin
    foreach t in array array['alertas_politica', 'alertas_cliente', 'alerta_identificadores', 'alerta_incidentes',
                             'alerta_deuda_movimientos', 'alerta_confirmaciones', 'alerta_eventos',
                             'alerta_solicitudes_titular', 'alertas_eliminadas', 'usuarios_roles_historial'] loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on public.%I from public, anon, authenticated', t);
        execute format('grant select, insert, update, delete on public.%I to service_role', t);
    end loop;
end $$;
revoke all on public.alerta_incidentes_vigentes, public.alerta_deudas from public, anon, authenticated;
grant select on public.alerta_incidentes_vigentes, public.alerta_deudas to service_role;

-- Sin políticas: ni anon ni authenticated pasan RLS (y además no tienen permisos).
-- service_role la salta (BYPASSRLS). No se usa FORCE ROW LEVEL SECURITY: el dueño
-- (postgres) ejecuta las funciones SECURITY DEFINER que escriben el historial de roles.

-- ------------------------------------------------------------------------------
-- 5. FUNCIONES DE OPERACIÓN (una acción = una transacción con su evento)
-- ------------------------------------------------------------------------------
-- Reciben taller_id y usuario (id) desde el backend, que los toma del token
-- verificado. Aquí se vuelve a validar al usuario contra auth.users.

create or replace function public._alertas_politica_vigente()
returns public.alertas_politica language sql stable set search_path = '' as $$
    select * from public.alertas_politica order by id desc limit 1;
$$;

-- Bloquea la fila de la alerta y verifica que sea del taller
create or replace function public._alerta_de_taller(p_taller_id uuid, p_alerta_id bigint)
returns public.alertas_cliente language plpgsql set search_path = '' as $$
declare
    v public.alertas_cliente;
begin
    select * into v from public.alertas_cliente
     where id = p_alerta_id and taller_id = p_taller_id for update;
    if not found then
        raise exception 'Alerta no encontrada.' using errcode = 'no_data_found';
    end if;
    return v;
end $$;

create or replace function public._alerta_evento(
    p_taller_id uuid, p_alerta_id bigint, p_tipo text, p_detalle jsonb,
    p_usuario uuid, p_email text, p_capacidad text, p_monto numeric default null)
returns void language sql set search_path = '' as $$
    insert into public.alerta_eventos (alerta_id, taller_id, tipo, detalle, monto, usuario, usuario_email, capacidad)
    values (p_alerta_id, p_taller_id, p_tipo, coalesce(p_detalle, '{}'::jsonb), p_monto, p_usuario, p_email, p_capacidad);
$$;

create or replace function public._alerta_insertar_identificadores(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_email text, p_identificadores jsonb)
returns integer language plpgsql set search_path = '' as $$
declare
    v_item jsonb;
    v_n    integer := 0;
begin
    for v_item in select * from jsonb_array_elements(coalesce(p_identificadores, '[]'::jsonb)) loop
        if exists (select 1 from public.alerta_identificadores
                    where alerta_id = p_alerta_id and tipo = v_item ->> 'tipo'
                      and valor = v_item ->> 'valor' and activo) then
            continue;
        end if;
        insert into public.alerta_identificadores (alerta_id, taller_id, tipo, valor, valor_original, agregado_por)
        values (p_alerta_id, p_taller_id, v_item ->> 'tipo', v_item ->> 'valor',
                left(nullif(btrim(v_item ->> 'original'), ''), 120), p_usuario);
        perform public._alerta_evento(p_taller_id, p_alerta_id, 'identificador_agregado',
            jsonb_build_object('tipo', v_item ->> 'tipo'), p_usuario, p_email, 'supervisor');
        v_n := v_n + 1;
    end loop;
    return v_n;
end $$;

-- 5.1 Crear alerta (supervisor): nivel con justificación, identificadores y primer incidente
create or replace function public.alerta_crear(
    p_taller_id uuid, p_usuario uuid, p_nombre text, p_motivo text,
    p_nivel text, p_motivo_nivel text, p_identificadores jsonb, p_incidente jsonb)
returns bigint language plpgsql set search_path = '' as $$
declare
    a    record;
    v_id bigint;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    if jsonb_array_length(coalesce(p_identificadores, '[]'::jsonb)) = 0 then
        raise exception 'La alerta necesita al menos un identificador.' using errcode = 'check_violation';
    end if;
    insert into public.alertas_cliente (taller_id, nombre_referencia, nivel, motivo_nivel, motivo_general,
                                        activada_por, activada_por_email, revisar_antes_de)
    values (p_taller_id, btrim(p_nombre), p_nivel, btrim(p_motivo_nivel), btrim(p_motivo), p_usuario, a.email,
            current_date + (public._alertas_politica_vigente()).dias_revision)
    returning id into v_id;
    perform public._alerta_evento(p_taller_id, v_id, 'creada',
        jsonb_build_object('nivel', p_nivel, 'motivo_nivel', btrim(p_motivo_nivel)), p_usuario, a.email, a.capacidad);
    perform public._alerta_insertar_identificadores(p_taller_id, v_id, p_usuario, a.email, p_identificadores);
    if p_incidente is not null and p_incidente <> 'null'::jsonb then
        perform public.alerta_registrar_incidente(p_taller_id, v_id, p_usuario, p_incidente);
    end if;
    return v_id;
end $$;

-- 5.2 Nivel (con justificación) y motivo (supervisor)
create or replace function public.alerta_actualizar(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid,
    p_nivel text default null, p_motivo_nivel text default null, p_motivo_general text default null)
returns void language plpgsql set search_path = '' as $$
declare
    a record;
    v public.alertas_cliente;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    v := public._alerta_de_taller(p_taller_id, p_alerta_id);
    if p_nivel is not null and p_nivel <> v.nivel then
        if char_length(btrim(coalesce(p_motivo_nivel, ''))) < 10 then
            raise exception 'Cambiar el nivel exige una justificación de al menos 10 caracteres.' using errcode = 'check_violation';
        end if;
        update public.alertas_cliente set nivel = p_nivel, motivo_nivel = btrim(p_motivo_nivel) where id = p_alerta_id;
        perform public._alerta_evento(p_taller_id, p_alerta_id, 'nivel_cambiado',
            jsonb_build_object('antes', v.nivel, 'despues', p_nivel, 'justificacion', btrim(p_motivo_nivel)),
            p_usuario, a.email, a.capacidad);
    end if;
    if p_motivo_general is not null and btrim(p_motivo_general) <> v.motivo_general then
        update public.alertas_cliente set motivo_general = btrim(p_motivo_general) where id = p_alerta_id;
        perform public._alerta_evento(p_taller_id, p_alerta_id, 'motivo_cambiado',
            jsonb_build_object('antes', v.motivo_general, 'despues', btrim(p_motivo_general)),
            p_usuario, a.email, a.capacidad);
    end if;
end $$;

-- 5.3 Desactivar / reactivar (supervisor). Desactivar no borra antecedentes.
create or replace function public.alerta_cambiar_estado(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_estado text, p_motivo text)
returns void language plpgsql set search_path = '' as $$
declare
    a record;
    v public.alertas_cliente;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    v := public._alerta_de_taller(p_taller_id, p_alerta_id);
    if v.estado = p_estado then
        return;
    end if;
    if char_length(btrim(coalesce(p_motivo, ''))) < 3 then
        raise exception 'Indica el motivo del cambio.' using errcode = 'check_violation';
    end if;
    if p_estado = 'inactiva' then
        update public.alertas_cliente
           set estado = 'inactiva', desactivada_por = p_usuario, desactivada_por_email = a.email,
               desactivada_en = now(), motivo_desactivacion = btrim(p_motivo)
         where id = p_alerta_id;
    elsif p_estado = 'activa' then
        update public.alertas_cliente
           set estado = 'activa', desactivada_por = null, desactivada_por_email = null, desactivada_por_sistema = false,
               desactivada_en = null, motivo_desactivacion = null,
               revisar_antes_de = current_date + (public._alertas_politica_vigente()).dias_revision
         where id = p_alerta_id;
    else
        raise exception 'Estado no válido: %', p_estado using errcode = 'check_violation';
    end if;
    perform public._alerta_evento(p_taller_id, p_alerta_id,
        case p_estado when 'inactiva' then 'desactivada' else 'reactivada' end,
        jsonb_build_object('motivo', btrim(p_motivo)), p_usuario, a.email, a.capacidad);
end $$;

-- 5.4 Revisión anual (supervisor): confirma que sigue vigente y fija la próxima fecha
create or replace function public.alerta_revisar(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_nota text)
returns date language plpgsql set search_path = '' as $$
declare
    a record;
    v public.alertas_cliente;
    v_proxima date;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    v := public._alerta_de_taller(p_taller_id, p_alerta_id);
    if v.estado <> 'activa' then
        raise exception 'Solo se revisan alertas activas.' using errcode = 'check_violation';
    end if;
    if char_length(btrim(coalesce(p_nota, ''))) < 5 then
        raise exception 'La revisión necesita una nota de al menos 5 caracteres.' using errcode = 'check_violation';
    end if;
    v_proxima := current_date + (public._alertas_politica_vigente()).dias_revision;
    update public.alertas_cliente
       set ultima_revision_por = p_usuario, ultima_revision_en = now(), revisar_antes_de = v_proxima
     where id = p_alerta_id;
    perform public._alerta_evento(p_taller_id, p_alerta_id, 'revisada',
        jsonb_build_object('nota', btrim(p_nota), 'proxima', v_proxima), p_usuario, a.email, a.capacidad);
    return v_proxima;
end $$;

-- 5.5 Identificadores (supervisor)
create or replace function public.alerta_agregar_identificadores(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_identificadores jsonb)
returns integer language plpgsql set search_path = '' as $$
declare
    a record;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    return public._alerta_insertar_identificadores(p_taller_id, p_alerta_id, p_usuario, a.email, p_identificadores);
end $$;

-- Marcar o desmarcar un teléfono como compartido (sigue en la alerta pero deja de atribuir)
create or replace function public.alerta_marcar_telefono_compartido(
    p_taller_id uuid, p_identificador_id bigint, p_usuario uuid, p_compartido boolean, p_motivo text)
returns void language plpgsql set search_path = '' as $$
declare
    a record;
    i public.alerta_identificadores;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    select * into i from public.alerta_identificadores
     where id = p_identificador_id and taller_id = p_taller_id and activo;
    if not found or i.tipo <> 'telefono' then
        raise exception 'Teléfono vigente no encontrado.' using errcode = 'no_data_found';
    end if;
    perform public._alerta_de_taller(p_taller_id, i.alerta_id);
    if char_length(btrim(coalesce(p_motivo, ''))) < 5 then
        raise exception 'Indica el motivo (al menos 5 caracteres).' using errcode = 'check_violation';
    end if;
    if i.compartido = p_compartido then
        return;
    end if;
    if p_compartido then
        update public.alerta_identificadores
           set compartido = true, compartido_por = p_usuario, compartido_en = now(), compartido_motivo = btrim(p_motivo)
         where id = p_identificador_id;
    else
        update public.alerta_identificadores
           set compartido = false, compartido_por = null, compartido_en = null, compartido_motivo = null
         where id = p_identificador_id;
    end if;
    perform public._alerta_evento(p_taller_id, i.alerta_id,
        case when p_compartido then 'telefono_compartido' else 'telefono_no_compartido' end,
        jsonb_build_object('identificador_id', i.id, 'motivo', btrim(p_motivo)), p_usuario, a.email, a.capacidad);
end $$;

create or replace function public.alerta_retirar_identificador(
    p_taller_id uuid, p_identificador_id bigint, p_usuario uuid, p_causa text, p_motivo text)
returns void language plpgsql set search_path = '' as $$
declare
    a record;
    i public.alerta_identificadores;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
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
       set activo = false, retirado_por = p_usuario, retirado_en = now(),
           causa_retiro = p_causa, motivo_retiro = btrim(p_motivo)
     where id = p_identificador_id;
    perform public._alerta_evento(p_taller_id, i.alerta_id, 'identificador_retirado',
        jsonb_build_object('identificador_id', i.id, 'tipo', i.tipo, 'causa', p_causa, 'motivo', btrim(p_motivo)),
        p_usuario, a.email, a.capacidad);
end $$;

-- 5.6 Incidentes (supervisor)
create or replace function public.alerta_registrar_incidente(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_incidente jsonb)
returns bigint language plpgsql set search_path = '' as $$
declare
    a    record;
    v_id bigint;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    if (p_incidente ->> 'fecha_incidente')::date > (now() at time zone 'America/Guayaquil')::date then
        raise exception 'La fecha del incidente no puede ser futura.' using errcode = 'check_violation';
    end if;
    insert into public.alerta_incidentes (alerta_id, taller_id, origen_id, categoria, descripcion, fecha_incidente,
                                          monto_acordado, monto_recibido, reparacion_id, registrado_por, registrado_por_email)
    values (p_alerta_id, p_taller_id, 0, p_incidente ->> 'categoria', btrim(p_incidente ->> 'descripcion'),
            (p_incidente ->> 'fecha_incidente')::date,
            (p_incidente ->> 'monto_acordado')::numeric,
            case when p_incidente ? 'monto_acordado' and (p_incidente ->> 'monto_acordado') is not null
                 then coalesce((p_incidente ->> 'monto_recibido')::numeric, 0) end,
            (p_incidente ->> 'reparacion_id')::integer, p_usuario, a.email)
    returning id into v_id;
    perform public._alerta_evento(p_taller_id, p_alerta_id, 'incidente_registrado',
        jsonb_build_object('incidente_id', v_id, 'categoria', p_incidente ->> 'categoria'), p_usuario, a.email, a.capacidad);
    return v_id;
end $$;

create or replace function public.alerta_corregir_incidente(
    p_taller_id uuid, p_incidente_id bigint, p_usuario uuid, p_cambios jsonb, p_motivo text, p_anular boolean default false)
returns bigint language plpgsql set search_path = '' as $$
declare
    a    record;
    o    public.alerta_incidentes;
    v_id bigint;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    select * into o from public.alerta_incidentes where id = p_incidente_id and taller_id = p_taller_id;
    if not found then
        raise exception 'Incidente no encontrado.' using errcode = 'no_data_found';
    end if;
    perform public._alerta_de_taller(p_taller_id, o.alerta_id);
    if exists (select 1 from public.alerta_incidentes where corrige_a = o.id) then
        raise exception 'Ese incidente ya fue corregido: corrige su versión más reciente.' using errcode = 'check_violation';
    end if;
    if coalesce((p_cambios ->> 'fecha_incidente')::date, o.fecha_incidente) > (now() at time zone 'America/Guayaquil')::date then
        raise exception 'La fecha del incidente no puede ser futura.' using errcode = 'check_violation';
    end if;
    insert into public.alerta_incidentes (alerta_id, taller_id, origen_id, categoria, descripcion, fecha_incidente,
                                          monto_acordado, monto_recibido, reparacion_id, registrado_por, registrado_por_email,
                                          corrige_a, motivo_correccion, anulado)
    values (o.alerta_id, p_taller_id, 0,
            coalesce(p_cambios ->> 'categoria', o.categoria),
            coalesce(btrim(p_cambios ->> 'descripcion'), o.descripcion),
            coalesce((p_cambios ->> 'fecha_incidente')::date, o.fecha_incidente),
            case when p_cambios ? 'monto_acordado' then (p_cambios ->> 'monto_acordado')::numeric else o.monto_acordado end,
            case when p_cambios ? 'monto_recibido' then (p_cambios ->> 'monto_recibido')::numeric
                 when p_cambios ? 'monto_acordado' and (p_cambios ->> 'monto_acordado') is not null
                     then coalesce(o.monto_recibido, 0)
                 when p_cambios ? 'monto_acordado' then null
                 else o.monto_recibido end,
            case when p_cambios ? 'reparacion_id' then (p_cambios ->> 'reparacion_id')::integer else o.reparacion_id end,
            p_usuario, a.email, o.id, btrim(p_motivo), coalesce(p_anular, false))
    returning id into v_id;
    perform public._alerta_evento(p_taller_id, o.alerta_id, 'incidente_corregido',
        jsonb_build_object('incidente_original', o.id, 'incidente_nuevo', v_id,
                           'anulado', coalesce(p_anular, false), 'motivo', btrim(p_motivo)),
        p_usuario, a.email, a.capacidad);
    return v_id;
end $$;

-- 5.7 Deudas (supervisor): un movimiento nunca modifica el incidente
create or replace function public.alerta_movimiento_deuda(
    p_taller_id uuid, p_origen_id bigint, p_usuario uuid, p_tipo text, p_monto numeric, p_nota text)
returns text language plpgsql set search_path = '' as $$
declare
    a       record;
    d       record;
    v_alerta bigint;
    v_estado text;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    select alerta_id into v_alerta from public.alerta_incidentes
     where id = p_origen_id and origen_id = p_origen_id and taller_id = p_taller_id;
    if not found then
        raise exception 'Deuda no encontrada.' using errcode = 'no_data_found';
    end if;
    perform public._alerta_de_taller(p_taller_id, v_alerta);   -- bloqueo: evita abonos simultáneos
    select * into d from public.alerta_deudas where origen_id = p_origen_id;
    if not found then
        raise exception 'Ese incidente no tiene una deuda vigente.' using errcode = 'check_violation';
    end if;
    if p_tipo = 'abono' then
        if d.estado = 'condonado' then
            raise exception 'La deuda está condonada: reábrela antes de registrar abonos.' using errcode = 'check_violation';
        end if;
        if p_monto is null or p_monto <= 0 or p_monto > d.saldo then
            raise exception 'El abono debe ser mayor que 0 y no puede superar el saldo (%).', d.saldo using errcode = 'check_violation';
        end if;
    elsif p_tipo = 'disputa' and d.estado = 'disputado' then
        raise exception 'La deuda ya está en disputa.' using errcode = 'check_violation';
    elsif p_tipo = 'fin_disputa' and d.estado <> 'disputado' then
        raise exception 'La deuda no está en disputa.' using errcode = 'check_violation';
    elsif p_tipo = 'condonacion' and (d.estado = 'condonado' or d.saldo = 0) then
        raise exception 'No hay saldo que condonar.' using errcode = 'check_violation';
    elsif p_tipo = 'reapertura' and d.estado <> 'condonado' then
        raise exception 'Solo se reabre una deuda condonada.' using errcode = 'check_violation';
    end if;

    insert into public.alerta_deuda_movimientos (alerta_id, taller_id, origen_id, tipo, monto, nota, usuario, usuario_email)
    values (v_alerta, p_taller_id, p_origen_id, p_tipo, case when p_tipo = 'abono' then p_monto end,
            nullif(btrim(coalesce(p_nota, '')), ''), p_usuario, a.email);
    perform public._alerta_evento(p_taller_id, v_alerta, 'deuda_movimiento',
        jsonb_build_object('origen_id', p_origen_id, 'tipo', p_tipo), p_usuario, a.email, a.capacidad,
        case when p_tipo = 'abono' then p_monto end);

    select estado into v_estado from public.alerta_deudas where origen_id = p_origen_id;
    if p_tipo = 'abono' and v_estado = 'saldado' then
        perform public._alerta_evento(p_taller_id, v_alerta, 'deuda_saldada',
            jsonb_build_object('origen_id', p_origen_id), p_usuario, a.email, a.capacidad);
    end if;
    return v_estado;
end $$;

-- 5.8 Confirmaciones al operar. Nivel 2 solo lo autoriza un supervisor.
create or replace function public.alerta_confirmar(
    p_taller_id uuid, p_alerta_id bigint, p_usuario uuid, p_tipo text, p_origen text,
    p_coincidencia jsonb, p_resultado text, p_mensaje_id bigint default null, p_reparacion_id integer default null)
returns bigint language plpgsql set search_path = '' as $$
declare
    a    record;
    v    public.alertas_cliente;
    v_id bigint;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'personal');
    select * into v from public.alertas_cliente where id = p_alerta_id and taller_id = p_taller_id;
    if not found or v.estado <> 'activa' then
        raise exception 'Alerta activa no encontrada.' using errcode = 'no_data_found';
    end if;
    if p_tipo in ('confirmacion', 'autorizacion') and p_resultado <> 'atribuida' then
        raise exception 'Primero se verifica la identidad: la alerta no está atribuida.' using errcode = 'check_violation';
    end if;
    if p_tipo = 'confirmacion' and v.nivel = 'autorizacion_supervisor' then
        raise exception 'Este cliente requiere la autorización de un supervisor.' using errcode = 'insufficient_privilege';
    end if;
    if p_tipo = 'autorizacion' and a.capacidad <> 'supervisor' then
        raise exception 'Solo un supervisor puede autorizar.' using errcode = 'insufficient_privilege';
    end if;
    insert into public.alerta_confirmaciones (alerta_id, taller_id, tipo, usuario, usuario_email, capacidad,
                                              origen, coincidencia, resultado_identificacion, mensaje_id, reparacion_id)
    values (p_alerta_id, p_taller_id, p_tipo, p_usuario, a.email, a.capacidad, p_origen,
            coalesce(p_coincidencia, '{}'::jsonb), p_resultado, p_mensaje_id, p_reparacion_id)
    returning id into v_id;
    return v_id;
end $$;

create or replace function public.alerta_enlazar_orden(p_taller_id uuid, p_mensaje_id bigint, p_reparacion_id integer)
returns integer language plpgsql set search_path = '' as $$
declare
    v_n integer;
begin
    update public.alerta_confirmaciones set reparacion_id = p_reparacion_id
     where taller_id = p_taller_id and mensaje_id = p_mensaje_id and reparacion_id is null;
    get diagnostics v_n = row_count;
    return v_n;
end $$;

-- 5.9 Búsqueda en lote. Devuelve una fila por (alerta, dato que coincidió) con lo
--     necesario para resolver la identidad en el backend: si el teléfono está
--     marcado como compartido y las cédulas vigentes de la alerta (para detectar
--     contradicciones). Los últimos 8 dígitos se buscan aparte y salen como 'sufijo8'.
create or replace function public.alertas_buscar(
    p_taller_id uuid,
    p_cedulas text[] default '{}', p_telefonos text[] default '{}', p_placas text[] default '{}',
    p_nombres text[] default '{}', p_sufijos8 text[] default '{}')
returns table (
    alerta_id bigint, nombre_referencia text, nivel text, motivo_general text,
    tipo_coincidencia text, valor_coincidencia text, telefono_compartido boolean,
    cedulas_alerta text[], incidentes integer, ultimo_incidente date, categorias text[],
    saldo_pendiente numeric, saldo_en_disputa numeric, revision_vencida boolean)
language sql stable set search_path = '' as $$
    with coincidencias as (
        select i.alerta_id, i.tipo, i.valor, i.compartido
          from public.alerta_identificadores i
         where i.taller_id = p_taller_id and i.activo
           and (   (i.tipo = 'cedula'   and i.valor = any (coalesce(p_cedulas, '{}')))
                or (i.tipo = 'telefono' and i.valor = any (coalesce(p_telefonos, '{}')))
                or (i.tipo = 'placa'    and i.valor = any (coalesce(p_placas, '{}')))
                or (i.tipo = 'nombre'   and i.valor = any (coalesce(p_nombres, '{}'))))
        union
        select i.alerta_id, 'sufijo8', i.sufijo8, i.compartido
          from public.alerta_identificadores i
         where i.taller_id = p_taller_id and i.activo and i.sufijo8 = any (coalesce(p_sufijos8, '{}'))
           and not (i.valor = any (coalesce(p_telefonos, '{}')))
    )
    select a.id, a.nombre_referencia, a.nivel, a.motivo_general,
           c.tipo, c.valor, (c.tipo in ('telefono', 'sufijo8') and c.compartido),
           coalesce((select array_agg(x.valor) from public.alerta_identificadores x
                      where x.alerta_id = a.id and x.tipo = 'cedula' and x.activo), '{}'),
           (select count(*)::integer from public.alerta_incidentes_vigentes v where v.alerta_id = a.id),
           (select max(v.fecha_incidente) from public.alerta_incidentes_vigentes v where v.alerta_id = a.id),
           coalesce((select array_agg(distinct v.categoria) from public.alerta_incidentes_vigentes v where v.alerta_id = a.id), '{}'),
           coalesce((select sum(d.saldo) from public.alerta_deudas d
                      where d.alerta_id = a.id and d.estado in ('pendiente', 'abonado_parcialmente')), 0),
           coalesce((select sum(d.saldo) from public.alerta_deudas d
                      where d.alerta_id = a.id and d.estado = 'disputado'), 0),
           a.revisar_antes_de < current_date
      from coincidencias c
      join public.alertas_cliente a on a.id = c.alerta_id and a.taller_id = p_taller_id and a.estado = 'activa';
$$;

-- 5.10 Conflictos de teléfono: órdenes del taller con ese teléfono y una cédula
--      válida distinta de las de la alerta. Solo AVISA al supervisor; no cambia nada.
create or replace function public.alerta_telefonos_en_conflicto(p_taller_id uuid, p_alerta_id bigint, p_usuario uuid)
returns table (identificador_id bigint, primera_orden_en timestamptz, ordenes integer)
language plpgsql stable set search_path = '' as $$
begin
    perform public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    return query
    select i.id, min(r.fecha_hora), count(*)::integer
      from public.alerta_identificadores i
      join public.reparaciones r on r.taller_id = p_taller_id and r.telefono = i.valor
     where i.alerta_id = p_alerta_id and i.taller_id = p_taller_id and i.activo and i.tipo = 'telefono'
       and r.fecha_hora >= i.agregado_en
       and public._identificacion_ec_valida(r.cedula)
       and not exists (select 1 from public.alerta_identificadores c
                        where c.alerta_id = i.alerta_id and c.tipo = 'cedula' and c.activo and c.valor = r.cedula)
     group by i.id;
end $$;

-- ------------------------------------------------------------------------------
-- 6. SOLICITUDES DEL TITULAR (supervisor del taller)
-- ------------------------------------------------------------------------------
create or replace function public.alerta_registrar_solicitud(
    p_taller_id uuid, p_usuario uuid, p_tipo text, p_recibida_en date, p_referencia text, p_alerta_id bigint default null)
returns bigint language plpgsql set search_path = '' as $$
declare
    a    record;
    v_id bigint;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    if p_alerta_id is not null then
        perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    end if;
    if p_recibida_en > current_date or p_recibida_en < current_date - 60 then
        raise exception 'La fecha de recepción no es válida.' using errcode = 'check_violation';
    end if;
    insert into public.alerta_solicitudes_titular (taller_id, alerta_id, tipo, recibida_en, referencia,
                                                   registrada_por, registrada_por_email)
    values (p_taller_id, p_alerta_id, p_tipo, p_recibida_en, btrim(p_referencia), p_usuario, a.email)
    returning id into v_id;
    if p_alerta_id is not null then
        perform public._alerta_evento(p_taller_id, p_alerta_id, 'solicitud_registrada',
            jsonb_build_object('solicitud_id', v_id, 'tipo', p_tipo), p_usuario, a.email, a.capacidad);
    end if;
    return v_id;
end $$;

-- Transiciones: recibida -> en_curso -> (atendida | rechazada | aprobada*)
-- *aprobada solo para eliminación u oposición: queda lista para que el superadmin ejecute.
create or replace function public.alerta_actualizar_solicitud(
    p_taller_id uuid, p_solicitud_id bigint, p_usuario uuid, p_estado text,
    p_resolucion text default null, p_alerta_id bigint default null)
returns void language plpgsql set search_path = '' as $$
declare
    a record;
    s public.alerta_solicitudes_titular;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    select * into s from public.alerta_solicitudes_titular
     where id = p_solicitud_id and taller_id = p_taller_id for update;
    if not found then
        raise exception 'Solicitud no encontrada.' using errcode = 'no_data_found';
    end if;
    if not (   (s.estado = 'recibida' and p_estado in ('en_curso', 'atendida', 'rechazada', 'aprobada'))
            or (s.estado = 'en_curso' and p_estado in ('atendida', 'rechazada', 'aprobada'))) then
        raise exception 'No se puede pasar de % a %.', s.estado, p_estado using errcode = 'check_violation';
    end if;
    if p_alerta_id is not null and s.alerta_id is null then
        perform public._alerta_de_taller(p_taller_id, p_alerta_id);
    end if;
    update public.alerta_solicitudes_titular
       set estado = p_estado,
           alerta_id = coalesce(s.alerta_id, p_alerta_id),
           resolucion = coalesce(nullif(btrim(coalesce(p_resolucion, '')), ''), s.resolucion),
           aprobada_por = case when p_estado = 'aprobada' then p_usuario else s.aprobada_por end,
           aprobada_en  = case when p_estado = 'aprobada' then now() else s.aprobada_en end,
           cerrada_por = case when p_estado in ('atendida', 'rechazada') then p_usuario end,
           cerrada_por_email = case when p_estado in ('atendida', 'rechazada') then a.email end,
           cerrada_en = case when p_estado in ('atendida', 'rechazada') then now() end
     where id = p_solicitud_id;
    if coalesce(s.alerta_id, p_alerta_id) is not null then
        perform public._alerta_evento(p_taller_id, coalesce(s.alerta_id, p_alerta_id), 'solicitud_actualizada',
            jsonb_build_object('solicitud_id', s.id, 'tipo', s.tipo, 'estado', p_estado), p_usuario, a.email, a.capacidad);
    end if;
end $$;

-- Datos de las alertas indicadas para responder una solicitud de ACCESO.
-- Excluye datos de otras personas (no hay) y correos del personal.
create or replace function public.alerta_exportar_titular(
    p_taller_id uuid, p_solicitud_id bigint, p_usuario uuid, p_alerta_ids bigint[])
returns jsonb language plpgsql set search_path = '' as $$
declare
    a       record;
    s       public.alerta_solicitudes_titular;
    v_id    bigint;
    v_salida jsonb := '[]'::jsonb;
begin
    a := public._alerta_actor(p_taller_id, p_usuario, 'supervisor');
    select * into s from public.alerta_solicitudes_titular
     where id = p_solicitud_id and taller_id = p_taller_id and tipo = 'acceso' and estado in ('recibida', 'en_curso');
    if not found then
        raise exception 'Solicitud de acceso abierta no encontrada.' using errcode = 'no_data_found';
    end if;
    foreach v_id in array coalesce(p_alerta_ids, '{}') loop
        perform public._alerta_de_taller(p_taller_id, v_id);
        v_salida := v_salida || jsonb_build_object(
            'alerta', (select jsonb_build_object('nombre_referencia', c.nombre_referencia, 'estado', c.estado,
                                                 'motivo_general', c.motivo_general, 'activada_en', c.activada_en,
                                                 'revisar_antes_de', c.revisar_antes_de)
                         from public.alertas_cliente c where c.id = v_id),
            'identificadores', (select coalesce(jsonb_agg(jsonb_build_object('tipo', i.tipo, 'valor', i.valor,
                                                 'vigente', i.activo) order by i.id), '[]'::jsonb)
                                  from public.alerta_identificadores i where i.alerta_id = v_id),
            'incidentes', (select coalesce(jsonb_agg(jsonb_build_object('categoria', v.categoria, 'descripcion', v.descripcion,
                                                 'fecha', v.fecha_incidente, 'monto_acordado', v.monto_acordado,
                                                 'monto_recibido', v.monto_recibido) order by v.fecha_incidente), '[]'::jsonb)
                             from public.alerta_incidentes_vigentes v where v.alerta_id = v_id),
            'deudas', (select coalesce(jsonb_agg(jsonb_build_object('saldo', d.saldo, 'estado', d.estado)), '[]'::jsonb)
                         from public.alerta_deudas d where d.alerta_id = v_id),
            'politica', (select jsonb_build_object('revision_dias', p.dias_revision,
                                                   'eliminacion_meses_tras_desactivar', p.meses_inactiva,
                                                   'validada_legalmente', p.validada_legalmente)
                           from public._alertas_politica_vigente() p));
        perform public._alerta_evento(p_taller_id, v_id, 'acceso_entregado',
            jsonb_build_object('solicitud_id', p_solicitud_id), p_usuario, a.email, a.capacidad);
    end loop;
    return v_salida;
end $$;

-- ------------------------------------------------------------------------------
-- 7. FUNCIONES DE PLATAFORMA (superadmin, validado contra auth.users)
-- ------------------------------------------------------------------------------

-- 7.1 Conteos por taller: solo números, ningún dato de clientes
create or replace function public.alertas_conteos_por_taller(p_admin uuid)
returns table (taller_id uuid, activas integer, inactivas integer, revision_vencida integer, solicitudes_abiertas integer)
language plpgsql stable set search_path = '' as $$
begin
    perform public._exigir_superadmin(p_admin);
    return query
    select t.id,
           (select count(*)::integer from public.alertas_cliente c where c.taller_id = t.id and c.estado = 'activa'),
           (select count(*)::integer from public.alertas_cliente c where c.taller_id = t.id and c.estado = 'inactiva'),
           (select count(*)::integer from public.alertas_cliente c
             where c.taller_id = t.id and c.estado = 'activa' and c.revisar_antes_de < current_date),
           (select count(*)::integer from public.alerta_solicitudes_titular s
             where s.taller_id = t.id and s.estado in ('recibida', 'en_curso', 'aprobada'))
      from public.talleres t;
end $$;

-- 7.2 Nueva versión de la política (nunca se edita la anterior)
create or replace function public.alertas_politica_nueva_version(
    p_admin uuid, p_dias_revision integer, p_dias_gracia integer, p_meses_inactiva integer,
    p_anios_tope integer, p_validada boolean, p_purga_activa boolean, p_nota text)
returns bigint language plpgsql set search_path = '' as $$
declare
    v_email text;
    v_id    bigint;
begin
    v_email := public._exigir_superadmin(p_admin);
    insert into public.alertas_politica (dias_revision, dias_gracia_revision, meses_inactiva, anios_tope_deuda,
                                         validada_legalmente, purga_activa, nota_validacion, creada_por, creada_por_email)
    values (p_dias_revision, p_dias_gracia, p_meses_inactiva, p_anios_tope,
            coalesce(p_validada, false), coalesce(p_purga_activa, false), nullif(btrim(coalesce(p_nota, '')), ''),
            p_admin, v_email)
    returning id into v_id;
    return v_id;
end $$;

-- 7.3 Tarea diaria: desactiva alertas con la revisión vencida + gracia. NO borra.
create or replace function public.alertas_vencer_revision()
returns integer language plpgsql set search_path = '' as $$
declare
    p   public.alertas_politica;
    r   record;
    v_n integer := 0;
begin
    p := public._alertas_politica_vigente();
    for r in select id, taller_id from public.alertas_cliente
              where estado = 'activa' and revisar_antes_de + p.dias_gracia_revision < current_date
              for update loop
        update public.alertas_cliente
           set estado = 'inactiva', desactivada_por_sistema = true, desactivada_en = now(),
               motivo_desactivacion = 'Revisión anual vencida sin atender'
         where id = r.id;
        perform public._alerta_evento(r.taller_id, r.id, 'desactivada_por_sistema',
            jsonb_build_object('motivo', 'revision_vencida'), null, null, 'sistema');
        v_n := v_n + 1;
    end loop;
    return v_n;
end $$;

-- 7.4 Candidatas a eliminación por conservación: SOLO ids, no borra nada.
--     Inactiva desde hace meses_inactiva y (sin saldo pendiente o en disputa,
--     o con su último incidente más antiguo que el tope de años).
create or replace function public.alertas_candidatas_eliminacion(p_admin uuid)
returns table (taller_id uuid, alerta_id bigint, desactivada_en timestamptz)
language plpgsql stable set search_path = '' as $$
declare
    p public.alertas_politica;
begin
    perform public._exigir_superadmin(p_admin);
    p := public._alertas_politica_vigente();
    return query
    select c.taller_id, c.id, c.desactivada_en
      from public.alertas_cliente c
     where c.estado = 'inactiva'
       and c.desactivada_en < now() - make_interval(months => p.meses_inactiva)
       and (   not exists (select 1 from public.alerta_deudas d
                            where d.alerta_id = c.id and d.estado in ('pendiente', 'abonado_parcialmente', 'disputado'))
            or (select max(v.fecha_incidente) from public.alerta_incidentes_vigentes v where v.alerta_id = c.id)
                   < current_date - make_interval(years => p.anios_tope_deuda));
end $$;

-- 7.5 Borrado interno (una alerta y todo lo vinculado) + constancia anónima
create or replace function public._alertas_borrar(
    p_taller_id uuid, p_alerta_id bigint, p_causa text, p_solicitud_id bigint, p_admin uuid)
returns integer language plpgsql set search_path = '' as $$
declare
    v_filas integer;
begin
    select 1 + (select count(*) from public.alerta_identificadores where alerta_id = p_alerta_id)
             + (select count(*) from public.alerta_incidentes where alerta_id = p_alerta_id)
             + (select count(*) from public.alerta_deuda_movimientos where alerta_id = p_alerta_id)
             + (select count(*) from public.alerta_confirmaciones where alerta_id = p_alerta_id)
             + (select count(*) from public.alerta_eventos where alerta_id = p_alerta_id)
      into v_filas;
    perform set_config('app.permitir_borrado_alertas', 'si', true);
    -- primero los hijos que se referencian entre sí (movimientos -> incidentes)
    delete from public.alerta_deuda_movimientos where alerta_id = p_alerta_id and taller_id = p_taller_id;
    delete from public.alerta_incidentes where alerta_id = p_alerta_id and taller_id = p_taller_id and corrige_a is not null;
    delete from public.alertas_cliente where id = p_alerta_id and taller_id = p_taller_id;
    perform set_config('app.permitir_borrado_alertas', '', true);
    insert into public.alertas_eliminadas (taller_id, alerta_id, causa, solicitud_id, filas_borradas, ejecutado_por)
    values (p_taller_id, p_alerta_id, p_causa, p_solicitud_id, v_filas, p_admin);
    return v_filas;
end $$;

-- 7.6 Eliminación por solicitud del titular (derecho legal): requiere una solicitud
--     de eliminación u oposición APROBADA por un supervisor del mismo taller.
--     El superadmin indica solo ids; la función no devuelve contenido.
create or replace function public.alertas_eliminar_por_solicitud(p_admin uuid, p_solicitud_id bigint)
returns integer language plpgsql set search_path = '' as $$
declare
    v_email text;
    s       public.alerta_solicitudes_titular;
    v_filas integer;
begin
    v_email := public._exigir_superadmin(p_admin);
    select * into s from public.alerta_solicitudes_titular where id = p_solicitud_id for update;
    if not found or s.estado <> 'aprobada' or s.tipo not in ('eliminacion', 'oposicion') or s.alerta_id is null then
        raise exception 'La eliminación necesita una solicitud de eliminación u oposición aprobada por un supervisor.'
            using errcode = 'check_violation';
    end if;
    -- Primero se cierra la solicitud (sigue apuntando a la alerta) y luego se borra
    -- la alerta: la base deja su alerta_id vacío. Todo en la misma transacción.
    update public.alerta_solicitudes_titular
       set estado = 'atendida', cerrada_por = p_admin, cerrada_por_email = v_email, cerrada_en = now()
     where id = s.id;
    v_filas := public._alertas_borrar(s.taller_id, s.alerta_id, 'solicitud_titular', s.id, p_admin);
    return v_filas;
end $$;

-- 7.7 Purga por conservación: BLOQUEADA dentro de la base mientras la política
--     vigente no esté validada legalmente y activada. Ni el backend, ni Render,
--     ni un cron pueden saltarse esta comprobación.
create or replace function public.alertas_purgar_por_conservacion(p_admin uuid)
returns integer language plpgsql set search_path = '' as $$
declare
    p       public.alertas_politica;
    r       record;
    v_total integer := 0;
begin
    perform public._exigir_superadmin(p_admin);
    p := public._alertas_politica_vigente();
    if p.id is null or not p.validada_legalmente or not p.purga_activa then
        raise exception 'Purga bloqueada: la política de conservación vigente no está validada legalmente ni activada.'
            using errcode = 'insufficient_privilege';
    end if;
    for r in select * from public.alertas_candidatas_eliminacion(p_admin) loop
        v_total := v_total + public._alertas_borrar(r.taller_id, r.alerta_id, 'conservacion', null, p_admin);
    end loop;
    return v_total;
end $$;

-- ------------------------------------------------------------------------------
-- 8. ROLES DE LAS CUENTAS DE TALLER (superadmin)
-- ------------------------------------------------------------------------------

-- 8.1 Cambio de rol: solo personal / supervisor, nunca toca un superadmin, exige
--     motivo, deja historial y revoca las sesiones (refresh tokens) del usuario.
--     SECURITY DEFINER para poder escribir app_metadata en auth.users.
--     Nota: un access token (JWT) ya emitido no se puede revocar; sigue siendo
--     válido hasta que expira. El backend no depende de él para el rol: lo lee
--     del servidor de Auth (get_user) en cada petición, así que el nuevo rol
--     rige desde la siguiente petición.
create or replace function public.usuario_cambiar_rol(
    p_admin uuid, p_usuario_id uuid, p_taller_id uuid, p_rol_nuevo text, p_motivo text)
returns integer language plpgsql security definer set search_path = '' as $$
declare
    v_email     text;
    u           record;
    v_anterior  text;
    v_sesiones  integer;
begin
    v_email := public._exigir_superadmin(p_admin);
    if p_rol_nuevo is null or p_rol_nuevo not in ('personal', 'supervisor') then
        raise exception 'Rol no permitido: solo personal o supervisor.' using errcode = 'check_violation';
    end if;
    if p_usuario_id = p_admin then
        raise exception 'Una cuenta no puede cambiar su propio rol.' using errcode = 'check_violation';
    end if;
    if char_length(btrim(coalesce(p_motivo, ''))) < 5 then
        raise exception 'Indica el motivo del cambio (al menos 5 caracteres).' using errcode = 'check_violation';
    end if;
    select au.id, au.raw_app_meta_data into u from auth.users au where au.id = p_usuario_id for update;
    if not found then
        raise exception 'Usuario no encontrado.' using errcode = 'no_data_found';
    end if;
    v_anterior := u.raw_app_meta_data ->> 'rol';
    if v_anterior = 'superadmin' then
        raise exception 'El rol superadmin no se modifica desde esta ruta.' using errcode = 'insufficient_privilege';
    end if;
    if coalesce(u.raw_app_meta_data ->> 'taller_id', '') <> p_taller_id::text then
        raise exception 'El usuario no pertenece a ese taller.' using errcode = 'check_violation';
    end if;
    if v_anterior is not distinct from p_rol_nuevo then
        raise exception 'El usuario ya tiene ese rol.' using errcode = 'check_violation';
    end if;

    update auth.users
       set raw_app_meta_data = coalesce(raw_app_meta_data, '{}'::jsonb) || jsonb_build_object('rol', p_rol_nuevo)
     where id = p_usuario_id;
    -- Revoca sus sesiones: los refresh tokens dejan de servir y debe volver a ingresar
    delete from auth.sessions where user_id = p_usuario_id;
    get diagnostics v_sesiones = row_count;

    insert into public.usuarios_roles_historial (usuario_id, taller_id, tipo, rol_anterior, rol_nuevo, motivo,
                                                 cambiado_por, cambiado_por_email, sesiones_revocadas)
    values (p_usuario_id, p_taller_id, 'cambio', coalesce(v_anterior, '(sin rol)'), p_rol_nuevo, btrim(p_motivo),
            p_admin, v_email, v_sesiones);
    return v_sesiones;
end $$;

-- 8.2 Registro de la creación de una cuenta con su rol inicial. Se llama justo
--     después de crearla en Auth y comprueba que el rol guardado sea el declarado.
create or replace function public.usuario_registrar_creacion(
    p_admin uuid, p_usuario_id uuid, p_taller_id uuid, p_motivo text)
returns void language plpgsql security definer set search_path = '' as $$
declare
    v_email text;
    u       record;
begin
    v_email := public._exigir_superadmin(p_admin);
    select au.raw_app_meta_data into u from auth.users au where au.id = p_usuario_id;
    if not found then
        raise exception 'Usuario no encontrado.' using errcode = 'no_data_found';
    end if;
    if coalesce(u.raw_app_meta_data ->> 'taller_id', '') <> p_taller_id::text
       or coalesce(u.raw_app_meta_data ->> 'rol', '') not in ('personal', 'supervisor') then
        raise exception 'La cuenta creada no tiene un rol de taller válido.' using errcode = 'check_violation';
    end if;
    insert into public.usuarios_roles_historial (usuario_id, taller_id, tipo, rol_anterior, rol_nuevo, motivo,
                                                 cambiado_por, cambiado_por_email)
    values (p_usuario_id, p_taller_id, 'creacion', null, u.raw_app_meta_data ->> 'rol',
            coalesce(nullif(btrim(coalesce(p_motivo, '')), ''), 'Creación de la cuenta'), p_admin, v_email);
end $$;

-- ------------------------------------------------------------------------------
-- 9. PERMISOS DE LAS FUNCIONES: solo service_role
-- ------------------------------------------------------------------------------
do $$
declare f record;
begin
    for f in select p.oid::regprocedure as firma
               from pg_proc p join pg_namespace n on n.oid = p.pronamespace
              where n.nspname = 'public'
                and (p.proname like '\_alerta%' or p.proname like 'alerta\_%' or p.proname like 'alertas\_%'
                     or p.proname like '\_alertas%' or p.proname like 'usuario\_%'
                     or p.proname in ('_identificacion_ec_valida', '_capacidad_de_rol', '_es_superadmin', '_exigir_superadmin'))
    loop
        execute format('revoke all on function %s from public, anon, authenticated', f.firma);
        execute format('grant execute on function %s to service_role', f.firma);
    end loop;
end $$;

-- ------------------------------------------------------------------------------
-- 10. DATOS INICIALES
-- ------------------------------------------------------------------------------
-- Política inicial: plazos propuestos, SIN validación legal y con la purga apagada.
insert into public.alertas_politica (dias_revision, dias_gracia_revision, meses_inactiva, anios_tope_deuda,
                                     purga_activa, validada_legalmente)
select 365, 30, 24, 5, false, false
 where not exists (select 1 from public.alertas_politica);

-- Módulo incluido en el plan Pro
insert into public.plan_modulos (plan_codigo, modulo) values ('pro', 'alertas_clientes')
on conflict do nothing;

commit;

-- ==============================================================================
-- REVERSIÓN (solo si se decide quitar la funcionalidad por completo).
-- Borra todos los datos de alertas. El historial de roles también se pierde.
-- ==============================================================================
-- begin;
--   do $$ declare f record; begin
--     for f in select p.oid::regprocedure as firma from pg_proc p join pg_namespace n on n.oid = p.pronamespace
--               where n.nspname = 'public'
--                 and (p.proname like '\_alerta%' or p.proname like 'alerta\_%' or p.proname like 'alertas\_%'
--                      or p.proname like '\_alertas%' or p.proname like 'usuario\_%'
--                      or p.proname in ('_identificacion_ec_valida', '_capacidad_de_rol', '_es_superadmin', '_exigir_superadmin'))
--     loop execute format('drop function if exists %s cascade', f.firma); end loop; end $$;
--   drop view if exists public.alerta_deudas, public.alerta_incidentes_vigentes;
--   drop table if exists public.alerta_eventos, public.alerta_confirmaciones, public.alerta_deuda_movimientos,
--                        public.alerta_solicitudes_titular, public.alerta_incidentes, public.alerta_identificadores,
--                        public.alertas_cliente, public.alertas_eliminadas, public.usuarios_roles_historial,
--                        public.alertas_politica cascade;
--   delete from public.plan_modulos where modulo = 'alertas_clientes';
-- commit;
