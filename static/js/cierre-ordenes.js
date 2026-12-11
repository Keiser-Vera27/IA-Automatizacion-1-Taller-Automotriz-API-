// ==============================================================================
// cierre-ordenes.js
// Cierre de órdenes: resumen de trabajos, confirmación de cierre y reabrir.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { avisoAlertaRegistroHTML, mostrarConfirmacionAlerta, mostrarRequiereAutorizacion } from './alertas-clientes.js';
import { cabeceraAuth, listaMaterialesHTML } from './catalogo-servicios.js';
import { agregarMensajeUsuario, estadoConexionGeor, mostrarNotificacion, quitarContextoPlaca, recordarMensajeUsuario } from './chat-geor.js';
import { generarImagenFactura } from './comprobantes.js';
import { cargarCuadreCaja, dinero, refrescarCuadrePronto } from './cuadre-caja.js';
import { avisoPendientesCierreHTML, mostrarFormularioFaltantes } from './datos-faltantes.js';
import { cerrarModal, escaparHTML, mostrarModal } from './modal-aviso.js';
import { mostrarOrdenesDelDia } from './ordenes-del-dia.js';
import { avisoGarantiaHTML, cargarVehiculosPendientes } from './panel-vehiculos.js';
import { cerrarSesion } from './sesion-y-modulos.js';

// ==============================================================================
// CIERRE DE ÓRDENES: resumen de trabajos, confirmación y reabrir
// ==============================================================================

// Tabla con los trabajos de la orden y el total (se usa en las ventanas de cierre).
// editable = true: los precios de lo que agrega ESTE mensaje se pueden corregir
// (ej. la IA no tomó un descuento) y el total se recalcula en vivo.
export function resumenTrabajosHTML(ctx, editable = false) {
    if (editable) return resumenEditableHTML(ctx);
    const e = escaparHTML;
    const trabajos = ctx.trabajos || [];
    const materiales = listaMaterialesHTML(ctx.materiales, ctx.avisos_materiales);
    if (!trabajos.length) return materiales;
    const filas = trabajos.map(t => `<tr><td>${e(t.descripcion)}</td><td class="num">${t.precio > 0 ? dinero(t.precio) : '—'}</td></tr>`).join('');
    const suma = trabajos.reduce((s, t) => s + (Number(t.precio) || 0), 0);
    const notaTotal = ctx.cobro_indicado && Math.abs(suma - ctx.total) > 0.009
        ? `<div class="sub">Monto indicado en el mensaje (la suma de los trabajos es ${dinero(suma)})</div>`
        : (Math.abs(suma - ctx.total) > 0.009 ? `<div class="sub">Incluye materiales que se cobran aparte</div>` : '');
    return `<table class="tabla-caja tabla-resumen-cierre">
                <thead><tr><th>Trabajos de la orden</th><th style="text-align:right;">Precio</th></tr></thead>
                <tbody>${filas}
                    <tr class="fila-total"><td>Total a cobrar${notaTotal}</td><td class="num">${dinero(ctx.total)}</td></tr>
                </tbody>
            </table>${materiales}`;
}

// Input de precio dentro de la tabla de cierre
function inputPrecioHTML(tipo, clave, valor, minimo, extra = '') {
    return `<input type="number" class="precio-editable" inputmode="decimal" step="0.01" min="${minimo}"
        value="${Number(valor || 0).toFixed(2)}" data-tipo="${tipo}" data-clave="${escaparHTML(clave)}"
        data-original="${Number(valor || 0).toFixed(2)}" ${extra} aria-label="Precio">`;
}

