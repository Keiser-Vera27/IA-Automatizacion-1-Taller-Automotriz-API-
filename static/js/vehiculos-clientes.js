// ==============================================================================
// vehiculos-clientes.js
// Vehículos y clientes: búsqueda y ficha completa de un vehículo.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { botonNuevaAlertaHTML, distintivoAlertaHTML, franjaAlertasFichaHTML } from './alertas-clientes.js';
import { cabeceraAuth } from './catalogo-servicios.js';
import { usarPlaca } from './chat-geor.js';
import { generarImagenFactura } from './comprobantes.js';
import { dinero } from './cuadre-caja.js';
import { escaparHTML, valorEnAtributo } from './modal-aviso.js';
import { cambiarVista } from './navegacion.js';
import { cargarManifiestoVehiculos, colorVehiculo, imagenVehiculo, ponerTexto } from './panel-vehiculos.js';
import { animarCifras } from './tema-y-movimiento.js';
import { SIN_CEDULA } from './utilidades.js';

// ==========================================================================
// VEHÍCULOS Y CLIENTES: búsqueda y ficha completa de un vehículo
// ==========================================================================
let temporizadorBusquedaVehiculo = null;
let ordenesFichaActual = {};          // id -> orden completa (para volver a descargar su PNG)

export function fechaCorta(iso) {
    if (!iso) return '—';
    return new Date(iso + 'T12:00:00').toLocaleDateString('es-EC', { day: 'numeric', month: 'short', year: 'numeric' });
}

// Buscador de placa de la barra superior: lleva a "Vehículos y clientes" con la búsqueda hecha
export function buscarDesdeBarra(evento) {
    if (evento) evento.preventDefault();
    const barra = document.getElementById('buscar-barra');
    const texto = barra.value.trim();
    cambiarVista('vista-vehiculos', false);
    const input = document.getElementById('buscar-vehiculo');
    input.value = texto;
    // Con la búsqueda hecha, en escritorio se abre el primer resultado en el panel derecho
    if (texto) buscarVehiculos().then(() => {
        const primero = listaVisibleVehiculos()[0];
        if (primero && esEscritorioVeh()) abrirFichaVehiculo(primero.placa);
    });
    barra.value = '';
    barra.blur();
}

// --- Estado de la vista (se conserva al cambiar de sección dentro de la sesión) ---
let vehiculosResumen = null;          // { cifras, vehiculos, truncado } de /vehiculos/resumen
let resultadosBusquedaVeh = null;     // resultados de /vehiculos/buscar mientras hay texto en el buscador
let filtroVehiculos = 'todos';        // 'todos' | 'en_taller' | 'recientes'
let placaActivaVehiculos = null;      // vehículo abierto en el panel de detalle
const DIAS_RECIENTES_VEH = 30;

const esEscritorioVeh = () => window.matchMedia('(min-width: 901px)').matches;

export function iniciarVistaVehiculos() {
    document.getElementById('veh-layout').classList.remove('con-detalle');
    cargarResumenVehiculos();
}

// Cifras de cabecera y lista inicial. Si falla (p. ej. backend sin actualizar),
// la vista sigue funcionando con el buscador.
async function cargarResumenVehiculos() {
    pintarCifrasVehiculos(vehiculosResumen?.cifras);
    if (vehiculosResumen) pintarListaVehiculos();
    else document.getElementById('resultados-vehiculos').innerHTML = '<p class="vacio-vehiculos">Cargando vehículos...</p>';
    try {
        const res = await fetch('/vehiculos/resumen', { headers: cabeceraAuth() });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
        vehiculosResumen = data;
    } catch (err) {
        console.warn('Resumen de vehículos no disponible:', err.message);
        if (!vehiculosResumen) vehiculosResumen = { cifras: null, vehiculos: [], truncado: false, sinResumen: true };
    }
    pintarCifrasVehiculos(vehiculosResumen.cifras);
    await cargarManifiestoVehiculos();
    pintarListaVehiculos();
    // En escritorio el panel derecho nunca queda vacío: se abre el primero de la lista
    if (!placaActivaVehiculos && esEscritorioVeh()) {
        const primero = listaVisibleVehiculos()[0];
        if (primero) abrirFichaVehiculo(primero.placa);
        else pintarDetalleVacio();
    }
}

