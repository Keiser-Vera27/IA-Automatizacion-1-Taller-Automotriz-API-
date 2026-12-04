// ==============================================================================
// admin/sesion.js
// Inicio y cierre de sesión del superadministrador.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { elModal } from './modal.js';
import { cambiarSeccion } from './navegacion.js';
import { cargarPlanes, llenarSelectPlanes } from './planes-datos.js';
import { cargarDashboard } from './resumen.js';
import { actualizarIconoTema } from './tema.js';

// ==========================================================================
// SESIÓN
// ==========================================================================
export function alternarVerClave(forzarOculta = false) {
    const input = elModal('admin_password');
    const boton = elModal('ver-clave');
    const mostrar = forzarOculta ? false : input.type === 'password';
    input.type = mostrar ? 'text' : 'password';
    boton.setAttribute('aria-pressed', String(mostrar));
    boton.setAttribute('aria-label', mostrar ? 'Ocultar contraseña' : 'Mostrar contraseña');
}

export async function loginAdmin() {
    const em = elModal("admin_email").value.trim();
    const pw = elModal("admin_password").value;
    const error = elModal("login_error");
    const boton = document.querySelector('#login-container .btn-login');
    error.textContent = '';
    if (!em || !pw) { error.textContent = 'Escribe tu correo y tu contraseña.'; return; }
    if (boton.classList.contains('enviando')) return;

    // Estado "Ingresando..." mientras responde el servidor
    const ponerEnviando = activo => {
        boton.classList.toggle('enviando', activo);
        boton.disabled = activo;
        boton.setAttribute('aria-busy', String(activo));
        boton.textContent = activo ? 'Ingresando...' : 'Ingresar';
    };
    ponerEnviando(true);
    try {
        const res = await fetch("/login", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email: em, password: pw })
        });
        const data = await res.json();
        if (data.status === "success" && data.token) {
            localStorage.setItem("admin_token", data.token);
            localStorage.setItem("admin_email", em);
            const ok = await verificarAcceso(data.token);
            if (!ok) error.textContent = 'Esta cuenta no tiene permisos de administrador.';
        } else {
            error.textContent = 'Correo o contraseña incorrectos.';
        }
    } catch {
        error.textContent = 'No se pudo conectar con el servidor. Intenta de nuevo.';
    } finally {
        ponerEnviando(false);
    }
}

// Comprueba que el token sea de superadmin y abre el panel. Devuelve true/false.
export async function verificarAcceso(token) {
    try {
        const res = await fetch("/admin/talleres", { headers: { 'Authorization': `Bearer ${token}` } });
        if (!res.ok) throw new Error();
    } catch {
        localStorage.removeItem("admin_token");
        return false;
    }
    elModal("login-container").hidden = true;
    elModal("panel-admin").hidden = false;
    elModal("adm-correo").textContent = localStorage.getItem("admin_email") || 'Administrador';
    actualizarIconoTema(document.documentElement.getAttribute('data-theme') || 'dark');
    alternarVerClave(true);
    await cargarPlanes().then(llenarSelectPlanes);
    const seccion = sessionStorage.getItem('adm_seccion') || 'sec-resumen';
    if (seccion !== 'sec-resumen') cargarDashboard();   // contador de errores del menú
    cambiarSeccion(seccion);
    return true;
}

export const cerrarSesionAdmin = () => {
    localStorage.removeItem("admin_token");
    sessionStorage.removeItem('adm_seccion');
    location.reload();
};
