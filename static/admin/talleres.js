// ==============================================================================
// admin/talleres.js
// Talleres: lista, alta, edición y ficha 360.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { abrirModal, confirmarAccion, elModal, mostrarAviso, showToast } from './modal.js';
import { cambiarSeccion, reanimar } from './navegacion.js';
import { precioDe } from './pagos.js';
import { cabeceraAdmin, esc, nombrePlan, planesCache } from './planes-datos.js';
import { cargarDashboard, dinero, fechaCorta, fijarUltimoResumen, haceCuanto, iniciales, minigrafico } from './resumen.js';

// ==========================================================================
// TALLERES
//   Lista (con búsqueda y filtros) + ficha 360° del taller elegido.
//   Datos: /admin/talleres (plan, módulos, estado) unidos con /admin/resumen
//   (lo pagado, el uso y la salud) cuando está disponible.
// ==========================================================================
export let talleresCache = [];  // filas de la lista ya unidas
let filtroTalleres = 'todos';
export let tallerAbierto = null;       // id del taller con la ficha abierta
let fichaPendiente = null;      // ficha pedida desde otra sección (se abre al entrar)
const DIAS_POR_VENCER = 7;

const diasHasta = iso => {
    if (!iso) return null;
    const [a, m, d] = String(iso).slice(0, 10).split('-').map(Number);
    const hoy = new Date(); hoy.setHours(0, 0, 0, 0);
    return Math.round((new Date(a, m - 1, d) - hoy) / 86400000);
};

export async function cargarTalleres() {
    const cont = elModal('lista-talleres');
    if (!talleresCache.length) cont.innerHTML = '<p class="res-vacio-chico">Cargando talleres...</p>';
    try {
        const [resT, resR] = await Promise.all([
            fetch('/admin/talleres', { headers: cabeceraAdmin() }),
            fetch('/admin/resumen?meses=6', { headers: cabeceraAdmin() }).catch(() => null)
        ]);
        const data = await resT.json();
        if (!resT.ok) throw new Error(data.detail || `Error ${resT.status}`);
        const resumen = resR && resR.ok ? await resR.json() : null;
        if (resumen) fijarUltimoResumen(resumen);
        const extra = Object.fromEntries((resumen?.talleres || []).map(t => [String(t.id), t]));
        talleresCache = (data.talleres || []).map(t => ({
            ...t,
            periodo: t.periodo || t.periodo_facturacion || t.plan,
            pagado_total: extra[t.id]?.pagado_total ?? null,
            n_pagos: extra[t.id]?.n_pagos ?? 0,
            salud: extra[t.id]?.salud || null,
            uso_semanal: extra[t.id]?.uso_semanal || null,
            ultima_actividad: extra[t.id]?.ultima_actividad || null,
        })).sort((a, b) => String(a.nombre).localeCompare(String(b.nombre), 'es'));
        pintarListaTalleres();
        // En escritorio se abre el primero para no dejar el panel vacío
        const anchoEscritorio = window.matchMedia('(min-width: 960px)').matches;
        if (!tallerAbierto && !fichaPendiente && anchoEscritorio && talleresCache.length) abrirFicha360(talleresCache[0].id, { desdeLista: true, mostrar: false });
        else if (tallerAbierto) marcarTallerActivo();
    } catch (e) {
        cont.innerHTML = `<p class="res-vacio-chico">No se pudo cargar la lista: ${esc(e.message)}</p>`;
    }
}

