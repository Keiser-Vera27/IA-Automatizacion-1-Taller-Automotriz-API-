// ==============================================================================
// cuadre-caja.js
// Cuadre de caja del día y tendencia de los últimos 7 días.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cabeceraAuth } from './catalogo-servicios.js';
import { revisarAvisosCotizacion } from './cotizaciones.js';
import { escaparHTML, mostrarModal } from './modal-aviso.js';
import { ponerTexto } from './panel-vehiculos.js';
import { isoLocal } from './utilidades.js';

// ==============================================================================
// CUADRE DE CAJA DEL DÍA: siempre visible y actualizado automáticamente
// ==============================================================================
const INTERVALO_CUADRE_MS = 30000;   // refresco periódico mientras la pestaña está visible
let temporizadorCuadre = null;
let cuadreCargando = false;          // evita peticiones superpuestas
let cuadreYaMostrado = false;        // tras la 1.ª carga, los refrescos son silenciosos

// Carga el cuadre. silencioso=true: no muestra "Calculando..." ni borra el
// panel si falla (solo marca el estado en la esquina), para que no parpadee.
export async function cargarCuadreCaja(silencioso = false) {
    const token = localStorage.getItem("taller_token");
    const panel = document.getElementById('panel-cuadre-caja');
    if (!panel || !token || cuadreCargando) return;
    cuadreCargando = true;

    if (!silencioso || !cuadreYaMostrado) {
        panel.innerHTML = `<div class="panel-caja"><p class="caja-cargando">Calculando cuadre de caja...</p></div>`;
    }

    try {
        const response = await fetch('/reporte-dia', {
            headers: { 'Authorization': `Bearer ${token}` }
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);

        const data = await response.json();
        renderizarCuadreDeCaja(data);
        cuadreYaMostrado = true;
        ponerTexto('cifra-cobrado', dinero(data.total_ingresos || 0));
        pintarTendenciaCaja(data.total_ingresos);
    } catch (error) {
        const estado = document.getElementById('estado-cuadre');
        if (cuadreYaMostrado && estado) {
            // Se conserva el último cuadre en pantalla y se avisa discretamente
            estado.textContent = "Sin conexión, reintentando...";
            estado.classList.add('estado-error');
        } else {
            panel.innerHTML = `<div class="panel-caja"><p class="caja-cargando">No se pudo cargar el cuadre de caja. Se reintentará automáticamente.</p></div>`;
        }
    } finally {
        cuadreCargando = false;
    }
}

// Arranca el refresco periódico (solo consulta si la pestaña está visible)
export function iniciarActualizacionCuadre() {
    detenerActualizacionCuadre();
    cargarCuadreCaja();
    revisarAvisosCotizacion();
    temporizadorCuadre = setInterval(() => {
        if (document.visibilityState !== "visible") return;
        cargarCuadreCaja(true);
        revisarAvisosCotizacion();   // ¿algún cliente respondió una cotización?
    }, INTERVALO_CUADRE_MS);
}

export function detenerActualizacionCuadre() {
    if (temporizadorCuadre) clearInterval(temporizadorCuadre);
    temporizadorCuadre = null;
    cuadreYaMostrado = false;
}

// Los registros se procesan en segundo plano (cola de IA): refrescamos un par
// de veces en los segundos siguientes para que el cuadre refleje el cambio.
export function refrescarCuadrePronto() {
    [4000, 12000].forEach(ms => setTimeout(() => cargarCuadreCaja(true), ms));
}

// Descarga el cuadre como imagen PNG (nítida para texto y tablas; JPG
// difumina las letras). Se genera siempre a ancho completo y fondo sólido,
// aunque se descargue desde un celular.
// 'panelId' permite descargar también el cuadre de un día pasado, que se arma
// fuera de pantalla (ver descargarCierreDelDia).
export async function descargarCuadreCaja(panelId = 'panel-cuadre-caja') {
    const selector = `#${panelId} .panel-caja`;
    const tarjeta = document.querySelector(selector);
    const boton = panelId === 'panel-cuadre-caja' ? document.getElementById('btn-descargar-cuadre') : null;
    if (!tarjeta || typeof html2canvas === 'undefined') {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo descargar', mensaje: 'El cuadre aún no está listo o falta la librería de imágenes. Recarga la página e inténtalo otra vez.' });
        return;
    }

    const oscuro = (document.documentElement.getAttribute("data-theme") || "dark") === "dark";
    const nombreTaller = localStorage.getItem("nombre_taller_actual") || "";
    const fecha = tarjeta.dataset.fecha || new Date().toISOString().slice(0, 10);

    try {
        if (boton) boton.disabled = true;
        const canvas = await html2canvas(tarjeta, {
            scale: 2,                                     // doble resolución: se lee bien al hacer zoom
            backgroundColor: oscuro ? "#100E18" : "#FFFFFF",
            // Cambios SOLO en la copia que se fotografía (la pantalla no cambia):
            onclone: (doc) => {
                const copia = doc.querySelector(selector);
                copia.style.width = '1000px';             // ancho fijo, también desde móvil
                copia.style.backdropFilter = 'none';
                copia.style.background = oscuro ? "#100E18" : "#FFFFFF";
                copia.querySelectorAll('.tabla-scroll').forEach(t => t.style.overflow = 'visible');
                // En la imagen va todo el detalle: se abren las secciones y se muestran todas las tablas
                copia.querySelectorAll('details').forEach(d => d.open = true);
                copia.querySelectorAll('.pestanas').forEach(p => p.remove());
                copia.querySelectorAll('.panel-pestana').forEach(p => { p.hidden = false; p.style.marginTop = '18px'; });
                if (nombreTaller) {
                    const titulo = copia.querySelector('.titulo-cuadre');
                    if (titulo) titulo.textContent = `${nombreTaller}: ${titulo.textContent}`;
                }
                // Pie con la hora exacta de generación (evita confundir cortes del mismo día)
                const pie = doc.createElement('p');
                pie.textContent = `Generado el ${new Date().toLocaleString('es-EC')}`;
                pie.style.cssText = 'margin:4px 0 0; font-size:12px; text-align:right; opacity:0.7;';
                copia.appendChild(pie);
            }
        });

        canvas.toBlob((blob) => {
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `Cuadre_Caja_${fecha}.png`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        }, 'image/png');
    } catch (error) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo descargar', mensaje: 'Ocurrió un error al generar la imagen del cuadre de caja.' });
    } finally {
        if (boton) boton.disabled = false;
    }
}

