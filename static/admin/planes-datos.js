// ==============================================================================
// admin/planes-datos.js
// Planes y módulos: datos compartidos (planes y catálogo de módulos).
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

// ==========================================================================
//   PLANES Y MÓDULOS
//   Plan = qué funciones tiene un taller. Excepción = un módulo activado o
//   quitado solo a ese taller (con fecha de fin opcional, ej. prueba gratis).
//   El backend valida todo (dependencias, fechas); aquí solo se ayuda.
// ==========================================================================
export let planesCache = [];
export let catalogoModulos = [];

// Escapa texto para meterlo en HTML (nombres de talleres, notas, etc.)
export function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function cabeceraAdmin(json = false) {
    const h = { 'Authorization': `Bearer ${localStorage.getItem("admin_token")}` };
    if (json) h['Content-Type'] = 'application/json';
    return h;
}

export function nombrePlan(codigo) {
    const p = planesCache.find(x => x.codigo === codigo);
    return p ? p.nombre : codigo;
}

export function nombreModulo(clave) {
    const m = catalogoModulos.find(x => x.clave === clave);
    return m ? m.nombre : clave;
}

export async function cargarPlanes() {
    try {
        const res = await fetch("/admin/planes", { headers: cabeceraAdmin() });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
        planesCache = data.planes || [];
        catalogoModulos = data.modulos || [];
        return true;
    } catch (e) {
        planesCache = [];
        return e.message;     // texto del error (ej. falta ejecutar el SQL)
    }
}

export function llenarSelectPlanes() {
    const sel = document.getElementById("nuevo_plan_codigo");
    if (!sel) return;
    if (!planesCache.length) {
        sel.innerHTML = '<option value="">Sin planes (ejecuta el SQL de planes)</option>';
        return;
    }
    sel.innerHTML = planesCache.map(p => `<option value="${esc(p.codigo)}">Plan ${esc(p.nombre)}</option>`).join('');
    // Por defecto el plan más completo (el último)
    sel.value = planesCache[planesCache.length - 1].codigo;
}

// Los datos compartidos solo se cambian con estas funciones
export function fijarPlanesCache(planes) {
    planesCache = planes;
}

export function fijarCatalogoModulos(modulos) {
    catalogoModulos = modulos;
}
