// ==============================================================================
// panel-vehiculos.js
// Panel de vehículos en el taller: tarjetas, filtros e imágenes de los modelos.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { distintivoAlertaHTML } from './alertas-clientes.js';
import { mostrarNotificacion, usarPlaca } from './chat-geor.js';
import { trabajosTarjetaHTML } from './cierre-ordenes.js';
import { estadoCotizacionHTML } from './cotizaciones.js';
import { dinero } from './cuadre-caja.js';
import { escaparHTML, valorEnAtributo } from './modal-aviso.js';
import { cerrarSesion, moduloActivo } from './sesion-y-modulos.js';
import { animarCifras } from './tema-y-movimiento.js';

// ==============================================================================
// GESTIÓN DEL PANEL VISUAL DE VEHÍCULOS
// ==============================================================================

export let filtroEstadoActual = 'Pendiente'; 

export async function cargarVehiculosPendientes(estadoFiltro = 'Pendiente') {
    filtroEstadoActual = estadoFiltro;
    const token = localStorage.getItem("taller_token");
    if (!token) return;

    // Botones del filtro "En el taller / Entregados hoy"
    const btnPend = document.getElementById('filtro-pendiente');
    const btnTerm = document.getElementById('filtro-terminado');
    if (btnPend) btnPend.setAttribute('aria-pressed', String(estadoFiltro === 'Pendiente'));
    if (btnTerm) btnTerm.setAttribute('aria-pressed', String(estadoFiltro === 'Terminado'));

    try {
        const response = await fetch('/vehiculos-pendientes', {
            headers: { 'Authorization': `Bearer ${token}` }
        });

        // Cierre automático si el token expiró
        if (response.status === 401) {
            cerrarSesion();
            mostrarNotificacion("Tu sesión ha caducado por seguridad. Por favor, inicia sesión nuevamente.", "warning");
            return;
        }

        if (!response.ok) return;
        const data = await response.json();
        const container = document.getElementById('panel-vehiculos-pendientes-container');
        if (!container) return;

        const listaVehiculos = data.vehiculos || [];
        // "Entregados hoy" también muestra los cerrados sin cobro del día
        const enTaller = listaVehiculos.filter(v => v.estado === 'Pendiente');
        const entregados = listaVehiculos.filter(v => v.estado === 'Terminado' || v.estado === 'Cerrado sin cobro');
        const vehiculosFiltrados = estadoFiltro === 'Terminado' ? entregados : enTaller;

        // Cifras del saludo y conteo del encabezado
        ultimosVehiculos = listaVehiculos;
        ponerTexto('cifra-taller', String(enTaller.length));
        ponerTexto('cifra-entregados', String(entregados.filter(v => v.estado === 'Terminado').length));
        const conteo = document.getElementById('conteo-taller');
        if (conteo) conteo.textContent = vehiculosFiltrados.length ? String(vehiculosFiltrados.length) : '';
        const titulo = document.getElementById('titulo-taller');
        if (titulo && titulo.firstChild) titulo.firstChild.textContent = estadoFiltro === 'Terminado' ? 'Entregados hoy' : 'En el taller';

        // Imágenes de modelos disponibles (se carga una sola vez)
        await cargarManifiestoVehiculos();

        if (!vehiculosFiltrados.length) {
            container.innerHTML = estadoFiltro === 'Terminado'
                ? `<div class="vacio-taller"><div class="simbolo">${ICONO_VEHICULO}</div>
                     <b>Todavía no hay entregas hoy</b>
                     <p>Cuando cierres una orden con Geor IA aparecerá aquí.</p></div>`
                : `<div class="vacio-taller"><div class="simbolo">${ICONO_VEHICULO}</div>
                     <b>No hay vehículos en el taller</b>
                     <p>Cuando registres un ingreso con Geor IA aparecerá aquí con su placa.</p>
                     <button type="button" class="btn-chico" onclick="usarSugerencia('Entró ')">Registrar un ingreso</button></div>`;
            return;
        }

        // El vehículo destacado: el que se eligió (o del que se habla); si no, el que ingresó último
        const ordenados = [...vehiculosFiltrados].sort((a, b) => String(b.fecha_hora || '').localeCompare(String(a.fecha_hora || '')));
        let destacado = ordenados.find(v => String(v.id) === String(vehiculoDestacadoId)) || ordenados[0];
        vehiculoDestacadoId = destacado.id;
        const resto = ordenados.filter(v => v !== destacado);

        // En el celular todos se muestran como tarjetas grandes en un carrusel;
        // en escritorio, el destacado es grande y el resto va en lista compacta.
        container.innerHTML = tarjetaVehiculoHTML(destacado, true)
            + resto.map(v => `<div class="solo-carrusel">${tarjetaVehiculoHTML(v, false)}</div>`).join('')
            + `<div class="lista-taller">${resto.map(filaVehiculoHTML).join('')}</div>`;
    } catch (e) {
        console.error("Error al cargar vehículos:", e);
    }
}

