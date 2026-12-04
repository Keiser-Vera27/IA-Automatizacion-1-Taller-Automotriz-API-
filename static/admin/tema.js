// ==============================================================================
// admin/tema.js
// Tema claro/oscuro (misma preferencia que la app del taller).
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { elModal } from './modal.js';

// ==========================================================================
// TEMA CLARO / OSCURO (misma preferencia que la app del taller)
// ==========================================================================
const ICONO_LUNA = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
const ICONO_SOL = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

export function prefiereMenosMovimiento() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function alternarTema() {
    const cambiar = () => {
        const nuevo = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
        document.documentElement.setAttribute('data-theme', nuevo);
        localStorage.setItem('as_tema', nuevo);
        actualizarIconoTema(nuevo);
    };
    // Fundido suave entre temas donde el navegador lo permite
    if (document.startViewTransition && !prefiereMenosMovimiento()) document.startViewTransition(cambiar);
    else cambiar();
}

export function actualizarIconoTema(tema) {
    elModal('icono-tema').innerHTML = tema === 'dark' ? ICONO_LUNA : ICONO_SOL;
    elModal('texto-tema').textContent = tema === 'dark' ? 'Oscuro' : 'Claro';
}
