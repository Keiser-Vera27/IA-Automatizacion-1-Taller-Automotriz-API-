// ==============================================================================
// garantias.js
// Garantías: avisos al ingresar, vista de garantías y reclamos al proveedor.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cabeceraAuth } from './catalogo-servicios.js';
import { mostrarNotificacion } from './chat-geor.js';
import { leerPreciosEditados, manejarRespuestaRegistro } from './cierre-ordenes.js';
import { cargarCuadreCaja, dinero } from './cuadre-caja.js';
import { cerrarModal, escaparHTML, mostrarModal } from './modal-aviso.js';
import { cargarVehiculosPendientes, filtroEstadoActual } from './panel-vehiculos.js';
import { animarCifras } from './tema-y-movimiento.js';
import { isoLocal, SIN_CEDULA } from './utilidades.js';
import { fechaCorta } from './vehiculos-clientes.js';

// ==============================================================================
// GARANTÍAS — ETAPA 2
// ==============================================================================

// Al cerrar por "Se cubre garantía": elegir la orden original, la causa y el costo
export async function cargarBloqueGarantiaCierre(bloque) {
    const e = escaparHTML;
    bloque.innerHTML = `<p class="nota-cierre">Buscando trabajos anteriores del vehículo...</p>`;
    let ordenes = [];
    try {
        const res = await fetch(`/reparaciones/${encodeURIComponent(bloque.dataset.orden)}/ordenes-previas`, { headers: cabeceraAuth() });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
        ordenes = data.ordenes || [];
    } catch (err) {
        bloque.innerHTML = `<p class="campo-error">No se pudieron cargar los trabajos anteriores: ${e(err.message)}</p>`;
        return;
    }
    bloque.dataset.cargado = '1';
    bloque._ordenes = ordenes;

    if (!ordenes.length) {
        bloque.innerHTML = `<p class="campo-error">Este vehículo no tiene trabajos terminados anteriores en el taller, así que no hay una garantía que cubrir. Usa otro motivo de cierre.</p>`;
        return;
    }
    // Se preselecciona el trabajo con garantía vigente más reciente
    const sugerida = ordenes.find(o => o.garantia_vigente) || ordenes[0];
    const etiquetaOrden = o => {
        const estado = o.garantia_vigente ? 'garantía vigente'
            : (o.garantia_vence ? `garantía vencida ${o.garantia_motivo_vencida}` : 'sin garantía registrada');
        return `N° ${o.id} · ${o.fecha} · ${o.trabajo || 'trabajo'} (${o.tecnico || 'sin técnico'}) — ${estado}`;
    };
    bloque.innerHTML = `
        <label class="campo-faltante">
            <span class="campo-etiqueta">Trabajo original que cubre la garantía</span>
            <select name="orden_origen_id" required onchange="ajustarProveedorGarantia()">
                ${ordenes.map(o => `<option value="${e(String(o.id))}" ${o === sugerida ? 'selected' : ''}>${e(etiquetaOrden(o))}</option>`).join('')}
            </select>
            <span class="campo-aviso" hidden>Este dato es obligatorio</span>
        </label>
        <label class="campo-faltante">
            <span class="campo-etiqueta">¿Por qué falló?</span>
            <select name="causa" required onchange="ajustarProveedorGarantia()">
                <option value="">Selecciona la causa...</option>
                <option value="mano_obra">Falla de mano de obra</option>
                <option value="repuesto">Falla del repuesto</option>
                <option value="otra">Otra causa</option>
            </select>
            <span class="campo-aviso" hidden>Este dato es obligatorio</span>
        </label>
        <label class="campo-faltante" id="campo-proveedor-garantia" hidden>
            <span class="campo-etiqueta">Proveedor del repuesto (se registra un reclamo pendiente)</span>
            <input name="proveedor" list="lista-proveedores-garantia" placeholder="Ej. Importadora Andina" autocomplete="off">
            <datalist id="lista-proveedores-garantia"></datalist>
            <span class="campo-aviso" hidden>Este dato es obligatorio</span>
        </label>
        <label class="campo-faltante">
            <span class="campo-etiqueta">Costo para el taller ($) — repuestos y materiales usados</span>
            <input name="costo" type="number" min="0" step="0.01" inputmode="decimal" placeholder="0.00">
        </label>`;
    ajustarProveedorGarantia();
}

