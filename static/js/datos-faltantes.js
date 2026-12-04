// ==============================================================================
// datos-faltantes.js
// Orden de trabajo con datos faltantes: ventana para completarlos.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { mostrarNotificacion } from './chat-geor.js';
import { activarPreciosEditables, resumenTrabajosHTML } from './cierre-ordenes.js';
import { confirmarDatosFaltantes } from './garantias.js';
import { cerrarModal, escaparHTML, mostrarModal } from './modal-aviso.js';
import { avisoGarantiaHTML } from './panel-vehiculos.js';

// ==============================================================================
// ORDEN DE TRABAJO CON DATOS FALTANTES: modal para completarlos
// El backend NO guarda nada hasta que estén todos los datos obligatorios.
// ==============================================================================
const BANCOS_SUGERIDOS = ['Pichincha', 'Guayaquil', 'Produbanco', 'Pacífico', 'Bolivariano',
                          'Internacional', 'Austro', 'Loja', 'Machala', 'JEP', 'Jardín Azuayo'];
const EJEMPLOS_CAMPO = {
    vehiculo: 'Ej. PXY9876', modelo: 'Ej. Chevrolet Sail', kilometraje: 'Ej. 85400', cliente: 'Ej. Juan Pérez',
    cedula: 'Ej. 0912345678', telefono: 'Ej. 0991234567', motivo: 'Ej. Ruido en la suspensión delantera',
    trabajo_realizado: 'Ej. Cambio de pastillas delanteras y rectificación de discos',
    cobro: 'Ej. 85.00',
    banco: 'Ej. Pichincha'
};

// Lista de datos que quedaron pendientes al ingresar y se exigirán al cerrar
export function avisoPendientesCierreHTML(pendientes) {
    if (!pendientes || !pendientes.length) return '';
    return `<div class="nota-cierre">Datos pendientes que se pedirán al cerrar la orden: ${pendientes.map(escaparHTML).join(', ')}.</div>`;
}

// Arma el HTML de un campo según su tipo (técnico y método de pago son listas)
function campoFaltanteHTML(f, tecnicos) {
    const e = escaparHTML;
    const error = f.problema && f.problema !== 'falta'
        ? `<span class="campo-error">${e(f.problema)}</span>` : '';
    // Opcional = dato del ingreso que se escribió mal: se corrige o se deja
    // vacío (se exigirá al cerrar la orden). Obligatorio = no se puede omitir.
    const req = f.opcional ? 'data-opcional="1"' : 'required';
    const nota = f.opcional ? '<span class="campo-opcional">(opcional: corrígelo o déjalo vacío)</span>' : '';
    let control;
    if (f.campo === 'oficial') {
        control = tecnicos.length
            ? `<select name="oficial" ${req}>
                   <option value="">${f.opcional ? 'Sin asignar todavía' : 'Selecciona el técnico...'}</option>
                   ${tecnicos.map(t => `<option value="${e(t)}">${e(t)}</option>`).join('')}
               </select>`
            : `<div class="campo-error">No hay técnicos registrados en este taller. Pide al administrador que los registre para poder asignar órdenes.</div>`;
    } else if (f.campo === 'metodo_pago') {
        control = `<select name="metodo_pago" required onchange="alternarCampoBanco(this)">
                       <option value="">Selecciona...</option>
                       <option>Efectivo</option><option>Transferencia</option><option>Tarjeta</option>
                   </select>
                   <div class="campo-banco" hidden>
                       <input name="banco" list="lista-bancos" placeholder="Banco de la transferencia (ej. Pichincha)" autocomplete="off">
                   </div>`;
    } else {
        const extra = ['cedula', 'telefono', 'kilometraje'].includes(f.campo) ? 'inputmode="numeric"'
                    : (f.campo === 'cobro' ? 'inputmode="decimal"' : '');
        const lista = f.campo === 'banco' ? 'list="lista-bancos"' : '';
        control = `<input name="${e(f.campo)}" value="${e(f.valor || '')}" placeholder="${e(EJEMPLOS_CAMPO[f.campo] || '')}"
                          autocomplete="off" ${req} ${extra} ${lista}>`;
    }
    // Cédula/RUC: casilla para el cliente que no quiso darla. Va en un <div>
    // (no <label>) porque la casilla lleva su propia etiqueta.
    if (f.campo === 'cedula') {
        return `<div class="campo-faltante campo-cedula">
                <label class="campo-etiqueta" for="campo-cedula">${e(f.etiqueta)} ${nota} ${error}</label>
                ${control.replace('<input ', '<input id="campo-cedula" ')}
                <label class="sin-cedula">
                    <input type="checkbox" class="check-sin-cedula">
                    <span>Cliente no quiso dar cédula</span>
                </label>
                <span class="campo-aviso" hidden>Este dato es obligatorio</span>
            </div>`;
    }
    return `<label class="campo-faltante">
                <span class="campo-etiqueta">${e(f.etiqueta)} ${nota} ${error}</span>
                ${control}
                <span class="campo-aviso" hidden>Este dato es obligatorio</span>
            </label>`;
}

