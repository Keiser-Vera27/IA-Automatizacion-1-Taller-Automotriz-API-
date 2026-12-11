-- ==============================================================================
-- Pruebas de la migración de alertas (sql/2026-12-08_alertas_clientes.sql).
-- Se ejecutan sobre el entorno simulado (00_entorno_supabase_simulado.sql) en un
-- Postgres LOCAL, como service_role (igual que el backend). Todo va dentro de una
-- transacción que se revierte. Cualquier fallo detiene el script con "FALLO <n>".
-- ==============================================================================
\set ON_ERROR_STOP on
begin;

-- Ayudante: ejecuta una sentencia que DEBE fallar con el código indicado
create function pg_temp.debe_fallar(p_sql text, p_codigo text, p_prueba text) returns void
language plpgsql as $$
begin
    execute p_sql;
    raise exception 'FALLO %: debía rechazarse y se aceptó', p_prueba;
exception
    when others then
        if sqlerrm like 'FALLO %' then raise; end if;
        if sqlstate <> p_codigo then
            raise exception 'FALLO %: se esperaba % y llegó % (%)', p_prueba, p_codigo, sqlstate, sqlerrm;
        end if;
end $$;
grant execute on function pg_temp.debe_fallar(text, text, text) to service_role;

-- Ayudantes de LECTURA de auth.* solo para verificar resultados. service_role no
-- tiene acceso al esquema auth (igual que en Supabase): las funciones de la
-- migración lo leen como SECURITY DEFINER, y aquí se hace lo mismo.
create function pg_temp.meta(p uuid) returns jsonb language sql security definer as
    $$ select raw_app_meta_data from auth.users where id = p $$;
create function pg_temp.sesiones(p uuid) returns bigint language sql security definer as
    $$ select count(*) from auth.sessions where user_id = p $$;
create function pg_temp.tokens() returns bigint language sql security definer as
    $$ select count(*) from auth.refresh_tokens $$;
grant execute on function pg_temp.meta(uuid), pg_temp.sesiones(uuid), pg_temp.tokens() to service_role;

-- Ids de prueba (ver el entorno simulado)
create temp table ids as select
    '11111111-1111-1111-1111-111111111111'::uuid ta, '22222222-2222-2222-2222-222222222222'::uuid tb,
    'a0000000-0000-0000-0000-00000000000a'::uuid jefe_a, 'a0000000-0000-0000-0000-00000000000b'::uuid sup_a,
    'a0000000-0000-0000-0000-00000000000c'::uuid pers_a, 'a0000000-0000-0000-0000-00000000000d'::uuid raro_a,
    'b0000000-0000-0000-0000-00000000000a'::uuid jefe_b, 'c0000000-0000-0000-0000-00000000000a'::uuid admin;
grant select on ids to service_role;
create temp table r (k text primary key, v bigint);
grant all on r to service_role;

set local role service_role;

