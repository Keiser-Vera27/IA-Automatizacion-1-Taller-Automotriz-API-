// ==============================================================================
// admin/navegacion.js
// Navegación entre secciones y menú del panel.
// Panel de administración (admin.html). Los archivos comparten el ámbito
// global y se cargan en el orden indicado en admin.html.
// ==============================================================================

// ==========================================================================
// NAVEGACIÓN ENTRE SECCIONES
// ==========================================================================
function toggleMenu(forzarAbierto) {
    // En escritorio la navegación siempre está visible; en el celular es un cajón
    const menu = elModal('menu-lateral');
    const abrir = typeof forzarAbierto === 'boolean' ? forzarAbierto : !menu.classList.contains('abierto');
    menu.classList.toggle('abierto', abrir);
    document.querySelector('.nav-fondo').classList.toggle('visible', abrir);
}

// Vuelve a disparar la animación de entrada de la sección
function reanimar(el) {
    if (!el || prefiereMenosMovimiento()) return;
    el.classList.remove('vista-entra');
    void el.offsetWidth;
    el.classList.add('vista-entra');
}

function cambiarSeccion(id) {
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
        if (fichaPendiente) { const f = fichaPendiente; fichaPendiente = null; abrirFicha360(f); }
        else if (tallerAbierto) abrirFicha360(tallerAbierto, { desdeLista: true, mostrar: false });
    }
    else if (id === 'sec-planes') cargarVistaPlanes();
    else if (id === 'sec-monitor') cargarColaIA();
}
