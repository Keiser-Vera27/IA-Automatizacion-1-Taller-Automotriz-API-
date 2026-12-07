// ==============================================================================
// alertas-clientes.js
// Alertas internas de clientes ("lista negra"): distintivos, franja de la ficha,
// confirmación antes de registrar un ingreso con Geor IA y gestión (crear,
// incidentes, correcciones, pagos, desactivar).
//
// Privacidad: todo esto es SOLO para el personal. Nada de este archivo se usa
// en comprobantes (comprobantes.js) ni en la cotización pública.
// Permisos: la página muestra solo los botones del rol del usuario, pero quien
// decide es el backend (y la base de datos), nunca esta página.
// Todo texto que viene de la base pasa por escaparHTML.
// ==============================================================================

import { cabeceraAuth } from './catalogo-servicios.js';
import { mostrarNotificacion } from './chat-geor.js';
import { dinero } from './cuadre-caja.js';
import { cerrarModal, escaparHTML, mostrarModal, valorEnAtributo } from './modal-aviso.js';
import { moduloActivo, rolUsuario } from './sesion-y-modulos.js';
import { isoLocal } from './utilidades.js';

const MODULO = 'alertas_clientes';
const e = escaparHTML;

const CATEGORIAS = {
    incumplimiento_pago: 'Incumplimiento de pago',
    disputa_precio: 'Disputa por precios',
    comportamiento_conflictivo: 'Comportamiento conflictivo',
    incumplimiento_acuerdo: 'Incumplimiento de acuerdos',
    otro: 'Otros'
};
const TIPOS_DATO = { cedula: 'Cédula', telefono: 'Teléfono', placa: 'Placa', nombre: 'Nombre' };
const EVENTOS = {
    creada: 'Alerta creada', desactivada: 'Alerta desactivada', reactivada: 'Alerta reactivada',
    nivel_cambiado: 'Nivel cambiado', motivo_cambiado: 'Motivo cambiado',
    identificador_agregado: 'Dato agregado', identificador_retirado: 'Dato retirado',
    incidente_registrado: 'Incidente registrado', incidente_corregido: 'Incidente corregido',
    pago_registrado: 'Pago registrado'
};

export const alertasDisponibles = () => moduloActivo(MODULO);
const esJefe = () => rolUsuario() === 'jefe';

const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
const ICONO_ALERTA = '<path d="M12 3 2.5 20h19z"/><path d="M12 10v4"/><path d="M12 17.5h.01"/>';

function fechaCorta(iso) {
    if (!iso) return '—';
    const d = new Date(String(iso).length <= 10 ? `${iso}T12:00:00` : iso);
    return d.toLocaleDateString('es-EC', { day: 'numeric', month: 'short', year: 'numeric' });
}

