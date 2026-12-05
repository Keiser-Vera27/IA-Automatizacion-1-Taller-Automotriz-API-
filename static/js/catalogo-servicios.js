// ==============================================================================
// catalogo-servicios.js
// Catálogo de servicios, materiales por servicio (kits) y garantías del taller.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { mostrarNotificacion } from './chat-geor.js';
import { dinero } from './cuadre-caja.js';
import { cerrarModal, escaparHTML, mostrarModal, valorEnAtributo } from './modal-aviso.js';
import { normalizarTexto, ponerTexto } from './panel-vehiculos.js';
import { aplicarModulos } from './sesion-y-modulos.js';
import { animarCifras } from './tema-y-movimiento.js';

// ==========================================================================
// CATÁLOGO DE SERVICIOS
// ==========================================================================
// ==============================================================================
// MATERIALES POR SERVICIO (kits): editor en el catálogo y vistas en órdenes
// ==============================================================================
export let opcionesInventarioCache = null;

export async function obtenerOpcionesInventario() {
    if (opcionesInventarioCache) return opcionesInventarioCache;
    const res = await fetch('/inventario/opciones', { headers: cabeceraAuth() });
    const data = await res.json().catch(() => ({}));
    opcionesInventarioCache = res.ok ? (data.repuestos || []) : [];
    return opcionesInventarioCache;
}

// Lista de materiales (ventanas de cierre y tarjetas). 'items' con codigo,
// nombre, cantidad, precio_unitario, incluido.
export function listaMaterialesHTML(items, avisos = []) {
    const e = escaparHTML;
    if ((!items || !items.length) && (!avisos || !avisos.length)) return '';
    const filas = (items || []).map(m => `<li>${Number(m.cantidad)} × ${e(m.nombre || m.codigo)} <span class="sub">(${e(m.codigo)})</span>
        <span class="precio-material">${m.incluido ? 'incluido' : dinero((m.precio_unitario || 0) * (m.cantidad || 0))}</span></li>`).join('');
    const alertas = (avisos || []).map(a => `<li>${e(a)}</li>`).join('');
    return `<div class="materiales-orden">
        ${filas ? `<strong>Materiales y repuestos:</strong><ul>${filas}</ul>` : ''}
        ${alertas ? `<ul class="avisos-stock">${alertas}</ul>` : ''}</div>`;
}

