// ==============================================================================
// modal-aviso.js
// Modal de aviso reutilizable (resultado de cada acción, centrado con botón OK).
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { mostrarNotificacion } from './chat-geor.js';
import { cancelarConfirmacionCierre } from './cierre-ordenes.js';

// ==============================================================================
// MODAL DE AVISO REUTILIZABLE (centro de pantalla + botón OK)
// Uso: mostrarModal({ tipo: 'success'|'warning'|'error'|'info', titulo, mensaje, detalles: [] })
//      mostrarModal({ cargando: true, titulo, mensaje })  -> sin botón, con spinner
// ==============================================================================
const ICONOS_MODAL = {
    success: '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
    warning: '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="14"/><line x1="12" y1="19" x2="12.01" y2="19"/></svg>',
    error:   '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    info:    '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="7.5" x2="12.01" y2="7.5"/></svg>'
};

// Escapa texto para meterlo en HTML, tanto entre etiquetas como DENTRO de un
// atributo (value="...", data-placa="..."). Antes no escapaba las comillas, así
// que un dato con " o ' podía cerrar el atributo e inyectar código.
export function escaparHTML(texto) {
    return String(texto ?? '').replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Valor para pasar a una función desde un atributo onclick='...'.
// JSON.stringify no escapa la comilla simple: un nombre como  x');alert(1)//
// cerraba el atributo. Aquí el JSON además se escapa como HTML (el navegador lo
// decodifica antes de ejecutar, así que la función recibe el valor original).
export function valorEnAtributo(valor) {
    return escaparHTML(JSON.stringify(valor ?? null));
}

export function mostrarModal({ tipo = 'info', titulo = '', mensaje = '', detalles = [], cargando = false } = {}) {
    const overlay = document.getElementById('modal-aviso');
    if (!overlay) { mostrarNotificacion(mensaje, tipo); return; }  // respaldo

    const caja = overlay.querySelector('.modal-caja');
    if (caja) caja.classList.remove('ancho', 'modal-cierre', 'modal-cot');   // la cotización usa un modal más ancho

    const icono = document.getElementById('modal-icono');
    icono.className = `modal-icono ${cargando ? 'info cargando' : tipo}`;
    icono.innerHTML = cargando ? '' : (ICONOS_MODAL[tipo] || ICONOS_MODAL.info);

    document.getElementById('modal-titulo').textContent = titulo;
    document.getElementById('modal-mensaje').innerHTML = mensaje;  // mensaje ya viene escapado

    // Lista de detalles (ej. filas con error). Máximo 10 visibles.
    const lista = document.getElementById('modal-detalles');
    if (detalles.length > 0) {
        let items = detalles.slice(0, 10).map(d => `<li>${escaparHTML(d)}</li>`).join('');
        if (detalles.length > 10) items += `<li>... y ${detalles.length - 10} más</li>`;
        lista.innerHTML = items;
        lista.classList.add('visible');
    } else {
        lista.innerHTML = '';
        lista.classList.remove('visible');
    }

    // Modo aviso: sin formulario ni botón Cancelar, OK solo cierra
    const formulario = document.getElementById('modal-formulario');
    if (formulario) { formulario.hidden = true; formulario.innerHTML = ''; formulario.classList.remove('en-columnas'); }
    const btnCancelar = document.getElementById('modal-btn-cancelar');
    if (btnCancelar) { btnCancelar.hidden = true; btnCancelar.textContent = 'Cancelar'; btnCancelar.disabled = false; }
    overlay.dataset.modo = '';

    // Mientras carga no se puede cerrar (no hay botón OK)
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'OK';
    btnOk.disabled = false;
    btnOk.classList.remove('precaucion');   // lo pone la confirmación de una alerta de cliente
    btnOk.onclick = cerrarModal;
    btnOk.hidden = cargando;
    overlay.dataset.bloqueado = cargando ? '1' : '';

    overlay.classList.add('visible');
    overlay.setAttribute('aria-hidden', 'false');
    if (!cargando) btnOk.focus();
}

export function cerrarModal() {
    const overlay = document.getElementById('modal-aviso');
    if (!overlay || overlay.dataset.bloqueado) return;
    overlay.classList.remove('visible');
    overlay.setAttribute('aria-hidden', 'true');
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Teclado: en modo aviso, Escape/Enter cierran. En modo formulario, Enter
    // envía y Escape cancela (así no se cierra por accidente al escribir).
    document.addEventListener('keydown', (e) => {
        const overlay = document.getElementById('modal-aviso');
        if (!overlay || !overlay.classList.contains('visible')) return;
        if (overlay.dataset.modo === 'confirmacion') {
            // En "¿Cerrar la orden?" el teclado nunca decide: Escape cancela sin guardar
            if (e.key === 'Escape') { e.preventDefault(); cancelarConfirmacionCierre(); }
            return;
        }
        if (overlay.dataset.modo === 'formulario') {
            if (e.key === 'Escape') { e.preventDefault(); document.getElementById('modal-btn-cancelar').click(); }
            else if (e.key === 'Enter' && e.target.tagName !== 'SELECT' && e.target.tagName !== 'TEXTAREA') { e.preventDefault(); document.getElementById('modal-btn-ok').click(); }
            return;
        }
        if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); cerrarModal(); }
    });
}