// --------------------------------------------------------------------------
// TARJETAS DE VEHÍCULO (estilo Uber: escenario con la imagen del modelo)
// --------------------------------------------------------------------------
let vehiculoDestacadoId = null;
export let ultimosVehiculos = [];
const ICONO_VEHICULO = '<svg class="icono" viewBox="0 0 24 24" style="width:24px;height:24px"><rect x="3" y="7" width="18" height="10" rx="2"/><path d="M3 10.5h18M7 14h4"/></svg>';
const ICONO_CHAT = '<svg class="icono" viewBox="0 0 24 24"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg>';

export function ponerTexto(id, texto) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = texto;
    // Las cifras del día (en el taller, entregados, cobrado) cuentan hasta su valor
    if (id.startsWith('cifra-')) animarCifras(el.parentElement, '#' + id);
}

// "hace 20 min", "hace 5 h", "ayer", "hace 3 días"
function haceCuanto(fecha) {
    if (!fecha) return '';
    const t = new Date(fecha).getTime();
    if (isNaN(t)) return '';
    const min = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (min < 1) return 'recién';
    if (min < 60) return `hace ${min} min`;
    const h = Math.round(min / 60);
    if (h < 24) return `hace ${h} h`;
    const d = Math.round(h / 24);
    return d === 1 ? 'ayer' : `hace ${d} días`;
}

// Estado visible de la orden y cuántos tramos del recorrido van hechos
// (ingreso, cotización, entrega). Solo usa estados que existen en el sistema.
function estadoOrden(v) {
    const c = v.cotizacion;
    const conCotizacion = moduloActivo('cotizaciones');
    const tramos = conCotizacion ? 3 : 2;
    if (v.estado === 'Terminado') return { texto: 'Entregado', clase: 'estado-terminado', hechos: tramos, tramos, entregado: true };
    if (v.estado === 'Cerrado sin cobro') return { texto: 'Cerrado sin cobro', clase: 'estado-sin-cobro', hechos: tramos, tramos, entregado: false };
    if (c && c.estado === 'respondida' && c.n_aprobados) return { texto: 'Cotización aprobada', clase: 'estado-terminado', hechos: 2, tramos };
    if (c && c.estado === 'respondida') return { texto: 'Cotización rechazada', clase: 'estado-sin-cobro', hechos: 1, tramos };
    if (c && !c.vencida) return { texto: 'Cotización enviada', clase: 'estado-info', hechos: 1, tramos };
    return { texto: 'En trabajo', clase: 'estado-pendiente', hechos: 1, tramos };
}

function recorridoHTML(est) {
    const tramos = Array.from({ length: est.tramos }, (_, i) => `<span class="${i < est.hechos ? 'si' : ''}"></span>`).join('');
    const nombres = est.tramos === 3 ? ['Ingreso', 'Cotización', 'Entrega'] : ['Ingreso', 'Entrega'];
    return `<div><div class="recorrido ${est.entregado ? 'entregado' : ''}" aria-hidden="true">${tramos}</div>
        <div class="recorrido-leyenda">${nombres.map(n => `<span>${n}</span>`).join('')}</div></div>`;
}

// Escenario con la imagen del modelo; si no hay imagen, la placa ocupa su lugar
function escenaVehiculoHTML(v, est) {
    const e = escaparHTML;
    const img = imagenVehiculo(v);
    const placa = e(v.vehiculo || 'S/C');
    return `<div class="tv-escena ${img ? '' : 'sin-imagen'}" data-placa="${placa}"
                 onclick='mencionarVehiculo(${valorEnAtributo(String(v.id))})' title="Hablar de este vehículo con Geor IA">
        <span class="badge-estado ${est.clase} flotante-izq">${e(est.texto)}</span>
        ${v.fecha_hora ? `<span class="flotante-der">Ingresó ${e(haceCuanto(v.fecha_hora))}</span>` : ''}
        ${img ? `<img src="${e(img)}" alt="${e(v.modelo || 'Vehículo')}" loading="lazy" onerror="imagenVehiculoFallo(this)">`
              : `<div class="respaldo"><span class="placa">${placa}</span></div>`}
    </div>`;
}