// Editor de materiales de un servicio del catálogo
export async function abrirMaterialesServicio(servicioId) {
    const overlay = document.getElementById('modal-aviso');
    const e = escaparHTML;
    let data;
    try {
        const res = await fetch(`/servicios/${encodeURIComponent(servicioId)}/materiales`, { headers: cabeceraAuth() });
        data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudieron cargar los materiales', mensaje: e(err.message) });
        return;
    }
    const opciones = await obtenerOpcionesInventario();
    const sv = data.servicio;

    mostrarModal({ tipo: 'info', titulo: `Materiales: ${sv.nombre}` });
    overlay.dataset.modo = 'formulario';

    const filas = data.materiales.map(m => `<tr>
        <td><b>${e(m.codigo)}</b><div class="sub">${e(m.nombre)} · stock ${m.stock ?? '—'}</div></td>
        <td class="centro">${Number(m.cantidad)}${m.por_cilindro ? ' <span class="sub">por cilindro</span>' : ''}</td>
        <td>${m.modelo ? e(m.modelo) : '<span class="sub">Todos</span>'}</td>
        <td class="centro"><button type="button" class="btn-icono-eliminar" title="Quitar" aria-label="Quitar"
            onclick='quitarMaterialServicio(${valorEnAtributo(String(sv.id))}, ${valorEnAtributo(String(m.id))})'><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button></td></tr>`).join('');

    document.getElementById('modal-mensaje').innerHTML = `
        Se descuentan solos del inventario cada vez que se registra este servicio en una orden.
        Los de <b>“Todos”</b> se usan en cualquier vehículo; los de un modelo, solo si el vehículo coincide
        (la variante más específica gana, ej. “Spark GT” antes que “Spark”).
        <div class="tabla-scroll"><table class="tabla-caja tabla-materiales">
            <thead><tr><th>Material</th><th style="text-align:center;">Cantidad</th><th>Vehículo</th><th></th></tr></thead>
            <tbody>${filas || '<tr><td colspan="4" class="vacio">Este servicio aún no tiene materiales.</td></tr>'}</tbody>
        </table></div>
        <label class="check-incluidos">
            <input type="checkbox" id="chk-materiales-incluidos" ${sv.materiales_incluidos ? 'checked' : ''}
                   onchange='cambiarMaterialesIncluidos(${valorEnAtributo(String(sv.id))}, this.checked)'>
            <span>Los materiales van <b>incluidos en el precio</b> del servicio (si lo desmarcas, se cobran aparte y se suman al total)</span>
        </label>`;

    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = `
        <div class="fila-nuevo-material">
            <label class="campo-faltante"><span class="campo-etiqueta">Código del inventario</span>
                <input name="codigo" list="lista-inventario-materiales" placeholder="Ej. #O01" autocomplete="off" required>
                <datalist id="lista-inventario-materiales">${opciones.map(o => `<option value="${e(o.codigo)}">${e(o.nombre)} (stock ${o.cantidad ?? 0})</option>`).join('')}</datalist>
                <span class="campo-aviso" hidden>Este dato es obligatorio</span></label>
            <label class="campo-faltante"><span class="campo-etiqueta">Cantidad</span>
                <input name="cantidad" type="number" min="1" step="1" inputmode="numeric" placeholder="Ej. 2" required>
                <span class="campo-aviso" hidden>Este dato es obligatorio</span></label>
        </div>
        <label class="campo-faltante"><span class="campo-etiqueta">Solo para el modelo (vacío = todos los vehículos)</span>
            <input name="modelo" placeholder="Ej. Spark, D-Max 3.0" autocomplete="off"></label>
        <label class="check-incluidos"><input type="checkbox" name="por_cilindro">
            <span>Cantidad <b>por cilindro</b> (ej. 2 o-rings por inyector: se multiplica por los cilindros del motor)</span></label>`;
    formulario.hidden = false;

    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.textContent = 'Cerrar';
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); cargarServicios(); };

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Agregar material';
    btnOk.onclick = async () => {
        const codigo = formulario.querySelector('[name=codigo]');
        const cantidad = formulario.querySelector('[name=cantidad]');
        let ok = true;
        [codigo, cantidad].forEach(c => {
            const falta = !c.value.trim() || (c === cantidad && !(parseInt(c.value, 10) >= 1));
            c.classList.toggle('invalido', falta);
            c.closest('.campo-faltante').querySelector('.campo-aviso').hidden = !falta;
            if (falta) ok = false;
        });
        if (!ok) return;
        btnOk.disabled = true;
        try {
            const res = await fetch(`/servicios/${encodeURIComponent(sv.id)}/materiales`, {
                method: 'POST', headers: cabeceraAuth(true),
                body: JSON.stringify({
                    codigo: codigo.value.trim(), cantidad: parseInt(cantidad.value, 10),
                    por_cilindro: formulario.querySelector('[name=por_cilindro]').checked,
                    modelo: formulario.querySelector('[name=modelo]').value.trim()
                })
            });
            const r = await res.json().catch(() => ({}));
            if (!res.ok) {
                mostrarNotificacion(escaparHTML(typeof r.detail === 'string' ? r.detail : `Error ${res.status}`), "warning");
                return;
            }
            abrirMaterialesServicio(sv.id);   // recarga la lista
        } finally {
            btnOk.disabled = false;
        }
    };
    setTimeout(() => formulario.querySelector('[name=codigo]').focus(), 50);
}

export async function quitarMaterialServicio(servicioId, materialId) {
    const res = await fetch(`/servicios/${encodeURIComponent(servicioId)}/materiales/${encodeURIComponent(materialId)}`,
                            { method: 'DELETE', headers: cabeceraAuth() });
    if (!res.ok) mostrarNotificacion("No se pudo quitar el material.", "warning");
    abrirMaterialesServicio(servicioId);
}