// Muestra/rellena el proveedor cuando la causa es "Falla del repuesto"
export function ajustarProveedorGarantia() {
    const bloque = document.getElementById('bloque-garantia-cierre');
    if (!bloque || !bloque._ordenes) return;
    const causa = bloque.querySelector('[name=causa]').value;
    const campo = document.getElementById('campo-proveedor-garantia');
    const input = campo.querySelector('input');
    campo.hidden = causa !== 'repuesto';
    input.required = causa === 'repuesto';

    const orden = bloque._ordenes.find(o => String(o.id) === bloque.querySelector('[name=orden_origen_id]').value);
    const proveedores = [...new Set((orden?.repuestos || []).map(r => r.proveedor).filter(p => p && p !== 'General'))];
    document.getElementById('lista-proveedores-garantia').innerHTML = proveedores.map(p => `<option value="${escaparHTML(p)}">`).join('');
    if (!input.value && proveedores.length === 1) input.value = proveedores[0];
}

// ---------------------------- Vista "Garantías" ----------------------------
// Período del reporte: 30 días, 90 días (por defecto), este año o fechas propias
let periodoGarantias = '90';

export function elegirPeriodoGarantias(periodo) {
    periodoGarantias = periodo;
    document.querySelectorAll('.gar-chips .veh-chip').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.periodo === periodo)));
    const fechas = document.getElementById('gar-fechas');
    fechas.hidden = periodo !== 'propio';
    if (periodo === 'propio') { document.getElementById('garantias-desde').focus(); return; }
    const hoy = new Date();
    const desde = periodo === 'anio' ? new Date(hoy.getFullYear(), 0, 1) : new Date(hoy.getTime() - Number(periodo) * 86400000);
    document.getElementById('garantias-desde').value = isoLocal(desde);
    document.getElementById('garantias-hasta').value = isoLocal(hoy);
    cargarReporteGarantias();
}

export function iniciarVistaGarantias() {
    const inDesde = document.getElementById('garantias-desde');
    if (!inDesde.value) { elegirPeriodoGarantias(periodoGarantias); return; }
    cargarReporteGarantias();
}

