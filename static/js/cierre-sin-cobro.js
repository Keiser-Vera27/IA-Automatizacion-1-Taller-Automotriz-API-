// ==============================================================================
// cierre-sin-cobro.js
// Cerrar una orden sin cobro (garantía, sin presupuesto, etc.).
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cargarBloqueGarantiaCierre, confirmarCerrarOrden } from './garantias.js';
import { cerrarModal, escaparHTML, mostrarModal } from './modal-aviso.js';

// ==============================================================================
// CERRAR ORDEN SIN COBRO (botón "Cerrar orden" en la tarjeta del vehículo)
// ==============================================================================
let motivosCierreCache = null;

async function obtenerMotivosCierre() {
    if (motivosCierreCache) return motivosCierreCache;
    const res = await fetch('/motivos-cierre', { headers: { 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` } });
    if (!res.ok) throw new Error('motivos');
    motivosCierreCache = (await res.json()).motivos || [];
    return motivosCierreCache;
}

// Abre el modal con la lista de motivos. 'boton' trae id, placa y cliente en data-*
export async function abrirCerrarOrden(boton) {
    const { id, placa, cliente } = boton.dataset;
    const e = escaparHTML;
    let motivos;
    try {
        motivos = await obtenerMotivosCierre();
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo abrir', mensaje: 'No se pudieron cargar los motivos de cierre. Revisa tu conexión.' });
        return;
    }

    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'info', titulo: 'Cerrar orden sin cobro' });
    overlay.dataset.modo = 'formulario';

    document.getElementById('modal-mensaje').innerHTML =
        `<div class="resumen-orden"><b>${e(placa)}</b>${cliente ? ' · ' + e(cliente) : ''} · Orden N° ${e(id)}</div>
         El vehículo sale del taller <b>sin registrar ningún cobro</b>.
         <div class="nota-cierre">Si se cobró algo (aunque sea un diagnóstico), no uses esta opción: regístralo por el chat como un trabajo terminado.</div>`;

    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = `
        <label class="campo-faltante">
            <span class="campo-etiqueta">Motivo del cierre</span>
            <select name="motivo" required onchange="ajustarDetalleCierre(this)">
                <option value="">Selecciona el motivo...</option>
                ${motivos.map(m => `<option value="${e(m.clave)}" data-obligatorio="${m.detalle_obligatorio ? 1 : 0}">${e(m.texto)}</option>`).join('')}
            </select>
            <span class="campo-aviso" hidden>Este dato es obligatorio</span>
        </label>
        <label class="campo-faltante">
            <span class="campo-etiqueta" id="etiqueta-detalle-cierre">Detalle (opcional)</span>
            <textarea name="detalle" placeholder="Ej. El cliente volverá cuando tenga el presupuesto"></textarea>
            <span class="campo-aviso" hidden>Este dato es obligatorio</span>
        </label>
        <div id="bloque-garantia-cierre" class="bloque-garantia-cierre" hidden data-orden="${e(id)}"></div>`;
    formulario.hidden = false;

    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Cerrar orden';
    btnOk.onclick = () => confirmarCerrarOrden(id, placa);
    setTimeout(() => formulario.querySelector('select').focus(), 50);
}

// Cambia la etiqueta/placeholder del detalle según el motivo elegido
export function ajustarDetalleCierre(select) {
    const opcion = select.selectedOptions[0];
    const obligatorio = opcion && opcion.dataset.obligatorio === '1';
    const textarea = document.querySelector('#modal-formulario textarea[name="detalle"]');
    const etiqueta = document.getElementById('etiqueta-detalle-cierre');
    textarea.required = obligatorio;
    const bloque = document.getElementById('bloque-garantia-cierre');
    if (bloque) {
        bloque.hidden = select.value !== 'garantia';
        if (select.value === 'garantia' && !bloque.dataset.cargado) cargarBloqueGarantiaCierre(bloque);
    }
    if (select.value === 'garantia') {
        etiqueta.textContent = '¿Qué se hizo bajo garantía?';
        textarea.placeholder = 'Ej. Se reajustó el embrague cambiado en la orden N° 1520';
    } else if (select.value === 'otro') {
        etiqueta.textContent = 'Describe el motivo';
        textarea.placeholder = 'Ej. El cliente retiró el vehículo sin autorizar el trabajo';
    } else {
        etiqueta.textContent = 'Detalle (opcional)';
        textarea.placeholder = 'Ej. El cliente volverá cuando tenga el presupuesto';
    }
}