async function pedir(url, opciones = {}) {
    const res = await fetch(url, {
        ...opciones,
        headers: { ...cabeceraAuth(), ...(opciones.body ? { 'Content-Type': 'application/json' } : {}) }
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        const detalle = typeof data.detail === 'string' ? data.detail
            : Array.isArray(data.detail) ? 'Revisa los datos: hay un campo con un valor no válido.' : `Error ${res.status}`;
        throw new Error(detalle);
    }
    return data;
}

// ------------------------------------------------------------------------------
// Distintivo ligero (búsqueda, lista de vehículos, tarjetas del taller)
// ------------------------------------------------------------------------------
export function distintivoAlertaHTML(alerta) {
    if (!alerta) return '';
    const debil = alerta.solo_por_nombre;
    const titulo = debil ? 'Posible coincidencia por nombre con un cliente con alerta: verifica la cédula'
                         : 'Cliente con alerta interna: revisa la ficha antes de atenderlo';
    return `<span class="badge-estado estado-alerta${debil ? ' debil' : ''}" title="${e(titulo)}">${debil ? 'Posible alerta' : 'Cliente con alerta'}</span>`;
}

// ------------------------------------------------------------------------------
// Bloque de una alerta (ficha, confirmación de ingreso)
// ------------------------------------------------------------------------------
function notaCoincidencia(a) {
    if (a.solo_por_nombre) return 'Coincide solo por el nombre: puede ser otra persona. Verifica la cédula antes de continuar.';
    if (a.solo_por_placa) return 'Coincide solo por la placa: el vehículo pudo cambiar de dueño. Verifica quién lo trae.';
    return '';
}

function bloqueAlertaHTML(a, { acciones = '' } = {}) {
    const piezas = [
        `${a.incidentes} ${a.incidentes === 1 ? 'incidente' : 'incidentes'}`,
        a.ultimo_incidente ? `último el ${fechaCorta(a.ultimo_incidente)}` : null,
        ...(a.categorias || [])
    ].filter(Boolean).map(x => `<span>${e(x)}</span>`).join('');
    const nota = notaCoincidencia(a);
    const recomendaciones = (a.recomendaciones || []).map(r => `<li>${e(r)}</li>`).join('');
    return `<section class="alerta-cliente${a.nivel === 'requiere_jefe' ? ' grave' : ''}" aria-label="Alerta interna del cliente">
        <header class="alerta-cabecera">
            <span class="alerta-icono" aria-hidden="true">${icono(ICONO_ALERTA)}</span>
            <div class="alerta-titulos">
                <span class="alerta-etiqueta">Alerta interna${a.nivel === 'requiere_jefe' ? ', requiere autorización del jefe' : ''}</span>
                <b>${e(a.nombre)}</b>
            </div>
            ${a.monto_pendiente > 0 ? `<span class="alerta-deuda"><span>Debe</span><b class="num">${dinero(a.monto_pendiente)}</b></span>` : ''}
        </header>
        <p class="alerta-motivo">${e(a.motivo)}</p>
        ${piezas ? `<div class="alerta-meta separados">${piezas}</div>` : ''}
        ${nota ? `<p class="alerta-nota">${e(nota)}</p>` : ''}
        ${recomendaciones ? `<div class="alerta-recomendaciones"><span>Recomendado</span><ul>${recomendaciones}</ul></div>` : ''}
        ${acciones ? `<div class="alerta-acciones">${acciones}</div>` : ''}
    </section>`;
}

// Franja de la ficha del vehículo. Las acciones dependen del rol.
const confirmadasEnFicha = new Set();   // no se pide "Entendido" dos veces en la misma sesión

export function franjaAlertasFichaHTML(alertas) {
    if (!alertas?.length) return '';
    return alertas.map(a => {
        const acciones = [
            `<button type="button" class="btn-chico" onclick='abrirDetalleAlerta(${valorEnAtributo(a.alerta_id)})'>Ver antecedentes</button>`,
            confirmadasEnFicha.has(a.alerta_id) ? '<span class="alerta-confirmada">Visto, se atenderá con precaución</span>'
                : `<button type="button" class="btn-chico" data-alerta="${e(String(a.alerta_id))}"
                     onclick='confirmarAlertaFicha(this, ${valorEnAtributo(a.alerta_id)}, ${valorEnAtributo(a.coincidencias || {})})'>Entendido, atender con precaución</button>`
        ].join('');
        return bloqueAlertaHTML(a, { acciones });
    }).join('');
}

// "Entendido": deja constancia de quién vio la alerta en la ficha (no bloquea nada)
export async function confirmarAlertaFicha(boton, alertaId, coincidencia) {
    boton.disabled = true;
    try {
        await pedir('/alertas/confirmaciones', { method: 'POST',
            body: JSON.stringify({ alerta_ids: [alertaId], origen: 'ficha', coincidencia }) });
        confirmadasEnFicha.add(alertaId);
        const marca = document.createElement('span');
        marca.className = 'alerta-confirmada';
        marca.textContent = 'Visto, se atenderá con precaución';
        boton.replaceWith(marca);
    } catch (err) {
        boton.disabled = false;
        mostrarModal({ tipo: 'error', titulo: 'No se pudo registrar', mensaje: e(err.message) });
    }
}

// Botón "Agregar alerta" de la ficha (solo jefe)
export function botonNuevaAlertaHTML(ficha) {
    if (!alertasDisponibles() || !esJefe()) return '';
    const d = ficha.dueno || {};
    const datos = { nombre: d.nombre || '', cedula: d.cedula || '', telefono: d.telefono || '', placa: ficha.vehiculo?.placa || '' };
    return `<button type="button" class="btn-chico btn-alerta" onclick='abrirNuevaAlerta(${valorEnAtributo(datos)})'>
        ${icono(ICONO_ALERTA)}Agregar alerta</button>`;
}

// ------------------------------------------------------------------------------
// Geor IA: "Cliente con alerta" antes de registrar un ingreso
// ------------------------------------------------------------------------------
// data: respuesta "confirmar_alerta" de /procesar-mensaje. alReenviar(res, data)
// procesa la respuesta del reenvío (normalmente manejarRespuestaRegistro).
export function mostrarConfirmacionAlerta(data, alReenviar) {
    const alertas = data.alertas || [];
    const puede = data.puede_confirmar !== false;
    mostrarModal({ tipo: 'warning', titulo: 'Cliente con alerta interna' });
    const overlay = document.getElementById('modal-aviso');
    overlay.dataset.modo = 'formulario';           // Escape cancela, nunca confirma
    overlay.querySelector('.modal-caja').classList.add('ancho');
    document.getElementById('modal-mensaje').innerHTML = `
        <p class="alerta-intro">Este cliente tiene antecedentes registrados en el taller. <b>Todavía no se guardó nada.</b></p>
        ${alertas.map(a => bloqueAlertaHTML(a)).join('')}
        <p class="alerta-pie">${puede
            ? 'Si continúas, el ingreso se registra y queda constancia de que lo autorizaste.'
            : 'Una de estas alertas requiere la autorización del jefe del taller. Pide al jefe que registre el ingreso.'}</p>`;

    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.textContent = 'No registrar';
    btnNo.onclick = () => {
        overlay.dataset.modo = '';
        cerrarModal();
        const input = document.getElementById('texto_reporte');
        if (input) input.value = '';
        mostrarNotificacion('No se registró el ingreso del cliente con alerta.', 'info');
    };
    const btnSi = document.getElementById('modal-btn-ok');
    btnSi.textContent = puede ? 'Continuar de todos modos' : 'Requiere al jefe';
    btnSi.disabled = !puede;
    // Continuar pese a la alerta no es la acción principal: sin degradado holográfico
    btnSi.classList.add('precaucion');
    btnSi.onclick = async () => {
        if (!puede) return;
        btnSi.disabled = btnNo.disabled = true;
        try {
            const res = await fetch('/procesar-mensaje', {
                method: 'POST',
                headers: { ...cabeceraAuth(), 'Content-Type': 'application/json' },
                body: JSON.stringify({ texto: '', borrador: data.borrador, alertas_confirmadas: alertas.map(a => a.alerta_id) })
            });
            const respuesta = await res.json().catch(() => ({}));
            overlay.dataset.modo = '';
            cerrarModal();
            await alReenviar(res, respuesta);
        } catch (err) {
            mostrarNotificacion('No pude conectarme con el servidor. El ingreso no se registró.', 'error');
        } finally {
            btnSi.disabled = !puede;
            btnNo.disabled = false;
        }
    };
    (puede ? btnNo : btnSi).focus();     // el foco inicial nunca está en "continuar"
}

// Aviso que NO bloquea: avance o cierre de la orden de un cliente con alerta
export function avisoAlertaRegistroHTML(avisos) {
    if (!avisos?.length) return '';
    return `<div class="alerta-aviso-registro">${avisos.map(a => `
        <p><b>Cliente con alerta:</b> ${e(a.nombre)}${a.monto_pendiente > 0 ? `, debe ${dinero(a.monto_pendiente)}` : ''}.</p>
        ${(a.recomendaciones || []).length ? `<ul>${a.recomendaciones.map(r => `<li>${e(r)}</li>`).join('')}</ul>` : ''}`).join('')}</div>`;
}

// ------------------------------------------------------------------------------
// Formularios (reutilizan el modal: campos .campo-faltante)
// ------------------------------------------------------------------------------
function campo(etiqueta, control, { ancho = false, ayuda = '' } = {}) {
    return `<label class="campo-faltante${ancho ? ' campo-ancho' : ''}">
        <span class="campo-etiqueta">${etiqueta}${ayuda ? ` <span class="campo-opcional">${ayuda}</span>` : ''}</span>
        ${control}
    </label>`;
}

const opcionesCategoria = (actual = '') => Object.entries(CATEGORIAS)
    .map(([k, v]) => `<option value="${k}"${k === actual ? ' selected' : ''}>${v}</option>`).join('');

// Abre un formulario en el modal; enviar(form) devuelve true si terminó bien
function abrirFormulario({ titulo, intro = '', campos, textoOk, enviar, ancho = true }) {
    mostrarModal({ tipo: 'info', titulo });
    const overlay = document.getElementById('modal-aviso');
    overlay.dataset.modo = 'formulario';
    overlay.querySelector('.modal-caja').classList.toggle('ancho', ancho);
    document.getElementById('modal-mensaje').innerHTML = intro;
    const formulario = document.getElementById('modal-formulario');
    formulario.innerHTML = campos;
    formulario.hidden = false;
    formulario.classList.add('en-columnas');
    const btnNo = document.getElementById('modal-btn-cancelar');
    btnNo.hidden = false;
    btnNo.textContent = 'Cancelar';
    btnNo.onclick = () => { overlay.dataset.modo = ''; cerrarModal(); };
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = textoOk;
    btnOk.onclick = async () => {
        // Validación nativa del navegador (required, min, max, maxlength)
        const invalido = [...formulario.querySelectorAll('input, select, textarea')].find(c => !c.checkValidity());
        if (invalido) { invalido.reportValidity(); invalido.focus(); return; }
        btnOk.disabled = btnNo.disabled = true;
        try {
            await enviar(formulario);
        } catch (err) {
            mostrarModal({ tipo: 'error', titulo: 'No se pudo guardar', mensaje: e(err.message) });
        } finally {
            btnOk.disabled = btnNo.disabled = false;
        }
    };
    formulario.querySelector('input, select, textarea')?.focus();
}

const valor = (form, nombre) => (form.querySelector(`[name="${nombre}"]`)?.value || '').trim();
const numeroOpcional = (form, nombre) => { const v = valor(form, nombre); return v ? Number(v) : null; };

function camposIncidenteHTML({ categoria = '', descripcion = '', fecha = isoLocal(new Date()), monto = '' } = {}) {
    return campo('Categoría', `<select name="categoria" required><option value="">Selecciona...</option>${opcionesCategoria(categoria)}</select>`)
        + campo('Fecha del incidente', `<input type="date" name="fecha_incidente" required max="${isoLocal(new Date())}" value="${e(fecha)}">`)
        + campo('Qué pasó', `<textarea name="descripcion" required minlength="10" maxlength="1000" rows="3"
            placeholder="Hechos verificables: qué se acordó, qué pagó, qué pasó. Sin insultos ni opiniones.">${e(descripcion)}</textarea>`, { ancho: true })
        + campo('Monto que quedó debiendo', `<input type="number" name="monto_adeudado" min="0.01" max="100000" step="0.01" inputmode="decimal" value="${e(monto)}" placeholder="0.00">`, { ayuda: '(opcional)' });
}

function incidenteDesdeFormulario(form) {
    return {
        categoria: valor(form, 'categoria'),
        fecha_incidente: valor(form, 'fecha_incidente'),
        descripcion: valor(form, 'descripcion'),
        monto_adeudado: numeroOpcional(form, 'monto_adeudado'),
        reparacion_id: null
    };
}

// --- Crear alerta (solo jefe) -----------------------------------------------------
export function abrirNuevaAlerta(datos = {}) {
    const casilla = (tipo, valorDato) => valorDato ? `
        <label class="alerta-dato"><input type="checkbox" name="dato_${tipo}" value="${e(valorDato)}" checked>
            <span>${TIPOS_DATO[tipo]}: <b>${e(valorDato)}</b></span></label>` : '';
    const sinCedula = !datos.cedula || /^0+$/.test(datos.cedula);
    abrirFormulario({
        titulo: 'Agregar cliente a alertas',
        intro: `<p class="alerta-intro">El personal verá una advertencia cuando este cliente vuelva. Es información <b>interna</b>:
            nunca aparece en órdenes, cotizaciones ni documentos del cliente.</p>`,
        textoOk: 'Guardar alerta',
        campos: campo('Nombre del cliente', `<input name="nombre_referencia" required minlength="2" maxlength="120" value="${e(datos.nombre || '')}">`)
            + campo('Nivel', `<select name="nivel" aria-describedby="ayuda-nivel">
                    <option value="advertencia">Solo advertir</option>
                    <option value="requiere_jefe">Requiere al jefe</option></select>
                    <span class="campo-opcional" id="ayuda-nivel">Con "Requiere al jefe", solo el jefe puede registrar su ingreso.</span>`)
            + campo('Motivo general', `<input name="motivo_general" required minlength="3" maxlength="300"
                    placeholder="Ej. Pagó menos de lo acordado y dejó saldo pendiente">`, { ancho: true })
            + `<fieldset class="alerta-datos campo-ancho"><legend>Reconocerlo por</legend>
                ${casilla('placa', datos.placa)}${casilla('cedula', sinCedula ? '' : datos.cedula)}${casilla('telefono', datos.telefono)}${casilla('nombre', datos.nombre)}
                <span class="campo-opcional">La cédula y el teléfono reconocen al cliente aunque venga en otro vehículo.</span>
              </fieldset>`
            + `<div class="alerta-separador campo-ancho">Primer incidente</div>`
            + camposIncidenteHTML(),
        enviar: async form => {
            const identificadores = ['placa', 'cedula', 'telefono', 'nombre']
                .map(tipo => form.querySelector(`[name="dato_${tipo}"]`))
                .filter(c => c && c.checked)
                .map(c => ({ tipo: c.name.replace('dato_', ''), valor: c.value }));
            if (!identificadores.length) throw new Error('Marca al menos un dato para reconocer al cliente.');
            await pedir('/alertas', { method: 'POST', body: JSON.stringify({
                nombre_referencia: valor(form, 'nombre_referencia'), motivo_general: valor(form, 'motivo_general'),
                nivel: valor(form, 'nivel') || 'advertencia', identificadores, incidente: incidenteDesdeFormulario(form) }) });
            mostrarModal({ tipo: 'success', titulo: 'Alerta guardada',
                mensaje: 'El personal verá la advertencia cuando este cliente vuelva.' });
            refrescarVistaActual();
        }
    });
}

// Después de un cambio, la ficha abierta se vuelve a cargar (para ver la franja)
function refrescarVistaActual() {
    window.dispatchEvent(new CustomEvent('alertas-cambiaron'));
}

// --- Detalle de una alerta ----------------------------------------------------------
export async function abrirDetalleAlerta(alertaId) {
    mostrarModal({ cargando: true, titulo: 'Cargando antecedentes...' });
    let d;
    try {
        d = await pedir(`/alertas/${encodeURIComponent(alertaId)}`);
    } catch (err) {
        document.getElementById('modal-aviso').dataset.bloqueado = '';
        mostrarModal({ tipo: 'error', titulo: 'No se pudo abrir la alerta', mensaje: e(err.message) });
        return;
    }
    document.getElementById('modal-aviso').dataset.bloqueado = '';
    const a = d.alerta;
    const activa = a.estado === 'activa';
    mostrarModal({ tipo: activa ? 'warning' : 'info', titulo: a.nombre_referencia });
    const overlay = document.getElementById('modal-aviso');
    overlay.querySelector('.modal-caja').classList.add('ancho');

    const datos = d.identificadores.filter(i => i.activo).map(i => `
        <li><span>${TIPOS_DATO[i.tipo]}: <b>${e(i.valor)}</b></span>
            ${esJefe() ? `<button type="button" class="btn-icono" aria-label="Retirar ${e(TIPOS_DATO[i.tipo])} ${e(i.valor)}"
                onclick='retirarDatoAlerta(${valorEnAtributo(i.id)}, ${valorEnAtributo(a.id)})'>${icono('<path d="M18 6 6 18M6 6l12 12"/>')}</button>` : ''}</li>`).join('');

    const incidentes = d.incidentes.slice().reverse().map(v => `
        <li class="alerta-incidente${v.vigente ? '' : ' historico'}">
            <div class="ai-cabecera">
                <b>${e(v.categoria_texto)}</b>
                <span class="ai-fecha">${fechaCorta(v.fecha_incidente)}</span>
                ${v.anulado ? '<span class="badge-estado estado-sin-cobro">Anulado</span>'
                  : v.reemplazado ? '<span class="badge-estado estado-info">Versión anterior</span>' : ''}
                ${v.monto_adeudado ? `<span class="ai-monto num">${dinero(v.monto_adeudado)}</span>` : ''}
            </div>
            <p>${e(v.descripcion)}</p>
            <div class="ai-meta separados"><span>Registró ${e(v.registrado_por_email || 'usuario')}</span><span>${fechaCorta(v.registrado_en)}</span>
                ${v.corrige_a ? `<span>Corrige el registro N° ${e(String(v.corrige_a))}: ${e(v.motivo_correccion || '')}</span>` : ''}</div>
            ${v.vigente && esJefe() ? `<button type="button" class="btn-chico" onclick='abrirCorreccionIncidente(${valorEnAtributo(v)})'>Corregir o anular</button>` : ''}
        </li>`).join('');

    const bitacora = d.eventos.map(ev => `<li><span>${e(EVENTOS[ev.tipo] || ev.tipo)}${ev.monto ? ` ${dinero(ev.monto)}` : ''}
        ${ev.detalle?.motivo ? `: ${e(ev.detalle.motivo)}` : ''}</span>
        <span class="separados"><span>${e(ev.usuario_email || '')}</span><span>${fechaCorta(ev.creado_en)}</span></span></li>`).join('');
    const confirmaciones = d.confirmaciones.map(c => `<li><span>${e(c.confirmado_por_email || '')} continuó desde ${c.origen === 'ingreso_geor' ? 'Geor IA' : c.origen === 'ficha' ? 'la ficha' : 'el cierre'}
        ${c.reparacion_id ? ` (orden N° ${e(String(c.reparacion_id))})` : ''}</span><span>${fechaCorta(c.confirmado_en)}</span></li>`).join('');

    const botones = [
        `<button type="button" class="btn-chico" onclick='abrirNuevoIncidente(${valorEnAtributo(a.id)})'>Registrar incidente</button>`,
        `<button type="button" class="btn-chico" onclick='abrirAgregarDato(${valorEnAtributo(a.id)})'>Agregar dato</button>`,
        esJefe() && d.deuda.pendiente > 0 ? `<button type="button" class="btn-chico" onclick='abrirPagoAlerta(${valorEnAtributo(a.id)}, ${valorEnAtributo(d.deuda.pendiente)})'>Registrar pago</button>` : '',
        esJefe() ? `<button type="button" class="btn-chico" onclick='abrirNivelAlerta(${valorEnAtributo({ id: a.id, nivel: a.nivel, motivo: a.motivo_general })})'>Nivel y motivo</button>` : '',
        esJefe() ? `<button type="button" class="btn-chico ${activa ? 'peligro' : ''}" onclick='abrirEstadoAlerta(${valorEnAtributo(a.id)}, ${valorEnAtributo(activa ? 'inactiva' : 'activa')})'>${activa ? 'Desactivar alerta' : 'Reactivar alerta'}</button>` : ''
    ].join('');

    document.getElementById('modal-mensaje').innerHTML = `
        <div class="alerta-detalle">
            <div class="alerta-resumen">
                <span class="badge-estado ${activa ? 'estado-alerta' : 'estado-sin-cobro'}">${activa ? 'Activa' : 'Inactiva'}</span>
                <span class="badge-estado estado-info">${e(a.nivel_texto)}</span>
                ${d.deuda.total > 0 ? `<span class="alerta-deuda-linea">Debe <b class="num">${dinero(d.deuda.pendiente)}</b>
                    ${d.deuda.pagado > 0 ? ` (abonó ${dinero(d.deuda.pagado)} de ${dinero(d.deuda.total)})` : ''}</span>` : ''}
            </div>
            <p class="alerta-motivo">${e(a.motivo_general)}</p>
            ${!activa ? `<p class="alerta-nota">Desactivada el ${fechaCorta(a.desactivada_en)}: ${e(a.motivo_desactivacion || '')}</p>` : ''}
            <div class="alerta-acciones">${botones}</div>
            ${d.recomendaciones.length ? `<div class="alerta-recomendaciones"><span>Recomendado</span><ul>${d.recomendaciones.map(r => `<li>${e(r)}</li>`).join('')}</ul></div>` : ''}
            <h3>Se reconoce por</h3><ul class="alerta-lista-datos">${datos || '<li>Sin datos vigentes</li>'}</ul>
            <h3>Antecedentes</h3><ul class="alerta-incidentes">${incidentes || '<li>Sin incidentes registrados.</li>'}</ul>
            ${confirmaciones ? `<h3>Quién continuó pese a la alerta</h3><ul class="alerta-bitacora">${confirmaciones}</ul>` : ''}
            <details class="alerta-historial"><summary>Historial de cambios</summary><ul class="alerta-bitacora">${bitacora}</ul></details>
        </div>`;
}

export function abrirNuevoIncidente(alertaId) {
    abrirFormulario({
        titulo: 'Registrar incidente', textoOk: 'Guardar incidente', campos: camposIncidenteHTML(),
        intro: '<p class="alerta-intro">Describe hechos verificables. Un incidente no se puede borrar: solo corregir, y la corrección queda registrada.</p>',
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/incidentes`, { method: 'POST', body: JSON.stringify(incidenteDesdeFormulario(form)) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export function abrirCorreccionIncidente(v) {
    abrirFormulario({
        titulo: 'Corregir incidente', textoOk: 'Guardar corrección',
        intro: '<p class="alerta-intro">El registro original se conserva. Se crea una versión nueva con tu corrección y su motivo.</p>',
        campos: camposIncidenteHTML({ categoria: v.categoria, descripcion: v.descripcion, fecha: v.fecha_incidente, monto: v.monto_adeudado || '' })
            .replace('min="0.01"', 'min="0"')
            + campo('Motivo de la corrección', '<input name="motivo_correccion" required minlength="5" maxlength="300" placeholder="Ej. El monto real era 20">', { ancho: true })
            + `<label class="alerta-dato campo-ancho"><input type="checkbox" name="anular"><span>Anular este incidente (se registró por error)</span></label>`,
        enviar: async form => {
            const nuevo = incidenteDesdeFormulario(form);
            const cambios = {};
            if (nuevo.categoria !== v.categoria) cambios.categoria = nuevo.categoria;
            if (nuevo.descripcion !== v.descripcion) cambios.descripcion = nuevo.descripcion;
            if (nuevo.fecha_incidente !== v.fecha_incidente) cambios.fecha_incidente = nuevo.fecha_incidente;
            if ((nuevo.monto_adeudado || 0) !== Number(v.monto_adeudado || 0)) cambios.monto_adeudado = nuevo.monto_adeudado || 0;
            await pedir(`/alertas/incidentes/${v.id}/correccion`, { method: 'POST', body: JSON.stringify({
                ...cambios, motivo_correccion: valor(form, 'motivo_correccion'), anular: form.querySelector('[name="anular"]').checked }) });
            refrescarVistaActual();
            abrirDetalleAlerta(v.alerta_id);
        }
    });
}

export function abrirAgregarDato(alertaId) {
    abrirFormulario({
        titulo: 'Agregar dato del cliente', textoOk: 'Agregar', ancho: false,
        campos: campo('Tipo', `<select name="tipo" required>${Object.entries(TIPOS_DATO).map(([k, t]) => `<option value="${k}">${t}</option>`).join('')}</select>`)
            + campo('Valor', '<input name="valor" required minlength="2" maxlength="120" autocomplete="off">'),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/identificadores`, { method: 'POST',
                body: JSON.stringify({ identificadores: [{ tipo: valor(form, 'tipo'), valor: valor(form, 'valor') }] }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export async function retirarDatoAlerta(identificadorId, alertaId) {
    try {
        await pedir(`/alertas/identificadores/${identificadorId}/retirar`, { method: 'POST' });
        refrescarVistaActual();
        abrirDetalleAlerta(alertaId);
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo retirar el dato', mensaje: e(err.message) });
    }
}

export function abrirPagoAlerta(alertaId, pendiente) {
    abrirFormulario({
        titulo: 'Registrar pago de la deuda', textoOk: 'Registrar pago', ancho: false,
        intro: `<p class="alerta-intro">Saldo pendiente: <b class="num">${dinero(pendiente)}</b>.</p>`,
        campos: campo('Monto pagado', `<input type="number" name="monto" required min="0.01" max="100000" step="0.01" inputmode="decimal">`)
            + campo('Nota', '<input name="nota" maxlength="300" placeholder="Ej. Abonó en efectivo">', { ayuda: '(opcional)' }),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/pagos`, { method: 'POST',
                body: JSON.stringify({ monto: Number(valor(form, 'monto')), nota: valor(form, 'nota') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export function abrirNivelAlerta({ id, nivel, motivo }) {
    abrirFormulario({
        titulo: 'Nivel y motivo de la alerta', textoOk: 'Guardar', ancho: false,
        campos: campo('Nivel', `<select name="nivel">
                <option value="advertencia"${nivel === 'advertencia' ? ' selected' : ''}>Solo advertir</option>
                <option value="requiere_jefe"${nivel === 'requiere_jefe' ? ' selected' : ''}>Requiere al jefe</option></select>`)
            + campo('Motivo general', `<input name="motivo_general" required minlength="3" maxlength="300" value="${e(motivo)}">`, { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/${id}`, { method: 'PATCH',
                body: JSON.stringify({ nivel: valor(form, 'nivel'), motivo_general: valor(form, 'motivo_general') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(id);
        }
    });
}

export function abrirEstadoAlerta(alertaId, estado) {
    const desactivar = estado === 'inactiva';
    abrirFormulario({
        titulo: desactivar ? 'Desactivar alerta' : 'Reactivar alerta', ancho: false,
        textoOk: desactivar ? 'Desactivar' : 'Reactivar',
        intro: `<p class="alerta-intro">${desactivar
            ? 'El personal dejará de ver la advertencia. Los antecedentes <b>no se borran</b> y la alerta se puede reactivar.'
            : 'El personal volverá a ver la advertencia cuando este cliente regrese.'}</p>`,
        campos: campo('Motivo', `<input name="motivo" required minlength="3" maxlength="300"
            placeholder="${desactivar ? 'Ej. Saldó la deuda' : 'Ej. Volvió a incumplir un acuerdo'}">`, { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/estado`, { method: 'POST', body: JSON.stringify({ estado, motivo: valor(form, 'motivo') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

// --- Lista de todas las alertas del taller ---------------------------------------------
export async function abrirListaAlertas(estado = 'activa') {
    mostrarModal({ cargando: true, titulo: 'Cargando alertas...' });
    let data;
    try {
        data = await pedir(`/alertas?estado=${encodeURIComponent(estado)}`);
    } catch (err) {
        document.getElementById('modal-aviso').dataset.bloqueado = '';
        mostrarModal({ tipo: 'error', titulo: 'No se pudieron cargar las alertas', mensaje: e(err.message) });
        return;
    }
    document.getElementById('modal-aviso').dataset.bloqueado = '';
    mostrarModal({ tipo: 'info', titulo: 'Alertas de clientes' });
    document.getElementById('modal-aviso').querySelector('.modal-caja').classList.add('ancho');
    const chip = (valorChip, texto) => `<button type="button" class="veh-chip" aria-pressed="${valorChip === estado}"
        onclick='abrirListaAlertas(${valorEnAtributo(valorChip)})'>${texto}</button>`;
    const filas = data.alertas.map(a => `
        <button type="button" class="alerta-fila" onclick='abrirDetalleAlerta(${valorEnAtributo(a.id)})'>
            <span class="alerta-fila-datos"><b>${e(a.nombre_referencia)}</b>
                <span class="separados">${a.identificadores.slice(0, 3).map(i => `<span>${e(i.valor)}</span>`).join('')}</span>
                <span class="alerta-fila-motivo">${e(a.motivo_general)}</span></span>
            <span class="alerta-fila-lado">
                <span class="badge-estado ${a.estado === 'activa' ? 'estado-alerta' : 'estado-sin-cobro'}">${a.estado === 'activa' ? 'Activa' : 'Inactiva'}</span>
                <span>${a.incidentes} ${a.incidentes === 1 ? 'incidente' : 'incidentes'}</span>
            </span>
        </button>`).join('');
    document.getElementById('modal-mensaje').innerHTML = `
        <div class="alerta-lista-cabecera">
            <div class="alerta-chips" role="group" aria-label="Filtrar alertas">${chip('activa', 'Activas')}${chip('inactiva', 'Inactivas')}${chip('', 'Todas')}</div>
            ${esJefe() ? `<button type="button" class="btn-chico principal" onclick="abrirNuevaAlerta()">${icono('<path d="M12 5v14M5 12h14"/>')}Nueva alerta</button>` : ''}
        </div>
        <div class="alerta-lista">${filas || `<p class="vacio-vehiculos">${estado === 'activa' ? 'No hay clientes con alerta activa.' : 'No hay alertas en este filtro.'}</p>`}</div>
        <p class="alerta-pie">Información interna del taller. Nunca aparece en documentos del cliente.</p>`;
}