// Resumen de cierre con precios corregibles: trabajos + materiales en una sola tabla
function resumenEditableHTML(ctx) {
    const e = escaparHTML;
    const trabajos = ctx.trabajos || [];
    const materiales = ctx.materiales || [];
    const filasTrabajos = trabajos.map(t => `<tr><td>${e(t.descripcion)}</td><td class="num">${
        t.editable ? inputPrecioHTML('trabajo', t.descripcion, t.precio, '0')
                   : (t.precio > 0 ? dinero(t.precio) : '—')}</td></tr>`).join('');
    const filasMateriales = materiales.map(m => {
        const nombre = `${Number(m.cantidad)} × ${e(m.nombre || m.codigo)} <span class="sub">(${e(m.codigo)})</span>`;
        if (m.incluido) return `<tr><td>${nombre}</td><td class="num sub">incluido</td></tr>`;
        if (!m.editable) return `<tr><td>${nombre}</td><td class="num">${dinero((m.precio_unitario || 0) * (m.cantidad || 0))}</td></tr>`;
        // Repuesto vendido: precio UNITARIO editable, con el de lista como referencia
        const lista = m.precio_lista != null ? `<div class="sub">Precio de lista: ${dinero(m.precio_lista)} c/u</div>` : '';
        const cant = Number(m.cantidad) > 1 ? `<div class="sub">c/u</div>` : '';
        return `<tr><td>${nombre}${lista}</td><td class="num">${
            inputPrecioHTML('repuesto', m.codigo, m.precio_unitario, '0', `data-cantidad="${Number(m.cantidad) || 0}"`)}${cant}</td></tr>`;
    }).join('');
    const hayEditables = trabajos.some(t => t.editable) || materiales.some(m => m.editable && !m.incluido);
    const nota = ctx.cobro_indicado ? 'Monto indicado en el mensaje' : '';
    const avisos = listaMaterialesHTML([], ctx.avisos_materiales);
    return `<table class="tabla-caja tabla-resumen-cierre">
                <thead><tr><th>Detalle de la orden</th><th style="text-align:right;">Precio</th></tr></thead>
                <tbody>${filasTrabajos}${filasMateriales}
                    <tr class="fila-total"><td>Total a cobrar<div class="sub" id="nota-total-cierre">${nota}</div></td>
                        <td class="num" id="total-cierre-vivo">${dinero(ctx.total)}</td></tr>
                </tbody>
            </table>
            ${hayEditables ? '<div class="nota-precios">Si se dio otro precio al cliente, corrígelo aquí antes de cerrar.</div>' : ''}
            ${avisos}`;
}

// Recalcula el total en vivo al editar un precio (misma regla que el backend)
export function activarPreciosEditables(ctx) {
    const inputs = document.querySelectorAll('#modal-mensaje .precio-editable');
    if (!inputs.length) return;
    // Parte fija: lo que no se puede editar y sí se cobra
    const fijo = (ctx.trabajos || []).filter(t => !t.editable).reduce((s, t) => s + (Number(t.precio) || 0), 0)
        + (ctx.materiales || []).filter(m => !m.editable && !m.incluido)
              .reduce((s, m) => s + (Number(m.precio_unitario) || 0) * (Number(m.cantidad) || 0), 0);
    const recalcular = () => {
        let suma = fijo;
        inputs.forEach(i => {
            const v = Number(i.value) || 0;
            suma += i.dataset.tipo === 'repuesto' ? v * (Number(i.dataset.cantidad) || 0) : v;
        });
        const cambiado = [...inputs].some(i => Math.abs((Number(i.value) || 0) - Number(i.dataset.original)) > 0.0049);
        // Con el monto dicho en el mensaje, manda ese monto mientras no se corrija un precio
        const total = ctx.cobro_indicado && !cambiado ? ctx.total : suma;
        document.getElementById('total-cierre-vivo').textContent = dinero(total);
        const nota = document.getElementById('nota-total-cierre');
        if (nota) nota.textContent = cambiado ? 'Recalculado con los precios corregidos'
                                              : (ctx.cobro_indicado ? 'Monto indicado en el mensaje' : '');
    };
    inputs.forEach(i => {
        i.addEventListener('input', () => { i.classList.remove('invalido'); recalcular(); });
        i.addEventListener('focus', () => i.select());
    });
}

// Precios corregidos en la ventana (solo los que cambiaron).
// Devuelve null si no cambió nada y false si hay un valor inválido.
export function leerPreciosEditados() {
    const precios = { repuestos: {}, trabajos: {} };
    let valido = true, hayCambios = false;
    document.querySelectorAll('#modal-mensaje .precio-editable').forEach(i => {
        const v = Number(i.value);
        // Vacío, no numérico, negativo o exagerado. 0 es válido: en un repuesto
        // significa regalado; en un trabajo, que se usa el precio del catálogo.
        const malo = i.value.trim() === '' || !Number.isFinite(v) || v < 0 || v > 100000;
        i.classList.toggle('invalido', malo);
        if (malo) { valido = false; return; }
        if (Math.abs(v - Number(i.dataset.original)) < 0.005) return;
        hayCambios = true;
        precios[i.dataset.tipo === 'repuesto' ? 'repuestos' : 'trabajos'][i.dataset.clave] = Math.round(v * 100) / 100;
    });
    if (!valido) {
        mostrarNotificacion("Revisa los precios marcados en rojo.", "warning");
        return false;
    }
    return hayCambios ? precios : null;
}

