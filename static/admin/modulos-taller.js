// ==============================================================================
// admin/modulos-taller.js
// Módulos de un taller (ventana): plan y excepciones por taller.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { abrirModal, elModal, mostrarAviso, showToast } from './modal.js';
import { cabeceraAdmin, catalogoModulos, esc, fijarCatalogoModulos, nombreModulo } from './planes-datos.js';
import { MESES_CORTOS, cargarDashboard, hoyISO } from './resumen.js';
import { abrirFicha360, cargarTalleres, tallerAbierto } from './talleres.js';

// ==========================================================================
// MÓDULOS DE UN TALLER (modal)
//   Cada módulo: "Según plan", "Activar" o "Quitar" (excepción solo para este
//   taller, con fecha de fin opcional). Quitar no borra datos: solo los oculta.
// ==========================================================================
const TEXTO_ACCION = {
    activado: 'Activó', desactivado: 'Quitó', segun_plan: 'Volvió a lo del plan',
    cambio_plan: 'Cambió de plan', plan_editado: 'Editó el plan'
};

export async function modalModulos(tallerId) {
    let data;
    try {
        const res = await fetch(`/admin/talleres/${encodeURIComponent(tallerId)}/modulos`, { headers: cabeceraAdmin() });
        data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
    } catch (e) {
        mostrarAviso(e.message, "error");
        return;
    }
    fijarCatalogoModulos(catalogoModulos.length ? catalogoModulos : data.modulos.map(m => ({ clave: m.clave, nombre: m.nombre, requiere: m.requiere || [] })));
    window._planesModal = data.planes;

    const filas = data.modulos.map(m => {
        const opcion = (valor, texto) => `
            <label class="mod-opcion"><input type="radio" name="mod-${esc(m.clave)}" value="${valor}" ${m.estado === valor ? 'checked' : ''}
                onchange="ajustarFilaModulo(this)"><span>${texto}</span></label>`;
        let estado;
        if (m.activo) estado = '<span class="res-salud ok"><i></i>Activo</span>';
        else if (m.bloqueado) estado = `<span class="res-salud inactivo"><i></i>Falta ${esc(m.requiere_nombres.join(', '))}</span>`;
        else estado = '<span class="res-salud inactivo mod-apagado"><i></i>Inactivo</span>';
        return `
        <div class="mod-fila" data-clave="${esc(m.clave)}" data-en-plan="${m.en_plan ? '1' : '0'}">
            <div class="mod-info">
                <div class="mod-titulo"><b>${esc(m.nombre)}</b>${estado}${m.vencida ? '<span class="res-chip amarillo">Excepción vencida</span>' : ''}</div>
                <p>${esc(m.descripcion)}${m.requiere_nombres.length ? ` Requiere: ${esc(m.requiere_nombres.join(', '))}.` : ''}</p>
            </div>
            <div class="mod-control" role="radiogroup" aria-label="${esc(m.nombre)}">
                ${opcion('plan', `Según plan<small class="mod-txt-plan">${m.en_plan ? 'incluido' : 'no incluido'}</small>`)}
                ${opcion('activado', 'Activar')}
                ${opcion('desactivado', 'Quitar')}
            </div>
            <div class="mod-excepcion">
                <label>Hasta (opcional)<input type="date" class="inp-hasta" value="${esc(m.hasta || '')}" min="${hoyISO()}"></label>
                <label>Nota (opcional)<input type="text" class="inp-nota" maxlength="300" value="${esc(m.nota)}" placeholder="Ej. Prueba gratis de 30 días"></label>
            </div>
        </div>`;
    }).join('');

    const historial = (data.historial || []).map(h => `
        <li><span class="hist-fecha">${esc(formatearFecha(h.fecha))}</span>
            <span><b>${esc(TEXTO_ACCION[h.accion] || h.accion)}</b>${h.modulo ? ' ' + esc(nombreModulo(h.modulo)) : ''}${h.detalle ? ': ' + esc(h.detalle) : ''}
            ${h.admin_email ? `<span class="hist-quien">${esc(h.admin_email)}</span>` : ''}</span></li>`).join('');

    const html = `
        <div class="mod-cabecera">
            <label>Plan del taller
                <select id="sel-plan-taller" onchange="refrescarEtiquetasPlan()">
                    ${data.planes.map(p => `<option value="${esc(p.codigo)}" ${p.codigo === data.taller.plan_codigo ? 'selected' : ''}>${esc(p.nombre)}</option>`).join('')}
                </select></label>
            <p class="adm-ayuda">"Según plan" sigue lo que incluye el plan. "Activar" o "Quitar" es una excepción solo para este taller;
                con fecha, vuelve sola a lo del plan cuando vence. Quitar un módulo no borra datos: solo los oculta.</p>
        </div>
        <div class="mod-lista">${filas}</div>
        <details class="mod-historial">
            <summary>Últimos cambios</summary>
            <ul class="historial-modulos">${historial || '<li><span class="res-tenue">Sin cambios registrados.</span></li>'}</ul>
        </details>`;

    abrirModal(`Módulos de ${data.taller.nombre}`, html, () => guardarModulos(tallerId), true, 'Guardar módulos');
    document.querySelectorAll('#modal-body .mod-fila').forEach(f => ajustarFilaModulo(f.querySelector('input[type=radio]:checked')));
}