// Baja hasta la sección de reclamos a proveedores (desde el aviso de pendientes)
export function irAReclamosProveedor() {
    document.getElementById('gar-proveedores')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

export async function cargarReporteGarantias() {
    const cont = document.getElementById('resultado-garantias');
    const e = escaparHTML;
    const desde = document.getElementById('garantias-desde').value;
    const hasta = document.getElementById('garantias-hasta').value;
    cont.innerHTML = `<p class="caja-cargando">Cargando reporte de garantías...</p>`;
    let d;
    try {
        const res = await fetch(`/reporte-garantias?desde=${encodeURIComponent(desde)}&hasta=${encodeURIComponent(hasta)}`, { headers: cabeceraAuth() });
        d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.detail || `Error ${res.status}`);
    } catch (err) {
        cont.innerHTML = `<p class="campo-error">No se pudo cargar el reporte: ${e(err.message)}</p>`;
        return;
    }
    const r = d.resumen;
    const pct = v => v === null || v === undefined ? '—' : `${v}%`;
    const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
    const LIMITE_TASA = 10;   // desde este % de retorno se marca en rojo

    // --- Cifras ---
    const cifra = (clase, etiqueta, valor, ic, extra = '') => `
        <div class="veh-cifra ${clase}">
            <span class="veh-cifra-icono" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24">${ic}</svg></span>
            <div><div class="veh-cifra-etiqueta">${etiqueta}</div><div class="veh-cifra-valor">${valor}</div>${extra ? `<div class="gar-cifra-extra">${extra}</div>` : ''}</div>
        </div>`;
    const cifras = [
        cifra('menta', 'Garantías entregadas', r.entregadas, '<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/><path d="m9 12 2 2 4-4"/>'),
        cifra('lila', 'Reclamos atendidos', r.reclamos, '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v4h4"/>'),
        cifra(r.tasa_retorno >= LIMITE_TASA ? 'rojo' : '', 'Tasa de retorno', pct(r.tasa_retorno), '<path d="M4 19h16"/><path d="M7 15l4-4 3 3 5-6"/>'),
        cifra('ambar', 'Costo neto para el taller', dinero(r.costo_neto), '<path d="M12 3v18M16.5 7.5C16 6 14.4 5 12 5c-2.8 0-4.5 1.3-4.5 3.2 0 4.6 9 2.5 9 7 0 2-1.8 3.3-4.5 3.3-2.5 0-4.2-1-4.8-2.6"/>',
              `Costo ${dinero(r.costo_total)}, recuperado ${dinero(r.recuperado_proveedores)}`)
    ].join('');

    const avisoPendientes = r.reclamos_proveedor_pendientes ? `
        <div class="gar-aviso">
            ${icono('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>')}
            <span><b>${r.reclamos_proveedor_pendientes} ${r.reclamos_proveedor_pendientes === 1 ? 'reclamo a proveedor espera' : 'reclamos a proveedores esperan'} respuesta.</b> Márcalos cuando el proveedor conteste.</span>
            <button type="button" class="btn-chico" onclick="irAReclamosProveedor()">Ver reclamos</button>
        </div>` : '';

    // --- Por técnico: lista con barra de tasa de retorno ---
    const maxTasa = Math.max(LIMITE_TASA * 2, ...d.por_tecnico.map(t => t.tasa || 0));
    const filasTec = d.por_tecnico.map(t => {
        const alta = (t.tasa || 0) >= LIMITE_TASA;
        return `
        <li class="gar-tec ${alta ? 'alta' : ''}">
            <span class="avatar-tecnico" style="--tono:${alta ? '#E5486A' : '#8B5CF6'}">${e(String(t.tecnico || '?').trim().charAt(0).toUpperCase())}</span>
            <div class="gar-tec-datos">
                <div class="gar-tec-fila"><b>${e(t.tecnico)}</b><span class="gar-tasa">${pct(t.tasa)}</span></div>
                <div class="gar-barra" aria-hidden="true"><span style="width:${Math.min(100, ((t.tasa || 0) / maxTasa) * 100)}%"></span></div>
                <div class="gar-tec-meta separados"><span>${t.entregadas} ${t.entregadas === 1 ? 'entregada' : 'entregadas'}</span><span>${t.reclamos} ${t.reclamos === 1 ? 'reclamo' : 'reclamos'}</span><span>${dinero(t.costo)}</span></div>
            </div>
        </li>`;
    }).join('');

    // --- Por causa: barras horizontales ---
    const maxCausa = Math.max(1, ...d.por_causa.map(c => c.reclamos));
    const filasCausa = d.por_causa.slice().sort((a, b) => b.reclamos - a.reclamos).map(c => `
        <li class="gar-causa">
            <div class="gar-tec-fila"><span>${e(c.causa)}</span><b>${c.reclamos}</b></div>
            <div class="gar-barra lila" aria-hidden="true"><span style="width:${(c.reclamos / maxCausa) * 100}%"></span></div>
            <div class="gar-tec-meta">${dinero(c.costo)}</div>
        </li>`).join('');

    // --- Servicios con más reclamos ---
    const filasSrv = d.por_servicio.map(s => `
        <li class="gar-servicio">
            <div class="gar-servicio-nombre"><b>${e(s.servicio)}</b>
                <span class="separados"><span>${s.reclamos} de ${s.entregadas} ${s.entregadas === 1 ? 'entregada' : 'entregadas'}</span><span>${dinero(s.costo)}</span></span></div>
            <span class="gar-tasa ${(s.tasa || 0) >= LIMITE_TASA ? 'alta' : ''}">${pct(s.tasa)}</span>
        </li>`).join('');

    // --- Reclamos a proveedores: tarjetas con su respuesta ---
    const claseReclamo = est => ({ Pendiente: 'estado-pendiente', Aprobado: 'estado-terminado', Rechazado: 'estado-sin-cobro' })[est] || '';
    const filasProv = d.reclamos_proveedor.map(p => {
        const id = JSON.stringify(String(p.id));
        return `
        <article class="gar-prov ${p.estado === 'Pendiente' ? 'pendiente' : ''}">
            <div class="gar-prov-cabecera">
                <span class="placa chica">${e(p.vehiculo)}</span>
                <span class="badge-estado ${claseReclamo(p.estado)}">${e(p.estado)}</span>
                <span class="gar-prov-monto">${dinero(p.costo)}</span>
            </div>
            <div class="gar-prov-proveedor"><b>${e(p.proveedor)}</b></div>
            <div class="gar-prov-meta">${e(p.repuestos)}</div>
            <div class="gar-prov-meta separados"><span>Orden N° ${e(String(p.orden_origen))}</span><span>${fechaCorta(p.fecha)}</span></div>
            ${p.estado === 'Aprobado' ? `<div class="gar-prov-recuperado">Recuperado ${dinero(p.recuperado)}</div>` : ''}
            <div class="gar-prov-acciones">${p.estado === 'Pendiente'
                ? `<button type="button" class="btn-chico principal" onclick='resolverReclamoProveedor(${id}, "Aprobado", ${Number(p.costo) || 0})'>${icono('<path d="m5 12 5 5L20 7"/>')}Aprobado</button>
                   <button type="button" class="btn-chico" onclick='resolverReclamoProveedor(${id}, "Rechazado", 0)'>${icono('<path d="M6 6l12 12M18 6 6 18"/>')}Rechazado</button>`
                : `<button type="button" class="btn-chico" onclick='resolverReclamoProveedor(${id}, "Pendiente", 0)'>${icono('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v4h4"/>')}Reabrir</button>`}</div>
        </article>`;
    }).join('');

    // --- Repuestos que fallaron y detalle (tablas que en el celular se vuelven tarjetas) ---
    // Cada celda lleva su título (data-titulo) para mostrarse como "etiqueta: valor" en el celular
    const celda = (titulo, contenido, clase = '') => `<td data-titulo="${titulo}" class="${clase}"><div class="gar-celda">${contenido}</div></td>`;
    const filasRep = d.por_repuesto.map(p => `<tr>
        ${celda('Código', e(p.codigo || '-'))}${celda('Repuesto', `<b>${e(p.nombre)}</b>`)}
        ${celda('Proveedor', e(p.proveedor || '-'))}${celda('Reclamos', String(p.reclamos), 'num')}</tr>`).join('');
    const filasDet = d.detalle.map(x => `<tr>
        ${celda('Fecha', fechaCorta(x.fecha))}
        ${celda('Placa', `<span class="placa chica">${e(x.vehiculo)}</span><div class="sub">${e(x.cliente)}</div>`)}
        ${celda('Trabajo original', `${e(x.trabajo_original)}<div class="sub">Orden N° ${e(String(x.orden_origen))}</div>`)}
        ${celda('Técnico', e(x.tecnico))}${celda('Causa', e(x.causa))}
        ${celda('Qué se hizo', e(x.detalle || '-'), 'celda-trabajo')}
        ${celda('Costo', `<b>${dinero(x.costo)}</b>`, 'num')}</tr>`).join('');
    // Celular (< 768 px): cada reclamo como tarjeta de 4 bloques
    // (cabecera, trabajo y costo, técnico y causa, qué se hizo). En escritorio se oculta.
    const tarjetasDet = d.detalle.map(x => `
        <article class="gar-det">
            <header class="gar-det-cab">
                <span class="placa chica">${e(x.vehiculo)}</span>
                <div class="gar-det-quien">
                    <b>${x.cliente && x.cliente !== '-' ? e(x.cliente) : 'Sin cliente registrado'}</b>
                    <span>Orden N° ${e(String(x.orden_origen))}</span>
                </div>
                <time class="gar-det-fecha" datetime="${e(x.fecha)}">${fechaCorta(x.fecha)}</time>
            </header>
            <div class="gar-det-trabajo">
                <span>${e(x.trabajo_original)}</span>
                <b>${dinero(x.costo)}</b>
            </div>
            <dl class="gar-det-datos">
                <div><dt>Técnico</dt><dd>${e(x.tecnico)}</dd></div>
                <div><dt>Causa</dt><dd>${e(x.causa)}</dd></div>
            </dl>
            ${x.detalle ? `<div class="gar-det-hizo"><span>Qué se hizo</span><p>${e(x.detalle)}</p></div>` : ''}
        </article>`).join('');
    const tabla = (cabeceras, filas, vacio) => filas
        ? `<div class="tabla-scroll"><table class="gar-tabla">
            <thead><tr>${cabeceras.map(([t, cl]) => `<th class="${cl || ''}">${t}</th>`).join('')}</tr></thead>
            <tbody>${filas}</tbody></table></div>`
        : `<p class="gar-vacio">${vacio}</p>`;

    const tarjeta = (titulo, cuerpo, extra = '', id = '') => `
        <section class="gar-tarjeta" ${id ? `id="${id}"` : ''}>
            <div class="gar-tarjeta-titulo"><h2>${titulo}</h2>${extra}</div>
            ${cuerpo}
        </section>`;

    cont.innerHTML = `
        <div class="veh-cifras gar-cifras">${cifras}</div>
        ${avisoPendientes}
        <div class="gar-grid">
            ${tarjeta('Por técnico', filasTec ? `<ol class="gar-lista">${filasTec}</ol>` : '<p class="gar-vacio">Sin trabajos con garantía en el período.</p>',
                `<span class="gar-nota">Reclamos sobre garantías entregadas</span>`)}
            <div class="gar-columna">
                ${tarjeta('Por causa', filasCausa ? `<ul class="gar-lista">${filasCausa}</ul>` : '<p class="gar-vacio">Sin reclamos en el período.</p>')}
                ${tarjeta('Servicios con más reclamos', filasSrv ? `<ul class="gar-lista">${filasSrv}</ul>` : '<p class="gar-vacio">Sin reclamos en el período.</p>')}
            </div>
        </div>
        ${tarjeta('Reclamos a proveedores', filasProv ? `<div class="gar-provs">${filasProv}</div>` : '<p class="gar-vacio">No hay reclamos a proveedores.</p>',
            '<span class="gar-nota">Los del período y todos los pendientes</span>', 'gar-proveedores')}
        ${tarjeta('Repuestos que fallaron', tabla([['Código'], ['Repuesto'], ['Proveedor'], ['Reclamos', 'num']], filasRep, 'Ningún reclamo por falla de repuesto en el período.'))}
        ${tarjeta(`Detalle de reclamos <span class="gar-conteo">${d.detalle.length}</span>`,
            tabla([['Fecha'], ['Placa'], ['Trabajo original'], ['Técnico'], ['Causa'], ['Qué se hizo'], ['Costo', 'num']], filasDet, 'Sin reclamos de garantía en el período.')
            + (tarjetasDet ? `<div class="gar-det-lista">${tarjetasDet}</div>` : ''), '', 'gar-detalle')}`;
    animarCifras(cont.querySelector('.gar-cifras'));
}

