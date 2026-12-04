// ==============================================================================
// ordenes-del-dia.js
// Órdenes cerradas de un día pasado (pedidas desde el chat).
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cabeceraAuth } from './catalogo-servicios.js';
import { generarImagenFactura } from './comprobantes.js';
import { descargarCuadreCaja, dinero, renderizarCuadreDeCaja } from './cuadre-caja.js';
import { escaparHTML, mostrarModal } from './modal-aviso.js';

// ==========================================================================
// ÓRDENES CERRADAS DE UN DÍA PASADO (pedidas desde el chat)
// Respaldo cuando no se descargó el cierre: se puede bajar cada orden en PNG
// o el cuadre de caja completo de esa fecha, igual al del panel principal.
// ==========================================================================
let ordenesDelDia = null;   // última respuesta: { fecha, fecha_legible, resumen, ordenes: [...] }

export function mostrarOrdenesDelDia(data) {
    ordenesDelDia = data;
    const e = escaparHTML;
    const r = data.resumen || {};
    const ordenes = data.ordenes || [];

    const resumen = ordenes.length
        ? `<div class="od-resumen">
               <span><b>${r.cerradas}</b> cerradas</span>
               <span><b>${r.cobradas}</b> cobradas · <b>${dinero(r.total_cobrado)}</b></span>
               ${r.sin_cobro ? `<span><b>${r.sin_cobro}</b> sin cobro</span>` : ''}
           </div>`
        : `<p class="vacio-vehiculos">No hay órdenes cerradas ese día. Igual puedes descargar el cierre de caja (incluye egresos).</p>`;

    const lista = ordenes.map((o, i) => {
        const sinCobro = o.estado !== 'Terminado';
        const pago = sinCobro
            ? `<span class="badge-estado estado-sin-cobro">Sin cobro</span>${o.motivo_cierre ? ` <span class="od-sub">${e(o.motivo_cierre)}</span>` : ''}`
            : `<b>${dinero(o.cobro)}</b> <span class="od-sub">${e([o.metodo_pago, o.banco].filter(Boolean).join(' · '))}</span>`;
        return `<article class="od-orden">
            <header class="od-cab">
                <span class="od-hora">${e(o.hora || '--:--')}</span>
                <b>${e(o.vehiculo)}</b>${o.modelo ? ` <span class="od-sub">${e(o.modelo)}</span>` : ''}
                <span class="od-num">N° ${e(String(o.id))}</span>
            </header>
            <div class="od-linea">${e(o.cliente)}${o.oficial ? ` · Técnico: ${e(o.oficial)}` : ''}</div>
            ${o.trabajo ? `<div class="od-linea od-trabajo">${e(o.trabajo)}</div>` : ''}
            <div class="od-pie">
                <div>${pago}</div>
                <button type="button" class="dash-chip" onclick="descargarOrdenDelDia(${i}, this)">Descargar PNG</button>
            </div>
        </article>`;
    }).join('');

    mostrarModal({ tipo: 'info', titulo: `Órdenes cerradas · ${data.fecha_legible || data.fecha}` });
    document.querySelector('#modal-aviso .modal-caja').classList.add('ancho');
    document.getElementById('modal-mensaje').innerHTML = `
        <div class="od-contenedor">
            ${resumen}
            <button type="button" id="btn-cierre-dia" class="btn-cierre-dia" onclick="descargarCierreDelDia()">
                Descargar cierre de caja del día (PNG)
            </button>
            ${ordenes.length ? `<div class="od-lista">${lista}</div>` : ''}
        </div>`;
}

// Descarga una orden puntual con la misma plantilla de "Orden de Trabajo"
export async function descargarOrdenDelDia(indice, boton) {
    const item = ordenesDelDia && ordenesDelDia.ordenes[indice];
    if (!item) return;
    const texto = boton ? boton.textContent : '';
    try {
        if (boton) { boton.disabled = true; boton.textContent = 'Generando...'; }
        await generarImagenFactura(item.orden);
    } finally {
        if (boton) { boton.disabled = false; boton.textContent = texto; }
    }
}

// Pide el cuadre de esa fecha a /reporte-dia, lo dibuja FUERA de pantalla con
// el mismo diseño del panel principal y lo descarga como PNG.
export async function descargarCierreDelDia() {
    if (!ordenesDelDia) return;
    const fecha = ordenesDelDia.fecha;
    const boton = document.getElementById('btn-cierre-dia');
    const textoBoton = boton ? boton.textContent : '';
    const idContenedor = 'panel-cuadre-historico';
    let contenedor = null;

    try {
        if (boton) { boton.disabled = true; boton.textContent = 'Generando cierre de caja...'; }
        const res = await fetch(`/reporte-dia?fecha=${encodeURIComponent(fecha)}`, { headers: cabeceraAuth() });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);

        // Contenedor temporal, invisible para el usuario, a ancho de escritorio
        contenedor = document.createElement('div');
        contenedor.id = idContenedor;
        contenedor.style.cssText = 'position:fixed; left:-10000px; top:0; width:1000px;';
        document.body.appendChild(contenedor);

        renderizarCuadreDeCaja(data, idContenedor);
        // Fuera del panel principal no hacen falta (y evitan ids duplicados)
        contenedor.querySelectorAll('#estado-cuadre, #btn-descargar-cuadre').forEach(n => n.remove());

        await descargarCuadreCaja(idContenedor);
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo descargar el cierre', mensaje: escaparHTML(err.message || 'Error desconocido.') });
    } finally {
        if (contenedor) contenedor.remove();
        if (boton) { boton.disabled = false; boton.textContent = textoBoton; }
    }
}