// Punto 4: ventana "¿Cerrar la orden?" con el resumen. Nada se guarda hasta decidir.
function mostrarConfirmacionCierre(data) {
    const overlay = document.getElementById('modal-aviso');
    const e = escaparHTML;
    const ctx = data.contexto || {};
    mostrarModal({ tipo: 'warning', titulo: '¿Cerrar la orden?' });
    overlay.dataset.modo = 'confirmacion';   // Escape = cancelar sin guardar (nunca decide solo)

    const pago = [ctx.metodo_pago, ctx.banco].filter(Boolean).join(' · ');
    const cabecera = [ctx.placa && ctx.placa !== 'S/C' ? `<b>${e(ctx.placa)}</b>` : 'Venta al mostrador',
                      ctx.modelo ? e(ctx.modelo) : '', ctx.cliente ? e(ctx.cliente) : ''].filter(Boolean).join(' · ');
    document.getElementById('modal-mensaje').innerHTML = `
        <div class="resumen-orden">${cabecera}</div>
        ${resumenTrabajosHTML(ctx, true)}
        <div class="datos-cierre">
            ${ctx.tecnico ? `<span>Técnico: <b>${e(ctx.tecnico)}</b></span>` : ''}
            ${pago ? `<span>Pago: <b>${e(pago)}</b></span>` : ''}
        </div>
        <div class="nota-cierre">Al cerrar, la orden pasa a <b>Terminado</b>, se registra el cobro y la garantía.
            Si el trabajo aún no termina, elige <b>“No, sigue abierta”</b>: los trabajos se agregan a la orden sin cerrarla.
            <br><button type="button" class="btn-link" onclick="cancelarConfirmacionCierre()">Cancelar sin guardar nada</button></div>`;

    activarPreciosEditables(ctx);
    const formulario = document.getElementById('modal-formulario');
    formulario.hidden = true; formulario.innerHTML = '';

    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.textContent = 'No, sigue abierta';
    btnNo.onclick = () => enviarDecisionCierre(data.borrador, 'abierta');

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Cerrar orden';
    btnOk.dataset.texto = 'Cerrar orden';
    btnOk.onclick = () => enviarDecisionCierre(data.borrador, 'cerrar');
    setTimeout(() => btnOk.focus(), 50);
}

export function cancelarConfirmacionCierre() {
    const overlay = document.getElementById('modal-aviso');
    overlay.dataset.modo = '';
    document.getElementById('modal-btn-cancelar').textContent = 'Cancelar';
    cerrarModal();
    mostrarNotificacion("No se guardó nada. Tu mensaje sigue en el cuadro de texto.", "warning");
}

