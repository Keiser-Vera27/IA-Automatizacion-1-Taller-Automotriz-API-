// ==============================================================================
// navegacion.js
// Navegación entre vistas y menú hamburguesa.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cargarServicios } from './catalogo-servicios.js';
import { cargarDatosDashboard } from './dashboard.js';
import { iniciarVistaGarantias } from './garantias.js';
import { reanimar } from './tema-y-movimiento.js';
import { iniciarVistaVehiculos } from './vehiculos-clientes.js';

// ==========================================================================
// NAVEGACIÓN Y MENÚ HAMBURGUESA
// ==========================================================================
export function toggleMenu(forzarAbierto) {
    // En escritorio la navegación siempre está visible; en el celular es un cajón
    const menu = document.getElementById('menu-lateral');
    const fondo = document.querySelector('.nav-fondo');
    const abrir = typeof forzarAbierto === 'boolean' ? forzarAbierto : !menu.classList.contains('abierto');
    menu.classList.toggle('abierto', abrir);
    if (fondo) fondo.classList.toggle('visible', abrir);
}

function cerrarMenu() { toggleMenu(false); }

export function cambiarVista(idVista, desdeMenu = true) {
    // Ocultar todas las vistas
    const vistas = document.querySelectorAll('.vista-app');
    vistas.forEach(vista => vista.style.display = 'none');
    
    // Mostrar la vista seleccionada
    document.getElementById(idVista).style.display = 'block';
    document.body.dataset.vista = idVista;
    reanimar(document.getElementById(idVista), 'vista-entra');

    // Marcar la sección actual en el menú lateral y en la barra inferior
    document.querySelectorAll('[data-vista]').forEach(b => {
        if (b.dataset.vista === idVista) b.setAttribute('aria-current', 'page');
        else b.removeAttribute('aria-current');
    });
    window.scrollTo(0, 0);
    
    // Cerrar el cajón del menú (en el celular)
    cerrarMenu();
    
    // Si entramos al dashboard, cargamos los gráficos (lo programaremos luego)
    if (idVista === 'vista-dashboard') {
        cargarDatosDashboard(); 
    } else if (idVista === 'vista-servicios') {
        cargarServicios();
    } else if (idVista === 'vista-garantias') {
        iniciarVistaGarantias();
    } else if (idVista === 'vista-vehiculos') {
        iniciarVistaVehiculos();
    }
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Cerrar el cajón con Escape
    document.addEventListener('keydown', e => { if (e.key === 'Escape') cerrarMenu(); });
}