// Si la imagen no carga, se muestra la placa
export function imagenVehiculoFallo(img) {
    const escena = img.parentElement;
    escena.classList.add('sin-imagen');
    const div = document.createElement('div');
    div.className = 'respaldo';
    const placa = document.createElement('span');
    placa.className = 'placa';
    placa.textContent = escena.dataset.placa;
    div.appendChild(placa);
    escena.appendChild(div);
    img.remove();
}

function tarjetaVehiculoHTML(v, destacada) {
    const e = escaparHTML;
    const est = estadoOrden(v);
    const img = imagenVehiculo(v);
    const color = colorVehiculo(v.color);
    const id = e(String(v.id));
    const placa = e(v.vehiculo || '');
    const cliente = e(v.cliente || '');

    // Detalles de la orden (texto de la BD siempre escapado)
    const detalles = [];
    if (v.estado === 'Pendiente') detalles.push(['Motivo', v.motivo || 'No especificado']);
    if (v.estado === 'Terminado') detalles.push(['Cobro', `${dinero(v.cobro || 0)} (${v.metodo_pago || 'Efectivo'})`]);
    if (v.estado === 'Cerrado sin cobro') detalles.push(['Motivo de cierre', v.motivo_cierre || '-']);
    if (v.oficial) detalles.push(['Técnico', v.oficial]);
    if (v.kilometraje) detalles.push(['Kilometraje', `${Number(v.kilometraje).toLocaleString('es-EC')} km`]);
    if (v.telefono) detalles.push(['Teléfono', null, `<a href="tel:${e(v.telefono)}" class="link-telefono" onclick="event.stopPropagation()">${e(v.telefono)}</a>`]);
    if (v.detalle_cierre) detalles.push(['Detalle', v.detalle_cierre]);

    // Acciones: las mismas de antes, con los mismos manejadores
    const acciones = [];
    acciones.push(`<button type="button" class="btn-chico principal" onclick='mencionarVehiculo(${valorEnAtributo(String(v.id))})'>${ICONO_CHAT}En el chat</button>`);
    if (v.vehiculo && v.vehiculo !== 'S/C') acciones.push(`<button type="button" class="btn-chico" title="Ver todo el historial de este vehículo"
        onclick='event.stopPropagation(); abrirFichaVehiculo(${valorEnAtributo(v.vehiculo)})'>Ficha</button>`);
    if (v.estado === 'Pendiente' && moduloActivo('cotizaciones')) acciones.push(`<button type="button" class="btn-chico" title="Armar una cotización para que el cliente la apruebe"
        data-id="${id}" data-placa="${placa}" data-cliente="${cliente}" onclick="event.stopPropagation(); abrirCotizador(this)">Cotizar</button>`);
    if (v.estado === 'Terminado') {
        const datosVehiculoStr = JSON.stringify(v).replace(/'/g, "&apos;").replace(/"/g, "&quot;");
        acciones.push(`<button type="button" class="btn-chico" onclick="event.stopPropagation(); generarComprobantePNG('${datosVehiculoStr}')">Descargar orden</button>`);
    }
    if (v.estado === 'Pendiente') acciones.push(`<button type="button" class="btn-chico" style="margin-left:auto" title="Cerrar la orden sin cobro (garantía, sin presupuesto...)"
        data-id="${id}" data-placa="${placa}" data-cliente="${cliente}" onclick="event.stopPropagation(); abrirCerrarOrden(this)">Cerrar orden</button>`);
    if (v.estado === 'Terminado' || v.estado === 'Cerrado sin cobro') acciones.push(`<button type="button" class="btn-chico" style="margin-left:auto" title="Volver a abrir esta orden (cerrada por error)"
        data-id="${id}" data-placa="${placa}" onclick="event.stopPropagation(); abrirReabrirOrden(this)">Reabrir</button>`);

    const anio = v.anio ? ` <span class="anio">${e(v.anio)}</span>` : '';
    const extra = [
        v.estado === 'Pendiente' ? trabajosTarjetaHTML(v) : '',
        v.estado === 'Pendiente' ? estadoCotizacionHTML(v) : '',
        marcaGarantia(v.garantia_previa)
    ].join('');

    return `<article class="tv ${destacada ? 'destacada' : ''}" data-id="${id}">
        ${escenaVehiculoHTML(v, est)}
        <div class="tv-datos">
            <div class="tv-fila">
                <div style="min-width:0">
                    <div class="tv-modelo">${e(v.modelo || 'Modelo sin registrar')}${anio}</div>
                    ${v.alerta ? `<div class="tv-alerta">${distintivoAlertaHTML(v.alerta)}</div>` : ''}
                    <div class="tv-sub">
                        ${color ? `<span><span class="color-veh" style="background:${color.tono}"></span>${e(v.color)}</span>` : ''}
                        <span class="${color ? 'separado' : ''}">${cliente || 'Cliente sin nombre'}</span>
                        <span class="separado">Orden N° ${id}</span>
                    </div>
                </div>
                ${img ? `<span class="placa chica">${placa}</span>` : ''}
            </div>
            ${recorridoHTML(est)}
            ${detalles.length ? `<dl class="tv-detalle">${detalles.map(([dt, dd, html]) =>
                `<div><dt>${e(dt)}</dt><dd>${html || e(dd)}</dd></div>`).join('')}</dl>` : ''}
            <div class="tv-extra">${extra}</div>
            <div class="tv-acciones">${acciones.join('')}</div>
        </div>
    </article>`;
}

// Fila compacta (escritorio): miniatura del modelo, datos y estado
function filaVehiculoHTML(v) {
    const e = escaparHTML;
    const est = estadoOrden(v);
    const img = imagenVehiculo(v);
    const placa = e(v.vehiculo || 'S/C');
    return `<button type="button" class="tv-fila-lista" onclick='destacarVehiculo(${valorEnAtributo(String(v.id))})'
                title="Ver detalles de ${placa}">
        <span class="mini" data-placa="${placa}">${img
            ? `<img src="${e(img)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'placa chica',textContent:this.parentElement.dataset.placa}))">`
            : `<span class="placa chica">${placa}</span>`}</span>
        <span style="min-width:0">
            <span class="t" style="display:block">${e(v.modelo || 'Modelo sin registrar')}</span>
            <span class="s" style="display:block">${img ? `${placa}, ` : ''}${e(v.cliente || 'Cliente sin nombre')}</span>
        </span>
        <span class="lado">
            ${distintivoAlertaHTML(v.alerta)}
            <span class="badge-estado ${est.clase}">${e(est.texto)}</span>
            ${v.fecha_hora ? `<span class="hace">${e(haceCuanto(v.fecha_hora))}</span>` : ''}
        </span>
    </button>`;
}

// Pasa un vehículo de la lista a la tarjeta destacada
export function destacarVehiculo(id) {
    vehiculoDestacadoId = id;
    cargarVehiculosPendientes(filtroEstadoActual);
}

// Tocar un vehículo lo pone como contexto de la conversación con Geor IA
export function mencionarVehiculo(id) {
    const v = ultimosVehiculos.find(x => String(x.id) === String(id));
    if (!v) return;
    if (String(vehiculoDestacadoId) !== String(id)) destacarVehiculo(id);
    usarPlaca(v.vehiculo, v);
}

// --------------------------------------------------------------------------
// IMÁGENES DE LOS MODELOS (galería propia en /web/vehiculos)
// manifest.json dice qué modelos y colores hay; la búsqueda es:
//   modelo exacto en su color -> modelo en blanco -> tipo de carrocería -> placa
// --------------------------------------------------------------------------
let manifiestoVehiculos = null;

export async function cargarManifiestoVehiculos() {
    if (manifiestoVehiculos) return manifiestoVehiculos;
    try {
        const res = await fetch('vehiculos/manifest.json', { cache: 'no-cache' });
        manifiestoVehiculos = res.ok ? await res.json() : {};
    } catch (e) {
        manifiestoVehiculos = {};
    }
    return manifiestoVehiculos;
}

// Colores en español -> color de la galería y tono del punto de color
// palabra del color -> [color de la galería de imágenes (o null), tono del punto de color]
// Incluye las formas en femenino ("blanca", "negra") porque así se escriben muchos registros.
const COLORES_VEHICULO = {
    blanco: ['blanco', '#E9E9EC'], blanca: ['blanco', '#E9E9EC'], perla: ['blanco', '#EDEAE2'], crema: ['blanco', '#E8E0CC'],
    negro: ['negro', '#1B1B1F'], negra: ['negro', '#1B1B1F'],
    gris: ['gris', '#6E727A'], grafito: ['gris', '#4A4D53'], plomo: ['gris', '#6E727A'],
    plata: ['plata', '#A9ADB4'], plateado: ['plata', '#A9ADB4'], plateada: ['plata', '#A9ADB4'],
    rojo: ['rojo', '#C8323B'], roja: ['rojo', '#C8323B'], vino: ['rojo', '#7A1F2B'], guinda: ['rojo', '#7A1F2B'], granate: ['rojo', '#7A1F2B'],
    azul: ['azul', '#2C55B8'], celeste: ['azul', '#6FA8DC'], turquesa: ['azul', '#2FA4A9'],
    amarillo: ['amarillo', '#E8C33A'], amarilla: ['amarillo', '#E8C33A'],   // taxis
    verde: [null, '#2F7D4F'], naranja: [null, '#E07B2C'], anaranjado: [null, '#E07B2C'], anaranjada: [null, '#E07B2C'],
    cafe: [null, '#6B4A33'], marron: [null, '#6B4A33'], beige: [null, '#CDB99A'],
    dorado: [null, '#B8975A'], dorada: [null, '#B8975A'], morado: [null, '#6A3FB5'], morada: [null, '#6A3FB5']
};

export function normalizarTexto(t) {
    return String(t || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9 ]+/g, ' ').trim();
}