async function enviarDecisionCierre(borrador, decision) {
    const precios = leerPreciosEditados();
    if (precios === false) return;
    const btnOk = document.getElementById('modal-btn-ok');
    const btnNo = document.getElementById('modal-btn-cancelar');
    btnOk.disabled = btnNo.disabled = true;
    try {
        const res = await fetch('/procesar-mensaje', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` },
            body: JSON.stringify(Object.assign({ borrador, decision_cierre: decision }, precios ? { precios } : {}))
        });
        const data = await res.json().catch(() => ({}));
        btnNo.textContent = 'Cancelar';
        await manejarRespuestaRegistro(res, data, true, decision);
    } catch (err) {
        mostrarNotificacion("Error de conexión. Inténtalo de nuevo.", "error");
    } finally {
        btnOk.disabled = btnNo.disabled = false;
    }
}

// Lista de trabajos en la tarjeta de un vehículo pendiente
export function trabajosTarjetaHTML(v) {
    const trabajos = Array.isArray(v.trabajos) ? v.trabajos.filter(t => t && t.descripcion) : [];
    const materiales = listaMaterialesHTML((v.reparacion_detalles || []).map(d => ({
        codigo: d.inventario?.codigo || '', nombre: d.inventario?.nombre || '', cantidad: d.cantidad,
        precio_unitario: d.precio_unitario, incluido: !!d.incluido })));
    if (!trabajos.length) return materiales;
    const e = escaparHTML;
    const total = trabajos.reduce((s, t) => s + (Number(t.precio) || 0), 0);
    return `<div class="trabajos-tarjeta"><strong>Trabajos:</strong>
        <ul>${trabajos.map(t => `<li>${e(t.descripcion)}${t.precio > 0 ? ` <span>${dinero(t.precio)}</span>` : ''}</li>`).join('')}</ul>
        ${total > 0 ? `<div class="total-parcial">Total parcial: <b>${dinero(total)}</b></div>` : ''}</div>${materiales}`;
}

// Punto 5: reabrir una orden cerrada hoy por error
export function abrirReabrirOrden(boton) {
    const { id, placa } = boton.dataset;
    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'warning', titulo: 'Reabrir orden' });
    overlay.dataset.modo = 'formulario';
    document.getElementById('modal-mensaje').innerHTML =
        `<div class="resumen-orden"><b>${escaparHTML(placa)}</b> · Orden N° ${escaparHTML(id)}</div>
         La orden vuelve a <b>Pendiente</b> y se <b>deshace el cierre</b>: se quitan los trabajos y repuestos que se
         registraron al cerrarla (los repuestos vuelven al stock), lo que el cierre agregó al motivo, el cobro, la forma
         de pago y la garantía. Al cerrarla de nuevo, escribe el cierre completo.
         <div class="nota-cierre">Se conservan los trabajos y repuestos registrados antes del cierre (ingreso, avances y cotizaciones aprobadas).</div>`;
    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Reabrir';
    btnOk.onclick = async () => {
        btnOk.disabled = true;
        try {
            const res = await fetch(`/reparaciones/${encodeURIComponent(id)}/reabrir`, { method: 'POST', headers: cabeceraAuth() });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                mostrarModal({ tipo: 'error', titulo: 'No se pudo reabrir', mensaje: escaparHTML(data.detail || `Error ${res.status}`) });
                return;
            }
            // Se muestra qué se deshizo, para que el usuario sepa qué volver a escribir
            const quitados = [...(data.trabajos_quitados || []), ...(data.materiales_devueltos || []).map(m => `${m} (vuelve al stock)`)];
            mostrarModal({ tipo: 'success', titulo: 'Orden reabierta',
                mensaje: `<b>${escaparHTML(placa)}</b> está otra vez en Pendientes.`
                    + (quitados.length ? '<br>Se quitó lo registrado en el cierre:' : ''),
                detalles: quitados });
            cargarVehiculosPendientes('Pendiente');
            cargarCuadreCaja(true);
        } catch (err) {
            mostrarNotificacion("Error de conexión al reabrir la orden.", "error");
        } finally {
            btnOk.disabled = false;
        }
    };
}

// Maneja la respuesta de /procesar-mensaje (envío normal o confirmación del modal)
export async function manejarRespuestaRegistro(res, data, desdeModal, decisionCierre = null) {
    const inputTexto = document.getElementById('texto_reporte');

    // Mismo mensaje enviado por 3.ª vez en 10 minutos: bloqueado (anti-spam)
    if (res.status === 429) {
        if (inputTexto) inputTexto.value = "";
        mostrarModal({ tipo: 'warning', titulo: 'Mensaje repetido bloqueado',
                       mensaje: escaparHTML(data.detail || "Este mensaje ya se envió varias veces seguidas.") });
        return;
    }

    if (!res.ok) {
        const mensajeError = data.detail || "Error al procesar la solicitud en el servidor.";
        if (desdeModal) {
            mostrarModal({ tipo: 'error', titulo: 'No se pudo registrar', mensaje: escaparHTML(mensajeError) });
        } else {
            inputTexto.value = "";
            mostrarNotificacion(mensajeError, "warning");
        }
        return;
    }

    // Ajuste de inventario: se muestra "antes -> después" y se pide confirmar; no se guardó nada
    if (data.status === "confirmar_ajuste") {
        mostrarConfirmacionAjuste(data);
        return;
    }

    // Cliente con alerta interna: no se guardó nada; se muestra la alerta y se
    // pide confirmar explícitamente (el backend vuelve a validar al reenviar)
    if (data.status === "confirmar_alerta") {
        mostrarConfirmacionAlerta(data, (r, d) => manejarRespuestaRegistro(r, d, true));
        return;
    }
    // Nivel 2 con una cuenta de personal: no se guardó nada; un supervisor debe registrarlo
    if (data.status === "requiere_autorizacion") {
        mostrarRequiereAutorizacion(data);
        return;
    }

    // Mismo mensaje por 2.ª vez: no se guardó nada; se pregunta antes de reenviar
    if (data.status === "confirmar_repetido") {
        mostrarConfirmacionRepetido(ultimoTextoEnviado, data.mensaje_bd);
        return;
    }

    // Faltan datos obligatorios: NO se guardó nada, se piden en el modal
    // Punto 4: el backend detectó un cierre y pide confirmarlo con el resumen
    if (data.status === "confirmar_cierre") {
        mostrarConfirmacionCierre(data);
        return;
    }

    if (data.status === "faltan_datos") {
        mostrarNotificacion(data.mensaje_bd || "Faltan datos obligatorios: complétalos en la ventana.", "warning");
        mostrarFormularioFaltantes(data);
        return;
    }

    // El plan del taller no incluye lo que se intentó registrar (ej. inventario)
    if (data.status === "modulo_no_disponible") {
        mostrarModal({ tipo: 'warning', titulo: 'Función no incluida en tu plan', mensaje: escaparHTML(data.mensaje_bd) });
        return;
    }

    // Órdenes cerradas de un día (ej. "dame las órdenes cerradas el 9 de octubre")
    if (data.status === "ordenes_dia") {
        inputTexto.value = "";
        mostrarOrdenesDelDia(data);
        return;
    }

    // INTERCEPTAMOS LA SOLICITUD DE ORDEN DE TRABAJO
    if (data.status === "imprimir_orden") {
        inputTexto.value = "";
        mostrarNotificacion(data.mensaje_bd, "success");
        generarImagenFactura(data.datos_orden);
        return;
    }

    if (data.status === "éxito") {
        inputTexto.value = "";
        // Avance o cierre de la orden de un cliente con alerta: una línea dentro de la
        // ventana que ya existe (o en la notificación), nunca un modal propio
        const lineaAlerta = avisoAlertaRegistroHTML(data.alerta_aviso);
        let modalMostrado = true;
        if (decisionCierre === 'cerrar') {
            mostrarModal({ tipo: 'success', titulo: 'Orden cerrada', mensaje: 'La orden se está cerrando y el cobro aparecerá en el cuadre de caja.' + lineaAlerta });
        } else if (decisionCierre === 'abierta') {
            mostrarModal({ tipo: 'success', titulo: 'Orden actualizada', mensaje: 'Se agregaron los trabajos y la orden <b>sigue abierta</b>.' + lineaAlerta });
        } else if (data.cierre_descartado) {
            mostrarModal({ tipo: 'info', titulo: 'Registrado sin cerrar la orden',
                mensaje: 'El mensaje no dice que el trabajo terminó o se cobró, así que la orden <b>sigue abierta</b>. '
                       + 'Cuando termine, escribe por ejemplo: “listo el ABC123, se cobró 50 en efectivo”.' + lineaAlerta });
        } else if (data.garantia) {
            mostrarModal({ tipo: data.garantia.vigente ? 'warning' : 'info', titulo: 'Orden registrada',
                           mensaje: avisoGarantiaHTML(data.garantia) + avisoPendientesCierreHTML(data.pendientes_cierre) + lineaAlerta });
        } else if (desdeModal && data.tipo_ajuste) {
            mostrarModal({ tipo: 'success', titulo: 'Ajuste aplicado', mensaje: escaparHTML(data.mensaje_bd || 'El inventario se está actualizando.') });
        } else if (desdeModal) {
            mostrarModal({ tipo: 'success', titulo: 'Orden registrada',
                           mensaje: 'La orden se está guardando.' + avisoPendientesCierreHTML(data.pendientes_cierre) + lineaAlerta });
        } else {
            modalMostrado = false;
        }
        const pendientes = (data.pendientes_cierre || []).length
            ? `<br>Pendiente para el cierre: ${data.pendientes_cierre.map(escaparHTML).join(', ')}.` : '';
        const recordatorio = !modalMostrado && data.alerta_aviso?.length
            ? `<br>${data.alerta_aviso.map(a => escaparHTML(a.linea)).join('<br>')}` : '';
        mostrarNotificacion(`${data.mensaje_bd}${pendientes}${recordatorio}`, data.validado === false || recordatorio ? "warning" : "success");
        cargarVehiculosPendientes();
        refrescarCuadrePronto();   // el registro se procesa en segundo plano
    }
    else if (data.status === "éxito_consulta") {
        inputTexto.value = "";
        mostrarNotificacion(`<b>Respuesta del Gerente IA:</b><br>${data.mensaje_bd}`, "info");
    }
    else {
        inputTexto.value = "";
        mostrarNotificacion(`Error del sistema: ${data.mensaje || "Desconocido"}`, "error");
    }
}

// Función unificada: Envía reportes o consultas analíticas
// Texto del último envío (para reenviarlo si el usuario confirma que lo repite a propósito)
let ultimoTextoEnviado = '';
// Candado: mientras un envío está en curso, otro toque en "Enviar" no hace nada.
// Evita el doble toque que antes registraba dos veces el mismo ingreso.
let envioEnCurso = false;

// "¿Enviar otra vez el mismo mensaje?" (2.ª vez dentro de 10 minutos)
function mostrarConfirmacionRepetido(texto, mensaje) {
    mostrarModal({ tipo: 'warning', titulo: '¿Enviar otra vez el mismo mensaje?', mensaje: escaparHTML(mensaje || '') });
    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.textContent = 'No, cancelar';
    btnNo.onclick = () => {
        cerrarModal();
        const inputTexto = document.getElementById('texto_reporte');
        if (inputTexto) inputTexto.value = '';
        mostrarNotificacion('No se envió: el mensaje repetido se descartó.', 'info');
    };
    const btnSi = document.getElementById('modal-btn-ok');
    btnSi.textContent = 'Sí, enviar de nuevo';
    btnSi.onclick = () => { cerrarModal(); enviarAlServidor(texto, { confirmarRepetido: true }); };
}

// "¿Aplicar estos cambios al inventario?" con la lista antes -> después
function mostrarConfirmacionAjuste(data) {
    const r = data.repuesto || {};
    const filas = (data.cambios || []).map(c => `
        <tr><th scope="row">${escaparHTML(c.campo)}</th>
            <td class="antes">${escaparHTML(c.antes)}</td>
            <td aria-hidden="true">→</td>
            <td class="despues"><b>${escaparHTML(c.despues)}</b></td></tr>`).join('');
    const mensaje = `
        <p class="ajuste-repuesto"><b>${escaparHTML(r.nombre || '')}</b>
           <span class="ajuste-codigo">${escaparHTML(r.codigo || '')}</span>
           ${r.aplicacion && r.aplicacion !== 'General' ? `· ${escaparHTML(r.aplicacion)}` : ''}</p>
        <table class="tabla-ajuste"><tbody>${filas}</tbody></table>
        <p class="ajuste-nota">Solo se guarda si confirmas.</p>`;
    mostrarModal({ tipo: 'warning', titulo: '¿Aplicar estos cambios al inventario?', mensaje });
    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.textContent = 'No, cancelar';
    btnNo.onclick = () => {
        cerrarModal();
        const inputTexto = document.getElementById('texto_reporte');
        if (inputTexto) inputTexto.value = '';
        mostrarNotificacion('Ajuste cancelado: el inventario no cambió.', 'info');
    };
    const btnSi = document.getElementById('modal-btn-ok');
    btnSi.textContent = 'Sí, aplicar cambios';
    btnSi.onclick = async () => {
        btnSi.disabled = true;
        btnNo.disabled = true;
        try {
            const res = await fetch('/procesar-mensaje', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` },
                body: JSON.stringify({ texto: '', borrador: data.borrador })
            });
            const respuesta = await res.json().catch(() => ({}));
            btnSi.disabled = false;
            btnNo.disabled = false;
            cerrarModal();
            await manejarRespuestaRegistro(res, respuesta, true);
        } catch (e) {
            btnSi.disabled = false;
            btnNo.disabled = false;
            mostrarNotificacion("No pude conectarme con el servidor. El ajuste no se aplicó.", "error");
        }
    };
}

