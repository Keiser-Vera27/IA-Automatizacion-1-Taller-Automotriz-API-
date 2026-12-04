// ==============================================================================
// admin/pagos.js
// Registrar pagos de la suscripción de un taller.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { abrirModal, elModal, mostrarAviso, showToast } from './modal.js';
import { cabeceraAdmin, esc, planesCache } from './planes-datos.js';
import { cargarResumen, dinero, fechaCorta, hoyISO, ultimoResumen } from './resumen.js';
import { cargarTalleres } from './talleres.js';

// ==========================================================================
// REGISTRAR PAGO
//   Guarda el cobro y renueva al taller hasta la fecha que cubre el pago.
//   Reemplaza al antiguo "Renovar pago", que solo cambiaba la fecha.
// ==========================================================================
const METODOS_PAGO = [['transferencia', 'Transferencia'], ['efectivo', 'Efectivo'], ['deposito', 'Depósito'], ['tarjeta', 'Tarjeta'], ['otro', 'Otro']];
const MESES_PERIODO = { mensual: 1, trimestral: 3, anual: 12 };
let talleresParaPago = [];

// Misma regla que el servidor: desde el vencimiento vigente (o desde hoy) + meses del periodo
function calcularCubreHasta(venceISO, periodo) {
    const hoy = hoyISO();
    const base = venceISO && venceISO > hoy ? venceISO : hoy;
    const [a, m, d] = base.split('-').map(Number);
    const total = m - 1 + MESES_PERIODO[periodo];
    const anio = a + Math.floor(total / 12), mes = total % 12;
    const ultimo = new Date(anio, mes + 1, 0).getDate();
    return `${anio}-${String(mes + 1).padStart(2, '0')}-${String(Math.min(d, ultimo)).padStart(2, '0')}`;
}

// Datos de cada taller para el formulario (del Resumen si ya cargó; si no, del listado)
async function obtenerTalleresParaPago() {
    if (ultimoResumen?.talleres?.length) return ultimoResumen.talleres;
    const res = await fetch('/admin/talleres', { headers: cabeceraAdmin() });
    const data = await res.json();
    return (data.talleres || []).map(t => {
        const periodo = t.periodo || t.plan || 'mensual';
        const plan = planesCache.find(p => p.codigo === t.plan_codigo);
        return { id: t.id, nombre: t.nombre, plan_codigo: t.plan_codigo, plan: t.plan_nombre || '', periodo,
                 vence: t.fecha_vencimiento, precio: plan ? Number(plan[`precio_${periodo}`]) : 0 };
    });
}

export function precioDe(taller, periodo) {
    const plan = planesCache.find(p => p.codigo === taller.plan_codigo);
    return plan ? Number(plan[`precio_${periodo}`] || 0) : (periodo === taller.periodo ? taller.precio : 0);
}