export function filtrarTalleres(filtro) {
    filtroTalleres = filtro;
    document.querySelectorAll('.tal-filtros button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.filtro === filtro)));
    pintarListaTalleres();
}

function cumpleFiltro(t, filtro) {
    const dias = diasHasta(t.fecha_vencimiento);
    if (filtro === 'activos') return t.estado_pago === 'activo';
    if (filtro === 'suspendidos') return t.estado_pago !== 'activo';
    if (filtro === 'por_vencer') return t.estado_pago === 'activo' && dias !== null && dias <= DIAS_POR_VENCER;
    return true;
}

export function pintarListaTalleres() {
    ['todos', 'activos', 'por_vencer', 'suspendidos'].forEach(f =>
        elModal(`tal-n-${f}`).textContent = talleresCache.filter(t => cumpleFiltro(t, f)).length);
    const q = (elModal('tal-buscar').value || '').trim().toLowerCase();
    const lista = talleresCache.filter(t => cumpleFiltro(t, filtroTalleres) &&
        (!q || `${t.nombre} ${t.email}`.toLowerCase().includes(q)));
    const cont = elModal('lista-talleres');
    if (!lista.length) {
        cont.innerHTML = `<p class="res-vacio-chico">${talleresCache.length ? 'Ningún taller coincide con la búsqueda o el filtro.' : 'Todavía no hay talleres registrados.'}</p>`;
        return;
    }
    cont.innerHTML = lista.map(t => {
        const dias = diasHasta(t.fecha_vencimiento);
        let estado;
        if (t.estado_pago !== 'activo') estado = '<span class="res-salud suspendido"><i></i>Suspendido</span>';
        else if (dias !== null && dias < 0) estado = '<span class="res-salud baja"><i></i>Vencido</span>';
        else if (dias !== null && dias <= DIAS_POR_VENCER) estado = `<span class="res-salud inactivo"><i></i>Vence en ${dias} día${dias === 1 ? '' : 's'}</span>`;
        else if (t.salud === 'bajando') estado = '<span class="res-salud baja"><i></i>Uso bajando</span>';
        else estado = '<span class="res-salud ok"><i></i>Activo</span>';
        return `<button type="button" class="tal-item" role="listitem" data-id="${esc(t.id)}" onclick="abrirFicha360('${esc(t.id)}')">
            <span class="res-av">${esc(iniciales(t.nombre))}</span>
            <span class="tal-item-txt"><b>${esc(t.nombre)}</b>
                <span class="tal-item-meta"><span class="res-plan">${esc(t.plan_nombre || t.plan_codigo || 'Sin plan')}</span><span>${esc(t.periodo || '')}</span><span>Vence ${fechaCorta(t.fecha_vencimiento)}</span></span></span>
            <span class="tal-item-der">${estado}${t.pagado_total !== null ? `<span class="res-tenue">${dinero(t.pagado_total)} pagado</span>` : ''}</span>
        </button>`;
    }).join('');
    marcarTallerActivo();
}

function marcarTallerActivo() {
    document.querySelectorAll('.tal-item').forEach(b => b.classList.toggle('activo', b.dataset.id === String(tallerAbierto)));
}

// --- Registrar un taller nuevo (formulario en modal) ---
export function modalNuevoTaller() {
    const opcionesPlan = planesCache.length
        ? planesCache.map(p => `<option value="${esc(p.codigo)}">${esc(p.nombre)}</option>`).join('')
        : '<option value="">Sin planes (ejecuta el SQL de planes)</option>';
    const html = `
        <div class="adm-rejilla-2">
            <label class="adm-campo-ancho">Nombre del taller<input type="text" id="nuevo_nombre" maxlength="80" placeholder="Ej. Lubricadora El Pana"></label>
            <label>Correo del dueño<input type="email" id="nuevo_email" placeholder="dueno@correo.com" autocomplete="off"></label>
            <label>Contraseña inicial<input type="text" id="nuevo_pass" minlength="6" placeholder="Mínimo 6 caracteres" autocomplete="off">
                <span class="adm-ayuda">Compártela con el dueño; podrá usarla para entrar.</span></label>
            <label>Plan<select id="nuevo_plan_codigo">${opcionesPlan}</select></label>
            <label>Periodo de pago<select id="nuevo_plan">
                <option value="mensual">Mensual</option><option value="trimestral">Trimestral</option><option value="anual">Anual</option></select></label>
            <label class="adm-campo-ancho adm-check"><input type="checkbox" id="nuevo_supervisora">
                <span>Cuenta supervisora
                <span class="adm-ayuda">Sin marcar, la cuenta del dueño se crea como "personal". Supervisora puede gestionar las alertas de clientes y autorizar el nivel 2.</span></span></label>
        </div>`;
    abrirModal('Registrar taller', html, crearTaller, false, 'Crear taller');
    if (planesCache.length) elModal('nuevo_plan_codigo').value = planesCache[planesCache.length - 1].codigo;
}

async function crearTaller() {
    const req = {
        nombre_taller: elModal("nuevo_nombre").value.trim(),
        email_jefe: elModal("nuevo_email").value.trim(),
        password_jefe: elModal("nuevo_pass").value,
        plan: elModal("nuevo_plan").value,               // columna antigua (periodo)
        periodo_facturacion: elModal("nuevo_plan").value,
        cuenta_supervisora: elModal("nuevo_supervisora").checked
    };
    const planCodigo = elModal("nuevo_plan_codigo").value;
    if (planCodigo) req.plan_codigo = planCodigo;   // vacío = migración de planes aún no ejecutada
    if (!req.nombre_taller || !req.email_jefe || !req.password_jefe) { showToast("Completa el nombre, el correo y la contraseña.", "error"); return; }
    if (req.password_jefe.length < 6) { showToast("La contraseña debe tener al menos 6 caracteres.", "error"); return; }

    const btn = elModal('modal-btn-confirmar');
    btn.disabled = true;
    try {
        const res = await fetch("/admin/talleres", { method: "POST", headers: cabeceraAdmin(true), body: JSON.stringify(req) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            const detalle = data.detail ? (typeof data.detail === 'string' ? data.detail : 'Revisa los datos del formulario.') : data.mensaje;
            showToast(detalle || `Error ${res.status}`, "error");
            return;
        }
        // "parcial": el taller se creó pero el usuario del dueño falló
        const extra = data.rol ? ` La cuenta del dueño es ${data.rol === 'supervisor' ? 'supervisora' : 'de personal'}.` : '';
        mostrarAviso((data.mensaje || "Taller registrado.") + extra + (data.aviso ? ` ${data.aviso}` : ''),
                     data.status === 'parcial' || data.aviso ? 'warning' : 'success',
                     data.status === 'parcial' ? 'Taller creado a medias' : 'Taller registrado');
        tallerAbierto = data.taller_id || tallerAbierto;
        await cargarTalleres();
        if (data.taller_id) abrirFicha360(data.taller_id);
        cargarDashboard();
    } catch {
        showToast("Error de conexión al servidor.", "error");
    } finally {
        btn.disabled = false;
    }
}

// --- Agregar una cuenta al taller: "personal" por defecto; supervisor pide confirmación ---
export function modalAgregarUsuario(id) {
    const t = talleresCache.find(x => String(x.id) === String(id));
    const html = `
        <p class="adm-modal-sub">${t ? `Podrá entrar a ${esc(t.nombre)} con este correo.` : 'Podrá entrar al taller con este correo.'}</p>
        <label>Correo del usuario<input type="email" id="modal_user_email" placeholder="usuario@correo.com" autocomplete="off"></label>
        <label>Contraseña<input type="text" id="modal_user_pass" placeholder="Mínimo 6 caracteres" autocomplete="off"></label>
        <label>Rol<select id="modal_user_rol">
            <option value="personal" selected>Personal</option><option value="supervisor">Supervisor</option></select>
            <span class="adm-ayuda">Supervisor gestiona las alertas de clientes y autoriza el nivel 2. El resto del sistema es igual para ambos.</span></label>`;
    const crear = async (email, pass, rol) => {
        try {
            const res = await fetch(`/admin/talleres/${encodeURIComponent(id)}/usuarios`, {
                method: "POST", headers: cabeceraAdmin(true),
                body: JSON.stringify({ email, password: pass, rol })
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) { showToast(typeof data.detail === 'string' ? data.detail : "No se pudo crear el usuario.", "error"); return; }
            mostrarAviso(`${email} ya puede entrar al taller como ${rol === 'supervisor' ? 'supervisor' : 'personal'}.${data.aviso ? ` ${data.aviso}` : ''}`,
                         data.aviso ? "warning" : "success", "Usuario agregado");
        } catch {
            showToast("Error de conexión al servidor.", "error");
        }
    };
    abrirModal("Agregar usuario", html, async () => {
        const email = elModal("modal_user_email").value.trim();
        const pass = elModal("modal_user_pass").value;
        const rol = elModal("modal_user_rol").value;
        if (!email || !pass) { showToast("Completa el correo y la contraseña.", "error"); return; }
        if (pass.length < 6) { showToast("La contraseña debe tener al menos 6 caracteres.", "error"); return; }
        if (rol === 'supervisor') {
            confirmarAccion({ titulo: 'Crear cuenta supervisora',
                mensaje: `${email} podrá gestionar las alertas de clientes de este taller y autorizar ingresos de nivel 2. ¿Continuar?`,
                textoBoton: 'Crear como supervisor', alConfirmar: () => crear(email, pass, rol) });
            return;
        }
        const btn = elModal('modal-btn-confirmar');
        btn.disabled = true;
        try { await crear(email, pass, rol); } finally { btn.disabled = false; }
    }, false, 'Agregar usuario');
}

// --- Suspender / reactivar (siempre con confirmación) ---
export function suspender(id) {
    const t = talleresCache.find(x => String(x.id) === String(id));
    confirmarAccion({
        titulo: `¿Suspender ${t ? t.nombre : 'este taller'}?`,
        mensaje: 'El taller no podrá usar el sistema hasta que lo reactives o registres un pago. Sus datos no se borran.',
        textoBoton: 'Suspender', peligro: true,
        alConfirmar: () => cambiarEstadoTaller(id, 'suspendido', 'Taller suspendido', `${t ? t.nombre : 'El taller'} quedó suspendido.`)
    });
}

export function reactivar(id) {
    const t = talleresCache.find(x => String(x.id) === String(id));
    confirmarAccion({
        titulo: `¿Reactivar ${t ? t.nombre : 'este taller'}?`,
        mensaje: 'Vuelve a tener acceso con su fecha de vencimiento actual. Si te pagó, mejor usa "Registrar pago": reactiva y deja constancia del cobro.',
        textoBoton: 'Reactivar',
        alConfirmar: () => cambiarEstadoTaller(id, 'activo', 'Taller reactivado', `${t ? t.nombre : 'El taller'} vuelve a estar activo.`)
    });
}

async function cambiarEstadoTaller(id, estado, titulo, mensaje) {
    try {
        const res = await fetch(`/admin/talleres/${encodeURIComponent(id)}`, {
            method: "PATCH", headers: cabeceraAdmin(true), body: JSON.stringify({ estado_pago: estado })
        });
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            mostrarAviso(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`, 'error');
            return;
        }
        mostrarAviso(mensaje, estado === 'activo' ? 'success' : 'info', titulo);
        await cargarTalleres();
        if (String(tallerAbierto) === String(id)) abrirFicha360(id, { desdeLista: true, mostrar: elModal('tal-layout').classList.contains('con-detalle') });
        cargarDashboard();
    } catch {
        mostrarAviso("Error de conexión al servidor.", 'error');
    }
}

// --- Ficha 360° ---
// mostrar = false: carga la ficha sin tapar la lista en el celular (al volver a la sección)
export async function abrirFicha360(id, { desdeLista = false, mostrar = true } = {}) {
    if (elModal('sec-talleres').hidden) {
        fichaPendiente = id;
        cambiarSeccion('sec-talleres');   // carga la lista y abre esta ficha
        return;
    }
    tallerAbierto = id;
    marcarTallerActivo();
    if (mostrar) elModal('tal-layout').classList.add('con-detalle');   // en el celular la ficha reemplaza a la lista
    if (!desdeLista && !window.matchMedia('(min-width: 960px)').matches) window.scrollTo(0, 0);
    const cont = elModal('contenido-360');
    cont.innerHTML = '<p class="res-vacio-chico">Cargando la ficha del taller...</p>';
    try {
        const [resF, resP] = await Promise.all([
            fetch(`/admin/talleres/${encodeURIComponent(id)}/ficha-360`, { headers: cabeceraAdmin() }),
            fetch(`/admin/talleres/${encodeURIComponent(id)}/pagos`, { headers: cabeceraAdmin() }).catch(() => null)
        ]);
        if (!resF.ok) throw new Error();
        const data = await resF.json();
        const pagos = resP && resP.ok ? await resP.json() : { pagos: [], total: 0 };
        if (String(tallerAbierto) !== String(id)) return;   // el usuario ya eligió otro
        renderizarFicha360(data, pagos);
        reanimar(cont);
    } catch {
        cont.innerHTML = '<p class="res-vacio-chico">No se pudo cargar la ficha de este taller.</p>';
    }
}

export function cerrarVista360() {
    // En el celular vuelve a la lista; en escritorio la ficha sigue a la derecha
    elModal('tal-layout')?.classList.remove('con-detalle');
}

const NOMBRE_METODO = { efectivo: 'Efectivo', transferencia: 'Transferencia', deposito: 'Depósito', tarjeta: 'Tarjeta', otro: 'Otro' };

function renderizarFicha360(data, pagos) {
    const t = data.taller, u = data.uso, a = data.actividad;
    const fila = talleresCache.find(x => String(x.id) === String(t.id)) || {};
    const activo = t.estado_pago === 'activo';
    const dias = diasHasta(t.fecha_vencimiento);
    let estadoVence = '';
    if (activo && dias !== null) estadoVence = dias < 0 ? `<span class="res-chip rojo">Vencido hace ${-dias} día${dias === -1 ? '' : 's'}</span>`
        : dias <= DIAS_POR_VENCER ? `<span class="res-chip amarillo">${dias === 0 ? 'Vence hoy' : `Faltan ${dias} día${dias === 1 ? '' : 's'}`}</span>` : '';
    const precio = fila.plan_codigo ? precioDe({ plan_codigo: fila.plan_codigo, periodo: t.periodo }, t.periodo || 'mensual') : 0;
    const SALUD = { activo: ['Uso estable', 'ok'], bajando: ['Uso bajando', 'baja'], inactivo: ['Sin uso reciente', 'inactivo'] };
    const [txtSalud, clsSalud] = SALUD[fila.salud] || ['', ''];
    const ultima = a.ultima_actividad && a.ultima_actividad !== 'Sin actividad' ? haceCuanto(a.ultima_actividad) : 'Sin actividad registrada';

    const listaPagos = (pagos.pagos || []).slice(0, 6).map(p => `
        <li><span class="tal-pago-fecha">${fechaCorta(p.fecha_pago)}</span>
            <span class="tal-pago-txt"><b>${esc(NOMBRE_METODO[p.metodo] || p.metodo)}</b><span>${esc(p.periodo)}${p.cubre_hasta ? `, cubre hasta ${fechaCorta(p.cubre_hasta)}` : ''}${p.nota ? `. ${esc(p.nota)}` : ''}</span></span>
            <span class="res-monto">${dinero(p.monto)}</span></li>`).join('');
    const avisoPagos = pagos.falta_migracion
        ? `<p class="res-vacio-chico">El historial aparecerá cuando se ejecute la migración ${esc(pagos.falta_migracion)}.</p>`
        : '<p class="res-vacio-chico">Aún no hay pagos registrados para este taller.</p>';

    elModal("contenido-360").innerHTML = `
    <div class="f360">
        <header class="f360-cab">
            <span class="res-av f360-av">${esc(iniciales(t.nombre))}</span>
            <div class="f360-titulo">
                <h2>${esc(t.nombre)}</h2>
                <span class="res-tenue">${esc(t.email || '')}</span>
                <div class="f360-chips">
                    <span class="res-salud ${activo ? 'ok' : 'suspendido'}"><i></i>${activo ? 'Activo' : 'Suspendido'}</span>
                    <span class="res-plan">Plan ${esc(t.plan_codigo ? nombrePlan(t.plan_codigo) : t.plan)}</span>
                    <span class="res-plan">Pago ${esc(t.periodo || '')}</span>
                    ${txtSalud ? `<span class="res-salud ${clsSalud}"><i></i>${txtSalud}</span>` : ''}
                </div>
            </div>
        </header>

        <div class="f360-acciones">
            <button type="button" class="btn btn-primario" onclick="modalRegistrarPago('${esc(t.id)}')">Registrar pago</button>
            <button type="button" class="btn-chico" onclick="modalModulos('${esc(t.id)}')">Módulos</button>
            <button type="button" class="btn-chico" onclick="modalAgregarUsuario('${esc(t.id)}')">Agregar usuario</button>
            <button type="button" class="btn-chico" onclick="modalUsuariosTaller('${esc(t.id)}')">Usuarios y roles</button>
            ${activo
                ? `<button type="button" class="btn-chico adm-btn-peligro" onclick="suspender('${esc(t.id)}')">Suspender</button>`
                : `<button type="button" class="btn-chico" onclick="reactivar('${esc(t.id)}')">Reactivar</button>`}
            <!-- Preparado para la futura función "Entrar como este taller" -->
            <button type="button" class="btn-chico f360-impersonar" onclick="mostrarAviso('La función Entrar como este taller está en desarrollo.', 'info')">Entrar como este taller</button>
        </div>

        <div class="f360-kpis">
            <div><span>Órdenes</span><b>${u.reparaciones}</b></div>
            <div><span>Vehículos</span><b>${u.vehiculos}</b></div>
            <div><span>Clientes</span><b>${u.clientes}</b></div>
            <div><span>Usos de IA hoy</span><b>${a.ia_hoy}</b></div>
        </div>

        <div class="f360-rejilla">
            <section class="f360-bloque">
                <h3>Suscripción</h3>
                <dl class="f360-datos">
                    <div><dt>Vence</dt><dd>${fechaCorta(t.fecha_vencimiento)} ${estadoVence}</dd></div>
                    <div><dt>Cobro por periodo</dt><dd>${precio ? dinero(precio) : 'Sin precio'}</dd></div>
                    <div><dt>Te ha pagado</dt><dd>${dinero(pagos.total || 0)} <span class="res-tenue">en ${(pagos.pagos || []).length} pago${(pagos.pagos || []).length === 1 ? '' : 's'}</span></dd></div>
                    <div><dt>Cliente desde</dt><dd>${t.created_at && t.created_at !== 'Desconocida' ? fechaCorta(t.created_at) : 'Sin fecha'}</dd></div>
                </dl>
            </section>
            <section class="f360-bloque">
                <h3>Uso</h3>
                <dl class="f360-datos">
                    <div><dt>Última actividad</dt><dd>${esc(ultima)}</dd></div>
                </dl>
                ${fila.uso_semanal ? `<div class="f360-uso">${minigrafico(fila.uso_semanal, clsSalud || 'ok').replace('width="104" height="28"', 'width="100%" height="56" preserveAspectRatio="none"').replace('viewBox="0 0 104 28"', 'viewBox="0 0 104 28"')}
                    <span class="res-tenue">Órdenes por semana, últimas 8 semanas</span></div>` : ''}
            </section>
            <section class="f360-bloque f360-ancho">
                <h3>Historial de pagos</h3>
                ${listaPagos ? `<ul class="tal-pagos">${listaPagos}</ul>` : avisoPagos}
            </section>
            <section class="f360-bloque f360-ancho">
                <h3>Módulos activos <span class="res-tenue">${(t.modulos || []).length}</span></h3>
                <div class="f360-modulos">${(t.modulos || []).map(m => `<span class="res-plan">${esc(m)}</span>`).join('') || '<span class="res-tenue">Solo funciones básicas</span>'}</div>
            </section>
        </div>
        <p class="f360-id res-tenue">ID del taller: ${esc(t.id)}</p>
    </div>`;
}

// Acceso directo desde el Resumen
export function abrirMonitorIA() { cambiarSeccion('sec-monitor'); }

// Ficha pedida desde otra sección: se entrega una sola vez
export function tomarFichaPendiente() {
    const f = fichaPendiente;
    fichaPendiente = null;
    return f;
}