// Toma la primera palabra del color que se reconozca ("rojo vino" -> rojo)
export function colorVehiculo(texto) {
    for (const palabra of normalizarTexto(texto).split(/\s+/)) {
        if (COLORES_VEHICULO[palabra]) {
            const [galeria, tono] = COLORES_VEHICULO[palabra];
            return { galeria, tono };
        }
    }
    return null;
}

// Devuelve la ruta de la imagen del modelo, o null si no hay ninguna
export function imagenVehiculo(v) {
    const m = manifiestoVehiculos || {};
    const modelos = m.modelos || {};
    const palabras = normalizarTexto(v.modelo).split(/\s+/).filter(Boolean);
    if (!palabras.length) return null;

    // Prueba de lo más específico a lo menos: "chevrolet-spark-gt", "chevrolet-spark", y sin marca ("spark")
    const candidatos = [];
    for (let n = palabras.length; n >= 1; n--) candidatos.push(palabras.slice(0, n).join('-'));
    for (let n = palabras.length; n >= 2; n--) candidatos.push(palabras.slice(1, n).join('-'));
    // Primero la clave exacta; si no, el alias que coincida con el candidato más específico
    // (así "luv d-max" encuentra la Luv D-Max antes que la Luv o la D-Max)
    let clave = candidatos.find(c => modelos[c]);
    for (const c of candidatos) {
        if (clave) break;
        clave = Object.keys(modelos).find(k => (modelos[k].alias || []).includes(c));
    }
    const color = colorVehiculo(v.color);

    if (clave) {
        const info = modelos[clave];
        const colores = info.colores || [];
        const elegido = color && colores.includes(color.galeria) ? color.galeria : (colores.includes('blanco') ? 'blanco' : colores[0]);
        if (elegido) return `vehiculos/modelos/${clave}-${elegido}.webp`;
        if (info.tipo && (m.tipos || {})[info.tipo]) return `vehiculos/${m.tipos[info.tipo]}`;
    }
    return null;
}

