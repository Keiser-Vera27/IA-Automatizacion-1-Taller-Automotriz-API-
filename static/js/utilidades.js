// ==============================================================================
// utilidades.js
// Funciones pequeñas que usan varios archivos de la app.
// ==============================================================================

// Fecha local en formato AAAA-MM-DD (sin pasar por UTC)
export function isoLocal(d) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