-- ------------------------------------------------------------------------------
-- 1. ROLES Y CAMBIO DE ROL
-- ------------------------------------------------------------------------------
do $$
declare i ids; n integer;
begin
    select * into i from ids;
    -- 1.1 solo superadmin cambia roles
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''supervisor'', ''Prueba de permisos'')',
            i.jefe_a, i.pers_a, i.ta), '42501', '1.1');
    -- 1.2 nunca asignar superadmin, ni jefe
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''superadmin'', ''Intento indebido'')',
            i.admin, i.pers_a, i.ta), '23514', '1.2a');
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''jefe'', ''Intento indebido'')',
            i.admin, i.pers_a, i.ta), '23514', '1.2b');
    -- 1.3 nunca modificar un superadmin ni la propia cuenta
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''personal'', ''Intento indebido'')',
            i.admin, i.admin, i.ta), '23514', '1.3a');
    -- 1.4 taller equivocado y motivo vacío
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''supervisor'', ''Taller equivocado'')',
            i.admin, i.pers_a, i.tb), '23514', '1.4a');
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''supervisor'', '''')',
            i.admin, i.pers_a, i.ta), '23514', '1.4b');
    -- 1.5 cambio válido: actualiza el rol, revoca sus 2 sesiones y deja historial
    n := public.usuario_cambiar_rol(i.admin, i.raro_a, i.ta, 'personal', 'Normalizar rol desconocido');
    if n <> 0 then raise exception 'FALLO 1.5a'; end if;
    n := public.usuario_cambiar_rol(i.admin, i.pers_a, i.ta, 'supervisor', 'Ascenso a supervisor del taller');
    if n <> 2 then raise exception 'FALLO 1.5b: sesiones revocadas %', n; end if;
    if pg_temp.meta(i.pers_a) ->> 'rol' <> 'supervisor' then raise exception 'FALLO 1.5c'; end if;
    if pg_temp.sesiones(i.pers_a) > 0 or pg_temp.tokens() > 0 then
        raise exception 'FALLO 1.5d: quedaron sesiones o refresh tokens'; end if;
    if pg_temp.meta(i.pers_a) ->> 'taller_id' <> i.ta::text then
        raise exception 'FALLO 1.5e: se perdió el taller_id'; end if;
    if not exists (select 1 from public.usuarios_roles_historial
                    where usuario_id = i.pers_a and rol_anterior = 'personal' and rol_nuevo = 'supervisor'
                      and cambiado_por = i.admin and cambiado_por_email = 'admin@plataforma.com' and sesiones_revocadas = 2) then
        raise exception 'FALLO 1.5f: historial incompleto'; end if;
    -- 1.6 mismo rol: rechazado; vuelta a personal para el resto de pruebas
    perform pg_temp.debe_fallar(format('select public.usuario_cambiar_rol(%L, %L, %L, ''supervisor'', ''Repetido'')',
            i.admin, i.pers_a, i.ta), '23514', '1.6');
    perform public.usuario_cambiar_rol(i.admin, i.pers_a, i.ta, 'personal', 'Vuelve a personal');
    -- 1.7 historial inmutable, incluso con la bandera de borrado
    perform pg_temp.debe_fallar('update public.usuarios_roles_historial set motivo = ''cambiado''', '23514', '1.7a');
    perform set_config('app.permitir_borrado_alertas', 'si', true);
    perform pg_temp.debe_fallar('delete from public.usuarios_roles_historial', '23514', '1.7b');
    perform set_config('app.permitir_borrado_alertas', '', true);
    -- 1.8 registro de creación: solo cuentas con rol personal o supervisor
    perform public.usuario_registrar_creacion(i.admin, i.sup_a, i.ta, 'Cuenta supervisora del dueño');
    perform pg_temp.debe_fallar(format('select public.usuario_registrar_creacion(%L, %L, %L, ''x'')',
            i.admin, i.jefe_a, i.ta), '23514', '1.8');
    raise notice 'OK 1 roles';
end $$;

-- ------------------------------------------------------------------------------
-- 2. IDENTIDAD Y CAPACIDADES
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint;
begin
    select * into i from ids;
    -- 2.1 jefe (cuenta existente) actúa como supervisor
    a := public.alerta_crear(i.ta, i.jefe_a, 'Juan Perez', 'Pagó menos de lo acordado', 'confirmacion',
            'Antecedente de pago parcial verificado en la orden 90',
            '[{"tipo":"placa","valor":"GSA1234"},{"tipo":"cedula","valor":"0912345675"},{"tipo":"telefono","valor":"0991234567"},{"tipo":"nombre","valor":"juan perez"}]',
            '{"categoria":"incumplimiento_pago","descripcion":"Se acordaron 80 por amortiguadores y pagó 50.","fecha_incidente":"2026-11-20","monto_acordado":80,"monto_recibido":50,"reparacion_id":90}');
    insert into r values ('a', a);
    -- 2.2 el correo registrado sale de auth.users, no de un parámetro
    if (select activada_por_email from public.alertas_cliente where id = a) <> 'jefe.a@taller.com' then raise exception 'FALLO 2.2'; end if;
    -- 2.3 personal y rol desconocido no crean; otro taller tampoco; el superadmin no opera
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'X Y', 'Motivo', 'confirmacion', 'Justificación suficiente', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, i.pers_a), '42501', '2.3a');
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'X Y', 'Motivo', 'confirmacion', 'Justificación suficiente', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, i.raro_a), '42501', '2.3b');
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'X Y', 'Motivo', 'confirmacion', 'Justificación suficiente', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, i.jefe_b), '42501', '2.3c');
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'X Y', 'Motivo', 'confirmacion', 'Justificación suficiente', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, i.admin), '42501', '2.3d');
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'X Y', 'Motivo', 'confirmacion', 'Justificación suficiente', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, gen_random_uuid()), '42501', '2.3e');
    -- 2.4 personal tampoco registra incidentes, retira datos ni marca teléfonos
    perform pg_temp.debe_fallar(format($q$select public.alerta_registrar_incidente(%L, %s, %L, '{"categoria":"otro","descripcion":"Intento de personal","fecha_incidente":"2026-11-01"}')$q$,
            i.ta, a, i.pers_a), '42501', '2.4a');
    raise notice 'OK 2 identidad y capacidades';