// POST a /procesar-mensaje con el candado de envío
async function enviarAlServidor(texto, { confirmarRepetido = false } = {}) {
    const token = localStorage.getItem("taller_token");
    if (envioEnCurso) return;
    envioEnCurso = true;
    const boton = document.querySelector('.btn-enviar');
    if (boton) boton.disabled = true;
    ultimoTextoEnviado = texto;
    try {
        mostrarNotificacion("Analizando mensaje con inteligencia artificial...", "info");
        const res = await fetch('/procesar-mensaje', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${token}`
            },
            body: JSON.stringify({ texto, confirmar_repetido: confirmarRepetido })
        });
        const data = await res.json().catch(() => ({}));
        estadoConexionGeor(true);
        await manejarRespuestaRegistro(res, data, false);
    } catch (e) {
        console.error("Error:", e);
        estadoConexionGeor(false);
        mostrarNotificacion("<b>No pude conectarme con el servidor.</b><br>Tu mensaje sigue en el campo de texto. Revisa el internet y vuelve a enviarlo.", "error");
    } finally {
        envioEnCurso = false;
        if (boton) boton.disabled = false;
    }
}

export async function enviarReporte() {
    const inputTexto = document.getElementById('texto_reporte');
    const texto = inputTexto.value;
    const token = localStorage.getItem("taller_token");

    if (envioEnCurso) return;        // doble toque: el primer envío sigue en curso

    if (texto.trim() === "") {
        mostrarNotificacion("Por favor, escriba un reporte o una pregunta antes de enviar.", "warning");
        return;
    }

    if (!token) {
        mostrarNotificacion("Sesión expirada. Por favor, inicia sesión nuevamente.", "error");
        cerrarSesion();
        return;
    }

    // El mensaje queda en la conversación; el vehículo del contexto ya va escrito en el texto
    agregarMensajeUsuario(texto.trim());
    recordarMensajeUsuario(texto);
    quitarContextoPlaca();

    await enviarAlServidor(texto);
}

// Descarga de inventario
export async function descargarInventario() {
    const token = localStorage.getItem("taller_token");
    try {
        mostrarNotificacion("Generando formato de auditoria de inventario...", "info");

        const response = await fetch('/exportar-inventario', {
            headers: { 'Authorization': `Bearer ${token}` }
        });

        if (response.ok) {
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `Auditoria Inventario ${new Date().toLocaleDateString()}.xlsx`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            mostrarNotificacion("Auditoria de inventario descargada correctamente.", "success");
        } else {
            const errData = await response.json().catch(() => ({}));
            mostrarNotificacion(errData.detail || "Error al generar el archivo de inventario.", "warning");
        }
    } catch (error) {
        mostrarNotificacion("Error de conexion al descargar el inventario.", "error");
    }
}

// Descarga la plantilla oficial de inventario (encabezados correctos,
// validaciones y hoja de instrucciones) generada por el backend.
export async function descargarPlantillaInventario() {
    const token = localStorage.getItem("taller_token");
    try {
        const response = await fetch('/plantilla-inventario', {
            headers: { 'Authorization': `Bearer ${token}` }
        });
        if (!response.ok) {
            const errData = await response.json().catch(() => ({}));
            mostrarModal({
                tipo: 'error',
                titulo: 'No se pudo descargar la plantilla',
                mensaje: escaparHTML(errData.detail || `El servidor respondió con el código ${response.status}.`)
            });
            return;
        }
        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'Plantilla_Inventario.xlsx';
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(url);
    } catch (error) {
        mostrarModal({
            tipo: 'error',
            titulo: 'Error de conexión',
            mensaje: 'No se pudo descargar la plantilla. Revisa tu internet e inténtalo de nuevo.'
        });
    }
}

// Importación masiva de inventario (abre el selector de archivo)
export function abrirSelectorInventario() {
    document.getElementById('input-excel-inventario').click();
}