// Formatea dinero: 1234.5 -> "$1,234.50"
export function dinero(valor) {
    return '$' + Number(valor || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// Colores fijos por método de pago (la barra y los puntos de la tabla coinciden)
const COLORES_METODO = {
    'Efectivo': '#34C77B', 'Transferencia': '#8B5CF6', 'Tarjeta': '#3B82F6',
    'Otro': '#F59E0B', 'Sin especificar': '#8E88A4'
};

function fechaLarga(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T12:00:00');
    return isNaN(d) ? iso : d.toLocaleDateString('es-EC', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
}

export function renderizarCuadreDeCaja(data, panelId = 'panel-cuadre-caja') {
    const panel = document.getElementById(panelId);
    if (!panel) return;
    const e = escaparHTML;  // todo texto que viene de la BD se escapa
    // Cuadre de un día pasado (pedido desde el chat): los textos no dicen "hoy"
    const esHoy = !data.fecha || data.fecha === isoLocal(new Date());
    const cuando = esHoy ? 'hoy' : 'ese día';

    const claseNeto = data.neto > 0 ? 'monto-positivo' : (data.neto < 0 ? 'monto-negativo' : 'monto-neutro');
    const claseCaja = data.efectivo_en_caja < 0 ? 'monto-negativo' : 'monto-neutro';
    const v = data.vehiculos || {};

    // ---------- Alertas: datos incompletos que impiden cuadrar bien ----------
    const alertas = data.alertas || [];

    // ---------- Ingresos por método de pago ----------
    const metodos = data.ingresos_por_metodo || [];
    const filasMetodos = metodos.length ? metodos.map(m => `
            <tr class="fila-metodo">
                <td><span class="punto-metodo" style="background:${COLORES_METODO[m.metodo]}"></span>${e(m.metodo)}</td>
                <td class="centro">${m.ordenes}</td>
                <td class="num">${dinero(m.total)}</td>
                <td class="num">${m.porcentaje}%</td>
            </tr>
            ${(m.bancos || []).map(b => `
            <tr class="fila-banco">
                <td>${e(b.banco)}</td>
                <td class="centro">${b.ordenes}</td>
                <td class="num">${dinero(b.total)}</td>
                <td></td>
            </tr>`).join('')}`).join('')
        : `<tr><td colspan="4" class="vacio">Sin cobros registrados ${cuando}.</td></tr>`;

    // ---------- Órdenes cerradas ----------
    const ordenes = data.ordenes_cerradas || [];
    const filasOrdenes = ordenes.length ? ordenes.map(o => `
            <tr>
                <td>${e(o.hora || '-')}</td>
                <td><b>${e(o.vehiculo)}</b>${o.modelo ? `<div class="sub">${e(o.modelo)}</div>` : ''}</td>
                <td>${e(o.cliente)}</td>
                <td class="celda-trabajo" title="${e(o.trabajo)}">${e(o.trabajo || '-')}</td>
                <td>${e(o.oficial)}</td>
                <td>${e(o.metodo_pago)}${o.banco ? `<div class="sub">${e(o.banco)}</div>` : ''}</td>
                <td class="num">${dinero(o.cobro)}${o.repuestos > 0 ? `<div class="sub">rep. ${dinero(o.repuestos)}</div>` : ''}</td>
            </tr>`).join('') + `
            <tr class="fila-total"><td colspan="6">Total cobrado</td><td class="num">${dinero(data.total_ingresos)}</td></tr>`
        : `<tr><td colspan="7" class="vacio">Sin órdenes cerradas ${cuando}.</td></tr>`;

    // ---------- Cerrados sin cobro (garantías, sin presupuesto, etc.) ----------
    const sinCobro = data.cerrados_sin_cobro || [];
    const bloqueSinCobro = sinCobro.length ? `
            <h4>Cerrados sin cobro (${sinCobro.length})</h4>
            <div class="tabla-scroll">
                <table class="tabla-caja">
                    <thead><tr><th>Hora</th><th>Placa</th><th>Cliente</th><th>Técnico</th><th>Motivo</th><th>Detalle</th></tr></thead>
                    <tbody>${sinCobro.map(c => `
                        <tr>
                            <td>${e(c.hora || '-')}</td>
                            <td><b>${e(c.vehiculo)}</b>${c.modelo ? `<div class="sub">${e(c.modelo)}</div>` : ''}</td>
                            <td>${e(c.cliente)}</td>
                            <td>${e(c.oficial)}</td>
                            <td>${e(c.motivo)}</td>
                            <td class="celda-trabajo" title="${e(c.detalle)}">${e(c.detalle || '-')}</td>
                        </tr>`).join('')}
                    </tbody>
                </table>
            </div>` : '';

    // ---------- Egresos ----------
    const egresos = data.egresos || [];
    const filasEgresos = egresos.length ? egresos.map(g => `
            <tr>
                <td>${e(g.hora || '-')}</td>
                <td>${e(g.motivo)}</td>
                <td>${e(g.vehiculo || '-')}</td>
                <td>${e(g.responsable)}</td>
                <td class="num">${dinero(g.monto)}</td>
            </tr>`).join('') + `
            <tr class="fila-total"><td colspan="4">Total egresos</td><td class="num">${dinero(data.total_egresos)}</td></tr>`
        : `<tr><td colspan="5" class="vacio">Sin egresos registrados ${cuando}.</td></tr>`;
    const porResponsable = (data.egresos_por_responsable || []);
    const bloqueResponsables = porResponsable.length > 1 ? `
        <div class="chips-responsables">${porResponsable.map(r =>
            `<span class="chip">${e(r.responsable)}: <b>${dinero(r.total)}</b> (${r.cantidad})</span>`).join('')}
        </div>` : '';

    // ---------- Técnicos ----------
    const tecnicos = data.rendimiento_tecnicos || [];
    const filasTecnicos = tecnicos.length ? tecnicos.map(t => `
            <tr>
                <td>${e(t.tecnico)}</td>
                <td class="centro">${t.trabajos}</td>
                <td class="num">${dinero(t.total_generado)}</td>
                <td class="num">${dinero(t.mano_de_obra)}</td>
                <td class="num comision">${dinero(t.comision_a_pagar)}</td>
            </tr>`).join('') + `
            <tr class="fila-total"><td colspan="4">Total comisiones a pagar</td><td class="num comision">${dinero(data.total_comisiones)}</td></tr>`
        : `<tr><td colspan="5" class="vacio">Sin datos de técnicos ${cuando}.</td></tr>`;

    // Pestañas del detalle (una tabla a la vez). El id evita choques si hay
    // dos cuadres en pantalla (el de hoy y uno pedido desde el chat).
    const idc = `cuadre-${panelId}`;
    const pestana = (clave, texto, n, activa) => `<button type="button" role="tab" class="pestana" id="${idc}-tab-${clave}"
        aria-controls="${idc}-${clave}" aria-selected="${activa}" onclick="mostrarPestanaCuadre(this)">${texto}${n !== null ? ` <span class="n">${n}</span>` : ''}</button>`;

    // Leyenda corta de métodos de pago (nombre y porcentaje)
    const leyendaMetodos = metodos.map(m =>
        `<span><span class="punto-metodo" style="background:${COLORES_METODO[m.metodo]}"></span>${e(m.metodo)} <b>${m.porcentaje}%</b></span>`).join('');

    panel.innerHTML = `
        <div class="panel-caja cuadre" data-fecha="${e(data.fecha)}">
            <div class="cabecera-caja">
                <div class="titulo-caja-wrap">
                    <h3 class="titulo-cuadre">Cuadre de caja</h3>
                    <span class="fecha-cuadre">${e(fechaLarga(data.fecha))}</span>
                </div>
                <div class="acciones-cuadre" data-html2canvas-ignore="true">
                    <span id="estado-cuadre" class="estado-cuadre">Actualizado ${new Date().toLocaleTimeString('es-EC', { hour: '2-digit', minute: '2-digit' })}</span>
                    <button id="btn-descargar-cuadre" class="btn-chico btn-descargar-cuadre" onclick="descargarCuadreCaja()"
                            title="Descargar cuadre de caja (imagen PNG)"><svg class="icono" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11"/><polyline points="7 10 12 15 17 10"/><path d="M5 20h14"/></svg>Descargar</button>
                </div>
            </div>

            <!-- Lo que se mira a diario: cuánto debe haber en caja y cómo va la semana -->
            <div class="cuadre-banda">
                <div class="banda-cifra">
                    <span class="etiqueta">Debe haber en caja</span>
                    <span class="monto ${claseCaja}">${dinero(data.efectivo_en_caja)}</span>
                    <span class="explica"><span class="pastilla">Efectivo</span>${dinero(data.efectivo_cobrado)} cobrado menos ${dinero(data.total_egresos)} de egresos</span>
                </div>
                <!-- Tendencia de ingresos de los últimos 7 días (se completa con datos reales) -->
                <div class="banda-tendencia" id="tendencia-${panelId}" ${esHoy ? '' : 'hidden'}></div>
            </div>

            <div class="cuadre-cuerpo">
                <dl class="cuadre-cifras">
                    <div class="cifra-caja ingreso">
                        <span class="icono-cifra" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24"><path d="M12 19V5M6 11l6-6 6 6"/></svg></span>
                        <dt>Ingresos</dt><dd>${dinero(data.total_ingresos)}</dd>
                        <span class="delta" id="delta-ingresos-${panelId}"></span>
                    </div>
                    <div class="cifra-caja egreso">
                        <span class="icono-cifra" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24"><path d="M12 5v14M6 13l6 6 6-6"/></svg></span>
                        <dt>Egresos</dt><dd>${dinero(data.total_egresos)}</dd>
                    </div>
                    <div class="cifra-caja neto">
                        <span class="icono-cifra" aria-hidden="true"><svg class="icono" viewBox="0 0 24 24"><path d="M5 9h14M5 15h14"/></svg></span>
                        <dt>Neto del día</dt><dd class="${claseNeto}">${dinero(data.neto)}</dd>
                    </div>
                </dl>

                ${metodos.length ? `
                <div class="cuadre-metodos">
                    ${donaMetodos(metodos, data.total_ingresos)}
                    <ul class="leyenda-metodos">${metodos.map(m => `
                        <li><span class="punto-metodo" style="background:${COLORES_METODO[m.metodo]}"></span>
                            <span class="nombre">${e(m.metodo)}</span>
                            <span class="valor">${dinero(m.total)}</span>
                            <span class="pct">${m.porcentaje}%</span></li>`).join('')}
                    </ul>
                </div>` : `<p class="cargando-panel">Sin cobros registrados ${cuando}.</p>`}
            </div>

            ${alertas.length ? `
            <details class="alertas-caja">
                <summary>Hay ${alertas.length === 1 ? '1 dato por revisar' : `${alertas.length} datos por revisar`} antes de cerrar caja</summary>
                <ul>${alertas.map(a => `<li>${e(a)}</li>`).join('')}</ul>
            </details>` : ''}

            <!-- El detalle queda guardado: se abre solo cuando se necesita -->
            <details class="cuadre-detalle">
                <summary>
                    <span>Ver detalle del día</span>
                    <span class="resumen-detalle">${ordenes.length} ${ordenes.length === 1 ? 'orden cerrada' : 'órdenes cerradas'}, ${egresos.length} ${egresos.length === 1 ? 'egreso' : 'egresos'}</span>
                </summary>

                <div class="pestanas" role="tablist" aria-label="Detalle del cuadre">
                    ${pestana('ordenes', 'Órdenes', ordenes.length, true)}
                    ${pestana('egresos', 'Egresos', egresos.length, false)}
                    ${pestana('tecnicos', 'Técnicos', tecnicos.length, false)}
                    ${pestana('pagos', 'Pagos', null, false)}
                </div>

                <div class="panel-pestana" role="tabpanel" id="${idc}-ordenes" aria-labelledby="${idc}-tab-ordenes">
                    <div class="tabla-scroll">
                        <table class="tabla-caja">
                            <thead><tr>
                                <th>Hora</th><th>Placa</th><th>Cliente</th><th>Trabajo</th><th>Técnico</th><th>Pago</th><th style="text-align:right;">Cobro</th>
                            </tr></thead>
                            <tbody>${filasOrdenes}</tbody>
                        </table>
                    </div>
                    ${bloqueSinCobro}
                </div>

                <div class="panel-pestana" role="tabpanel" id="${idc}-egresos" aria-labelledby="${idc}-tab-egresos" hidden>
                    ${bloqueResponsables}
                    <div class="tabla-scroll">
                        <table class="tabla-caja">
                            <thead><tr>
                                <th>Hora</th><th>Motivo</th><th>Placa</th><th>Responsable</th><th style="text-align:right;">Monto</th>
                            </tr></thead>
                            <tbody>${filasEgresos}</tbody>
                        </table>
                    </div>
                </div>

                <div class="panel-pestana" role="tabpanel" id="${idc}-tecnicos" aria-labelledby="${idc}-tab-tecnicos" hidden>
                    <div class="tabla-scroll">
                        <table class="tabla-caja">
                            <thead><tr>
                                <th>Técnico</th><th style="text-align:center;">Trabajos</th><th style="text-align:right;">Generado</th><th style="text-align:right;">Mano de obra</th><th style="text-align:right;">Comisión</th>
                            </tr></thead>
                            <tbody>${filasTecnicos}</tbody>
                        </table>
                    </div>
                </div>

                <div class="panel-pestana" role="tabpanel" id="${idc}-pagos" aria-labelledby="${idc}-tab-pagos" hidden>
                    <div class="grid-caja">
                        <table class="tabla-caja tabla-compacta">
                            <thead><tr><th>Método</th><th style="text-align:center;">Órdenes</th><th style="text-align:right;">Total</th><th style="text-align:right;">%</th></tr></thead>
                            <tbody>${filasMetodos}</tbody>
                        </table>
                        <dl class="linea-detalle">
                            <div><dt>Mano de obra</dt><dd>${dinero(data.total_mano_obra)}</dd></div>
                            <div><dt>Repuestos</dt><dd>${dinero(data.total_repuestos)}</dd></div>
                            <div><dt>Comisiones</dt><dd>${dinero(data.total_comisiones)}</dd></div>
                            <div><dt>Vehículos que ingresaron</dt><dd>${v.ingresados_hoy || 0}</dd></div>
                            <div><dt>Entregados</dt><dd>${v.entregados_hoy || 0}</dd></div>
                            ${v.cerrados_sin_cobro ? `<div><dt>Cerrados sin cobro</dt><dd>${v.cerrados_sin_cobro}</dd></div>` : ''}
                            <div><dt>${esHoy ? 'En el taller' : 'Quedaron en el taller'}</dt><dd>${v.pendientes_en_taller || 0}</dd></div>
                        </dl>
                    </div>
                    <p class="nota-cuadre">Transferencias y tarjeta van directo al banco; no se cuentan en caja. Se asume que los egresos se pagan en efectivo.</p>
                </div>
            </details>
        </div>
    `;
}

// Gráfico circular de métodos de pago (SVG), con el total al centro
function donaMetodos(metodos, total) {
    const R = 42, C = 2 * Math.PI * R;
    let acumulado = 0;
    const arcos = metodos.map(m => {
        const largo = Math.max(0, (m.porcentaje / 100) * C - 3);   // 3 = separación entre tramos
        const arco = `<circle r="${R}" cx="50" cy="50" fill="none" stroke="${COLORES_METODO[m.metodo]}" stroke-width="11"
            stroke-dasharray="${largo} ${C - largo}" stroke-dashoffset="${-acumulado}" stroke-linecap="round"/>`;
        acumulado += (m.porcentaje / 100) * C;
        return arco;
    }).join('');
    return `<div class="dona" role="img" aria-label="Ingresos por método de pago">
        <svg viewBox="0 0 100 100"><g transform="rotate(-90 50 50)">
            <circle r="${R}" cx="50" cy="50" fill="none" stroke="var(--linea)" stroke-width="11"/>${arcos}</g></svg>
        <div class="dona-centro"><span>Cobrado</span><b>${dinero(total)}</b></div>
    </div>`;
}

// --------------------------------------------------------------------------
// TENDENCIA DE 7 DÍAS: ingresos de los 6 días anteriores (se piden una vez por
// sesión y se guardan, porque un día cerrado ya no cambia) + el de hoy en vivo.
// --------------------------------------------------------------------------
let historialCaja = null;

async function cargarHistorialCaja() {
    if (historialCaja) return historialCaja;
    let guardado = {};
    try { guardado = JSON.parse(sessionStorage.getItem('historial_caja') || '{}'); } catch (e) {}
    const dias = [];
    for (let i = 6; i >= 1; i--) {
        const d = new Date(); d.setDate(d.getDate() - i);
        dias.push(isoLocal(d));
    }
    const faltan = dias.filter(f => guardado[f] === undefined);
    await Promise.all(faltan.map(async f => {
        try {
            const r = await fetch(`/reporte-dia?fecha=${encodeURIComponent(f)}`, { headers: cabeceraAuth() });
            if (r.ok) guardado[f] = Number((await r.json()).total_ingresos || 0);
        } catch (e) { /* sin ese día: la tendencia lo omite */ }
    }));
    try { sessionStorage.setItem('historial_caja', JSON.stringify(guardado)); } catch (e) {}
    historialCaja = dias.filter(f => guardado[f] !== undefined).map(f => ({ fecha: f, total: guardado[f] }));
    return historialCaja;
}

// Dibuja la línea de los 7 días y el cambio frente a ayer
async function pintarTendenciaCaja(totalHoy, panelId = 'panel-cuadre-caja') {
    const caja = document.getElementById(`tendencia-${panelId}`);
    if (!caja) return;
    const previos = await cargarHistorialCaja();
    const puntos = [...previos, { fecha: isoLocal(new Date()), total: Number(totalHoy || 0) }];
    if (puntos.length < 2) { caja.hidden = true; return; }

    const W = 260, H = 74, P = 6;
    const max = Math.max(...puntos.map(p => p.total), 1);
    const x = i => P + (i * (W - 2 * P)) / (puntos.length - 1);
    const y = v => H - P - (v / max) * (H - 2 * P - 8);
    const linea = puntos.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.total).toFixed(1)}`).join(' ');
    const area = `${linea} L${x(puntos.length - 1).toFixed(1)},${H} L${x(0).toFixed(1)},${H} Z`;
    const ultimo = puntos[puntos.length - 1];
    const diasCortos = puntos.map(p => new Date(p.fecha + 'T12:00:00').toLocaleDateString('es-EC', { weekday: 'narrow' }).toUpperCase());
    const semana = puntos.reduce((s, p) => s + p.total, 0);

    caja.innerHTML = `
        <div class="tendencia-cab"><span>Ingresos de los últimos 7 días</span><b>${dinero(semana)}</b></div>
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
            <defs><linearGradient id="grad-tendencia" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stop-color="currentColor" stop-opacity=".25"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/>
            </linearGradient></defs>
            <path d="${area}" fill="url(#grad-tendencia)"/>
            <path d="${linea}" fill="none" stroke="#C6FF3D" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
            <circle cx="${x(puntos.length - 1)}" cy="${y(ultimo.total)}" r="3.5" fill="#C6FF3D"/>
        </svg>
        <div class="tendencia-dias">${diasCortos.map((d, i) => `<span${i === diasCortos.length - 1 ? ' class="hoy"' : ''}>${i === diasCortos.length - 1 ? 'Hoy' : d}</span>`).join('')}</div>`;
    caja.hidden = false;

    // Cambio frente a ayer en la cifra de ingresos
    const ayer = previos.length ? previos[previos.length - 1].total : null;
    const delta = document.getElementById(`delta-ingresos-${panelId}`);
    if (delta && ayer !== null && ayer > 0) {
        const cambio = Math.round(((ultimo.total - ayer) / ayer) * 100);
        delta.textContent = `${cambio >= 0 ? '+' : ''}${cambio}% frente a ayer`;
        delta.className = `delta ${cambio >= 0 ? 'sube' : 'baja'}`;
    }
}

// Pestañas del detalle del cuadre: muestra una tabla a la vez
export function mostrarPestanaCuadre(boton) {
    const lista = boton.closest('.pestanas');
    lista.querySelectorAll('[role="tab"]').forEach(t => {
        const activa = t === boton;
        t.setAttribute('aria-selected', String(activa));
        const panel = document.getElementById(t.getAttribute('aria-controls'));
        if (panel) panel.hidden = !activa;
    });
}

// Al cerrar sesión se olvida el historial de la caja
export function reiniciarHistorialCaja() {
    historialCaja = null;
}