function pintarCifrasVehiculos(c) {
    const n = v => (v === null || v === undefined) ? '—' : Number(v).toLocaleString('es-EC');
    const cifra = (clase, etiqueta, valor, icono) => `
        <div class="veh-cifra ${clase}">
            <span class="veh-cifra-icono" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24">${icono}</svg></span>
            <div><div class="veh-cifra-etiqueta">${etiqueta}</div><div class="veh-cifra-valor">${valor}</div></div>
        </div>`;
    document.getElementById('veh-cifras').innerHTML = [
        cifra('', 'Vehículos registrados', n(c?.vehiculos), '<path d="M5 16l1.5-5A2 2 0 0 1 8.4 9.5h7.2a2 2 0 0 1 1.9 1.5L19 16"/><rect x="3" y="16" width="18" height="4" rx="1.5"/>'),
        cifra('ambar', 'En el taller ahora', n(c?.en_taller), '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>'),
        cifra('menta', 'Garantías activas', n(c?.garantias_activas), '<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/><path d="m9 12 2 2 4-4"/>'),
        cifra('lila', 'Visitas este mes', n(c?.visitas_mes), '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>')
    ].join('');
    animarCifras(document.getElementById('veh-cifras'));
}

// Lista que se ve según el texto buscado y el filtro rápido
function listaVisibleVehiculos(filtro = filtroVehiculos) {
    const base = resultadosBusquedaVeh ?? (vehiculosResumen?.vehiculos || []);
    if (filtro === 'en_taller') return base.filter(v => v.en_taller);
    if (filtro === 'recientes') {
        const limite = new Date(); limite.setDate(limite.getDate() - DIAS_RECIENTES_VEH);
        const corte = limite.toISOString().slice(0, 10);
        return base.filter(v => v.ultima_visita && v.ultima_visita >= corte);
    }
    return base;
}

export function filtrarVehiculos(filtro) {
    filtroVehiculos = filtro;
    pintarListaVehiculos();
}

function filaVehiculoListaHTML(r) {
    const e = escaparHTML;
    const img = imagenVehiculo({ modelo: r.modelo, color: r.color });
    const activo = r.placa === placaActivaVehiculos;
    return `
    <button type="button" class="resultado-vehiculo${activo ? ' activo' : ''}" ${activo ? 'aria-current="true"' : ''} data-placa="${e(r.placa)}"
            onclick='abrirFichaVehiculo(${valorEnAtributo(r.placa)})'>
        <span class="resultado-mini" data-placa="${e(r.placa)}">${img
            ? `<img src="${e(img)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'placa chica',textContent:this.parentElement.dataset.placa}))">`
            : `<span class="placa chica">${e(r.placa)}</span>`}</span>
        <span class="resultado-datos">
            <b>${e(r.cliente || 'Sin cliente registrado')}</b>
            <span class="separados">${[img ? r.placa : null, r.modelo, r.telefono].filter(Boolean).map(x => `<span>${e(x)}</span>`).join('') || '&nbsp;'}</span>
        </span>
        <span class="resultado-fecha">${distintivoAlertaHTML(r.alerta)}${r.en_taller
            ? '<span class="badge-estado estado-pendiente">En taller</span>'
            : `<b>${fechaCorta(r.ultima_visita)}</b>${r.visitas ? `<span>${r.visitas} ${r.visitas === 1 ? 'visita' : 'visitas'}</span>` : ''}`}</span>
    </button>`;
}

function pintarListaVehiculos() {
    const cont = document.getElementById('resultados-vehiculos');
    const q = document.getElementById('buscar-vehiculo').value.trim();
    // Conteos de cada filtro y botón activo
    ['todos', 'en_taller', 'recientes'].forEach(f => {
        ponerTexto(`veh-n-${f}`, String(listaVisibleVehiculos(f).length));
        document.querySelector(`.veh-chip[data-filtro="${f}"]`)?.setAttribute('aria-pressed', String(f === filtroVehiculos));
    });
    const lista = listaVisibleVehiculos();
    if (lista.length) {
        const nota = !resultadosBusquedaVeh && vehiculosResumen?.truncado && filtroVehiculos === 'todos'
            ? '<p class="veh-nota-lista">Se muestran los vehículos más recientes. Usa el buscador para encontrar los demás.</p>' : '';
        cont.innerHTML = lista.map(filaVehiculoListaHTML).join('') + nota;
        return;
    }
    const e = escaparHTML;
    if (resultadosBusquedaVeh) {
        cont.innerHTML = `<p class="vacio-vehiculos">No hay vehículos ni clientes que coincidan con "${e(q)}"${filtroVehiculos !== 'todos' ? ' con este filtro' : ''}.</p>`;
    } else if (vehiculosResumen?.sinResumen) {
        cont.innerHTML = '<p class="vacio-vehiculos">Escribe al menos 2 letras o números para buscar.</p>';
    } else {
        cont.innerHTML = `<p class="vacio-vehiculos">${filtroVehiculos === 'en_taller' ? 'No hay vehículos en el taller ahora.'
            : filtroVehiculos === 'recientes' ? `Ningún vehículo vino en los últimos ${DIAS_RECIENTES_VEH} días.`
            : 'Todavía no hay vehículos registrados. Registra el primero escribiéndole a Geor IA.'}</p>`;
    }
}

