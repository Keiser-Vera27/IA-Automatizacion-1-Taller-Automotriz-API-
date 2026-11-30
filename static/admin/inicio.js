// ==============================================================================
// admin/inicio.js
// Arranque del panel: se carga al final, cuando ya existen todas las funciones.
// Panel de administración (admin.html). Los archivos comparten el ámbito
// global y se cargan en el orden indicado en admin.html.
// ==============================================================================

// Al abrir la página: si hay una sesión guardada, entra directo
(async () => {
    const token = localStorage.getItem("admin_token");
    if (token) await verificarAcceso(token);
})();
