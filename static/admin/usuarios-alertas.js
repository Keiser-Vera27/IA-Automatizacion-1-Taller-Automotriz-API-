// ==============================================================================
// admin/usuarios-alertas.js
// Panel del superadmin: cuentas de un taller con su rol (cambio auditado) y la
// administración del módulo de alertas de clientes SIN ver su contenido:
// conteos por taller, política de conservación, candidatas (solo ids) y la
// ejecución de eliminaciones que aprobó el supervisor del taller.
// El backend y la base vuelven a validar todo; aquí solo se muestran botones.
// ==============================================================================

import { abrirModal, confirmarAccion, elModal, mostrarAviso, showToast } from './modal.js';
import { cabeceraAdmin, esc } from './planes-datos.js';
import { fechaCorta } from './resumen.js';
import { talleresCache } from './talleres.js';

const ROLES = { personal: 'Personal', supervisor: 'Supervisor', jefe: 'Jefe (cuenta antigua, actúa como supervisor)' };

async function pedirAdmin(url, opciones = {}) {
    const res = await fetch(url, { ...opciones, headers: cabeceraAdmin(!!opciones.body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        const detalle = typeof data.detail === 'string' ? data.detail
            : Array.isArray(data.detail) ? (data.detail[0]?.msg?.replace(/^Value error, /, '') || 'Revisa los datos.') : `Error ${res.status}`;
        throw new Error(detalle);
    }
    return data;
}

// Cuentas del último listado: los botones pasan solo su posición (nunca JSON en el HTML)
let usuariosMostrados = [];

const nombreTaller = id => talleresCache.find(t => String(t.id) === String(id))?.nombre || 'Taller';

// ------------------------------------------------------------------------------
// Cuentas del taller y cambio de rol
// ------------------------------------------------------------------------------
export async function modalUsuariosTaller(tallerId) {
    let data;
    try {
        data = await pedirAdmin(`/admin/talleres/${encodeURIComponent(tallerId)}/usuarios`);
    } catch (err) {
        mostrarAviso(err.message, 'error', 'No se pudieron cargar las cuentas');
        return;
    }
    usuariosMostrados = data.usuarios.map(u => ({ taller: tallerId, id: u.id, email: u.email, rol: u.rol }));
    const filas = data.usuarios.map((u, i) => `<li class="adm-usuario">
        <span><b>${esc(u.email || '')}</b><span class="adm-ayuda">${esc(ROLES[u.rol] || u.rol)}${u.ultimo_ingreso ? ` · último ingreso ${esc(fechaCorta(u.ultimo_ingreso))}` : ''}</span></span>
        ${u.rol === 'superadmin' ? '' : `<button type="button" class="btn-chico" onclick="modalCambiarRol(${i})">Cambiar rol</button>`}
    </li>`).join('') || '<li class="res-vacio-chico">Este taller no tiene cuentas.</li>';
    const historial = data.historial.map(h => `<li><span>${esc(h.tipo === 'creacion' ? `Creada como ${h.rol_nuevo}` : `${h.rol_anterior} → ${h.rol_nuevo}`)}: ${esc(h.motivo)}</span>
        <span class="adm-ayuda">${esc(h.cambiado_por_email || '')} · ${esc(fechaCorta(h.cambiado_en))}${h.sesiones_revocadas ? ` · ${h.sesiones_revocadas} sesiones cerradas` : ''}</span></li>`).join('');
    abrirModal(`Usuarios de ${nombreTaller(tallerId)}`, `
        <p class="adm-modal-sub">El rol solo cambia lo que se puede hacer en las alertas de clientes. Cada cambio queda en el historial y cierra las sesiones de esa persona.</p>
        <ul class="adm-lista-usuarios">${filas}</ul>
        ${historial ? `<details class="adm-historial"><summary>Historial de roles</summary><ul class="adm-lista-usuarios">${historial}</ul></details>` : ''}`,
        null, true, 'Cerrar');
    const ok = elModal('modal-btn-confirmar');
    ok.onclick = () => elModal('modal-btn-cancelar')?.click();
}

export function modalCambiarRol(indice) {
    const cuenta = usuariosMostrados[Number(indice)];
    if (!cuenta) return;
    const { taller, id, email, rol } = cuenta;
    const nuevo = rol === 'supervisor' ? 'personal' : 'supervisor';
    abrirModal('Cambiar rol', `
        <p class="adm-modal-sub">${esc(email || '')} es <b>${esc(ROLES[rol] || rol)}</b>.</p>
        <label>Nuevo rol<select id="rol_nuevo">
            <option value="personal"${nuevo === 'personal' ? ' selected' : ''}>Personal</option>
            <option value="supervisor"${nuevo === 'supervisor' ? ' selected' : ''}>Supervisor</option></select></label>
        <label>Motivo<input type="text" id="rol_motivo" minlength="5" maxlength="300" placeholder="Ej. Ahora coordina el taller" autocomplete="off">
            <span class="adm-ayuda">Obligatorio. Queda en el historial junto con tu cuenta.</span></label>`, async () => {
        const datos = { rol: elModal('rol_nuevo').value, motivo: elModal('rol_motivo').value.trim() };
        if (datos.motivo.length < 5) { showToast('Escribe el motivo (al menos 5 caracteres).', 'error'); return; }
        if (datos.rol === rol) { showToast('La cuenta ya tiene ese rol.', 'error'); return; }
        const btn = elModal('modal-btn-confirmar');
        btn.disabled = true;
        try {
            const r = await pedirAdmin(`/admin/talleres/${encodeURIComponent(taller)}/usuarios/${encodeURIComponent(id)}/rol`,
                                       { method: 'POST', body: JSON.stringify(datos) });
            mostrarAviso(`${r.mensaje} Se cerraron ${r.sesiones_revocadas} sesiones.`, 'success', 'Rol actualizado');
        } catch (err) {
            showToast(err.message, 'error');
        } finally {
            btn.disabled = false;
        }
    }, false, 'Cambiar rol');
}

// ------------------------------------------------------------------------------
// Alertas de clientes: administración sin contenido
// ------------------------------------------------------------------------------
export async function modalAlertasPlataforma() {
    let conteos, politica, candidatas;
    try {
        [conteos, politica, candidatas] = await Promise.all([
            pedirAdmin('/admin/alertas/conteos'), pedirAdmin('/admin/alertas/politica'), pedirAdmin('/admin/alertas/candidatas')]);
    } catch (err) {
        mostrarAviso(err.message, 'error', 'No se pudo cargar el módulo de alertas');
        return;
    }
    const filas = conteos.talleres.filter(t => t.activas || t.inactivas || t.solicitudes_abiertas).map(t => `<tr>
        <td>${esc(nombreTaller(t.taller_id))}</td><td class="num">${t.activas}</td><td class="num">${t.inactivas}</td>
        <td class="num">${t.revision_vencida}</td><td class="num">${t.solicitudes_abiertas}</td></tr>`).join('')
        || '<tr><td colspan="5" class="res-vacio-chico">Ningún taller tiene alertas todavía.</td></tr>';
    const p = politica.politica;
    const aprobadas = candidatas.aprobadas.map(s => `<li class="adm-usuario">
        <span><b>Solicitud N° ${esc(String(s.id))}</b><span class="adm-ayuda">${esc(nombreTaller(s.taller_id))} · ${esc(s.tipo)} · aprobada ${esc(fechaCorta(s.aprobada_en))} · vence ${esc(fechaCorta(s.vence_en))}</span></span>
        <button type="button" class="btn-chico adm-btn-peligro" onclick="ejecutarEliminacionAlerta(${Number(s.id)})">Ejecutar eliminación</button></li>`).join('');
    abrirModal('Alertas de clientes', `
        <p class="adm-modal-sub">Solo conteos e ids: el contenido de las alertas es de cada taller y no se muestra aquí.</p>
        <table class="adm-tabla-alertas"><thead><tr><th>Taller</th><th>Activas</th><th>Inactivas</th><th>Revisión vencida</th><th>Solicitudes abiertas</th></tr></thead>
            <tbody>${filas}</tbody></table>
        <h3 class="adm-subtitulo">Eliminaciones aprobadas por el taller</h3>
        <ul class="adm-lista-usuarios">${aprobadas || '<li class="res-vacio-chico">No hay eliminaciones pendientes.</li>'}</ul>
        <h3 class="adm-subtitulo">Conservación</h3>
        ${p ? `<p class="adm-ayuda">Revisión cada ${p.dias_revision} días, ${p.dias_gracia_revision} de gracia; eliminación propuesta ${p.meses_inactiva} meses después de desactivar; tope de ${p.anios_tope_deuda} años con saldo.
            ${p.validada_legalmente ? 'Validada legalmente.' : '<b>Pendiente de validación legal.</b>'} ${p.purga_activa ? 'Purga activa.' : 'Purga apagada: la base la bloquea.'}</p>`
            : '<p class="res-vacio-chico">La migración de alertas aún no se ejecutó.</p>'}
        <p class="adm-ayuda">Candidatas a eliminación por conservación: ${candidatas.candidatas.length} (solo se listan; no se borra nada).</p>
        ${p ? '<button type="button" class="btn-chico" onclick="modalPoliticaAlertas()">Nueva versión de la política</button>' : ''}`,
        null, true, 'Cerrar');
    const ok = elModal('modal-btn-confirmar');
    ok.onclick = () => elModal('modal-btn-cancelar')?.click();
}

export function ejecutarEliminacionAlerta(solicitudId) {
    confirmarAccion({
        titulo: 'Ejecutar eliminación',
        mensaje: `Se borrará la alerta de la solicitud N° ${solicitudId} y todo lo vinculado. Queda solo una constancia anónima. No se puede deshacer.`,
        textoBoton: 'Eliminar definitivamente', peligro: true,
        alConfirmar: async () => {
            try {
                const r = await pedirAdmin(`/admin/alertas/solicitudes/${encodeURIComponent(solicitudId)}/eliminar`, { method: 'POST' });
                mostrarAviso(`Se eliminaron ${r.filas_borradas} registros. La solicitud quedó atendida.`, 'success', 'Eliminación ejecutada');
            } catch (err) {
                mostrarAviso(err.message, 'error', 'No se ejecutó la eliminación');
            }
        }
    });
}

export async function modalPoliticaAlertas() {
    let p;
    try {
        p = (await pedirAdmin('/admin/alertas/politica')).politica;
    } catch (err) {
        mostrarAviso(err.message, 'error');
        return;
    }
    const numero = (id, etiqueta, valor, min, max, ayuda) => `<label>${etiqueta}<input type="number" id="${id}" min="${min}" max="${max}" step="1" value="${Number(valor)}">
        <span class="adm-ayuda">${ayuda}</span></label>`;
    abrirModal('Política de conservación', `
        <p class="adm-modal-sub">Se guarda como una versión nueva; la anterior no se edita. Activar la purga exige la validación legal documentada, y la base la bloquea sin ella.</p>
        <div class="adm-rejilla-2">
            ${numero('pol_rev', 'Revisión (días)', p.dias_revision, 30, 1095, '30 a 1095')}
            ${numero('pol_gracia', 'Gracia (días)', p.dias_gracia_revision, 0, 180, '0 a 180')}
            ${numero('pol_meses', 'Eliminar tras desactivar (meses)', p.meses_inactiva, 1, 120, 'Solo lista candidatas')}
            ${numero('pol_tope', 'Tope con saldo (años)', p.anios_tope_deuda, 1, 10, 'No es una autorización legal')}
            <label class="adm-campo-ancho adm-check"><input type="checkbox" id="pol_validada"${p.validada_legalmente ? ' checked' : ''}>
                <span>Plazos validados legalmente</span></label>
            <label class="adm-campo-ancho adm-check"><input type="checkbox" id="pol_purga"${p.purga_activa ? ' checked' : ''}>
                <span>Activar la purga automática</span></label>
            <label class="adm-campo-ancho">Nota de validación<input type="text" id="pol_nota" maxlength="1000" value="${esc(p.nota_validacion || '')}"
                placeholder="Quién validó, fecha y referencia del documento">
                <span class="adm-ayuda">Obligatoria si marcas la validación legal.</span></label>
        </div>`, async () => {
        const datos = {
            dias_revision: Number(elModal('pol_rev').value), dias_gracia_revision: Number(elModal('pol_gracia').value),
            meses_inactiva: Number(elModal('pol_meses').value), anios_tope_deuda: Number(elModal('pol_tope').value),
            validada_legalmente: elModal('pol_validada').checked, purga_activa: elModal('pol_purga').checked,
            nota_validacion: elModal('pol_nota').value.trim() || null
        };
        try {
            await pedirAdmin('/admin/alertas/politica', { method: 'POST', body: JSON.stringify(datos) });
            mostrarAviso('Se guardó una nueva versión de la política.', 'success', 'Política actualizada');
        } catch (err) {
            showToast(err.message, 'error');
        }
    }, true, 'Guardar versión');
}