end $$;

-- ------------------------------------------------------------------------------
-- 3. NIVELES
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint;
begin
    select * into i from ids; select v into a from r where k = 'a';
    -- 3.1 justificación obligatoria al crear y al cambiar de nivel
    perform pg_temp.debe_fallar(format($q$select public.alerta_crear(%L, %L, 'Ana Ruiz', 'Motivo', 'confirmacion', 'corta', '[{"tipo":"placa","valor":"AAA111"}]', null)$q$,
            i.ta, i.sup_a), '23514', '3.1a');
    perform pg_temp.debe_fallar(format('select public.alerta_actualizar(%L, %s, %L, ''autorizacion_supervisor'', null, null)',
            i.ta, a, i.sup_a), '23514', '3.1b');
    -- 3.2 nivel 1: el personal confirma una alerta atribuida
    perform public.alerta_confirmar(i.ta, a, i.pers_a, 'confirmacion', 'ingreso_geor', '{"cedula":"0912345675"}', 'atribuida', 501);
    -- 3.3 sin atribución no se confirma; la verificación de identidad sí la hace el personal
    perform pg_temp.debe_fallar(format('select public.alerta_confirmar(%L, %s, %L, ''confirmacion'', ''ingreso_geor'', ''{}'', ''posible'')',
            i.ta, a, i.pers_a), '23514', '3.3a');
    perform public.alerta_confirmar(i.ta, a, i.pers_a, 'identidad_descartada', 'ingreso_geor', '{"nombre":"juan perez"}', 'posible', 502);
    -- 3.4 nivel 2: el personal no puede; el supervisor autoriza
    perform public.alerta_actualizar(i.ta, a, i.sup_a, 'autorizacion_supervisor', 'Reincidencia confirmada por el supervisor', null);
    perform pg_temp.debe_fallar(format('select public.alerta_confirmar(%L, %s, %L, ''confirmacion'', ''ingreso_geor'', ''{}'', ''atribuida'')',
            i.ta, a, i.pers_a), '42501', '3.4a');
    perform pg_temp.debe_fallar(format('select public.alerta_confirmar(%L, %s, %L, ''autorizacion'', ''ingreso_geor'', ''{}'', ''atribuida'')',
            i.ta, a, i.pers_a), '42501', '3.4b');
    perform public.alerta_confirmar(i.ta, a, i.sup_a, 'autorizacion', 'ingreso_geor', '{}', 'atribuida', 503);
    -- Desde la ficha solo se verifica la identidad: confirmar o autorizar ahí se rechaza
    perform public.alerta_confirmar(i.ta, a, i.pers_a, 'identidad_confirmada', 'ficha', '{"nombre":"juan perez"}', 'posible');
    perform pg_temp.debe_fallar(format('select public.alerta_confirmar(%L, %s, %L, ''autorizacion'', ''ficha'', ''{}'', ''atribuida'')',
        i.ta, a, i.sup_a), '23514', '3.4c');
    if not exists (select 1 from public.alerta_eventos where alerta_id = a and tipo = 'nivel_cambiado'
                    and detalle ->> 'justificacion' = 'Reincidencia confirmada por el supervisor') then
        raise exception 'FALLO 3.5: el cambio de nivel no quedó en la bitácora'; end if;
    -- 3.6 una confirmación no se edita; solo se enlaza su orden una vez
    if public.alerta_enlazar_orden(i.ta, 503, 90) <> 1 then raise exception 'FALLO 3.6a'; end if;
    perform pg_temp.debe_fallar(format('update public.alerta_confirmaciones set usuario = %L where mensaje_id = 503', i.jefe_a), '23514', '3.6b');
    perform pg_temp.debe_fallar('update public.alerta_confirmaciones set reparacion_id = 91 where mensaje_id = 503', '23514', '3.6c');
    raise notice 'OK 3 niveles';
end $$;