function pintarDetalleVacio() {
    document.getElementById('ficha-vehiculo').innerHTML = `
        <div class="veh-detalle-vacio">
            <span class="placa">ABC1234</span>
            <p>Selecciona un vehículo de la lista para ver su propietario, su estado y sus servicios.</p>
        </div>`;
}

// En el celular: vuelve de la ficha a la lista
export function mostrarBusquedaVehiculos() {
    document.getElementById('veh-layout').classList.remove('con-detalle');
    document.getElementById('vehiculos-busqueda').scrollIntoView?.({ block: 'start' });
}

// Busca mientras se escribe, sin disparar una consulta por cada tecla
export function buscarVehiculosDiferido() {
    clearTimeout(temporizadorBusquedaVehiculo);
    temporizadorBusquedaVehiculo = setTimeout(buscarVehiculos, 300);
}

async function buscarVehiculos() {
    const q = document.getElementById('buscar-vehiculo').value.trim();
    const cont = document.getElementById('resultados-vehiculos');
    if (q.length < 2) {
        resultadosBusquedaVeh = null;
        pintarListaVehiculos();
        return;
    }
    try {
        const res = await fetch(`/vehiculos/buscar?q=${encodeURIComponent(q)}`, { headers: cabeceraAuth() });
        const data = await res.json().catch(() => ({}));
        // Si mientras tanto el texto cambió, esta respuesta ya no sirve
        if (document.getElementById('buscar-vehiculo').value.trim() !== q) return;
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
        await cargarManifiestoVehiculos();
        resultadosBusquedaVeh = data.resultados || [];
        pintarListaVehiculos();
    } catch (err) {
        cont.innerHTML = `<p class="vacio-vehiculos">No se pudo buscar: ${escaparHTML(err.message)}</p>`;
    }
}