// Marca en la tarjeta si el vehículo tiene (o tuvo hace poco) garantía de otro trabajo
function marcaGarantia(g) {
    if (!g) return '';
    const vence = new Date(g.vence + 'T12:00:00').toLocaleDateString('es-EC');
    const texto = g.vigente
        ? `En garantía hasta ${vence} (orden N° ${g.orden_id})`
        : `Garantía vencida ${g.motivo_vencida} (orden N° ${g.orden_id})`;
    return `<div class="marca-garantia ${g.vigente ? 'vigente' : 'vencida'}" title="${escaparHTML(g.trabajo)}">${escaparHTML(texto)}</div>`;
}

// Texto del aviso de garantía (modal de ingreso / confirmación)
export function avisoGarantiaHTML(g) {
    if (!g) return '';
    const e = escaparHTML;
    const vence = new Date(g.vence + 'T12:00:00').toLocaleDateString('es-EC');
    const km = g.km_limite ? ` o ${Number(g.km_limite).toLocaleString('es-EC')} km` : '';
    return g.vigente
        ? `<div class="aviso-garantia vigente"><b>Este vehículo tiene garantía vigente</b> por la orden N° ${e(g.orden_id)}:
             ${e(g.trabajo || 'trabajo anterior')}${g.tecnico ? ` (técnico: ${e(g.tecnico)})` : ''}. Válida hasta el ${vence}${km}.</div>`
        : `<div class="aviso-garantia vencida"><b>Garantía vencida ${e(g.motivo_vencida)}</b> de la orden N° ${e(g.orden_id)}:
             ${e(g.trabajo || 'trabajo anterior')}. Venció el ${vence}${km}. El taller decide si la cubre.</div>`;
}

// Estado de este panel: otros archivos lo cambian solo con estas funciones
export function reiniciarPanelVehiculos() {
    ultimosVehiculos = [];
    vehiculoDestacadoId = null;
}

export function fijarVehiculoDestacado(id) {
    vehiculoDestacadoId = id;
}
