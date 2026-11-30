// ==============================================================================
// admin/tema.js
// Tema claro/oscuro (misma preferencia que la app del taller).
// Panel de administración (admin.html). Los archivos comparten el ámbito
// global y se cargan en el orden indicado en admin.html.
// ==============================================================================

// ==========================================================================
// TEMA CLARO / OSCURO (misma preferencia que la app del taller)
// ==========================================================================
const ICONO_LUNA = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
const ICONO_SOL = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

function prefiereMenosMovimiento() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function alternarTema() {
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

function actualizarIconoTema(tema) {
    elModal('icono-tema').innerHTML = tema === 'dark' ? ICONO_LUNA : ICONO_SOL;
    elModal('texto-tema').textContent = tema === 'dark' ? 'Oscuro' : 'Claro';
}
