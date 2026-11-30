// ==============================================================================
// comisiones.js
// Liquidación de técnicos por rango de fechas y ranking anual en vivo.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { mostrarNotificacion } from './chat-geor.js';
import { dinero } from './cuadre-caja.js';
import { escaparHTML } from './modal-aviso.js';
import { esperarModulos, moduloActivo } from './sesion-y-modulos.js';

// ==============================================================================
// REPORTE DE LIQUIDACIÓN QUINCENAL / PERSONALIZADA
// ==============================================================================
export async function cargarLiquidacionFechas() {
    const token = localStorage.getItem("taller_token");
    const fechaInicio = document.getElementById('fechaInicioLiq').value;
    const fechaFin = document.getElementById('fechaFinLiq').value;
    const contenedorResultado = document.getElementById('resultado-liquidacion');

    if (!fechaInicio || !fechaFin) {
        mostrarNotificacion("Por favor selecciona ambas fechas para el corte de liquidación.", "warning");
        return;
    }

    if (fechaInicio > fechaFin) {
        mostrarNotificacion("La fecha de inicio no puede ser posterior a la fecha final.", "warning");
        return;
    }

    contenedorResultado.innerHTML = `<p class="cargando-panel">Calculando liquidación del periodo…</p>`;

    try {
        const response = await fetch(`/reporte-liquidacion?fecha_inicio=${fechaInicio}&fecha_fin=${fechaFin}`, {
            headers: { 'Authorization': `Bearer ${token}` }
        });

        if (!response.ok) {
            const errData = await response.json().catch(() => ({}));
            contenedorResultado.innerHTML = "";
            mostrarNotificacion(errData.detail || "Error al calcular la liquidación.", "warning");
            return;
        }

        const data = await response.json();
        renderizarLiquidacion(data);

    } catch (error) {
        contenedorResultado.innerHTML = "";
        mostrarNotificacion("Error de conexión al generar la liquidación.", "error");
    }
}

function renderizarLiquidacion(data) {
    const contenedor = document.getElementById('resultado-liquidacion');
    if (!contenedor) return;

    let filas = data.liquidacion_tecnicos.length > 0
        ? data.liquidacion_tecnicos.map(t => `
            <tr>
                <td>${escaparHTML(t.tecnico)}</td>
                <td class="centro">${t.trabajos_realizados}</td>
                <td class="num">${dinero(t.facturacion_total)}</td>
                <td class="num">${dinero(t.mano_de_obra_acumulada)}</td>
                <td class="num comision">${dinero(t.comision_a_pagar)}</td>
            </tr>`).join('')
        : `<tr><td colspan="5" class="vacio">No hay registros en este periodo.</td></tr>`;

    contenedor.innerHTML = `
        <h4 class="titulo-resultado">Resultado: ${escaparHTML(data.periodo)}</h4>
        <div class="tabla-scroll">
            <table class="tabla-caja">
                <thead>
                    <tr>
                        <th>Técnico</th>
                        <th style="text-align: center;">Trabajos</th>
                        <th style="text-align: right;">Facturación total</th>
                        <th style="text-align: right;">Mano de obra (neto)</th>
                        <th style="text-align: right;">Comisión a pagar</th>
                    </tr>
                </thead>
                <tbody>${filas}</tbody>
            </table>
        </div>
    `;
}
// ==============================================================================
// LEADERBOARD / RANKING ANUAL EN VIVO
// ==============================================================================
export async function cargarRankingAnual() {
    const token = localStorage.getItem("taller_token");
    const contenedor = document.getElementById('resultado-ranking-anual');
    if (!contenedor) return;
    await esperarModulos();
    if (!moduloActivo('tecnicos')) return;   // el plan no incluye técnicos

    contenedor.innerHTML = `<p class="cargando-panel">Cargando posiciones del año…</p>`;

    try {
        const response = await fetch('/ranking-anual', {
            headers: { 'Authorization': `Bearer ${token}` }
        });

        if (!response.ok) {
            contenedor.innerHTML = `<p class="cargando-panel error">No se pudo cargar el ranking anual. Pulsa Actualizar para reintentar.</p>`;
            return;
        }

        const data = await response.json();
        renderizarRankingAnual(data);

    } catch (error) {
        console.error("Error:", error);
        contenedor.innerHTML = `<p class="cargando-panel error">Sin conexión con el servidor. Pulsa Actualizar para reintentar.</p>`;
    }
}

function renderizarRankingAnual(data) {
    const contenedor = document.getElementById('resultado-ranking-anual');
    if (!contenedor) return;
    const e = escaparHTML;
    const lista = data.leaderboard || [];
    if (!lista.length) {
        contenedor.innerHTML = `<p class="cargando-panel">Aún no hay órdenes con técnico asignado este año.</p>`;
        return;
    }

    // La barra de cada técnico se mide contra la comisión más alta del año
    const maxComision = Math.max(...lista.map(t => Number(t.comision_acumulada) || 0), 1);
    // Color estable por técnico para su inicial
    const TONOS = ['#8B5CF6', '#34C77B', '#3B82F6', '#F59E0B', '#EC4899', '#14B8A6', '#F97316'];
    const tono = nombre => TONOS[[...String(nombre)].reduce((a, c) => a + c.charCodeAt(0), 0) % TONOS.length];

    const filas = lista.map((t, i) => {
        const medalla = t.posicion <= 3 ? `puesto-top puesto-${t.posicion}` : '';
        const ancho = Math.max(4, Math.round(((Number(t.comision_acumulada) || 0) / maxComision) * 100));
        const inicial = String(t.tecnico || '?').trim().charAt(0).toUpperCase();
        return `
            <li class="fila-tecnico${i >= 5 ? ' fila-extra' : ''}"${i >= 5 ? ' hidden' : ''}>
                <span class="puesto ${medalla}">${t.posicion}</span>
                <span class="avatar-tecnico" style="--tono:${tono(t.tecnico)}">${e(inicial)}</span>
                <div class="datos-tecnico">
                    <div class="fila-nombre">
                        <b>${e(t.tecnico)}</b>
                        <span class="comision">${dinero(t.comision_acumulada)}</span>
                    </div>
                    <div class="barra-tecnico"><span style="width:${ancho}%"></span></div>
                    <div class="fila-meta">
                        <span>${t.trabajos_totales} trabajos</span>
                        <span>Facturado ${dinero(t.facturacion_anual)}</span>
                        <span>Mano de obra ${dinero(t.mano_de_obra_acumulada)}</span>
                    </div>
                </div>
            </li>`;
    }).join('');

    contenedor.innerHTML = `
        <ol class="lista-ranking">${filas}</ol>
        ${lista.length > 5 ? `<button type="button" class="btn-chico ver-todos" onclick="this.closest('#resultado-ranking-anual').querySelectorAll('.fila-extra').forEach(f => f.hidden = false); this.remove();">Ver los ${lista.length} técnicos</button>` : ''}
    `;
}