// Fecha y nota solo se muestran cuando hay excepción
export function ajustarFilaModulo(radio) {
    if (!radio) return;
    const fila = radio.closest('.mod-fila');
    const valor = fila.querySelector('input[type=radio]:checked').value;
    fila.classList.toggle('con-excepcion', valor !== 'plan');
    fila.dataset.estado = valor;
}

// Al cambiar de plan, "Según plan (incluido / no incluido)" se actualiza
export function refrescarEtiquetasPlan() {
    const codigo = elModal('sel-plan-taller').value;
    const plan = (window._planesModal || []).find(p => p.codigo === codigo) || { modulos: [] };
    document.querySelectorAll('#modal-body .mod-fila').forEach(f => {
        const incluido = plan.modulos.includes(f.dataset.clave);
        f.dataset.enPlan = incluido ? '1' : '0';
        f.querySelector('.mod-txt-plan').textContent = incluido ? 'incluido' : 'no incluido';
    });
}

async function guardarModulos(tallerId) {
    const ajustes = [...document.querySelectorAll('#modal-body .mod-fila')].map(f => ({
        modulo: f.dataset.clave,
        estado: f.querySelector('input[type=radio]:checked').value,
        hasta: f.querySelector('.inp-hasta').value || null,
        nota: f.querySelector('.inp-nota').value.trim()
    }));
    const btn = elModal('modal-btn-confirmar');
    btn.disabled = true;
    try {
        const res = await fetch(`/admin/talleres/${encodeURIComponent(tallerId)}/modulos`, {
            method: "PUT", headers: cabeceraAdmin(true),
            body: JSON.stringify({ plan_codigo: elModal('sel-plan-taller').value, ajustes })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`, "error");
            return;
        }
        mostrarAviso(data.cambios ? `Se guardaron ${data.cambios} cambio${data.cambios > 1 ? 's' : ''}.` : 'No había cambios que guardar.',
                     data.cambios ? 'success' : 'info', data.cambios ? 'Módulos actualizados' : 'Sin cambios');
        if (!elModal('sec-talleres').hidden) {
            await cargarTalleres();
            if (String(tallerAbierto) === String(tallerId)) abrirFicha360(tallerId, { desdeLista: true, mostrar: elModal('tal-layout').classList.contains('con-detalle') });
        }
        cargarDashboard();
    } catch {
        showToast("Error de conexión al servidor.", "error");
    } finally {
        btn.disabled = false;
    }
}

function formatearFecha(valor) {
    const d = new Date(String(valor || '').replace(' ', 'T'));
    if (isNaN(d)) return String(valor || '');
    return `${d.getDate()} ${MESES_CORTOS[d.getMonth()]} ${d.getFullYear()}, ${d.toLocaleTimeString('es-EC', { hour: '2-digit', minute: '2-digit' })}`;
}
