// ==============================================================================
// cotizaciones.js
// Cotizaciones: armado del presupuesto y avisos de respuesta del cliente.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cabeceraAuth, obtenerOpcionesInventario, opcionesInventarioCache } from './catalogo-servicios.js';
import { mostrarNotificacion } from './chat-geor.js';
import { dinero } from './cuadre-caja.js';
import { cerrarModal, escaparHTML, mostrarModal, valorEnAtributo } from './modal-aviso.js';
import { cargarVehiculosPendientes, filtroEstadoActual } from './panel-vehiculos.js';
import { moduloActivo } from './sesion-y-modulos.js';
import { fechaCorta } from './vehiculos-clientes.js';

// ==========================================================================
// COTIZACIONES: el taller arma el presupuesto, el cliente aprueba por un link
// ==========================================================================
export let lineasCotizacion = [];
let catalogoCotizacion = null;      // servicios del catálogo (con precio)
let ordenCotizacion = null;         // { id, placa, cliente }

const PRIORIDADES_COT = { urgente: 'Urgente', recomendado: 'Recomendado', opcional: 'Opcional' };

// Estado de la cotización en la tarjeta del vehículo
export function estadoCotizacionHTML(v) {
    const c = v.cotizacion;
    if (!c) return '';
    let texto, clase;
    if (c.estado === 'respondida') {
        texto = c.n_aprobados ? `Cliente aprobó ${c.n_aprobados} de ${c.n_items}, ${dinero(c.total_aprobado)}` : 'Cliente rechazó la cotización';
        clase = c.n_aprobados ? 'aprobada' : 'rechazada';
    } else if (c.vencida) {
        texto = 'Cotización vencida sin respuesta'; clase = 'rechazada';
    } else {
        texto = `Cotización enviada por ${dinero(c.total)}, esperando respuesta`; clase = 'pendiente';
    }
    return `<button type="button" class="marca-cotizacion ${clase}" title="Ver cotizaciones de esta orden"
        onclick='event.stopPropagation(); verCotizacionesOrden(${valorEnAtributo(String(v.id))}, ${valorEnAtributo(v.vehiculo || '')})'>${escaparHTML(texto)}</button>`;
}

// ==========================================================================
// AVISO: EL CLIENTE RESPONDIÓ UNA COTIZACIÓN
// ==========================================================================
// El cliente responde desde el link de WhatsApp, sin que el taller esté
// mirando. Cada 30 s (y al volver a la pestaña) se consulta si hay respuestas
// nuevas; se muestran en un pop-up y, al pulsar OK, se marcan como vistas en
// el servidor (no se repiten, ni en otro celular del taller).
let revisandoAvisosCot = false;

export async function revisarAvisosCotizacion() {
    if (revisandoAvisosCot || !localStorage.getItem("taller_token") || !moduloActivo('cotizaciones')) return;
    // No se interrumpe al usuario si tiene otra ventana abierta: se reintenta en el próximo ciclo
    const overlay = document.getElementById('modal-aviso');
    if (overlay && overlay.classList.contains('visible')) return;
    revisandoAvisosCot = true;
    try {
        const res = await fetch('/cotizaciones/avisos', { headers: cabeceraAuth() });
        if (!res.ok) return;
        const avisos = (await res.json()).avisos || [];
        if (!avisos.length) return;
        // La respuesta pudo tardar: si mientras tanto se abrió otra ventana, se espera
        if (overlay && overlay.classList.contains('visible')) return;
        mostrarAvisosCotizacion(avisos);
        // La tarjeta del vehículo ya muestra el nuevo estado y los trabajos aprobados
        cargarVehiculosPendientes(typeof filtroEstadoActual !== 'undefined' ? filtroEstadoActual : 'Pendiente');
    } catch (err) {
        console.error("No se pudieron revisar las respuestas de cotizaciones:", err);
    } finally {
        revisandoAvisosCot = false;
    }
}