// Registra la respuesta del proveedor a un reclamo
export function resolverReclamoProveedor(id, estado, montoSugerido) {
    const enviar = async (monto) => {
        const res = await fetch(`/reparaciones/${encodeURIComponent(id)}/reclamo-proveedor`, {
            method: 'PATCH', headers: cabeceraAuth(true), body: JSON.stringify({ estado, monto })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) { mostrarModal({ tipo: 'error', titulo: 'No se pudo actualizar', mensaje: escaparHTML(data.detail || `Error ${res.status}`) }); return; }
        const overlay = document.getElementById('modal-aviso'); overlay.dataset.modo = ''; cerrarModal();
        cargarReporteGarantias();
    };
    if (estado !== 'Aprobado') { enviar(0); return; }

    // Aprobado: preguntar cuánto devolvió o abonó el proveedor
    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'success', titulo: 'Reclamo aprobado' });
    overlay.dataset.modo = 'formulario';
    document.getElementById('modal-mensaje').innerHTML = '¿Cuánto devolvió o abonó el proveedor? (reposición del repuesto o nota de crédito)';
    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = `<label class="campo-faltante"><span class="campo-etiqueta">Monto recuperado ($)</span>
        <input name="monto" type="number" min="0" step="0.01" inputmode="decimal" value="${Number(montoSugerido || 0).toFixed(2)}"></label>`;
    formulario.hidden = false;
    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Guardar';
    btnOk.onclick = () => enviar(Math.max(0, parseFloat(formulario.querySelector('[name=monto]').value || '0') || 0));
}

