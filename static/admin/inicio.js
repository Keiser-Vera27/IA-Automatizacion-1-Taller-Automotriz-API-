// ==============================================================================
// admin/inicio.js
// Arranque del panel: se carga al final, cuando ya existen todas las funciones.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { verificarAcceso } from './sesion.js';


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Al abrir la página: si hay una sesión guardada, entra directo
    (async () => {
        const token = localStorage.getItem("admin_token");
        if (token) await verificarAcceso(token);
    })();
}