-- ------------------------------------------------------------------------------
-- 4. IDENTIFICACIÓN Y TELÉFONOS
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint; a2 bigint; t bigint; fila record; n integer;
begin
    select * into i from ids; select v into a from r where k = 'a';
    -- 4.1 cédula inválida, teléfono inválido y "sin cédula" se rechazan
    perform pg_temp.debe_fallar(format($q$select public.alerta_agregar_identificadores(%L, %s, %L, '[{"tipo":"cedula","valor":"0912345678"}]')$q$, i.ta, a, i.sup_a), '23514', '4.1a');
    perform pg_temp.debe_fallar(format($q$select public.alerta_agregar_identificadores(%L, %s, %L, '[{"tipo":"cedula","valor":"0000000000"}]')$q$, i.ta, a, i.sup_a), '23514', '4.1b');
    perform pg_temp.debe_fallar(format($q$select public.alerta_agregar_identificadores(%L, %s, %L, '[{"tipo":"telefono","valor":"12345"}]')$q$, i.ta, a, i.sup_a), '23514', '4.1c');
    -- RUC de persona natural válido
    perform public.alerta_agregar_identificadores(i.ta, a, i.sup_a, '[{"tipo":"cedula","valor":"0912345675001"}]');
    -- 4.2 una cédula vigente pertenece a una sola alerta del taller; en otro taller sí puede existir
    a2 := public.alerta_crear(i.ta, i.sup_a, 'Maria Lopez', 'Disputa por el precio', 'confirmacion', 'Discusión registrada en la orden 91',
            '[{"tipo":"placa","valor":"PBX0456"}]', null);
    insert into r values ('a2', a2);
    perform pg_temp.debe_fallar(format($q$select public.alerta_agregar_identificadores(%L, %s, %L, '[{"tipo":"cedula","valor":"0912345675"}]')$q$, i.ta, a2, i.sup_a), '23505', '4.2a');
    perform public.alerta_crear(i.tb, i.jefe_b, 'Juan Perez', 'Otro taller', 'confirmacion', 'Antecedente propio del taller B',
            '[{"tipo":"cedula","valor":"0912345675"}]', null);
    -- 4.3 búsqueda: la fila trae las cédulas de la alerta para detectar contradicciones
    select * into fila from public.alertas_buscar(i.ta, p_telefonos => '{0991234567}');
    if fila.alerta_id <> a or fila.telefono_compartido or not ('0912345675' = any (fila.cedulas_alerta)) then raise exception 'FALLO 4.3'; end if;
    -- 4.4 últimos 8 dígitos: coincidencia auxiliar separada
    select * into fila from public.alertas_buscar(i.ta, p_sufijos8 => '{91234567}');
    if fila.tipo_coincidencia <> 'sufijo8' then raise exception 'FALLO 4.4'; end if;
    -- 4.5 marcar compartido exige motivo; luego la búsqueda lo informa
    select id into t from public.alerta_identificadores where alerta_id = a and tipo = 'telefono';
    perform pg_temp.debe_fallar(format('select public.alerta_marcar_telefono_compartido(%L, %s, %L, true, '''')', i.ta, t, i.sup_a), '23514', '4.5a');
    perform pg_temp.debe_fallar(format('select public.alerta_marcar_telefono_compartido(%L, %s, %L, true, ''Lo usa la familia'')', i.ta, t, i.pers_a), '42501', '4.5b');
    perform public.alerta_marcar_telefono_compartido(i.ta, t, i.sup_a, true, 'Lo usa toda la familia');
    select * into fila from public.alertas_buscar(i.ta, p_telefonos => '{0991234567}');
    if not fila.telefono_compartido then raise exception 'FALLO 4.5c'; end if;
    perform public.alerta_marcar_telefono_compartido(i.ta, t, i.sup_a, false, 'Confirmado que es solo suyo');
    -- 4.6 conflicto: orden nueva con ese teléfono y otra cédula -> aviso, sin cambios
    insert into public.reparaciones (taller_id, vehiculo, cliente, cedula, telefono, fecha_hora)
    values (i.ta, 'NEW0001', 'Pedro Gomez', '1710034065', '0991234567', now() + interval '1 second');
    select count(*) into n from public.alerta_telefonos_en_conflicto(i.ta, a, i.sup_a);
    if n <> 1 then raise exception 'FALLO 4.6a: conflictos %', n; end if;
    if not (select activo and not compartido from public.alerta_identificadores where id = t) then raise exception 'FALLO 4.6b'; end if;
    -- 4.7 retirar exige causa válida y motivo; el valor nunca se edita
    perform pg_temp.debe_fallar(format('select public.alerta_retirar_identificador(%L, %s, %L, ''vendido'', ''Causa inventada'')', i.ta, t, i.sup_a), '23514', '4.7a');
    perform pg_temp.debe_fallar(format('update public.alerta_identificadores set valor = ''0999999999'' where id = %s', t), '23514', '4.7b');
    perform public.alerta_retirar_identificador(i.ta, t, i.sup_a, 'cambio_propietario', 'El número pasó a otra persona');
    if exists (select 1 from public.alertas_buscar(i.ta, p_telefonos => '{0991234567}')) then raise exception 'FALLO 4.7c'; end if;
    -- 4.8 no se puede dejar una alerta sin identificadores
    select id into t from public.alerta_identificadores where alerta_id = a2 and activo;
    perform pg_temp.debe_fallar(format('select public.alerta_retirar_identificador(%L, %s, %L, ''dato_erroneo'', ''Se registró mal'')', i.ta, t, i.sup_a), '23514', '4.8');
    raise notice 'OK 4 identificación y teléfonos';
end $$;

-- ------------------------------------------------------------------------------
-- 5. INMUTABILIDAD, CORRECCIONES Y DEUDAS
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint; inc bigint; inc2 bigint; est text; d record;
begin
    select * into i from ids; select v into a from r where k = 'a';
    select id into inc from public.alerta_incidentes where alerta_id = a;
    -- 5.1 inmutables
    perform pg_temp.debe_fallar(format('update public.alerta_incidentes set descripcion = ''cambiado en silencio'' where id = %s', inc), '23514', '5.1a');
    perform pg_temp.debe_fallar(format('delete from public.alerta_incidentes where id = %s', inc), '23514', '5.1b');
    perform pg_temp.debe_fallar(format('delete from public.alertas_cliente where id = %s', a), '23514', '5.1c');
    perform pg_temp.debe_fallar('update public.alerta_eventos set capacidad = ''supervisor''', '23514', '5.1d');
    perform pg_temp.debe_fallar('update public.alertas_politica set dias_revision = 400', '23514', '5.1e');
    -- 5.2 montos incoherentes
    perform pg_temp.debe_fallar(format($q$select public.alerta_registrar_incidente(%L, %s, %L, '{"categoria":"otro","descripcion":"Montos al revés de prueba","fecha_incidente":"2026-11-01","monto_acordado":10,"monto_recibido":20}')$q$, i.ta, a, i.sup_a), '23514', '5.2');
    -- 5.3 estados: 80 acordado, 50 recibido -> abonado parcialmente, saldo 30
    select * into d from public.alerta_deudas where origen_id = inc;
    if d.estado <> 'abonado_parcialmente' or d.saldo <> 30 then raise exception 'FALLO 5.3: % %', d.estado, d.saldo; end if;
    inc2 := public.alerta_registrar_incidente(i.ta, a, i.sup_a,
        '{"categoria":"incumplimiento_acuerdo","descripcion":"No volvió a pagar la segunda cuota acordada.","fecha_incidente":"2026-12-01","monto_acordado":40}');
    if (select estado from public.alerta_deudas where origen_id = inc2) <> 'pendiente' then raise exception 'FALLO 5.3b'; end if;
    -- 5.4 abono mayor al saldo: rechazado; personal no registra movimientos
    perform pg_temp.debe_fallar(format('select public.alerta_movimiento_deuda(%L, %s, %L, ''abono'', 31, null)', i.ta, inc, i.sup_a), '23514', '5.4a');
    perform pg_temp.debe_fallar(format('select public.alerta_movimiento_deuda(%L, %s, %L, ''abono'', 10, null)', i.ta, inc, i.pers_a), '42501', '5.4b');
    -- 5.5 disputa, fin de disputa
    est := public.alerta_movimiento_deuda(i.ta, inc, i.sup_a, 'disputa', null, 'El cliente objeta el monto');
    if est <> 'disputado' then raise exception 'FALLO 5.5a'; end if;
    est := public.alerta_movimiento_deuda(i.ta, inc, i.sup_a, 'fin_disputa', null, 'Acuerdo alcanzado');
    if est <> 'abonado_parcialmente' then raise exception 'FALLO 5.5b'; end if;
    -- 5.6 abono que salda: evento deuda_saldada; el incidente original intacto
    est := public.alerta_movimiento_deuda(i.ta, inc, i.sup_a, 'abono', 30, 'Pagó en efectivo');
    if est <> 'saldado' or not exists (select 1 from public.alerta_eventos where alerta_id = a and tipo = 'deuda_saldada') then
        raise exception 'FALLO 5.6a'; end if;
    if (select monto_recibido from public.alerta_incidentes where id = inc) <> 50 then raise exception 'FALLO 5.6b'; end if;
    -- 5.7 condonación y reapertura
    est := public.alerta_movimiento_deuda(i.ta, inc2, i.sup_a, 'condonacion', null, 'Decisión del supervisor');
    if est <> 'condonado' then raise exception 'FALLO 5.7a'; end if;
    perform pg_temp.debe_fallar(format('select public.alerta_movimiento_deuda(%L, %s, %L, ''abono'', 5, null)', i.ta, inc2, i.sup_a), '23514', '5.7b');
    est := public.alerta_movimiento_deuda(i.ta, inc2, i.sup_a, 'reapertura', null, 'Se retoma el cobro');
    if est <> 'pendiente' then raise exception 'FALLO 5.7c'; end if;
    -- 5.8 corrección de montos conserva los abonos (acordado 80 -> 90: saldo 90-50-30 = 10)
    perform public.alerta_corregir_incidente(i.ta, inc, i.sup_a, '{"monto_acordado":90}', 'El acordado real era 90');
    select * into d from public.alerta_deudas where origen_id = inc;
    if d.saldo <> 10 or d.estado <> 'abonado_parcialmente' or d.incidente_id = inc then raise exception 'FALLO 5.8: % %', d.saldo, d.estado; end if;
    -- 5.9 solo se corrige la versión vigente; anular la saca de las deudas
    perform pg_temp.debe_fallar(format('select public.alerta_corregir_incidente(%L, %s, %L, ''{}'', ''Otra vez la original'')', i.ta, inc, i.sup_a), '23514', '5.9a');
    perform public.alerta_corregir_incidente(i.ta, inc2, i.sup_a, '{}', 'Registrado en el cliente equivocado', true);
    if exists (select 1 from public.alerta_deudas where origen_id = inc2) then raise exception 'FALLO 5.9b'; end if;
    -- 5.10 fecha futura rechazada
    perform pg_temp.debe_fallar(format($q$select public.alerta_registrar_incidente(%L, %s, %L, '{"categoria":"otro","descripcion":"Fecha en el futuro","fecha_incidente":"2099-01-01"}')$q$, i.ta, a, i.sup_a), '23514', '5.10');
    raise notice 'OK 5 inmutabilidad, correcciones y deudas';
end $$;

-- ------------------------------------------------------------------------------
-- 6. AISLAMIENTO ENTRE TALLERES
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint; n integer;
begin
    select * into i from ids; select v into a from r where k = 'a';
    -- 6.1 la búsqueda del taller B no ve las alertas de A (la cédula de B es otra alerta)
    select count(*) into n from public.alertas_buscar(i.tb, p_placas => '{GSA1234}');
    if n <> 0 then raise exception 'FALLO 6.1'; end if;
    -- 6.2 un usuario de B no opera alertas de A, ni con el taller de A ni con el suyo
    perform pg_temp.debe_fallar(format('select public.alerta_revisar(%L, %s, %L, ''Revisión ajena'')', i.ta, a, i.jefe_b), '42501', '6.2a');
    perform pg_temp.debe_fallar(format('select public.alerta_revisar(%L, %s, %L, ''Revisión ajena'')', i.tb, a, i.jefe_b), 'P0002', '6.2b');
    -- 6.3 una orden de otro taller no se enlaza
    perform pg_temp.debe_fallar(format($q$select public.alerta_registrar_incidente(%L, %s, %L, '{"categoria":"otro","descripcion":"Orden de otro taller","fecha_incidente":"2026-11-01","reparacion_id":95}')$q$, i.ta, a, i.sup_a), '23503', '6.3');
    -- 6.4 los conteos del superadmin solo traen números; otros no pueden pedirlos
    perform pg_temp.debe_fallar(format('select * from public.alertas_conteos_por_taller(%L)', i.sup_a), '42501', '6.4a');
    if (select activas from public.alertas_conteos_por_taller(i.admin) where taller_id = i.ta) <> 2 then raise exception 'FALLO 6.4b'; end if;
    raise notice 'OK 6 aislamiento';
end $$;

-- ------------------------------------------------------------------------------
-- 7. SOLICITUDES DEL TITULAR
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint; a2 bigint; s bigint; s2 bigint; j jsonb; n integer;
begin
    select * into i from ids; select v into a from r where k = 'a'; select v into a2 from r where k = 'a2';
    perform pg_temp.debe_fallar(format('select public.alerta_registrar_solicitud(%L, %L, ''acceso'', current_date, ''Presencial en mostrador'')', i.ta, i.pers_a), '42501', '7.1a');
    perform pg_temp.debe_fallar(format('select public.alerta_registrar_solicitud(%L, %L, ''acceso'', current_date, ''Cliente con cedula 0912345675'')', i.ta, i.sup_a), '23514', '7.1b');
    s := public.alerta_registrar_solicitud(i.ta, i.sup_a, 'acceso', current_date, 'Presencial en mostrador', a);
    if (select vence_en from public.alerta_solicitudes_titular where id = s) <> current_date + 15 then raise exception 'FALLO 7.2'; end if;
    -- 7.3 reporte de acceso: datos de la alerta, sin correos del personal
    j := public.alerta_exportar_titular(i.ta, s, i.sup_a, array[a]);
    if jsonb_array_length(j) <> 1 or j::text like '%@taller.com%' then raise exception 'FALLO 7.3'; end if;
    perform pg_temp.debe_fallar(format('select public.alerta_actualizar_solicitud(%L, %s, %L, ''atendida'', null)', i.ta, s, i.sup_a), '23514', '7.4a');
    perform public.alerta_actualizar_solicitud(i.ta, s, i.sup_a, 'atendida', 'Se entregó el reporte de acceso en persona');
    perform pg_temp.debe_fallar(format('select public.alerta_actualizar_solicitud(%L, %s, %L, ''en_curso'', null)', i.ta, s, i.sup_a), '23514', '7.4b');
    -- 7.5 eliminación: sin aprobación el superadmin no puede ejecutar; aprobada sí
    s2 := public.alerta_registrar_solicitud(i.ta, i.sup_a, 'eliminacion', current_date, 'Correo recibido por el taller', a2);
    perform pg_temp.debe_fallar(format('select public.alertas_eliminar_por_solicitud(%L, %s)', i.admin, s2), '23514', '7.5a');
    perform pg_temp.debe_fallar(format('select public.alerta_actualizar_solicitud(%L, %s, %L, ''aprobada'', null)', i.ta, s2, i.sup_a), '23514', '7.5b');
    perform public.alerta_actualizar_solicitud(i.ta, s2, i.sup_a, 'aprobada', 'Procede: no hay deuda ni reclamo pendiente');
    perform pg_temp.debe_fallar(format('select public.alertas_eliminar_por_solicitud(%L, %s)', i.sup_a, s2), '42501', '7.5c');
    n := public.alertas_eliminar_por_solicitud(i.admin, s2);
    if n < 3 or exists (select 1 from public.alertas_cliente where id = a2)
       or exists (select 1 from public.alerta_eventos where alerta_id = a2)
       or exists (select 1 from public.alerta_identificadores where alerta_id = a2) then raise exception 'FALLO 7.5d'; end if;
    if not exists (select 1 from public.alertas_eliminadas where alerta_id = a2 and causa = 'solicitud_titular' and solicitud_id = s2) then
        raise exception 'FALLO 7.5e'; end if;
    if (select estado || coalesce(alerta_id::text, '-') from public.alerta_solicitudes_titular where id = s2) <> 'atendida-' then
        raise exception 'FALLO 7.5f'; end if;
    raise notice 'OK 7 solicitudes del titular';
end $$;

-- ------------------------------------------------------------------------------
-- 8. CONSERVACIÓN: revisión anual y purga bloqueada en la base
-- ------------------------------------------------------------------------------
do $$
declare i ids; a bigint; n integer;
begin
    select * into i from ids; select v into a from r where k = 'a';
    -- 8.1 la política inicial existe y tiene la purga apagada
    if (select count(*) from public.alertas_politica) <> 1 or (select purga_activa or validada_legalmente from public.alertas_politica) then
        raise exception 'FALLO 8.1'; end if;
    -- 8.2 la revisión fija la próxima fecha según la política
    if public.alerta_revisar(i.ta, a, i.sup_a, 'Sigue vigente: no ha saldado') <> current_date + 365 then raise exception 'FALLO 8.2'; end if;
    -- 8.3 vencida + 30 días de gracia -> el sistema la desactiva (no la borra)
    update public.alertas_cliente set revisar_antes_de = current_date - 31 where id = a;
    if public.alertas_vencer_revision() <> 1 then raise exception 'FALLO 8.3a'; end if;
    if (select estado || desactivada_por_sistema::text from public.alertas_cliente where id = a) <> 'inactivatrue'
       or not exists (select 1 from public.alerta_eventos where alerta_id = a and tipo = 'desactivada_por_sistema' and capacidad = 'sistema') then
        raise exception 'FALLO 8.3b'; end if;
    -- 8.4 candidata tras 24 meses inactiva (fecha simulada); la purga sigue BLOQUEADA
    update public.alertas_cliente set desactivada_en = now() - interval '25 months' where id = a;
    -- con saldo pendiente (10) NO es candidata, aunque lleve 25 meses inactiva
    select count(*) into n from public.alertas_candidatas_eliminacion(i.admin);
    if n <> 0 then raise exception 'FALLO 8.4a: con deuda no debía ser candidata (%)', n; end if;
    -- saldada la deuda, sí lo es
    perform public.alerta_movimiento_deuda(i.ta, (select origen_id from public.alerta_deudas where alerta_id = a), i.sup_a, 'abono', 10, 'Saldo final');
    select count(*) into n from public.alertas_candidatas_eliminacion(i.admin);
    if n <> 1 then raise exception 'FALLO 8.4a2: candidatas %', n; end if;
    perform pg_temp.debe_fallar(format('select public.alertas_purgar_por_conservacion(%L)', i.admin), '42501', '8.4b');
    -- 8.5 no se puede activar la purga sin validación legal documentada
    perform pg_temp.debe_fallar(format('select public.alertas_politica_nueva_version(%L, 365, 30, 24, 5, false, true, null)', i.admin), '23514', '8.5a');
    perform pg_temp.debe_fallar(format('select public.alertas_politica_nueva_version(%L, 365, 30, 24, 5, true, true, ''Validado'')', i.sup_a), '42501', '8.5b');
    -- 8.6 versión validada pero con la purga apagada: sigue bloqueada
    perform public.alertas_politica_nueva_version(i.admin, 365, 30, 24, 5, true, false, 'Validación del abogado X, oficio 123 del 2027');
    perform pg_temp.debe_fallar(format('select public.alertas_purgar_por_conservacion(%L)', i.admin), '42501', '8.6');
    -- 8.7 validada y activada: purga la candidata y deja la constancia
    perform public.alertas_politica_nueva_version(i.admin, 365, 30, 24, 5, true, true, 'Validación del abogado X, oficio 123 del 2027');
    n := public.alertas_purgar_por_conservacion(i.admin);
    if n < 1 or exists (select 1 from public.alertas_cliente where id = a)
       or not exists (select 1 from public.alertas_eliminadas where alerta_id = a and causa = 'conservacion') then
        raise exception 'FALLO 8.7'; end if;
    -- 8.8 la solicitud de acceso atendida se conserva (alerta_id queda vacío)
    if exists (select 1 from public.alerta_solicitudes_titular where alerta_id = a) then raise exception 'FALLO 8.8'; end if;
    raise notice 'OK 8 conservación';
end $$;

reset role;

-- ------------------------------------------------------------------------------
-- 9. PERMISOS DEL NAVEGADOR: anon y authenticated no leen ni ejecutan nada
-- ------------------------------------------------------------------------------
do $$
declare t text; f record;
begin
    foreach t in array array['alertas_politica', 'alertas_cliente', 'alerta_identificadores', 'alerta_incidentes',
                             'alerta_deuda_movimientos', 'alerta_confirmaciones', 'alerta_eventos',
                             'alerta_solicitudes_titular', 'alertas_eliminadas', 'usuarios_roles_historial',
                             'alerta_incidentes_vigentes', 'alerta_deudas'] loop
        if has_table_privilege('anon', 'public.' || t, 'select') or has_table_privilege('authenticated', 'public.' || t, 'select')
           or has_table_privilege('authenticated', 'public.' || t, 'insert') then
            raise exception 'FALLO 9.1: % expuesta', t; end if;
    end loop;
    for f in select p.oid::regprocedure as firma from pg_proc p join pg_namespace n on n.oid = p.pronamespace
              where n.nspname = 'public' and (p.proname like '%alerta%' or p.proname like 'usuario\_%') loop
        if has_function_privilege('anon', f.firma, 'execute') or has_function_privilege('authenticated', f.firma, 'execute') then
            raise exception 'FALLO 9.2: % ejecutable desde el navegador', f.firma; end if;
    end loop;
    if (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
         where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity
           and c.relname in ('alertas_politica', 'alertas_cliente', 'alerta_identificadores', 'alerta_incidentes',
                             'alerta_deuda_movimientos', 'alerta_confirmaciones', 'alerta_eventos',
                             'alerta_solicitudes_titular', 'alertas_eliminadas', 'usuarios_roles_historial')) > 0 then
        raise exception 'FALLO 9.3: tabla sin RLS'; end if;
    raise notice 'OK 9 permisos del navegador';
end $$;

select 'TODAS LAS PRUEBAS SQL PASARON' as resultado;
rollback;
