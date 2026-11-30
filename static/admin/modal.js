// ==============================================================================
// admin/modal.js
// Modal único del panel: avisos, confirmaciones y foco del teclado.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { toggleMenu } from './navegacion.js';

// ==========================================================================
// MODAL ÚNICO
//   - mostrarAviso(): resultado de una acción, con ícono y botón OK.
//   - abrirModal(): formulario con Cancelar / Guardar (renovar pago, módulos...).
//   - confirmarAccion(): pregunta antes de algo delicado (suspender un taller).
// ==========================================================================
const ICONOS_MODAL = {
    success: '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
    warning: '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="14"/><line x1="12" y1="19" x2="12.01" y2="19"/></svg>',
    error:   '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    info:    '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="7.5" x2="12.01" y2="7.5"/></svg>'
};
const TITULOS_AVISO = { success: 'Listo', error: 'No se pudo completar', warning: 'Atención', info: 'Aviso' };

let accionModalCallback = null;   // lo que hace el botón principal en modo formulario

export const elModal = id => document.getElementById(id);

// Deja el modal en un estado limpio antes de cada uso
function prepararModal({ modo, titulo, ancho = false }) {
    const overlay = elModal('modal-aviso');
    const caja = overlay.querySelector('.modal-caja');
    caja.classList.toggle('adm-modal-ancho', ancho);
    caja.classList.toggle('adm-modal-formulario', modo !== 'aviso');
    overlay.dataset.modo = modo;
    elModal('modal-titulo').textContent = titulo;
    elModal('modal-mensaje').innerHTML = '';
    elModal('modal-body').innerHTML = '';
    elModal('modal-body').hidden = true;
    elModal('modal-error').hidden = true;
    elModal('modal-icono').className = 'modal-icono';
    elModal('modal-icono').innerHTML = '';
    const ok = elModal('modal-btn-confirmar');
    ok.disabled = false;
    ok.classList.remove('adm-peligro');
    const cancelar = elModal('modal-btn-cancelar');
    cancelar.hidden = modo === 'aviso';
    cancelar.onclick = cerrarModal;
    return { overlay, ok };
}

let focoAntesDelModal = null;   // para devolver el foco al cerrar

function mostrarModalPreparado(overlay, enfocar) {
    if (!overlay.classList.contains('visible')) focoAntesDelModal = document.activeElement;
    overlay.classList.add('visible');
    overlay.setAttribute('aria-hidden', 'false');
    setTimeout(() => enfocar && enfocar.focus(), 60);
}

// Resultado de una acción: ícono, título, mensaje (texto plano) y OK
export function mostrarAviso(mensaje, tipo = 'info', titulo) {
    const { overlay, ok } = prepararModal({ modo: 'aviso', titulo: titulo || TITULOS_AVISO[tipo] || 'Aviso' });
    const icono = elModal('modal-icono');
    icono.className = `modal-icono ${tipo}`;
    icono.innerHTML = ICONOS_MODAL[tipo] || ICONOS_MODAL.info;
    elModal('modal-mensaje').textContent = mensaje;
    ok.textContent = 'OK';
    ok.onclick = cerrarModal;
    accionModalCallback = null;
    mostrarModalPreparado(overlay, ok);
}

// Compatibilidad: el resto del panel sigue llamando a showToast().
// Si hay un formulario abierto, el error se muestra dentro de él (no se pierde lo escrito).
export function showToast(message, type = 'info') {
    const overlay = elModal('modal-aviso');
    const enFormulario = overlay.classList.contains('visible') && overlay.dataset.modo !== 'aviso';
    if (enFormulario && type === 'error') {
        const error = elModal('modal-error');
        error.textContent = message;
        error.hidden = false;
        return;
    }
    mostrarAviso(message, type);
}

// Formulario: htmlInputs ya viene escapado por quien lo arma
export function abrirModal(titulo, htmlInputs, callbackConfirmar, ancho = false, textoBoton = 'Guardar') {
    const { overlay, ok } = prepararModal({ modo: 'formulario', titulo, ancho });
    const cuerpo = elModal('modal-body');
    cuerpo.innerHTML = htmlInputs;
    cuerpo.hidden = false;
    ok.textContent = textoBoton;
    accionModalCallback = callbackConfirmar;
    ok.onclick = () => { if (accionModalCallback) accionModalCallback(); };
    mostrarModalPreparado(overlay, cuerpo.querySelector('input, select') || ok);
}

// Confirmación antes de una acción delicada. El botón de peligro va en rojo.
export function confirmarAccion({ titulo, mensaje, textoBoton = 'Confirmar', peligro = false, alConfirmar }) {
    const { overlay, ok } = prepararModal({ modo: 'confirmacion', titulo });
    const icono = elModal('modal-icono');
    icono.className = `modal-icono ${peligro ? 'error' : 'warning'}`;
    icono.innerHTML = ICONOS_MODAL.warning;
    elModal('modal-mensaje').textContent = mensaje;
    ok.textContent = textoBoton;
    ok.classList.toggle('adm-peligro', peligro);
    accionModalCallback = alConfirmar;
    ok.onclick = async () => {
        ok.disabled = true;
        try { await alConfirmar(); } finally { ok.disabled = false; }
    };
    mostrarModalPreparado(overlay, elModal('modal-btn-cancelar'));   // el foco inicial nunca en el botón peligroso
}

export function cerrarModal() {
    const overlay = elModal('modal-aviso');
    overlay.classList.remove('visible');
    overlay.setAttribute('aria-hidden', 'true');
    accionModalCallback = null;
    // El foco vuelve al botón que abrió el modal (si sigue en la página)
    if (focoAntesDelModal && document.contains(focoAntesDelModal)) focoAntesDelModal.focus({ preventScroll: true });
    focoAntesDelModal = null;
}

// Con el modal abierto, Tab recorre solo sus controles
function retenerFocoEnModal(e) {
    const caja = document.querySelector('#modal-aviso .modal-caja');
    const enfocables = [...caja.querySelectorAll('button, input, select, textarea, summary, [tabindex]:not([tabindex="-1"])')]
        .filter(el => !el.disabled && !el.hidden && el.offsetParent !== null);
    if (!enfocables.length) return;
    const primero = enfocables[0], ultimo = enfocables[enfocables.length - 1];
    if (!caja.contains(document.activeElement)) { e.preventDefault(); primero.focus(); }
    else if (e.shiftKey && document.activeElement === primero) { e.preventDefault(); ultimo.focus(); }
    else if (!e.shiftKey && document.activeElement === ultimo) { e.preventDefault(); primero.focus(); }
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Teclado: Escape siempre cancela. Enter solo acepta en un aviso (en un
    // formulario o una confirmación hay que pulsar el botón a propósito).
    document.addEventListener('keydown', e => {
        const overlay = elModal('modal-aviso');
        if (!overlay.classList.contains('visible')) {
            if (e.key === 'Escape') toggleMenu(false);
            return;
        }
        if (e.key === 'Escape') { e.preventDefault(); cerrarModal(); }
        else if (e.key === 'Tab') retenerFocoEnModal(e);
        else if (e.key === 'Enter' && overlay.dataset.modo === 'aviso') { e.preventDefault(); cerrarModal(); }
    });

    // Clic fuera de la caja: cierra solo los avisos
    elModal('modal-aviso').addEventListener('click', e => {
        if (e.target.id === 'modal-aviso' && e.currentTarget.dataset.modo === 'aviso') cerrarModal();
    });
}