export async function confirmarCerrarOrden(id, placa) {
    const formulario = document.getElementById('modal-formulario');
    const motivo = formulario.querySelector('select[name="motivo"]');
    const detalle = formulario.querySelector('textarea[name="detalle"]');
    let completo = true;
    const extra = motivo.value === 'garantia'
        ? [...formulario.querySelectorAll('#bloque-garantia-cierre [name]')] : [];
    // Con motivo "garantía" debe existir una orden original para elegir
    if (motivo.value === 'garantia' && !formulario.querySelector('[name=orden_origen_id]')) return;
    [motivo, detalle, ...extra].forEach(ctrl => {
        if (!ctrl.closest('.campo-faltante')) return;
        const falta = ctrl.required && !ctrl.closest('[hidden]') && ctrl.value.trim().length < (ctrl.tagName === 'TEXTAREA' ? 3 : 1);
        ctrl.classList.toggle('invalido', falta);
        const aviso = ctrl.closest('.campo-faltante').querySelector('.campo-aviso');
        if (aviso) aviso.hidden = !falta;
        if (falta) completo = false;
    });
    if (!completo) return;

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.disabled = true;
    btnOk.textContent = 'Cerrando...';
    try {
        const res = await fetch(`/reparaciones/${encodeURIComponent(id)}/cerrar-sin-cobro`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` },
            body: JSON.stringify(Object.assign(
                { motivo: motivo.value, detalle: detalle.value.trim() },
                motivo.value === 'garantia' ? {
                    orden_origen_id: formulario.querySelector('[name=orden_origen_id]')?.value || null,
                    causa: formulario.querySelector('[name=causa]')?.value || null,
                    costo: parseFloat(formulario.querySelector('[name=costo]')?.value || '0') || 0,
                    proveedor: formulario.querySelector('[name=proveedor]')?.value.trim() || ''
                } : {}))
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            mostrarModal({ tipo: 'error', titulo: 'No se pudo cerrar la orden', mensaje: escaparHTML(data.detail || `Error ${res.status}`) });
            return;
        }
        mostrarModal({ tipo: 'success', titulo: 'Orden cerrada',
                       mensaje: `<b>${escaparHTML(placa)}</b> se cerró sin cobro. Motivo: ${escaparHTML(data.motivo || '')}.` });
        cargarVehiculosPendientes(typeof filtroEstadoActual !== 'undefined' ? filtroEstadoActual : 'Pendiente');
        cargarCuadreCaja(true);
    } catch (err) {
        btnOk.disabled = false;
        btnOk.textContent = 'Cerrar orden';
        mostrarNotificacion("Error de conexión al cerrar la orden. Inténtalo de nuevo.", "error");
    }
}

// Valida en pantalla y reenvía al backend junto con el borrador firmado
export async function confirmarDatosFaltantes(borrador, decisionCierre = null) {
    const formulario = document.getElementById('modal-formulario');
    const datos = {};
    let completo = true;

    formulario.querySelectorAll('input[name], select[name]').forEach(ctrl => {
        if (ctrl.disabled) return;          // p. ej. la cédula con "Cliente no quiso dar cédula"
        const visible = !ctrl.closest('[hidden]');
        const valor = ctrl.value.trim();
        const aviso = ctrl.closest('.campo-faltante').querySelector('.campo-aviso');
        const obligatorio = ctrl.required || (ctrl.name === 'banco' && visible);
        const falta = visible && obligatorio && !valor;
        ctrl.classList.toggle('invalido', falta);
        if (aviso) aviso.hidden = !falta;
        if (falta) completo = false;
        if (visible && (valor || ctrl.dataset.opcional === '1')) datos[ctrl.name] = valor;
    });
    if (!completo) return;
    // Cliente no quiso dar cédula: se guarda 0000000000 para que el campo no quede vacío
    if (formulario.querySelector('.check-sin-cedula:checked')) datos.cedula = SIN_CEDULA;
    const precios = leerPreciosEditados();
    if (precios === false) return;

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.disabled = true;
    btnOk.textContent = 'Registrando...';
    try {
        const res = await fetch('/procesar-mensaje', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` },
            body: JSON.stringify(Object.assign({ borrador: borrador, datos_confirmados: datos },
                                               decisionCierre ? { decision_cierre: decisionCierre } : {},
                                               precios ? { precios } : {}))
        });
        const data = await res.json().catch(() => ({}));
        await manejarRespuestaRegistro(res, data, true, decisionCierre);
    } catch (err) {
        btnOk.disabled = false;
        btnOk.textContent = btnOk.dataset.texto || 'Registrar orden';
        mostrarNotificacion("Error de conexión al registrar la orden. Inténtalo de nuevo.", "error");
    }
}