export async function cambiarMaterialesIncluidos(servicioId, incluidos) {
    const res = await fetch(`/servicios/${encodeURIComponent(servicioId)}/materiales-config`, {
        method: 'PATCH', headers: cabeceraAuth(true), body: JSON.stringify({ materiales_incluidos: incluidos })
    });
    if (!res.ok) mostrarNotificacion("No se pudo guardar el cambio.", "warning");
}

// ==============================================================================
// CATÁLOGO DE SERVICIOS + GARANTÍAS (cada taller define las suyas)
// Nota: antes había dos copias de guardarServicio/eliminarServicio y las de
// abajo usaban una clave de token equivocada ('as_token'), así que agregar y
// eliminar servicios fallaba sin avisar. Queda una sola versión.
// ==============================================================================
let garantiaTallerActual = { dias: 30, km: 1000 };

function textoGarantia(dias, km) {
    if (dias === 0) return 'Sin garantía';
    const partes = [`${dias} días`];
    if (km) partes.push(`${Number(km).toLocaleString('es-EC')} km`);
    return partes.join(' o ');
}

export function cabeceraAuth(json = false) {
    const h = { 'Authorization': `Bearer ${localStorage.getItem("taller_token")}` };
    if (json) h['Content-Type'] = 'application/json';
    return h;
}

let serviciosCatalogo = [];   // última lista recibida de /servicios (se filtra en pantalla)

export async function cargarServicios() {
    if (!localStorage.getItem("taller_token")) return;
    try {
        const res = await fetch("/servicios", { headers: cabeceraAuth() });
        const data = await res.json();
        garantiaTallerActual = data.garantia_defecto || garantiaTallerActual;
        serviciosCatalogo = data.servicios || [];

        // Garantía por defecto del taller (la define el dueño)
        const nota = document.getElementById('nota-garantia-defecto');
        if (nota) {
            nota.innerHTML = `
                <div class="srv-garantia-valor">${textoGarantia(garantiaTallerActual.dias, garantiaTallerActual.km)}</div>
                <p>Se aplica a los servicios que no tienen garantía propia. En cada trabajo también puedes indicarla al cerrar
                (ej. "...se le dio garantía de 3 meses"), y esa tiene prioridad.</p>
                <button type="button" class="btn-chico" onclick="editarGarantiaTaller()">Cambiar garantía</button>`;
        }
        pintarServicios();
    } catch (error) {
        console.error("Error cargando servicios:", error);
    }
}