// Casilla "Cliente no quiso dar cédula": desactiva el campo y quita la obligación
function activarCasillaSinCedula(formulario) {
    const check = formulario.querySelector('.check-sin-cedula');
    const campo = formulario.querySelector('input[name="cedula"]');
    if (!check || !campo) return;
    const caja = campo.closest('.campo-faltante');
    const eraObligatorio = campo.required;
    check.addEventListener('change', () => {
        campo.disabled = check.checked;
        campo.required = check.checked ? false : eraObligatorio;
        campo.classList.remove('invalido');
        caja.querySelector('.campo-aviso').hidden = true;
        caja.classList.toggle('omitido', check.checked);
        if (!check.checked) campo.focus();
    });
}

// Muestra el campo "banco" solo cuando el pago es por transferencia
export function alternarCampoBanco(select) {
    const caja = select.parentElement.querySelector('.campo-banco');
    if (caja) caja.hidden = select.value !== 'Transferencia';
}

// Muestra el modal con SOLO los datos que faltan o son inválidos
export function mostrarFormularioFaltantes(data) {
    const overlay = document.getElementById('modal-aviso');
    const e = escaparHTML;
    const ctx = data.contexto || {};
    const tecnicos = data.tecnicos || [];

    const faltantes = data.faltantes || [];
    const hayObligatorios = faltantes.some(f => !f.opcional);
    const titulo = !hayObligatorios ? 'Revisa estos datos'
        : (ctx.es_cierre ? 'Faltan datos para cerrar la orden' : 'Faltan datos obligatorios');
    mostrarModal({ tipo: 'warning', titulo });  // base visual
    overlay.dataset.modo = 'formulario';

    const tipoOrden = ctx.es_cierre ? 'Cierre de trabajo' : 'Ingreso al taller';
    // Placa como badge y modelo/cliente como piezas separadas (sin puntos medios)
    const placaRes = ctx.placa && ctx.placa !== 'S/C' ? `<span class="placa chica">${e(ctx.placa)}</span>` : '';
    const piezasRes = [ctx.modelo, ctx.cliente].filter(Boolean).map(x => `<span>${e(x)}</span>`).join('');
    // Nombra exactamente lo que falta (antes era un texto genérico)
    const pendientes = faltantes.filter(f => !f.opcional).map(f => e(f.etiqueta));
    const listaFaltan = pendientes.length ? `<b>${pendientes.join(', ')}</b>` : 'los datos marcados';
    document.getElementById('modal-mensaje').innerHTML =
        `<div class="resumen-orden"><span class="resumen-tipo">${tipoOrden}</span>
            ${placaRes || piezasRes ? `<span class="resumen-vehiculo">${placaRes}<span class="separados">${piezasRes}</span></span>` : ''}</div>
         ${avisoGarantiaHTML(ctx.garantia)}
         ${ctx.es_cierre ? resumenTrabajosHTML(ctx, true) : ''}
         <div class="nota-faltantes">${ctx.es_cierre
            ? `La orden <b>sigue abierta</b>. Para cerrarla falta: ${listaFaltan}.`
            : `Para registrar el ingreso falta: ${listaFaltan}.`}</div>`;
    if (ctx.es_cierre) activarPreciosEditables(ctx);

    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = faltantes.map(f => campoFaltanteHTML(f, tecnicos)).join('')
        + `<datalist id="lista-bancos">${BANCOS_SUGERIDOS.map(b => `<option value="${e(b)}">`).join('')}</datalist>`;
    formulario.hidden = false;
    activarCasillaSinCedula(formulario);
    // Con 2 o más datos, los campos van en dos columnas (en el celular, una)
    formulario.classList.toggle('en-columnas', faltantes.length > 1);
    overlay.querySelector('.modal-caja').classList.add('modal-cierre');

    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => {
        overlay.dataset.modo = '';
        cerrarModal();
        mostrarNotificacion("Registro cancelado: no se guardó la orden. Tu mensaje sigue en el cuadro de texto.", "warning");
    };

    const btnOk = document.getElementById('modal-btn-ok');
    const textoBoton = ctx.es_cierre ? 'Cerrar orden' : 'Registrar orden';
    btnOk.textContent = textoBoton;
    btnOk.dataset.texto = textoBoton;
    // Sin técnicos registrados no se puede cerrar una orden (el técnico es obligatorio)
    btnOk.disabled = faltantes.some(f => f.campo === 'oficial' && !f.opcional) && !tecnicos.length;
    // En un cierre, completar los datos y pulsar "Cerrar orden" ES la confirmación
    // (la ventana ya muestra los trabajos y el total)
    btnOk.onclick = () => confirmarDatosFaltantes(data.borrador, ctx.es_cierre ? 'cerrar' : null);

    const primero = formulario.querySelector('input, select');
    if (primero) setTimeout(() => primero.focus(), 50);
}