// Importación masiva de inventario (sube el Excel al backend)
export async function subirInventarioExcel(event) {
    const input = event.target;
    const archivo = input.files[0];
    if (!archivo) return;

    const token = localStorage.getItem("taller_token");
    const formData = new FormData();
    formData.append("archivo", archivo);

    try {
        mostrarModal({
            cargando: true,
            titulo: 'Importando inventario',
            mensaje: `Procesando <b>${escaparHTML(archivo.name)}</b>, espera un momento...`
        });

        const response = await fetch('/importar-inventario', {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${token}` },
            body: formData
        });

        // Si el servidor responde algo que no es JSON (500, timeout del proxy),
        // no lo tratamos como "error de conexión": mostramos el código real.
        const data = await response.json().catch(() => ({}));
        document.getElementById('modal-aviso').dataset.bloqueado = '';

        if (!response.ok) {
            mostrarModal({
                tipo: 'error',
                titulo: 'No se pudo importar',
                mensaje: escaparHTML(data.detail || `El servidor respondió con el código ${response.status}.`)
            });
            return;
        }

        const errores = data.errores || [];
        const hojas = data.hojas || [];
        const procesados = (data.nuevos || 0) + (data.actualizados || 0);
        const omitidas = hojas.filter(h => h.omitida);

        let mensaje = `<b>${data.nuevos}</b> repuestos nuevos y <b>${data.actualizados}</b> actualizados`;
        if (data.total_filas !== undefined) mensaje += ` de ${data.total_filas} fila(s)`;
        mensaje += '.';

        // Resumen por hoja (cada hoja del Excel = una categoría)
        if (hojas.length > 1 || omitidas.length > 0) {
            const filas = hojas.map(h => h.omitida
                ? `<tr class="omitida"><td>${escaparHTML(h.hoja)}</td><td colspan="3">Omitida: ${escaparHTML(h.omitida)}</td></tr>`
                : `<tr><td>${escaparHTML(h.hoja)}</td><td>${h.nuevos}</td><td>${h.actualizados}</td><td>${h.errores || '-'}</td></tr>`
            ).join('');
            mensaje += `<table class="modal-tabla">
                <thead><tr><th>Hoja</th><th>Nuevos</th><th>Actualiz.</th><th>Errores</th></tr></thead>
                <tbody>${filas}</tbody></table>`;
        }
        if (errores.length > 0) mensaje += `${errores.length} fila(s) no se importaron:`;

        let tipo = 'success', titulo = 'Inventario importado';
        if (procesados === 0) { tipo = 'error'; titulo = 'No se importó ningún repuesto'; }
        else if (errores.length > 0 || omitidas.length > 0) { tipo = 'warning'; titulo = 'Importación con observaciones'; }

        mostrarModal({ tipo, titulo, mensaje, detalles: errores });
    } catch (error) {
        document.getElementById('modal-aviso').dataset.bloqueado = '';
        mostrarModal({
            tipo: 'error',
            titulo: 'Error de conexión',
            mensaje: 'No se pudo contactar al servidor. Revisa tu internet e inténtalo de nuevo.'
        });
    } finally {
        input.value = "";  // permite volver a elegir el mismo archivo
    }
}