// Cifras del catálogo y tabla (filtrada por el buscador de la vista)
export function pintarServicios() {
    const e = escaparHTML;
    const servicios = serviciosCatalogo;
    const conMateriales = servicios.filter(s => s.n_materiales).length;
    const precios = servicios.map(s => Number(s.precio_base || 0));
    const propias = servicios.filter(s => s.garantia_dias !== null && s.garantia_dias !== undefined).length;
    const cifra = (clase, etiqueta, valor, icono, modulo = '') => `
        <div class="veh-cifra ${clase}" ${modulo ? `data-modulo="${modulo}"` : ''}>
            <span class="veh-cifra-icono" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24">${icono}</svg></span>
            <div><div class="veh-cifra-etiqueta">${etiqueta}</div><div class="veh-cifra-valor">${valor}</div></div>
        </div>`;
    const cifras = document.getElementById('srv-cifras');
    if (cifras) cifras.innerHTML = [
        cifra('', 'Servicios en el catálogo', servicios.length, '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>'),
        cifra('lila', 'Precio promedio', precios.length ? dinero(precios.reduce((a, b) => a + b, 0) / precios.length) : '—', '<path d="M12 3v18M16.5 7.5C16 6 14.4 5 12 5c-2.8 0-4.5 1.3-4.5 3.2 0 4.6 9 2.5 9 7 0 2-1.8 3.3-4.5 3.3-2.5 0-4.2-1-4.8-2.6"/>'),
        cifra('menta', 'Con garantía propia', propias, '<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/><path d="m9 12 2 2 4-4"/>'),
        cifra('ambar', 'Con materiales', conMateriales, '<path d="M21 8l-9-5-9 5 9 5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>', 'materiales_servicio')
    ].join('');
    animarCifras(cifras);

    const q = normalizarTexto(document.getElementById('buscar-servicio')?.value || '');
    const visibles = q ? servicios.filter(s => normalizarTexto(s.nombre_servicio).includes(q)) : servicios;
    ponerTexto('srv-conteo', servicios.length ? (q ? `${visibles.length} de ${servicios.length}` : `${servicios.length} ${servicios.length === 1 ? 'servicio' : 'servicios'}`) : '');

    const tbody = document.getElementById('tabla-servicios');
    if (!servicios.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="vacio">Aún no hay servicios. Agrega el primero con el formulario de la derecha.</td></tr>';
    } else if (!visibles.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="vacio">Ningún servicio coincide con "${e(document.getElementById('buscar-servicio').value.trim())}".</td></tr>`;
    } else {
        const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
        tbody.innerHTML = visibles.map(s => {
            const propia = s.garantia_dias !== null && s.garantia_dias !== undefined;
            const dias = propia ? s.garantia_dias : garantiaTallerActual.dias;
            const km = (s.garantia_km !== null && s.garantia_km !== undefined) ? s.garantia_km : garantiaTallerActual.km;
            const id = JSON.stringify(String(s.id));
            return `
                <tr>
                    <td><div class="srv-nombre">
                        <span class="srv-inicial" aria-hidden="true">${e(String(s.nombre_servicio || '?').trim().charAt(0).toUpperCase())}</span>
                        <b>${e(s.nombre_servicio)}</b>
                    </div></td>
                    <td class="num srv-precio">${dinero(s.precio_base || 0)}</td>
                    <td class="srv-garantia-celda">
                        ${icono('<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/>').replace('class="icono"', 'class="icono srv-garantia-icono"')}
                        <span class="srv-garantia-texto">${e(textoGarantia(dias, km))}</span>
                        <span class="srv-origen ${propia ? 'propia' : ''}">${propia ? 'Propia' : 'Del taller'}</span>
                    </td>
                    <td data-modulo="materiales_servicio">
                        <button type="button" class="btn-chico ${s.n_materiales ? 'con-datos' : ''}" onclick='abrirMaterialesServicio(${id})'>
                            ${icono('<path d="M21 8l-9-5-9 5 9 5z"/><path d="M3 8v8l9 5 9-5V8"/>')}${s.n_materiales ? `${s.n_materiales} ${s.n_materiales === 1 ? 'material' : 'materiales'}` : '<span class="srv-mas" aria-hidden="true">+ </span>Agregar'}</button>
                    </td>
                    <td class="centro srv-acciones">
                        <button type="button" class="btn-icono" title="Editar garantía" aria-label="Editar garantía de ${e(s.nombre_servicio)}"
                            onclick='editarGarantiaServicio(${id}, ${valorEnAtributo(s.nombre_servicio)}, ${valorEnAtributo(s.garantia_dias)}, ${valorEnAtributo(s.garantia_km)})'>
                            ${icono('<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M14 6l4 4"/>')}</button>
                        <button type="button" class="btn-icono peligro" title="Eliminar" aria-label="Eliminar ${e(s.nombre_servicio)}" onclick='eliminarServicio(${id})'>
                            ${icono('<path d="M4 7h16"/><path d="M18 7l-1 13a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L6 7"/><path d="M10 11v6M14 11v6"/><path d="M9 7V4h6v3"/>')}</button>
                    </td>
                </tr>`;
        }).join('');
    }
    aplicarModulos();   // oculta la columna y la cifra de materiales si el plan no la incluye
}

// Botón "Nuevo servicio" de la cabecera: en escritorio lleva al formulario de la derecha;
// en el celular abre el mismo formulario como hoja inferior
const esCelularServicios = () => window.matchMedia('(max-width: 767px)').matches;

export function enfocarNuevoServicio() {
    const input = document.getElementById('nuevo-servicio-nombre');
    if (!input) return;
    if (esCelularServicios()) { abrirHojaServicio(); return; }
    input.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setTimeout(() => input.focus(), 250);
}

function abrirHojaServicio() {
    document.getElementById('vista-servicios').classList.add('hoja-abierta');
    document.body.classList.add('sin-desplazamiento');
    setTimeout(() => document.getElementById('nuevo-servicio-nombre')?.focus(), 280);
}

export function cerrarHojaServicio() {
    document.getElementById('vista-servicios')?.classList.remove('hoja-abierta');
    document.body.classList.remove('sin-desplazamiento');
}

// Lee un número entero opcional de un input (vacío -> null)
function enteroOpcional(id) {
    const v = document.getElementById(id).value.trim();
    return v === '' ? null : Math.max(0, parseInt(v, 10));
}

export async function guardarServicio() {
    const nombre = document.getElementById('nuevo-servicio-nombre').value.trim();
    const precio = document.getElementById('nuevo-servicio-precio').value;
    if (!nombre || precio === '' || isNaN(parseFloat(precio))) {
        mostrarModal({ tipo: 'warning', titulo: 'Faltan datos', mensaje: 'Ingresa el nombre del servicio y un precio válido.' });
        return;
    }
    try {
        const res = await fetch("/servicios", {
            method: "POST",
            headers: cabeceraAuth(true),
            body: JSON.stringify({
                nombre_servicio: nombre,
                precio_base: parseFloat(precio),
                garantia_dias: enteroOpcional('nuevo-servicio-garantia-dias'),
                garantia_km: enteroOpcional('nuevo-servicio-garantia-km')
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            mostrarModal({ tipo: 'error', titulo: 'No se pudo agregar', mensaje: escaparHTML(typeof err.detail === 'string' ? err.detail : `Error ${res.status}`) });
            return;
        }
        ['nuevo-servicio-nombre', 'nuevo-servicio-precio', 'nuevo-servicio-garantia-dias', 'nuevo-servicio-garantia-km']
            .forEach(id => document.getElementById(id).value = '');
        cerrarHojaServicio();   // en el celular se cierra la hoja al agregar
        cargarServicios();
    } catch (error) {
        mostrarNotificacion("Error de conexión al guardar el servicio.", "error");
    }
}

// Pide confirmación en el modal (en lugar del confirm() del navegador) y luego elimina
export function eliminarServicio(id) {
    const sv = serviciosCatalogo.find(x => String(x.id) === String(id));
    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'warning', titulo: 'Eliminar servicio',
        mensaje: `<b>${escaparHTML(sv?.nombre_servicio || 'Este servicio')}</b> saldrá del catálogo y Geor IA dejará de usar su precio. Las órdenes ya registradas no cambian.` });
    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Eliminar';
    btnOk.onclick = () => { cerrarModal(); eliminarServicioConfirmado(id); };
}

async function eliminarServicioConfirmado(id) {
    try {
        const res = await fetch(`/servicios/${encodeURIComponent(id)}`, { method: "DELETE", headers: cabeceraAuth() });
        if (res.ok) cargarServicios();
        else mostrarModal({ tipo: 'error', titulo: 'No se pudo eliminar', mensaje: `Error ${res.status}` });
    } catch (error) {
        mostrarNotificacion("Error de conexión al eliminar el servicio.", "error");
    }
}

// Modal genérico para editar días/km de garantía
function abrirModalGarantia({ titulo, descripcion, dias, km, permitirVacio, alGuardar }) {
    const overlay = document.getElementById('modal-aviso');
    mostrarModal({ tipo: 'info', titulo });
    overlay.dataset.modo = 'formulario';
    document.getElementById('modal-mensaje').innerHTML = descripcion;

    const valor = v => (v === null || v === undefined) ? '' : v;
    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = `
        <label class="campo-faltante">
            <span class="campo-etiqueta">Garantía en días (0 = sin garantía)</span>
            <input name="dias" type="number" min="0" inputmode="numeric" value="${valor(dias)}" placeholder="${permitirVacio ? 'Vacío = la del taller' : 'Ej. 30'}">
            <span class="campo-aviso" hidden>Ingresa un número de días</span>
        </label>
        <label class="campo-faltante">
            <span class="campo-etiqueta">Garantía en kilómetros (0 = sin límite de km)</span>
            <input name="km" type="number" min="0" inputmode="numeric" value="${valor(km)}" placeholder="${permitirVacio ? 'Vacío = la del taller' : 'Ej. 1000'}">
            <span class="campo-aviso" hidden>Ingresa un número de kilómetros</span>
        </label>`;
    formulario.hidden = false;

    const btnCancelar = document.getElementById('modal-btn-cancelar');
    btnCancelar.hidden = false;
    btnCancelar.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };

    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Guardar';
    btnOk.onclick = async () => {
        const campos = { dias: formulario.querySelector('[name=dias]'), km: formulario.querySelector('[name=km]') };
        const datos = {};
        let ok = true;
        for (const [k, input] of Object.entries(campos)) {
            const v = input.value.trim();
            const falta = !permitirVacio && v === '';
            input.classList.toggle('invalido', falta);
            input.closest('.campo-faltante').querySelector('.campo-aviso').hidden = !falta;
            if (falta) ok = false;
            datos[k] = v === '' ? null : Math.max(0, parseInt(v, 10));
        }
        if (!ok) return;
        btnOk.disabled = true;
        try {
            await alGuardar(datos);
        } finally {
            btnOk.disabled = false;
        }
    };
    setTimeout(() => formulario.querySelector('input').focus(), 50);
}

export function editarGarantiaTaller() {
    abrirModalGarantia({
        titulo: 'Garantía por defecto del taller',
        descripcion: 'Se aplica a todos los servicios que no tienen una garantía propia. Solo afecta a los trabajos que se cierren desde ahora.',
        dias: garantiaTallerActual.dias, km: garantiaTallerActual.km, permitirVacio: false,
        alGuardar: async (d) => {
            const res = await fetch('/garantia-taller', { method: 'PUT', headers: cabeceraAuth(true), body: JSON.stringify(d) });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) { mostrarModal({ tipo: 'error', titulo: 'No se pudo guardar', mensaje: escaparHTML(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`) }); return; }
            mostrarModal({ tipo: 'success', titulo: 'Garantía actualizada', mensaje: `Nueva garantía por defecto: <b>${textoGarantia(d.dias, d.km)}</b>.` });
            cargarServicios();
        }
    });
}