// Respuesta del cliente a una cotización: cifra de lo aprobado, lo que aprobó,
// lo que no aprobó (para volver a ofrecerlo), su comentario y si ya se agregó a la orden.
// Se usa en el aviso automático y en "Cotizaciones" de cada orden.
function respuestaCotizacionHTML(c) {
    const e = escaparHTML;
    const lineas = c.lineas || [];
    const si = lineas.filter(l => l.decision === 'aprobado');
    const no = lineas.filter(l => l.decision === 'rechazado');
    const pendientes = lineas.filter(l => l.decision !== 'aprobado' && l.decision !== 'rechazado');
    const respondida = c.respondida !== false;
    const nAprob = c.n_aprobados ?? si.length;
    const nItems = c.n_items ?? lineas.length;
    const pct = c.total > 0 ? Math.min(100, (Number(c.total_aprobado || 0) / c.total) * 100) : 0;
    const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
    const fila = l => `<li><span>${e(l.descripcion)}${Number(l.cantidad) !== 1 && l.cantidad ? ` <span class="cot-cant">x${Number(l.cantidad)}</span>` : ''}</span>
        ${l.subtotal !== undefined ? `<b class="num">${dinero(l.subtotal)}</b>` : ''}</li>`;

    // Estado en una píldora junto al cliente
    const estado = !respondida
        ? `<span class="cot-chip">${e(c.estadoTexto || 'Esperando respuesta')}</span>`
        : (nAprob ? `<span class="cot-chip ok">${nAprob === nItems ? 'Aprobó todo' : 'Aprobó en parte'}</span>`
                  : '<span class="cot-chip no">No aprobó</span>');

    // Resumen: monto aprobado (o total cotizado si aún no responde) y barra fina
    const resumen = respondida ? `
        <div class="cot-resumen">
            <span class="cot-resumen-etq">Aprobado</span>
            <b class="num ${nAprob ? 'ok' : ''}">${dinero(c.total_aprobado)}</b>
            <span class="cot-resumen-sub separados"><span>de ${dinero(c.total)}</span><span>${nAprob} de ${nItems} trabajos</span></span>
            <div class="cot-barra" aria-hidden="true"><span style="width:${pct}%"></span></div>
        </div>` : `
        <div class="cot-resumen">
            <span class="cot-resumen-etq">Total cotizado</span>
            <b class="num">${dinero(c.total)}</b>
            <span class="cot-resumen-sub">${nItems === 1 ? '1 trabajo' : `${nItems} trabajos`}</span>
        </div>`;

    const grupo = (clase, titulo, filas, pista = '') => filas.length ? `
        <section class="cot-grupo ${clase}">
            <h4><span class="cot-punto"></span>${titulo}<span class="cot-cuenta">${filas.length}</span></h4>
            <ul>${filas.map(fila).join('')}</ul>${pista}
        </section>` : '';

    let nota = '';
    if (respondida && nAprob) {
        nota = c.aplicada_a_orden
            ? `<p class="cot-nota">${icono('<path d="m5 12 5 5L20 7"/>')}Lo aprobado ya se agregó a la orden.</p>`
            : `<p class="cot-nota alerta">${icono('<path d="M12 8v5"/><circle cx="12" cy="16.5" r=".8"/><path d="M10.3 3.9 2.6 17.2A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0z"/>')}La orden ya estaba cerrada: lo aprobado no se agregó. Regístralo en una orden nueva.</p>`;
    }

    return `<article class="cot-resp">
        <header class="cot-resp-cab">
            ${c.vehiculo ? `<span class="placa chica">${e(c.vehiculo)}</span>` : ''}
            <div class="cot-quien"><b>${e(c.cliente || `Cotización #${c.id}`)}</b>${c.cliente ? `<span>Cotización #${e(String(c.id))}</span>` : ''}</div>
            ${estado}
        </header>
        ${resumen}
        ${grupo('si', 'Aprobados', si)}
        ${grupo('no', 'No aprobados', no, '<p class="cot-pista">Puedes volver a ofrecerlos en su próxima visita.</p>')}
        ${grupo('', 'Sin respuesta', pendientes)}
        ${c.comentario ? `<blockquote class="cot-comentario"><span>Comentario del cliente</span>${e(c.comentario)}</blockquote>` : ''}
        ${nota}
        ${c.acciones || ''}
    </article>`;
}

// Un bloque por cotización respondida (normalmente es una sola)
function avisoCotizacionHTML(a) {
    // Con el backend anterior solo llega la lista de aprobados (sin precios)
    const lineas = a.lineas || (a.aprobados || []).map(d => ({ descripcion: d, decision: 'aprobado' }));
    return respuestaCotizacionHTML({ ...a, lineas });
}

function mostrarAvisosCotizacion(avisos) {
    const unaSola = avisos.length === 1;
    const todasRechazadas = avisos.every(a => !a.n_aprobados);
    mostrarModal({
        tipo: todasRechazadas ? 'info' : 'success',
        titulo: unaSola ? 'El cliente respondió la cotización' : `${avisos.length} clientes respondieron sus cotizaciones`,
        mensaje: avisos.map(avisoCotizacionHTML).join(''),
    });
    document.querySelector('#modal-aviso .modal-caja').classList.add('ancho', 'modal-cot');
    // OK = visto: se marca en el servidor para que no vuelva a aparecer
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.onclick = () => {
        cerrarModal();
        fetch('/cotizaciones/avisos/visto', {
            method: 'POST', headers: cabeceraAuth(true),
            body: JSON.stringify({ ids: avisos.map(a => a.id) })
        }).catch(err => console.error("No se pudo marcar el aviso como visto:", err));
    };
}

export async function abrirCotizador(boton) {
    const { id, placa, cliente } = boton.dataset;
    ordenCotizacion = { id, placa, cliente };
    lineasCotizacion = [];
    try {
        const [resServ, inv] = await Promise.all([
            fetch('/servicios', { headers: cabeceraAuth() }).then(r => r.json()),
            moduloActivo('inventario') ? obtenerOpcionesInventario() : Promise.resolve([])
        ]);
        catalogoCotizacion = resServ.servicios || [];
    } catch (e) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo abrir', mensaje: 'No se pudo cargar el catálogo. Revisa tu conexión.' });
        return;
    }
    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'info', titulo: 'Nueva cotización' });
    overlay.querySelector('.modal-caja').classList.add('ancho');
    overlay.dataset.modo = 'formulario';
    const e = escaparHTML;
    document.getElementById('modal-mensaje').innerHTML =
        `<div class="resumen-orden"><b>${e(placa)}</b>${cliente ? ' · ' + e(cliente) : ''} · Orden N° ${e(id)}</div>
         El cliente recibe un link por WhatsApp y aprueba o rechaza cada línea. Lo que apruebe se agrega solo a la orden.`;

    const opcionesInv = (opcionesInventarioCache || []);
    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = `
        <div id="cot-lineas" class="cot-lineas"></div>
        <div class="cot-agregar">
            <button type="button" class="dash-chip" onclick="agregarLineaCotizacion('servicio')">+ Servicio</button>
            ${moduloActivo('inventario') ? `<button type="button" class="dash-chip" onclick="agregarLineaCotizacion('repuesto')">+ Repuesto</button>` : ''}
            <button type="button" class="dash-chip" onclick="agregarLineaCotizacion('otro')">+ Otro</button>
        </div>
        <datalist id="cot-inventario">${opcionesInv.map(o => `<option value="${e(o.codigo)}">${e(o.nombre)} · stock ${o.cantidad ?? 0}</option>`).join('')}</datalist>
        <div class="cot-total">Total: <b id="cot-total">$0.00</b></div>
        <label class="campo-faltante"><span class="campo-etiqueta">Nota para el cliente (opcional)</span>
            <textarea name="nota" maxlength="500" placeholder="Ej. Las pastillas están al 10%, recomendamos cambiarlas pronto."></textarea></label>
        <label class="campo-faltante"><span class="campo-etiqueta">Válida por</span>
            <select name="validez"><option value="3">3 días</option><option value="7" selected>7 días</option><option value="15">15 días</option><option value="30">30 días</option></select></label>`;
    formulario.hidden = false;
    agregarLineaCotizacion('servicio');

    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Crear cotización';
    btnOk.onclick = guardarCotizacion;
}

export function agregarLineaCotizacion(tipo) {
    lineasCotizacion.push({ tipo, servicio_id: '', codigo: '', descripcion: '', cantidad: 1, precio_unitario: 0, prioridad: 'recomendado' });
    pintarLineasCotizacion();
    const filas = document.querySelectorAll('#cot-lineas .cot-linea');
    const ultima = filas[filas.length - 1];
    if (ultima) ultima.querySelector('select, input').focus();
}

export function quitarLineaCotizacion(i) {
    lineasCotizacion.splice(i, 1);
    pintarLineasCotizacion();
}

function pintarLineasCotizacion() {
    const e = escaparHTML;
    const cont = document.getElementById('cot-lineas');
    cont.innerHTML = lineasCotizacion.length ? lineasCotizacion.map((l, i) => {
        let selector;
        if (l.tipo === 'servicio') {
            selector = `<select aria-label="Servicio" onchange="elegirServicioCot(${i}, this.value)">
                <option value="">Elige un servicio del catálogo...</option>
                ${catalogoCotizacion.map(s => `<option value="${e(String(s.id))}" ${String(s.id) === String(l.servicio_id) ? 'selected' : ''}>${e(s.nombre_servicio)}</option>`).join('')}
            </select>`;
        } else if (l.tipo === 'repuesto') {
            selector = `<input list="cot-inventario" aria-label="Código del repuesto" placeholder="Código del repuesto (ej. PAS-01)"
                value="${e(l.codigo)}" onchange="elegirRepuestoCot(${i}, this.value)">`;
        } else {
            selector = `<input aria-label="Descripción" maxlength="200" placeholder="Ej. Revisión de suspensión"
                value="${e(l.descripcion)}" oninput="lineasCotizacion[${i}].descripcion = this.value">`;
        }
        const sv = l.tipo === 'servicio' ? catalogoCotizacion.find(s => String(s.id) === String(l.servicio_id)) : null;
        const avisoAparte = sv && sv.materiales_incluidos === false && sv.n_materiales
            ? '<div class="cot-aviso">Este servicio tiene materiales que se cobran aparte: se sumarán al cerrar la orden.</div>' : '';
        const subtitulo = l.tipo === 'repuesto' && l.descripcion ? `<div class="cot-aviso">${e(l.descripcion)}</div>` : '';
        return `<div class="cot-linea">
            <div class="cot-linea-tipo">${l.tipo === 'servicio' ? 'Servicio' : l.tipo === 'repuesto' ? 'Repuesto' : 'Otro'}</div>
            <div class="cot-linea-principal">${selector}
                <button type="button" class="btn-icono-eliminar" aria-label="Quitar línea" title="Quitar" onclick="quitarLineaCotizacion(${i})">✕</button></div>
            ${subtitulo}${avisoAparte}
            <div class="cot-linea-numeros">
                <label>Cant.<input type="number" min="0.01" step="any" value="${l.cantidad}" oninput="cambiarNumeroCot(${i}, 'cantidad', this.value)"></label>
                <label>Precio ($)<input type="number" min="0" step="0.01" value="${l.precio_unitario}" oninput="cambiarNumeroCot(${i}, 'precio_unitario', this.value)"></label>
                <label>Prioridad<select onchange="lineasCotizacion[${i}].prioridad = this.value">
                    ${Object.entries(PRIORIDADES_COT).map(([k, t]) => `<option value="${k}" ${k === l.prioridad ? 'selected' : ''}>${t}</option>`).join('')}
                </select></label>
                <span class="cot-subtotal">${dinero(l.cantidad * l.precio_unitario)}</span>
            </div>
        </div>`;
    }).join('') : '<p class="vacio-vehiculos">Agrega al menos una línea.</p>';
    actualizarTotalCotizacion();
}

export function elegirServicioCot(i, id) {
    const s = catalogoCotizacion.find(x => String(x.id) === String(id));
    Object.assign(lineasCotizacion[i], { servicio_id: id, descripcion: s ? s.nombre_servicio : '', precio_unitario: s ? Number(s.precio_base || 0) : 0 });
    pintarLineasCotizacion();
}

export function elegirRepuestoCot(i, codigo) {
    const r = (opcionesInventarioCache || []).find(x => x.codigo === codigo.trim());
    Object.assign(lineasCotizacion[i], { codigo: codigo.trim(), descripcion: r ? r.nombre : '',
                                         precio_unitario: r ? Number(r.precio_venta || 0) : lineasCotizacion[i].precio_unitario });
    pintarLineasCotizacion();
}

export function cambiarNumeroCot(i, campo, valor) {
    lineasCotizacion[i][campo] = Math.max(0, parseFloat(valor) || 0);
    // Solo se actualizan el subtotal de la línea y el total (sin repintar: no se pierde el foco)
    const fila = document.querySelectorAll('#cot-lineas .cot-linea')[i];
    if (fila) fila.querySelector('.cot-subtotal').textContent = dinero(lineasCotizacion[i].cantidad * lineasCotizacion[i].precio_unitario);
    actualizarTotalCotizacion();
}

function actualizarTotalCotizacion() {
    const total = lineasCotizacion.reduce((s, l) => s + l.cantidad * l.precio_unitario, 0);
    const el = document.getElementById('cot-total');
    if (el) el.textContent = dinero(total);
}

async function guardarCotizacion() {
    const formulario = document.getElementById('modal-formulario');
    // Validación antes de enviar (el backend vuelve a validar todo)
    for (const [n, l] of lineasCotizacion.entries()) {
        const falta = l.tipo === 'servicio' ? !l.servicio_id : (l.tipo === 'repuesto' ? !l.codigo : !l.descripcion.trim());
        if (falta || !(l.cantidad > 0)) {
            mostrarNotificacion(`Completa la línea ${n + 1} (${falta ? 'qué se cotiza' : 'cantidad'}).`, 'warning');
            return;
        }
    }
    if (!lineasCotizacion.length) { mostrarNotificacion('Agrega al menos una línea.', 'warning'); return; }
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.disabled = true;
    try {
        const res = await fetch(`/reparaciones/${encodeURIComponent(ordenCotizacion.id)}/cotizaciones`, {
            method: 'POST', headers: cabeceraAuth(true),
            body: JSON.stringify({
                items: lineasCotizacion.map(l => ({
                    tipo: l.tipo, servicio_id: l.tipo === 'servicio' ? l.servicio_id : null,
                    codigo: l.tipo === 'repuesto' ? l.codigo : null, descripcion: l.descripcion.trim(),
                    cantidad: l.cantidad, precio_unitario: l.precio_unitario, prioridad: l.prioridad
                })),
                nota: formulario.querySelector('[name=nota]').value.trim(),
                validez_dias: parseInt(formulario.querySelector('[name=validez]').value, 10)
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            mostrarNotificacion(escaparHTML(typeof data.detail === 'string' ? data.detail : 'Revisa los datos de la cotización.'), 'warning');
            return;
        }
        mostrarEnvioCotizacion(data.cotizacion, data.whatsapp_url, data.mensaje);
        cargarVehiculosPendientes('Pendiente');
    } catch (e) {
        mostrarNotificacion('Error de conexión al crear la cotización.', 'error');
    } finally {
        btnOk.disabled = false;
    }
}

// Ventana para mandar el link (recién creada o para reenviar)
function mostrarEnvioCotizacion(cot, whatsappUrl, mensaje) {
    const e = escaparHTML;
    mostrarModal({ tipo: 'success', titulo: `Cotización N° ${cot.id} lista` });
    document.getElementById('modal-mensaje').innerHTML = `
        Total: <b>${dinero(cot.total)}</b> · válida hasta ${fechaCorta(cot.vence)}.
        <div class="cot-envio">
            ${whatsappUrl ? `<a class="btn-whatsapp" href="${e(whatsappUrl)}" target="_blank" rel="noopener">Enviar por WhatsApp</a>`
                          : '<div class="cot-aviso">El cliente no tiene un celular válido registrado: copia el link y envíaselo.</div>'}
            <button type="button" class="dash-chip" onclick='copiarTexto(${valorEnAtributo(mensaje || cot.link)}, this)'>Copiar mensaje con link</button>
        </div>
        <div class="cot-link">${e(cot.link)}</div>`;
}

export async function copiarTexto(texto, boton) {
    try {
        await navigator.clipboard.writeText(texto);
    } catch (e) {
        // Respaldo para navegadores sin acceso al portapapeles
        const t = document.createElement('textarea'); t.value = texto; document.body.appendChild(t); t.select();
        document.execCommand('copy'); t.remove();
    }
    if (boton) { const antes = boton.textContent; boton.textContent = 'Copiado'; setTimeout(() => boton.textContent = antes, 1500); }
}

// Cotizaciones de una orden: estado, respuesta del cliente, reenviar o anular
export async function verCotizacionesOrden(id, placa) {
    let data;
    try {
        const res = await fetch(`/reparaciones/${encodeURIComponent(id)}/cotizaciones`, { headers: cabeceraAuth() });
        data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudieron cargar', mensaje: escaparHTML(err.message) });
        return;
    }
    const e = escaparHTML;
    window._cotizacionesOrden = data.cotizaciones;
    const html = data.cotizaciones.map((c, n) => {
        const estadoTexto = c.estado === 'anulada' ? 'Anulada'
            : (c.vencida ? 'Vencida sin respuesta' : `Esperando respuesta, vence ${fechaCorta(c.vence)}`);
        const acciones = c.estado === 'pendiente' ? `<div class="cot-envio">
                ${!c.vencida ? `<button type="button" class="btn-chico" onclick="reenviarCotizacion(${n})">Reenviar</button>` : ''}
                <button type="button" class="btn-chico" onclick='anularCotizacion(${valorEnAtributo(String(c.id))}, ${valorEnAtributo(id)}, ${valorEnAtributo(placa)})'>Anular</button></div>` : '';
        return respuestaCotizacionHTML({
            id: c.id, total: c.total, total_aprobado: c.total_aprobado, n_items: c.n_items, n_aprobados: c.n_aprobados,
            respondida: c.estado === 'respondida', estadoTexto,
            lineas: c.items.map(i => ({ descripcion: i.descripcion, cantidad: i.cantidad, subtotal: i.subtotal, decision: i.decision })),
            comentario: c.comentario_cliente, aplicada_a_orden: c.aplicada_a_orden, acciones
        });
    }).join('') || '<p class="vacio-vehiculos">Esta orden no tiene cotizaciones.</p>';
    mostrarModal({ tipo: 'info', titulo: `Cotizaciones de ${placa}` });
    document.querySelector('#modal-aviso .modal-caja').classList.add('ancho', 'modal-cot');
    document.getElementById('modal-mensaje').innerHTML = html;
}

export function reenviarCotizacion(n) {
    const c = window._cotizacionesOrden[n];
    mostrarEnvioCotizacion(c, c.whatsapp_url, c.mensaje);
}

export async function anularCotizacion(cotId, ordenId, placa) {
    const res = await fetch(`/cotizaciones/${encodeURIComponent(cotId)}/anular`, { method: 'POST', headers: cabeceraAuth() });
    if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        mostrarNotificacion(escaparHTML(d.detail || 'No se pudo anular.'), 'warning');
    }
    cargarVehiculosPendientes('Pendiente');
    verCotizacionesOrden(ordenId, placa);
}
