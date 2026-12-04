// ==============================================================================
// admin/planes.js
// Sección de planes: precios y módulos de cada plan.
// Módulo del panel de administración (admin.html): importa lo que usa de
// otros archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { cerrarModal, confirmarAccion, elModal, mostrarAviso } from './modal.js';
import { cambiarSeccion } from './navegacion.js';
import { cabeceraAdmin, cargarPlanes, catalogoModulos, esc, fijarPlanesCache, llenarSelectPlanes, nombreModulo, planesCache } from './planes-datos.js';
import { dinero, fijarUltimoResumen, ultimoResumen } from './resumen.js';

// ==========================================================================
// PLANES Y MÓDULOS (sección)
//   Una tarjeta por plan: nombre, precios por periodo (con su equivalente
//   mensual y el ahorro), módulos con interruptores y guardar solo si cambió.
// ==========================================================================
function abrirPlanes() { cambiarSeccion('sec-planes'); }

// Cuántos talleres tiene cada plan y cuánto aportan al mes (del Resumen)
async function estadisticasPlanes() {
    if (!ultimoResumen) {
        try {
            const res = await fetch('/admin/resumen?meses=6', { headers: cabeceraAdmin() });
            if (res.ok) fijarUltimoResumen(await res.json());
        } catch { /* sin estadísticas: las tarjetas funcionan igual */ }
    }
    return Object.fromEntries((ultimoResumen?.planes || []).map(p => [p.codigo, p]));
}

export async function cargarVistaPlanes() {
    const cont = elModal("lista-planes");
    cont.innerHTML = '<p class="res-vacio-chico">Cargando planes...</p>';
    const ok = await cargarPlanes();
    if (ok !== true) { cont.innerHTML = `<div class="res-aviso">${esc(ok)}</div>`; return; }
    const stats = await estadisticasPlanes();
    cont.innerHTML = planesCache.map(p => {
        const s = stats[p.codigo];
        const precio = (periodo, etiqueta) => `
            <label class="pla-precio"><span>${etiqueta}</span>
                <span class="pla-input-dinero"><i>$</i><input type="number" min="0" step="0.01" class="inp-precio" data-periodo="${periodo}"
                    value="${Number(p[`precio_${periodo}`]).toFixed(2)}" oninput="cambioEnPlan(this)"></span>
                <small class="pla-equiv" data-equiv="${periodo}"></small></label>`;
        return `
        <section class="pla-card res-card" data-codigo="${esc(p.codigo)}">
            <header class="pla-cab">
                <label class="pla-nombre"><span class="solo-lector">Nombre del plan</span>
                    <input type="text" class="inp-nombre" value="${esc(p.nombre)}" maxlength="40" oninput="cambioEnPlan(this)"></label>
                <div class="pla-stats">
                    <span class="res-plan">${s ? `${s.talleres} taller${s.talleres === 1 ? '' : 'es'}` : '0 talleres'}</span>
                    ${s ? `<span class="res-tenue">${dinero(s.mrr)} al mes</span>` : ''}
                </div>
            </header>
            <div class="pla-precios">
                ${precio('mensual', 'Mensual')}${precio('trimestral', 'Trimestral')}${precio('anual', 'Anual')}
            </div>
            <div class="pla-modulos">
                <span class="res-eti">Módulos incluidos <b class="pla-conteo"></b></span>
                ${catalogoModulos.map(m => `
                <label class="pla-switch" title="${esc(m.descripcion)}">
                    <span class="pla-switch-txt"><b>${esc(m.nombre)}</b>
                        <small>${esc(m.descripcion)}${m.requiere_nombres?.length ? ` Requiere: ${esc(m.requiere_nombres.join(', '))}.` : ''}</small></span>
                    <input type="checkbox" role="switch" value="${esc(m.clave)}" ${p.modulos.includes(m.clave) ? 'checked' : ''}
                        onchange="ajustarDependencias(this); cambioEnPlan(this)">
                    <i aria-hidden="true"></i>
                </label>`).join('')}
            </div>
            <footer class="pla-pie">
                <span class="pla-estado res-tenue">Sin cambios</span>
                <button type="button" class="btn-chico" onclick="descartarPlan(this)" disabled>Descartar</button>
                <button type="button" class="btn btn-primario" onclick="guardarPlan('${esc(p.codigo)}', this)" disabled>Guardar plan</button>
            </footer>
        </section>`;
    }).join('') || '<p class="res-vacio-chico">No hay planes configurados.</p>';
    document.querySelectorAll('.pla-card').forEach(c => { c.dataset.original = JSON.stringify(leerPlan(c)); actualizarCardPlan(c); });
}

// Lo que dice la tarjeta ahora mismo (para comparar con lo guardado y para enviar)
function leerPlan(card) {
    const precio = p => Math.round(parseFloat(card.querySelector(`.inp-precio[data-periodo="${p}"]`).value || '0') * 100) / 100;
    return {
        nombre: card.querySelector('.inp-nombre').value.trim(),
        precio_mensual: precio('mensual'), precio_trimestral: precio('trimestral'), precio_anual: precio('anual'),
        modulos: [...card.querySelectorAll('input[type=checkbox]:checked')].map(c => c.value)
    };
}

