// ==============================================================================
// tema-y-movimiento.js
// Modo claro/oscuro y utilidades de movimiento (animaciones de cifras, respeto a 'reducir movimiento').
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { dinero } from './cuadre-caja.js';
import { renderTendencia, ultimoDashboard } from './dashboard.js';

// ==============================================================================
// Script del Taller Automotriz - Autotronic Solutions IA
// ==============================================================================

// Modo claro/oscuro (persistido en localStorage, aplicado también al cargar en index.html)
export function alternarTema() {
    // Fundido suave entre temas donde el navegador lo permite (y sin él, cambio directo)
    if (document.startViewTransition && !prefiereMenosMovimiento()) {
        document.startViewTransition(aplicarCambioTema);
    } else {
        aplicarCambioTema();
    }
}

function aplicarCambioTema() {
    const raiz = document.documentElement;
    const temaActual = raiz.getAttribute("data-theme") || "dark";
    const nuevoTema = temaActual === "light" ? "dark" : "light";
    raiz.setAttribute("data-theme", nuevoTema);
    localStorage.setItem("as_tema", nuevoTema);
    actualizarIconoTema(nuevoTema);
    // El gráfico del dashboard toma sus colores del tema: se redibuja
    if (typeof ultimoDashboard !== 'undefined' && ultimoDashboard) renderTendencia(ultimoDashboard);
}

// ==============================================================================
// MOVIMIENTO: utilidades compartidas (ver la sección MOVIMIENTO de style.css)
// ==============================================================================
function prefiereMenosMovimiento() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// Vuelve a disparar la animación de entrada de un elemento (al cambiar de vista)
export function reanimar(el, clase) {
    if (!el || prefiereMenosMovimiento()) return;
    el.classList.remove(clase);
    void el.offsetWidth;   // fuerza el reinicio de la animación
    el.classList.add(clase);
}

// Las cifras grandes cuentan desde su valor anterior hasta el nuevo (700 ms, desacelerando).
// Solo se animan formatos sin ambigüedad: enteros ("248") y dinero ("$1,234.50").
// Si el valor no cambió, no se anima (al filtrar o repintar no se repite).
const valoresCifras = new Map();
export function animarCifras(raiz, selector = '.veh-cifra-valor, .dash-kpi-valor, .cifra dd') {
    if (!raiz) return;
    raiz.querySelectorAll(selector).forEach((el, i) => {
        const texto = el.textContent.trim();
        const esDinero = /^\$[\d,]+\.\d{2}$/.test(texto);
        const esEntero = /^\d{1,7}$/.test(texto);
        if (!esDinero && !esEntero) return;
        const destino = Number(texto.replace(/[$,]/g, ''));
        const clave = (raiz.id || 'cifras') + ':' + (el.id || i);
        const origen = valoresCifras.has(clave) ? valoresCifras.get(clave) : 0;
        valoresCifras.set(clave, destino);
        if (origen === destino || prefiereMenosMovimiento()) return;
        const formato = v => esDinero ? dinero(v) : String(Math.round(v));
        const inicio = performance.now(), duracion = 700;
        const paso = ahora => {
            const t = Math.min(1, (ahora - inicio) / duracion);
            const e = 1 - Math.pow(1 - t, 3);                 // ease-out cúbico
            el.textContent = formato(origen + (destino - origen) * e);
            if (t < 1 && el.isConnected) requestAnimationFrame(paso);
            else el.textContent = texto;                       // termina con el texto exacto
        };
        requestAnimationFrame(paso);
    });
}

const ICONO_LUNA = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
const ICONO_SOL = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

export function actualizarIconoTema(tema) {
    const icono = document.getElementById("icono-tema");
    const texto = document.getElementById("texto-tema");
    if (!icono || !texto) return;
    // Íconos SVG (luna/sol) en lugar de caracteres especiales
    icono.innerHTML = tema === "dark" ? ICONO_LUNA : ICONO_SOL;
    texto.innerText = tema === "dark" ? "Oscuro" : "Claro";
}
