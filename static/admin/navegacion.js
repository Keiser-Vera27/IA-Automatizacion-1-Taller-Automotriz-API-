// ==============================================================================
// admin/navegacion.js
// Navegación entre secciones y menú del panel.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { elModal } from './modal.js';
import { cargarColaIA } from './monitor-ia.js';
import { cargarVistaPlanes } from './planes.js';
import { cargarResumen } from './resumen.js';
import { abrirFicha360, cargarTalleres, cerrarVista360, tallerAbierto, tomarFichaPendiente } from './talleres.js';
import { prefiereMenosMovimiento } from './tema.js';

// ==========================================================================
// NAVEGACIÓN ENTRE SECCIONES
// ==========================================================================
export function toggleMenu(forzarAbierto) {
    // En escritorio la navegación siempre está visible; en el celular es un cajón
    const menu = elModal('menu-lateral');
    const abrir = typeof forzarAbierto === 'boolean' ? forzarAbierto : !menu.classList.contains('abierto');
    menu.classList.toggle('abierto', abrir);
    document.querySelector('.nav-fondo').classList.toggle('visible', abrir);
}

// Vuelve a disparar la animación de entrada de la sección
export function reanimar(el) {
    if (!el || prefiereMenosMovimiento()) return;
    el.classList.remove('vista-entra');
    void el.offsetWidth;
    el.classList.add('vista-entra');
}

export function cambiarSeccion(id) {
    document.querySelectorAll('.adm-seccion').forEach(s => s.hidden = s.id !== id);
    document.querySelectorAll('[data-seccion]').forEach(b => {
        if (b.dataset.seccion === id) b.setAttribute('aria-current', 'page');
        else b.removeAttribute('aria-current');
    });
    sessionStorage.setItem('adm_seccion', id);   // al recargar se vuelve a la misma sección
    reanimar(elModal(id));
    toggleMenu(false);
    window.scrollTo(0, 0);
    // Cada sección carga sus datos al abrirse
    if (id === 'sec-resumen') cargarResumen();
    else if (id === 'sec-talleres') {
        cerrarVista360();
        cargarTalleres();
        const pendiente = tomarFichaPendiente();
        if (pendiente) abrirFicha360(pendiente);
        else if (tallerAbierto) abrirFicha360(tallerAbierto, { desdeLista: true, mostrar: false });
    }
    else if (id === 'sec-planes') cargarVistaPlanes();
    else if (id === 'sec-monitor') cargarColaIA();
}