export function editarGarantiaServicio(id, nombre, dias, km) {
    abrirModalGarantia({
        titulo: 'Garantía del servicio',
        descripcion: `<div class="resumen-orden">${escaparHTML(nombre)}</div>Déjalo vacío para usar la garantía por defecto del taller (${textoGarantia(garantiaTallerActual.dias, garantiaTallerActual.km)}).`,
        dias, km, permitirVacio: true,
        alGuardar: async (d) => {
            const res = await fetch(`/servicios/${encodeURIComponent(id)}/garantia`, {
                method: 'PATCH', headers: cabeceraAuth(true),
                body: JSON.stringify({ garantia_dias: d.dias, garantia_km: d.km })
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) { mostrarModal({ tipo: 'error', titulo: 'No se pudo guardar', mensaje: escaparHTML(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`) }); return; }
            const overlay = document.getElementById('modal-aviso'); overlay.dataset.modo = ''; cerrarModal();
            cargarServicios();
        }
    });
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Escape cierra la hoja; al pasar a escritorio también se cierra
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && document.getElementById('vista-servicios')?.classList.contains('hoja-abierta')) cerrarHojaServicio();
    });

    window.matchMedia('(max-width: 767px)').addEventListener?.('change', ev => { if (!ev.matches) cerrarHojaServicio(); });
}