export async function modalRegistrarPago(tallerId = null) {
    try { talleresParaPago = await obtenerTalleresParaPago(); }
    catch { mostrarAviso('No se pudo cargar la lista de talleres.', 'error'); return; }
    if (!talleresParaPago.length) { mostrarAviso('Primero registra un taller.', 'info'); return; }
    // Sin taller elegido: el que vence primero
    const ordenados = [...talleresParaPago].sort((a, b) => String(a.vence || '9').localeCompare(String(b.vence || '9')));
    const elegido = talleresParaPago.find(t => String(t.id) === String(tallerId)) || ordenados[0];

    const html = `
        <label class="adm-campo-ancho">Taller
            <select id="pago-taller" onchange="actualizarFormularioPago(true)" ${tallerId ? 'disabled' : ''}>
                ${ordenados.map(t => `<option value="${esc(t.id)}" ${t.id === elegido.id ? 'selected' : ''}>${esc(t.nombre)}</option>`).join('')}
            </select></label>
        <p class="adm-modal-sub" id="pago-detalle"></p>
        <div class="adm-rejilla-2">
            <label>Monto recibido
                <input type="number" id="pago-monto" min="0" step="0.01" inputmode="decimal">
                <span class="adm-ayuda" id="pago-sugerido"></span></label>
            <label>Método
                <select id="pago-metodo">${METODOS_PAGO.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select></label>
            <label>Fecha del pago
                <input type="date" id="pago-fecha" value="${hoyISO()}" max="${hoyISO()}"></label>
            <label>Periodo que paga
                <select id="pago-periodo" onchange="actualizarFormularioPago(false)">
                    <option value="mensual">Mensual</option><option value="trimestral">Trimestral</option><option value="anual">Anual</option>
                </select></label>
            <label class="adm-campo-ancho">Nota (opcional)
                <input type="text" id="pago-nota" maxlength="300" placeholder="Ej. Banco Pichincha, comprobante 4821"></label>
            <label class="adm-campo-ancho">Queda activo hasta
                <input type="date" id="pago-hasta" oninput="this.dataset.editado = '1'">
                <span class="adm-ayuda">Se calcula con el periodo desde su vencimiento actual. Puedes cambiarla.</span></label>
        </div>`;
    abrirModal('Registrar pago', html, guardarPago, false, 'Registrar pago');
    actualizarFormularioPago(true);
    setTimeout(() => elModal('pago-monto').focus(), 80);
}

// Rellena monto sugerido, periodo y fecha de cobertura según el taller elegido
export function actualizarFormularioPago(cambioTaller) {
    const t = talleresParaPago.find(x => String(x.id) === elModal('pago-taller').value);
    if (!t) return;
    const selPeriodo = elModal('pago-periodo');
    if (cambioTaller) selPeriodo.value = t.periodo || 'mensual';
    const periodo = selPeriodo.value;
    const precio = precioDe(t, periodo);
    elModal('pago-detalle').textContent = `Plan ${t.plan || 'sin plan'}, pago ${t.periodo || 'mensual'}. Vence el ${fechaCorta(t.vence)}.`;
    elModal('pago-monto').value = precio ? precio.toFixed(2) : '';
    elModal('pago-sugerido').textContent = precio ? `Sugerido según su plan: ${dinero(precio)}` : 'Escribe el monto que recibiste';
    const hasta = elModal('pago-hasta');
    if (cambioTaller) delete hasta.dataset.editado;
    if (!hasta.dataset.editado) hasta.value = calcularCubreHasta(t.vence, periodo);
}

async function guardarPago() {
    const id = elModal('pago-taller').value;
    const monto = parseFloat(elModal('pago-monto').value);
    const fecha = elModal('pago-fecha').value;
    if (!(monto >= 0) || elModal('pago-monto').value === '') { showToast('Escribe el monto que recibiste.', 'error'); return; }
    if (!fecha || fecha > hoyISO()) { showToast('La fecha del pago no puede ser futura.', 'error'); return; }
    const btn = elModal('modal-btn-confirmar');
    btn.disabled = true;
    try {
        const res = await fetch(`/admin/talleres/${encodeURIComponent(id)}/pagos`, {
            method: 'POST', headers: cabeceraAdmin(true),
            body: JSON.stringify({
                monto, fecha_pago: fecha, periodo: elModal('pago-periodo').value, metodo: elModal('pago-metodo').value,
                nota: elModal('pago-nota').value.trim(), cubre_hasta: elModal('pago-hasta').value || null
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast(typeof data.detail === 'string' ? data.detail : 'Revisa los datos del pago.', 'error');
            return;
        }
        mostrarAviso(data.mensaje || 'Pago registrado.', 'success', 'Pago registrado');
        if (!elModal('sec-resumen').hidden) cargarResumen();
        if (!elModal('sec-talleres').hidden) cargarTalleres();
    } catch {
        showToast('Error de conexión al servidor.', 'error');
    } finally {
        btn.disabled = false;
    }
}

// Compatibilidad: los botones "Renovar pago" existentes abren el nuevo formulario
function modalActualizarPago(id) { modalRegistrarPago(id); }