// Se puede abrir desde la lista, desde una tarjeta de vehículo o desde el dashboard
export async function abrirFichaVehiculo(placa) {
    placaActivaVehiculos = placa;
    if (document.getElementById('vista-vehiculos').style.display === 'none') {
        cambiarVista('vista-vehiculos', false);
    }
    // Marcar la fila activa sin volver a pintar la lista
    document.querySelectorAll('#resultados-vehiculos .resultado-vehiculo').forEach(b => {
        const es = b.dataset.placa === placa;
        b.classList.toggle('activo', es);
        if (es) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
    });
    document.getElementById('veh-layout').classList.add('con-detalle');
    const cont = document.getElementById('ficha-vehiculo');
    cont.innerHTML = '<p class="vacio-vehiculos">Cargando ficha...</p>';
    if (!esEscritorioVeh()) window.scrollTo({ top: 0, behavior: 'smooth' });
    try {
        const res = await fetch(`/vehiculos/${encodeURIComponent(placa)}/ficha`, { headers: cabeceraAuth() });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`);
        if (placaActivaVehiculos !== placa) return;   // se eligió otro mientras cargaba
        await renderFichaVehiculo(data);
    } catch (err) {
        cont.innerHTML = `<button type="button" class="btn-chico volver" onclick="mostrarBusquedaVehiculos()">Volver a la lista</button>
            <p class="vacio-vehiculos">${escaparHTML(err.message)}</p>`;
    }
}

// "Registrar vehículo": los registros entran por Geor IA, así que lleva al chat listo para escribir
export function registrarVehiculoDesdeVista() {
    cambiarVista('vista-chat');
    const input = document.getElementById('texto_reporte');
    if (input) setTimeout(() => input.focus(), 50);
}

// "Nueva orden" / "Actualizar orden": abre Geor IA con la placa ya puesta como contexto
export function nuevaOrdenVehiculo(placa, modelo, cliente) {
    cambiarVista('vista-chat');
    setTimeout(() => usarPlaca(placa, { vehiculo: placa, modelo, cliente }), 50);
}

// Muestra (u oculta) el historial completo; si se pasa una orden, baja hasta ella
export function verHistorialVehiculo(idOrden = null) {
    const bloque = document.getElementById('veh-historial-completo');
    if (!bloque) return;
    const mostrar = idOrden !== null || bloque.hidden;
    bloque.hidden = !mostrar;
    const boton = document.getElementById('veh-btn-historial');
    if (boton) boton.setAttribute('aria-expanded', String(mostrar));
    if (mostrar) (document.getElementById(`oh-${idOrden}`) || bloque).scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function renderFichaVehiculo(f) {
    const e = escaparHTML;
    const v = f.vehiculo, d = f.dueno, r = f.resumen;
    ordenesFichaActual = {};
    f.ordenes.forEach(o => { ordenesFichaActual[String(o.id)] = o; });

    // Datos del vehículo y contacto como piezas separadas (sin puntos medios)
    const piezas = lista => lista.filter(Boolean).map(x => `<span>${x}</span>`).join('');
    const colorFicha = colorVehiculo(v.color);
    const detalles = piezas([colorFicha ? null : v.color, v.cilindraje, v.cilindros ? `${v.cilindros} cilindros` : null].filter(Boolean).map(x => e(x)));
    const contacto = piezas([d.cedula ? (d.cedula === SIN_CEDULA ? 'Cédula no proporcionada' : `Cédula ${e(d.cedula)}`) : null, d.telefono ? e(d.telefono) : null]);
    const anteriores = d.anteriores.length
        ? `<div class="ficha-nota">También estuvo a nombre de: ${d.anteriores.map(a => `${e(a.nombre)} (hasta ${fechaCorta(a.ultima_vez)})`).join(', ')}</div>` : '';
    const estado = r.orden_abierta
        ? `<span class="badge-estado estado-pendiente">En el taller, orden N° ${e(String(r.orden_abierta))}</span>`
        : (r.visitas ? `<span class="badge-estado estado-terminado">Entregado</span>` : '');

    // Cifras compactas (la primera holográfica en oscuro)
    const kpi = (etiqueta, valor, extra = '') => `<div class="dash-kpi"><div class="dash-kpi-etiqueta">${etiqueta}</div>
        <div class="dash-kpi-valor">${valor}</div>${extra ? `<div class="dash-kpi-extra">${extra}</div>` : ''}</div>`;
    const kpis = [
        kpi('Total gastado', dinero(r.total_gastado), `desde ${fechaCorta(r.primera_visita)}`),
        kpi('Visitas', r.visitas, r.visitas ? `promedio ${dinero(r.promedio_visita)}` : ''),
        kpi('Kilometraje', r.km_actual ? `${Number(r.km_actual).toLocaleString('es-EC')} km` : '—',
            r.km_por_mes ? `≈ ${Number(r.km_por_mes).toLocaleString('es-EC')} km por mes` : '')
    ].join('');

    const garantias = f.garantias.length
        ? `<div class="aviso-garantia vigente"><b>Garantías vigentes</b><ul class="ficha-garantias">${f.garantias.map(g =>
            `<li>Orden N° ${e(String(g.orden_id))}: ${e(g.trabajo || 'trabajo')}, hasta ${fechaCorta(g.vence)}${g.km_limite ? ` o ${Number(g.km_limite).toLocaleString('es-EC')} km` : ''}</li>`).join('')}</ul></div>`
        : '';

    // Servicios recientes: las 3 últimas órdenes en filas compactas
    const resumenOrden = o => {
        const trabajos = (o._trabajos || []).map(t => t.descripcion).filter(Boolean);
        if (trabajos.length) return trabajos.slice(0, 2).join(', ') + (trabajos.length > 2 ? ` y ${trabajos.length - 2} más` : '');
        return o.motivo || (o.estado === 'Cerrado sin cobro' ? (o._motivo_cierre || 'Cerrada sin cobro') : 'Sin trabajos registrados');
    };
    const claseEstado = o => o.estado === 'Pendiente' ? 'estado-pendiente' : (o.estado === 'Cerrado sin cobro' ? 'estado-sin-cobro' : 'estado-terminado');
    const recientes = f.ordenes.slice(0, 3).map(o => {
        const fecha = o._ingreso ? new Date(o._ingreso + 'T12:00:00') : null;
        return `
        <button type="button" class="orden-mini" onclick='verHistorialVehiculo(${valorEnAtributo(String(o.id))})'>
            <span class="om-fecha">${fecha ? `<b>${fecha.getDate()}</b>${fecha.toLocaleDateString('es-EC', { month: 'short' }).replace('.', '')} ${String(fecha.getFullYear()).slice(2)}` : '—'}</span>
            <span class="om-datos">
                <span class="om-fila"><b>Orden N° ${e(String(o.id))}</b><span class="badge-estado ${claseEstado(o)}">${e(o.estado)}</span></span>
                <span class="om-trabajo">${e(resumenOrden(o))}</span>
            </span>
            <span class="om-monto">${o.estado === 'Terminado' ? dinero(o.cobro) : ''}</span>
        </button>`;
    }).join('');

    // Escenario con la imagen del modelo (o la placa si no hay imagen)
    await cargarManifiestoVehiculos();
    const img = imagenVehiculo({ modelo: v.modelo, color: v.color });
    const tel = String(d.telefono || '').trim();
    const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
    const datos = JSON.stringify([v.placa, v.modelo || '', d.nombre || '']).slice(1, -1);

    document.getElementById('ficha-vehiculo').innerHTML = `
        <button type="button" class="btn-chico volver" onclick="mostrarBusquedaVehiculos()">
            ${icono('<path d="M15 6l-6 6 6 6"/>')}Volver a la lista</button>
        <div class="det-cabecera">
            <div class="ficha-escena tv-escena ${img ? '' : 'sin-imagen'}" data-placa="${e(v.placa)}">
                ${img ? `<img src="${e(img)}" alt="${e(v.modelo || 'Vehículo')}" onerror="imagenVehiculoFallo(this)">`
                      : `<div class="respaldo"><span class="placa">${e(v.placa)}</span></div>`}
            </div>
            <div class="det-titulo">
                <div class="ficha-placa-fila">${img ? `<span class="placa ficha-placa">${e(v.placa)}</span>` : ''}${estado}</div>
                <h2 class="ficha-modelo">${e(v.modelo || 'Modelo sin registrar')}${v.anio ? ` <span>${e(String(v.anio))}</span>` : ''}</h2>
                <div class="ficha-detalle separados">${colorFicha ? `<span><span class="color-veh" style="background:${colorFicha.tono}"></span>${e(v.color)}</span>` : ''}${detalles}</div>
            </div>
        </div>

        <div class="det-acciones">
            <button type="button" class="btn-chico principal" onclick='nuevaOrdenVehiculo(${datos})'>
                ${icono('<path d="M12 5v14M5 12h14"/>')}${r.orden_abierta ? 'Actualizar orden' : 'Nueva orden'}</button>
            <button type="button" class="btn-chico" id="veh-btn-historial" aria-expanded="false" onclick="verHistorialVehiculo()">
                ${icono('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v4h4"/><path d="M12 8v4l3 2"/>')}Ver historial</button>
            ${d.whatsapp ? `<a class="btn-chico" href="https://wa.me/${e(d.whatsapp)}" target="_blank" rel="noopener">
                ${icono('<path d="M4 20l1.3-3.9A8 8 0 1 1 8 19z"/>')}WhatsApp</a>` : ''}
            ${tel ? `<a class="btn-chico" href="tel:${e(tel)}">${icono('<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>')}Llamar</a>` : ''}
            ${(f.alertas || []).length ? '' : botonNuevaAlertaHTML(f)}
        </div>

        ${franjaAlertasFichaHTML(f.alertas, f)}

        <div class="det-bloque ficha-dueno">
            <span class="avatar-tecnico" style="--tono:#8B5CF6">${e(String(d.nombre || '?').trim().charAt(0).toUpperCase())}</span>
            <div>
                <div class="det-etiqueta">Propietario</div>
                <b>${e(d.nombre || 'Sin cliente registrado')}</b>
                ${contacto ? `<div class="separados">${contacto}</div>` : ''}
            </div>
        </div>
        ${anteriores}

        <div class="dash-kpis ficha-kpis det-kpis">${kpis}</div>
        ${garantias}

        <div class="det-bloque det-servicios">
            <h3>Servicios recientes <span>${f.ordenes.length === 1 ? '1 orden' : `${f.ordenes.length} órdenes`}</span></h3>
            ${recientes || '<p class="vacio-vehiculos">Este vehículo aún no tiene órdenes.</p>'}
        </div>

        <div id="veh-historial-completo" hidden>
            <h3 class="ficha-titulo-historial">Historial completo</h3>
            ${f.truncado ? '<p class="ficha-nota">Se muestran las órdenes más recientes.</p>' : ''}
            <div class="ficha-historial">${f.ordenes.map(ordenHistorialHTML).join('')}</div>
        </div>`;
}

function ordenHistorialHTML(o) {
    const e = escaparHTML;
    const clase = o.estado === 'Pendiente' ? 'estado-pendiente' : (o.estado === 'Cerrado sin cobro' ? 'estado-sin-cobro' : 'estado-terminado');
    const fechas = o._salida && o._salida !== o._ingreso ? `${fechaCorta(o._ingreso)} → ${fechaCorta(o._salida)}` : fechaCorta(o._ingreso);
    const meta = [
        o.kilometraje ? `${Number(o.kilometraje).toLocaleString('es-EC')} km` : null,
        o.oficial ? `Técnico: ${e(o.oficial)}` : null,
        o.estado === 'Terminado' && o.metodo_pago ? `Pago: ${e([o.metodo_pago, o.banco].filter(Boolean).join(', '))}` : null
    ].filter(Boolean).map(x => `<span>${x}</span>`).join('');
    const trabajos = (o._trabajos || []).map(t =>
        `<li><span>${e(t.descripcion)}</span>${Number(t.precio) > 0 ? `<span class="num">${dinero(t.precio)}</span>` : ''}</li>`).join('');
    const repuestos = (o.reparacion_detalles || []).map(x => {
        const inv = x.inventario || {};
        return `<li><span>${Number(x.cantidad)} × ${e(inv.nombre || inv.codigo || 'Repuesto')}${inv.codigo ? ` <span class="sub">(${e(inv.codigo)})</span>` : ''}</span>
            <span class="num">${x.incluido ? 'incluido' : dinero(Number(x.cantidad) * Number(x.precio_unitario || 0))}</span></li>`;
    }).join('');
    const notas = [];
    if (o.estado === 'Cerrado sin cobro') notas.push(`Cerrada sin cobro: ${e(o._motivo_cierre || 'sin motivo')}${o.detalle_cierre ? `. ${e(o.detalle_cierre)}` : ''}`);
    if (o.garantia_orden_origen) notas.push(`Reclamo de garantía de la orden N° ${e(String(o.garantia_orden_origen))}`);
    if (o.estado === 'Terminado' && o.garantia_vence) notas.push(`Garantía hasta ${fechaCorta(String(o.garantia_vence).slice(0, 10))}`);

    return `<article class="orden-historial" id="oh-${e(String(o.id))}">
        <header class="oh-cabecera">
            <b>Orden N° ${e(String(o.id))}</b>
            <span class="badge-estado ${clase}">${e(o.estado)}</span>
            <span class="oh-fecha">${fechas}</span>
            ${o.estado === 'Terminado' ? `<span class="oh-monto">${dinero(o.cobro)}</span>` : ''}
        </header>
        ${meta ? `<div class="oh-meta separados">${meta}</div>` : ''}
        ${o.motivo ? `<div class="oh-motivo"><b>Motivo de ingreso:</b> ${e(o.motivo)}</div>` : ''}
        ${trabajos ? `<ul class="oh-lista">${trabajos}</ul>` : ''}
        ${repuestos ? `<div class="oh-subtitulo">Repuestos y materiales</div><ul class="oh-lista oh-repuestos">${repuestos}</ul>` : ''}
        ${notas.length ? `<div class="oh-notas">${notas.join('<br>')}</div>` : ''}
        ${o.estado === 'Terminado' ? `<button type="button" class="btn-chico" onclick='descargarOrdenFicha(${valorEnAtributo(String(o.id))})'>
            <svg class="icono" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11"/><polyline points="7 10 12 15 17 10"/><path d="M5 20h14"/></svg>Descargar orden</button>` : ''}
    </article>`;
}

export function descargarOrdenFicha(id) {
    const orden = ordenesFichaActual[id];
    if (orden) generarImagenFactura(orden);
}

// Una alerta se creó, cambió o se desactivó: se actualizan la ficha abierta y los distintivos
window.addEventListener('alertas-cambiaron', () => {
    vehiculosResumen = null;
    if (placaActivaVehiculos && document.getElementById('vista-vehiculos')?.style.display !== 'none') {
        abrirFichaVehiculo(placaActivaVehiculos);
        cargarResumenVehiculos();
    }
});

// Al cerrar sesión se olvida la búsqueda y la ficha abierta
export function reiniciarBusquedaVehiculos() {
    vehiculosResumen = null; resultadosBusquedaVeh = null; placaActivaVehiculos = null;
}