export function cambioEnPlan(el) { actualizarCardPlan(el.closest('.pla-card')); }

// Equivalente mensual, ahorro, conteo de módulos y botones según haya cambios
function actualizarCardPlan(card) {
    const datos = leerPlan(card);
    const meses = { trimestral: 3, anual: 12 };
    Object.entries(meses).forEach(([periodo, n]) => {
        const el = card.querySelector(`[data-equiv="${periodo}"]`);
        const mensual = datos[`precio_${periodo}`] / n;
        const ahorro = datos.precio_mensual ? Math.round((1 - mensual / datos.precio_mensual) * 100) : 0;
        el.textContent = datos[`precio_${periodo}`] ? `${dinero(mensual)} al mes${ahorro > 0 ? `, ahorra ${ahorro}%` : ''}` : '';
    });
    card.querySelector('[data-equiv="mensual"]').textContent = datos.precio_mensual ? 'Precio base' : '';
    card.querySelector('.pla-conteo').textContent = `${datos.modulos.length} de ${catalogoModulos.length}`;
    const cambiado = JSON.stringify(datos) !== card.dataset.original;
    card.classList.toggle('con-cambios', cambiado);
    card.querySelector('.pla-estado').textContent = cambiado ? 'Cambios sin guardar' : 'Sin cambios';
    card.querySelectorAll('.pla-pie button').forEach(b => b.disabled = !cambiado);
}

export function descartarPlan(btn) {
    const card = btn.closest('.pla-card');
    const o = JSON.parse(card.dataset.original);
    card.querySelector('.inp-nombre').value = o.nombre;
    ['mensual', 'trimestral', 'anual'].forEach(p => card.querySelector(`.inp-precio[data-periodo="${p}"]`).value = o[`precio_${p}`].toFixed(2));
    card.querySelectorAll('input[type=checkbox]').forEach(c => c.checked = o.modulos.includes(c.value));
    actualizarCardPlan(card);
}

// Marcar un módulo marca sus requisitos; desmarcar un requisito desmarca a quien lo necesita
export function ajustarDependencias(check) {
    const card = check.closest('.pla-card');
    const marcar = (clave, v) => { const c = card.querySelector(`input[type=checkbox][value="${clave}"]`); if (c) c.checked = v; };
    const mod = catalogoModulos.find(m => m.clave === check.value);
    if (check.checked) (mod.requiere || []).forEach(r => marcar(r, true));
    else catalogoModulos.filter(m => (m.requiere || []).includes(check.value)).forEach(m => marcar(m.clave, false));
}

export async function guardarPlan(codigo, btn) {
    const card = btn.closest('.pla-card');
    const cuerpo = leerPlan(card);
    if (cuerpo.nombre.length < 2) { mostrarAviso('El nombre del plan debe tener al menos 2 letras.', 'error'); return; }
    const s = (await estadisticasPlanes())[codigo];
    const guardar = async () => {
        btn.disabled = true;
        try {
            const res = await fetch(`/admin/planes/${encodeURIComponent(codigo)}`, {
                method: "PUT", headers: cabeceraAdmin(true), body: JSON.stringify(cuerpo)
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const d = data.detail;
                mostrarAviso(typeof d === 'string' ? d : (Array.isArray(d) ? 'Revisa el nombre y los precios.' : `Error ${res.status}`), "error");
                return;
            }
            // Lo guardado pasa a ser el nuevo punto de comparación
            if (data.planes) fijarPlanesCache(data.planes);
            else fijarPlanesCache(planesCache.map(p => p.codigo === codigo ? { ...p, ...cuerpo } : p));
            card.dataset.original = JSON.stringify(cuerpo);
            actualizarCardPlan(card);
            llenarSelectPlanes();
            fijarUltimoResumen(null);   // el MRR esperado cambia con los precios
            mostrarAviso(`El plan ${cuerpo.nombre} quedó guardado y ya se aplica a sus talleres.`, "success", "Plan guardado");
        } catch {
            mostrarAviso("Error de conexión al servidor.", "error");
        } finally {
            actualizarCardPlan(card);
        }
    };
    // Si el plan tiene talleres y se quitan módulos, se avisa antes
    const original = JSON.parse(card.dataset.original);
    const quitados = original.modulos.filter(m => !cuerpo.modulos.includes(m));
    if (s?.talleres && quitados.length) {
        confirmarAccion({
            titulo: `¿Quitar módulos del plan ${cuerpo.nombre}?`,
            mensaje: `${s.talleres} taller${s.talleres === 1 ? '' : 'es'} dejará${s.talleres === 1 ? '' : 'n'} de ver: ${quitados.map(nombreModulo).join(', ')}. Sus datos no se borran, solo se ocultan.`,
            textoBoton: 'Guardar plan', alConfirmar: async () => { cerrarModal(); await guardar(); }
        });
    } else {
        await guardar();
    }
}
