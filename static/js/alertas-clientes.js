// ==============================================================================
// alertas-clientes.js
// Alertas internas de clientes ("lista negra"): distintivos, franja de la ficha,
// verificación de identidad, la ventana única de Geor IA antes de registrar un
// ingreso y la gestión del supervisor (alertas, teléfonos, deudas, revisión,
// solicitudes del titular).
//
// Tres niveles de interacción (solo el tercero interrumpe):
//   1. Distintivo en listas: "Cliente con alerta" o "Verificar identidad".
//   2. Franja en la ficha: hechos si está atribuida; si no, solo qué dato
//      coincide y los botones "Es la misma persona" / "Es otra persona".
//   3. Ingreso con Geor IA: UNA ventana con la verificación y la confirmación.
//
// Privacidad: todo esto es SOLO para el personal. Nada de este archivo se usa
// en comprobantes ni en la cotización pública. Sin puntuaciones de riesgo.
// Permisos: la página muestra solo los botones de la capacidad del usuario,
// pero quien decide es el backend (y la base), nunca esta página.
// Todo texto que viene de la base pasa por escaparHTML.
// ==============================================================================

import { cabeceraAuth } from './catalogo-servicios.js';
import { mostrarNotificacion } from './chat-geor.js';
import { dinero } from './cuadre-caja.js';
import { cerrarModal, escaparHTML, mostrarModal, valorEnAtributo } from './modal-aviso.js';
import { esSupervisor, moduloActivo } from './sesion-y-modulos.js';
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
const NIVELES = {
    confirmacion: 'Nivel 1: confirmación',
    autorizacion_supervisor: 'Nivel 2: autorización de supervisor'
};
const TIPOS_DATO = { cedula: 'Cédula', telefono: 'Teléfono', placa: 'Placa', nombre: 'Nombre' };
const CAUSAS_RETIRO = {
    cambio_propietario: 'Cambió de propietario', compartido: 'Es compartido',
    dato_erroneo: 'Dato erróneo', otro: 'Otro'
};
const MOVIMIENTOS = {
    abono: 'Abono', disputa: 'Disputa', fin_disputa: 'Fin de la disputa',
    condonacion: 'Condonación', reapertura: 'Reapertura'
};
const TIPOS_SOLICITUD = { acceso: 'Acceso', rectificacion: 'Rectificación', eliminacion: 'Eliminación', oposicion: 'Oposición' };
const ESTADOS_SOLICITUD = { recibida: 'Recibida', en_curso: 'En curso', aprobada: 'Aprobada', atendida: 'Atendida', rechazada: 'Rechazada' };
const EVENTOS = {
    creada: 'Alerta creada', desactivada: 'Alerta desactivada', desactivada_por_sistema: 'Desactivada por revisión vencida',
    reactivada: 'Alerta reactivada', revisada: 'Revisión anual', nivel_cambiado: 'Nivel cambiado',
    motivo_cambiado: 'Motivo cambiado', identificador_agregado: 'Dato agregado', identificador_retirado: 'Dato retirado',
    telefono_compartido: 'Teléfono marcado como compartido', telefono_no_compartido: 'Teléfono ya no compartido',
    incidente_registrado: 'Incidente registrado', incidente_corregido: 'Incidente corregido',
    deuda_movimiento: 'Movimiento de deuda', deuda_saldada: 'Deuda saldada',
    solicitud_registrada: 'Solicitud del titular registrada', solicitud_actualizada: 'Solicitud del titular actualizada',
    acceso_entregado: 'Reporte de acceso entregado'
};
const CONFIRMACIONES = {
    confirmacion: 'confirmó y continuó', autorizacion: 'autorizó como supervisor',
    identidad_confirmada: 'verificó que es la misma persona', identidad_descartada: 'indicó que es otra persona'
};

export const alertasDisponibles = () => moduloActivo(MODULO);

const icono = cuerpo => `<svg class="icono" viewBox="0 0 24 24" aria-hidden="true">${cuerpo}</svg>`;
const ICONO_ALERTA = '<path d="M12 3 2.5 20h19z"/><path d="M12 10v4"/><path d="M12 17.5h.01"/>';
const ICONO_VERIFICAR = '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>';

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
            : Array.isArray(data.detail) ? (data.detail[0]?.msg?.replace(/^Value error, /, '') || 'Revisa los datos: hay un campo con un valor no válido.')
            : `Error ${res.status}`;
        throw new Error(detalle);
    }
    return data;
}

// Después de un cambio, la ficha abierta y los distintivos se vuelven a cargar
function refrescarVistaActual() {
    window.dispatchEvent(new CustomEvent('alertas-cambiaron'));
}

// ------------------------------------------------------------------------------
// 1. Distintivo ligero (búsqueda, lista de vehículos, tarjetas del taller)
// ------------------------------------------------------------------------------
export function distintivoAlertaHTML(alerta) {
    if (!alerta) return '';
    const atribuida = alerta.atribuida !== false;
    const titulo = atribuida ? 'Cliente con alerta interna: revisa la ficha antes de atenderlo'
                             : 'Un dato coincide con un cliente con alerta: verifica la identidad en la ficha';
    return `<span class="badge-estado estado-alerta${atribuida ? '' : ' debil'}" title="${e(titulo)}">${atribuida ? 'Cliente con alerta' : 'Verificar identidad'}</span>`;
}

// ------------------------------------------------------------------------------
// 2. Bloques de una alerta: atribuida (hechos) o por verificar (mínimo)
// ------------------------------------------------------------------------------
function lineaSaldoHTML(a) {
    if (a.saldo_pendiente > 0) return `<span class="alerta-deuda"><span>Saldo pendiente</span><b class="num">${dinero(a.saldo_pendiente)}</b></span>`;
    // Una deuda disputada no se presenta como cierta
    if (a.saldo_en_disputa > 0) return `<span class="alerta-deuda disputa"><span>Monto en disputa</span><b class="num">${dinero(a.saldo_en_disputa)}</b></span>`;
    return '';
}

function bloqueAtribuidoHTML(a, { acciones = '' } = {}) {
    const nivel2 = a.nivel === 'autorizacion_supervisor';
    const piezas = [
        `${a.incidentes} ${a.incidentes === 1 ? 'incidente' : 'incidentes'}`,
        a.ultimo_incidente ? `último el ${fechaCorta(a.ultimo_incidente)}` : null,
        ...(a.categorias || [])
    ].filter(Boolean).map(x => `<span>${e(x)}</span>`).join('');
    const recomendaciones = (a.recomendaciones || []).map(r => `<li>${e(r)}</li>`).join('');
    return `<section class="alerta-cliente${nivel2 ? ' grave' : ''}" aria-label="Alerta interna del cliente">
        <header class="alerta-cabecera">
            <span class="alerta-icono" aria-hidden="true">${icono(ICONO_ALERTA)}</span>
            <div class="alerta-titulos">
                <span class="alerta-etiqueta">Cliente con alerta${nivel2 ? ' · requiere autorización de un supervisor' : ''}</span>
                <b>${e(a.nombre)}</b>
            </div>
            ${lineaSaldoHTML(a)}
        </header>
        <p class="alerta-motivo">${e(a.motivo)}</p>
        ${piezas ? `<div class="alerta-meta separados">${piezas}</div>` : ''}
        ${a.revision_vencida ? '<p class="alerta-nota">Revisión vencida: un supervisor debe confirmar si la alerta sigue vigente.</p>' : ''}
        ${recomendaciones ? `<div class="alerta-recomendaciones"><span>Recomendado</span><ul>${recomendaciones}</ul></div>` : ''}
        ${acciones ? `<div class="alerta-acciones">${acciones}</div>` : ''}
    </section>`;
}

// Sin atribución: solo el nombre de referencia y qué dato coincidió (puede ser otra persona)
function bloqueVerificarHTML(a, { acciones = '' } = {}) {
    return `<section class="alerta-cliente verificar" aria-label="Posible coincidencia con una alerta">
        <header class="alerta-cabecera">
            <span class="alerta-icono" aria-hidden="true">${icono(ICONO_VERIFICAR)}</span>
            <div class="alerta-titulos">
                <span class="alerta-etiqueta">Verificar identidad</span>
                <b>${e(a.nombre)}</b>
            </div>
        </header>
        <p class="alerta-motivo">${e(a.mensaje)}</p>
        <div class="alerta-meta separados"><span>Coincide: ${e((a.datos_coincidentes || []).join(', '))}</span></div>
        ${acciones ? `<div class="alerta-acciones">${acciones}</div>` : ''}
    </section>`;
}

// Franja de la ficha del vehículo: informa, no pide confirmar nada.
export function franjaAlertasFichaHTML(alertas, ficha = {}) {
    if (!alertas?.length) return '';
    const d = ficha.dueno || {};
    const datos = { placa: ficha.vehiculo?.placa || '', cedula: d.cedula || '', telefono: d.telefono || '', nombre: d.nombre || '' };
    return `<div class="alerta-franja">${alertas.map(a => {
        if (a.resultado === 'atribuida') {
            const acciones = esSupervisor()
                ? `<button type="button" class="btn-chico" onclick='abrirDetalleAlerta(${valorEnAtributo(a.alerta_id)})'>Ver antecedentes</button>` : '';
            return bloqueAtribuidoHTML(a, { acciones });
        }
        const acciones = ['misma', 'otra'].map(decision => `<button type="button" class="btn-chico"
            onclick='decidirIdentidadFicha(this, ${valorEnAtributo(a.alerta_id)}, ${valorEnAtributo(decision)}, ${valorEnAtributo(datos)})'>
            ${decision === 'misma' ? 'Es la misma persona' : 'Es otra persona'}</button>`).join('');
        return `<div data-alerta-ficha="${e(String(a.alerta_id))}">${bloqueVerificarHTML(a, { acciones })}</div>`;
    }).join('')}</div>`;
}

// "Es la misma persona" / "Es otra persona" en la ficha: queda constancia
export async function decidirIdentidadFicha(boton, alertaId, decision, datos) {
    const contenedor = boton.closest('[data-alerta-ficha]');
    contenedor?.querySelectorAll('button').forEach(b => { b.disabled = true; });
    try {
        const r = await pedir(`/alertas/${encodeURIComponent(alertaId)}/identidad`, {
            method: 'POST', body: JSON.stringify({ decision, ...datos }) });
        if (!contenedor) return;
        contenedor.innerHTML = r.alerta ? bloqueAtribuidoHTML(r.alerta)
            : '<p class="alerta-descartada">Se registró que es otra persona. Esta coincidencia no aplica a este cliente.</p>';
    } catch (err) {
        contenedor?.querySelectorAll('button').forEach(b => { b.disabled = false; });
        mostrarModal({ tipo: 'error', titulo: 'No se pudo registrar', mensaje: e(err.message) });
    }
}

// Botón "Agregar alerta" de la ficha (solo supervisor)
export function botonNuevaAlertaHTML(ficha) {
    if (!alertasDisponibles() || !esSupervisor()) return '';
    const d = ficha.dueno || {};
    const datos = { nombre: d.nombre || '', cedula: d.cedula || '', telefono: d.telefono || '', placa: ficha.vehiculo?.placa || '' };
    return `<button type="button" class="btn-chico btn-alerta" onclick='abrirNuevaAlerta(${valorEnAtributo(datos)})'>
        ${icono(ICONO_ALERTA)}Agregar alerta</button>`;
}

// ------------------------------------------------------------------------------
// 3. Geor IA: una sola ventana antes de registrar un ingreso
// ------------------------------------------------------------------------------
// data: respuesta "confirmar_alerta" de /procesar-mensaje. alReenviar(res, data)
// procesa la respuesta del reenvío (normalmente manejarRespuestaRegistro).
// Cada decisión se envía al backend, que responde con el estado actualizado: la
// ventana se vuelve a dibujar en el mismo lugar hasta que no falte nada.
export function mostrarConfirmacionAlerta(data, alReenviar) {
    const alertas = data.alertas || [];
    const pendientesIdentidad = alertas.filter(a => a.paso === 'identidad');
    const porConfirmar = alertas.filter(a => a.paso === 'confirmacion' || a.paso === 'autorizacion');
    const autoriza = porConfirmar.some(a => a.paso === 'autorizacion');

    mostrarModal({ tipo: 'warning', titulo: pendientesIdentidad.length && !porConfirmar.length ? 'Verifica la identidad del cliente' : 'Cliente con alerta interna' });
    const overlay = document.getElementById('modal-aviso');
    overlay.dataset.modo = 'formulario';           // Escape cancela, nunca confirma
    overlay.querySelector('.modal-caja').classList.add('ancho');

    const botonesIdentidad = a => ['misma', 'otra'].map(decision => `<button type="button" class="btn-chico"
        data-identidad="${e(decision)}" data-alerta="${e(String(a.alerta_id))}">${decision === 'misma' ? 'Es la misma persona' : 'Es otra persona'}</button>`).join('');
    const bloques = alertas.map(a => {
        if (a.paso === 'identidad') return bloqueVerificarHTML(a, { acciones: botonesIdentidad(a) });
        if (a.paso === 'resuelta' && a.resultado !== 'atribuida') return '';
        return bloqueAtribuidoHTML(a);
    }).join('');
    document.getElementById('modal-mensaje').innerHTML = `
        <p class="alerta-intro"><b>Todavía no se guardó nada.</b> ${pendientesIdentidad.length
            ? 'Uno de los datos coincide con un cliente con alerta. Verifica si es la misma persona.'
            : 'Este cliente tiene antecedentes registrados en el taller.'}</p>
        ${bloques}
        ${porConfirmar.length ? `<p class="alerta-pie">${autoriza
            ? 'Como supervisor, al continuar autorizas el ingreso y queda constancia a tu nombre.'
            : 'Si continúas, el ingreso se registra y queda constancia de que lo confirmaste.'}</p>` : ''}`;

    const btnNo = document.getElementById('modal-btn-cancelar');
    const btnSi = document.getElementById('modal-btn-ok');
    const botones = () => [btnNo, btnSi, ...overlay.querySelectorAll('[data-identidad]')];
    const reenviar = async extra => {
        botones().forEach(b => { b.disabled = true; });
        try {
            const res = await fetch('/procesar-mensaje', {
                method: 'POST',
                headers: { ...cabeceraAuth(), 'Content-Type': 'application/json' },
                body: JSON.stringify({ texto: '', borrador: data.borrador, ...extra })
            });
            const respuesta = await res.json().catch(() => ({}));
            if (res.ok && respuesta.status === 'confirmar_alerta') {
                mostrarConfirmacionAlerta(respuesta, alReenviar);     // misma ventana, estado nuevo
                return;
            }
            overlay.dataset.modo = '';
            cerrarModal();
            await alReenviar(res, respuesta);
        } catch (err) {
            mostrarNotificacion('No pude conectarme con el servidor. El ingreso no se registró.', 'error');
            botones().forEach(b => { b.disabled = false; });
        }
    };

    overlay.querySelectorAll('[data-identidad]').forEach(b => {
        b.onclick = () => reenviar({ alertas_identidad: { [b.dataset.alerta]: b.dataset.identidad } });
    });

    btnNo.hidden = false;
    btnNo.textContent = 'No registrar';
    btnNo.onclick = () => {
        overlay.dataset.modo = '';
        cerrarModal();
        const input = document.getElementById('texto_reporte');
        if (input) input.value = '';
        mostrarNotificacion('No se registró el ingreso.', 'info');
    };
    btnSi.hidden = !porConfirmar.length;
    btnSi.textContent = autoriza ? 'Autorizar y registrar' : 'Confirmar y registrar';
    // Continuar pese a la alerta no es la acción principal: sin degradado holográfico
    btnSi.classList.add('precaucion');
    btnSi.onclick = () => reenviar({ alertas_confirmadas: porConfirmar.map(a => a.alerta_id) });
    btnNo.focus();     // el foco inicial nunca está en "continuar"
}

// Nivel 2 con una cuenta de personal: no se guardó nada
export function mostrarRequiereAutorizacion(data) {
    mostrarModal({ tipo: 'warning', titulo: 'Requiere autorización de un supervisor' });
    document.getElementById('modal-aviso').querySelector('.modal-caja').classList.add('ancho');
    document.getElementById('modal-mensaje').innerHTML = `
        <p class="alerta-intro"><b>No se registró nada.</b> ${e(data.mensaje_bd || '')}</p>
        ${(data.alertas || []).filter(a => a.resultado === 'atribuida').map(a => bloqueAtribuidoHTML(a)).join('')}`;
}

// Avance o cierre de la orden: una línea dentro de la ventana que ya existe
export function avisoAlertaRegistroHTML(avisos) {
    if (!avisos?.length) return '';
    return `<div class="alerta-aviso-registro">${avisos.map(a => `<p>${icono(ICONO_ALERTA)}<span>${e(a.linea)}</span></p>`).join('')}</div>`;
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

const opciones = (mapa, actual = '') => Object.entries(mapa)
    .map(([k, v]) => `<option value="${k}"${k === actual ? ' selected' : ''}>${e(v)}</option>`).join('');

// Abre un formulario en el modal; enviar(form) termina abriendo otra vista o lanza un error
function abrirFormulario({ titulo, intro = '', campos, textoOk, enviar, ancho = true, volver = null }) {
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
    btnNo.textContent = volver ? 'Volver' : 'Cancelar';
    btnNo.onclick = () => { overlay.dataset.modo = ''; volver ? volver() : cerrarModal(); };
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
const numeroOpcional = (form, nombre) => { const v = valor(form, nombre); return v === '' ? null : Number(v); };
const marcado = (form, nombre) => !!form.querySelector(`[name="${nombre}"]`)?.checked;

const EJEMPLO_DESCRIPCION = 'Ej. Se acordaron $120 por la reparación; pagó $50 el 3 de noviembre y no volvió por el saldo.';
const AYUDA_DESCRIPCION = 'Solo hechos: qué se acordó, qué se pagó, qué pasó y cuándo. Sin calificativos, sin cédulas ni teléfonos y sin datos de salud, religión, origen u opiniones.';

function camposIncidenteHTML({ categoria = '', descripcion = '', fecha = isoLocal(new Date()), acordado = '', recibido = '' } = {}) {
    return campo('Categoría', `<select name="categoria" required><option value="">Selecciona...</option>${opciones(CATEGORIAS, categoria)}</select>`)
        + campo('Fecha del incidente', `<input type="date" name="fecha_incidente" required max="${isoLocal(new Date())}" value="${e(fecha)}">`)
        + campo('Qué pasó', `<textarea name="descripcion" required minlength="10" maxlength="1000" rows="3"
            aria-describedby="ayuda-descripcion" placeholder="${e(EJEMPLO_DESCRIPCION)}">${e(descripcion)}</textarea>
            <span class="campo-opcional" id="ayuda-descripcion">${e(AYUDA_DESCRIPCION)}</span>`, { ancho: true })
        + campo('Monto acordado', `<input type="number" name="monto_acordado" min="0" max="100000" step="0.01" inputmode="decimal" value="${e(acordado)}" placeholder="0.00">`, { ayuda: '(si hubo dinero de por medio)' })
        + campo('Monto recibido', `<input type="number" name="monto_recibido" min="0" max="100000" step="0.01" inputmode="decimal" value="${e(recibido)}" placeholder="0.00">`, { ayuda: '(en ese momento)' });
}

function incidenteDesdeFormulario(form) {
    const acordado = numeroOpcional(form, 'monto_acordado');
    return {
        categoria: valor(form, 'categoria'),
        fecha_incidente: valor(form, 'fecha_incidente'),
        descripcion: valor(form, 'descripcion'),
        monto_acordado: acordado || null,
        monto_recibido: acordado ? (numeroOpcional(form, 'monto_recibido') || 0) : null,
        reparacion_id: null
    };
}

function camposNivelHTML(nivel = '', justificacion = '') {
    return campo('Nivel', `<select name="nivel" required aria-describedby="ayuda-nivel">
                <option value="">Selecciona...</option>${opciones(NIVELES, nivel)}</select>
            <span class="campo-opcional" id="ayuda-nivel">Nivel 1: cualquier usuario continúa confirmando. Nivel 2: solo un supervisor puede registrar su ingreso.</span>`)
        + campo('Justificación del nivel', `<textarea name="motivo_nivel" required minlength="10" maxlength="300" rows="2"
            placeholder="Ej. Segunda deuda sin pagar en el año">${e(justificacion)}</textarea>`);
}

// --- Crear alerta (supervisor) ---------------------------------------------------
export function abrirNuevaAlerta(datos = {}) {
    const casilla = (tipo, valorDato) => valorDato ? `
        <label class="alerta-dato"><input type="checkbox" name="dato_${tipo}" value="${e(valorDato)}" checked>
            <span>${TIPOS_DATO[tipo]}: <b>${e(valorDato)}</b></span></label>` : '';
    const sinCedula = !datos.cedula || /^0+$/.test(datos.cedula);
    abrirFormulario({
        titulo: 'Agregar cliente a alertas',
        intro: `<p class="alerta-intro">El personal verá un aviso cuando este cliente vuelva. Es información <b>interna</b>:
            nunca aparece en órdenes, cotizaciones ni documentos del cliente.</p>`,
        textoOk: 'Guardar alerta',
        campos: campo('Nombre de referencia', `<input name="nombre_referencia" required minlength="2" maxlength="120" value="${e(datos.nombre || '')}">`)
            + campo('Motivo general', `<input name="motivo_general" required minlength="3" maxlength="300"
                    placeholder="Ej. Dejó un saldo pendiente">`)
            + camposNivelHTML()
            + `<fieldset class="alerta-datos campo-ancho"><legend>Reconocerlo por</legend>
                ${casilla('cedula', sinCedula ? '' : datos.cedula)}${casilla('telefono', datos.telefono)}${casilla('placa', datos.placa)}${casilla('nombre', datos.nombre)}
                <span class="campo-opcional">Solo la cédula válida o un teléfono confiable reconocen al cliente con seguridad.
                    La placa identifica el vehículo y el nombre siempre pide verificar.</span>
              </fieldset>`
            + `<div class="alerta-separador campo-ancho">Primer incidente</div>`
            + camposIncidenteHTML(),
        enviar: async form => {
            const identificadores = ['cedula', 'telefono', 'placa', 'nombre']
                .map(tipo => form.querySelector(`[name="dato_${tipo}"]`))
                .filter(c => c && c.checked)
                .map(c => ({ tipo: c.name.replace('dato_', ''), valor: c.value }));
            if (!identificadores.length) throw new Error('Marca al menos un dato para reconocer al cliente.');
            const r = await pedir('/alertas', { method: 'POST', body: JSON.stringify({
                nombre_referencia: valor(form, 'nombre_referencia'), motivo_general: valor(form, 'motivo_general'),
                nivel: valor(form, 'nivel'), motivo_nivel: valor(form, 'motivo_nivel'),
                identificadores, incidente: incidenteDesdeFormulario(form) }) });
            refrescarVistaActual();
            abrirDetalleAlerta(r.alerta_id);
        }
    });
}

// --- Detalle de una alerta (supervisor) ------------------------------------------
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
    const id = a.id;
    mostrarModal({ tipo: activa ? 'warning' : 'info', titulo: a.nombre_referencia });
    document.getElementById('modal-aviso').querySelector('.modal-caja').classList.add('ancho');

    const conflicto = Object.fromEntries((d.telefonos_en_conflicto || []).map(c => [c.identificador_id, c]));
    const datos = d.identificadores.filter(i => i.activo).map(i => `
        <li><span>${TIPOS_DATO[i.tipo]}: <b>${e(i.valor)}</b>
                ${i.compartido ? `<span class="badge-estado estado-info" title="${e(i.compartido_motivo || '')}">Compartido: no atribuye</span>` : ''}
                ${conflicto[i.id] ? `<span class="alerta-conflicto">Usado por otro titular desde el ${fechaCorta(conflicto[i.id].primera_orden_en)} (${conflicto[i.id].ordenes} ${conflicto[i.id].ordenes === 1 ? 'orden' : 'órdenes'})</span>` : ''}</span>
            <span class="alerta-dato-acciones">
                ${i.tipo === 'telefono' ? `<button type="button" class="btn-chico" onclick='abrirTelefonoCompartido(${valorEnAtributo({ id: i.id, alerta: id, compartido: !i.compartido })})'>${i.compartido ? 'Quitar compartido' : 'Marcar compartido'}</button>` : ''}
                <button type="button" class="btn-chico" onclick='abrirRetiroDato(${valorEnAtributo({ id: i.id, alerta: id, tipo: i.tipo })})'>Retirar</button>
            </span></li>`).join('');
    const retirados = d.identificadores.filter(i => !i.activo).map(i => `<li><span>${TIPOS_DATO[i.tipo]}: ${e(i.valor)}</span>
        <span>${e(CAUSAS_RETIRO[i.causa_retiro] || '')}, ${fechaCorta(i.retirado_en)}</span></li>`).join('');

    const deudaDe = Object.fromEntries((d.deudas || []).map(x => [x.origen_id, x]));
    const movimientosDe = {};
    (d.movimientos || []).forEach(m => { (movimientosDe[m.origen_id] ||= []).push(m); });
    const incidentes = d.incidentes.slice().reverse().map(v => {
        const deuda = v.vigente ? deudaDe[v.origen_id] : null;
        const movs = deuda ? (movimientosDe[v.origen_id] || []) : [];
        return `<li class="alerta-incidente${v.vigente ? '' : ' historico'}">
            <div class="ai-cabecera">
                <b>${e(v.categoria_texto)}</b>
                <span class="ai-fecha">${fechaCorta(v.fecha_incidente)}</span>
                ${v.anulado ? '<span class="badge-estado estado-sin-cobro">Anulado</span>'
                  : v.reemplazado ? '<span class="badge-estado estado-info">Versión anterior</span>' : ''}
            </div>
            <p>${e(v.descripcion)}</p>
            ${v.monto_acordado ? `<div class="ai-meta separados"><span>Acordado ${dinero(v.monto_acordado)}</span><span>Recibido ${dinero(v.monto_recibido || 0)}</span></div>` : ''}
            ${deuda ? `<div class="alerta-deuda-bloque">
                <span class="badge-estado ${deuda.estado === 'saldado' || deuda.estado === 'condonado' ? 'estado-info' : 'estado-alerta'}">${e(deuda.estado_texto)}</span>
                <span class="num">${deuda.estado === 'disputado' ? 'Monto en disputa' : 'Saldo'}: <b>${dinero(deuda.saldo)}</b></span>
                ${deuda.abonado > 0 ? `<span>Abonos: ${dinero(deuda.abonado)}</span>` : ''}
                <button type="button" class="btn-chico" onclick='abrirMovimientoDeuda(${valorEnAtributo({ origen: v.origen_id, alerta: id, estado: deuda.estado, saldo: deuda.saldo })})'>Registrar movimiento</button>
            </div>
            ${movs.length ? `<ul class="alerta-bitacora">${movs.map(m => `<li><span>${e(MOVIMIENTOS[m.tipo] || m.tipo)}${m.monto ? ` ${dinero(m.monto)}` : ''}${m.nota ? `: ${e(m.nota)}` : ''}</span>
                <span class="separados"><span>${e(m.usuario_email || '')}</span><span>${fechaCorta(m.creado_en)}</span></span></li>`).join('')}</ul>` : ''}` : ''}
            <div class="ai-meta separados"><span>Registró ${e(v.registrado_por_email || 'usuario')}</span><span>${fechaCorta(v.registrado_en)}</span>
                ${v.corrige_a ? `<span>Corrige el registro N° ${e(String(v.corrige_a))}: ${e(v.motivo_correccion || '')}</span>` : ''}</div>
            ${v.vigente ? `<button type="button" class="btn-chico" onclick='abrirCorreccionIncidente(${valorEnAtributo(v)})'>Corregir o anular</button>` : ''}
        </li>`;
    }).join('');

    const bitacora = d.eventos.map(ev => `<li><span>${e(EVENTOS[ev.tipo] || ev.tipo)}${ev.monto ? ` ${dinero(ev.monto)}` : ''}
        ${ev.detalle?.justificacion ? `: ${e(ev.detalle.justificacion)}` : ev.detalle?.motivo ? `: ${e(ev.detalle.motivo)}` : ev.detalle?.nota ? `: ${e(ev.detalle.nota)}` : ''}</span>
        <span class="separados"><span>${e(ev.usuario_email || (ev.capacidad === 'sistema' ? 'Sistema' : ''))}</span><span>${fechaCorta(ev.creado_en)}</span></span></li>`).join('');
    const confirmaciones = d.confirmaciones.map(c => `<li><span>${e(c.usuario_email || '')} ${e(CONFIRMACIONES[c.tipo] || c.tipo)}
        ${c.origen === 'ficha' ? ' en la ficha' : ' en Geor IA'}${c.reparacion_id ? ` (orden N° ${e(String(c.reparacion_id))})` : ''}</span><span>${fechaCorta(c.creado_en)}</span></li>`).join('');
    const solicitudes = (d.solicitudes || []).map(s => `<li><span>${e(TIPOS_SOLICITUD[s.tipo])}: ${e(ESTADOS_SOLICITUD[s.estado])}</span>
        <span>Vence ${fechaCorta(s.vence_en)}</span></li>`).join('');

    const botones = [
        `<button type="button" class="btn-chico" onclick='abrirNuevoIncidente(${valorEnAtributo(id)})'>Registrar incidente</button>`,
        `<button type="button" class="btn-chico" onclick='abrirAgregarDato(${valorEnAtributo(id)})'>Agregar dato</button>`,
        activa ? `<button type="button" class="btn-chico" onclick='abrirRevisionAlerta(${valorEnAtributo(id)})'>Registrar revisión</button>` : '',
        `<button type="button" class="btn-chico" onclick='abrirNivelAlerta(${valorEnAtributo({ id, nivel: a.nivel, motivo_nivel: a.motivo_nivel, motivo: a.motivo_general })})'>Nivel y motivo</button>`,
        `<button type="button" class="btn-chico ${activa ? 'peligro' : ''}" onclick='abrirEstadoAlerta(${valorEnAtributo(id)}, ${valorEnAtributo(activa ? 'inactiva' : 'activa')})'>${activa ? 'Desactivar alerta' : 'Reactivar alerta'}</button>`
    ].join('');

    document.getElementById('modal-mensaje').innerHTML = `
        <div class="alerta-detalle">
            <div class="alerta-resumen">
                <span class="badge-estado ${activa ? 'estado-alerta' : 'estado-sin-cobro'}">${activa ? 'Activa' : 'Inactiva'}</span>
                <span class="badge-estado estado-info">${e(NIVELES[a.nivel] || a.nivel_texto)}</span>
                ${a.revision_vencida ? '<span class="badge-estado estado-alerta debil">Revisión vencida</span>'
                  : activa ? `<span class="alerta-deuda-linea">Revisar antes del ${fechaCorta(a.revisar_antes_de)}</span>` : ''}
            </div>
            <p class="alerta-motivo">${e(a.motivo_general)}</p>
            <p class="alerta-justificacion"><span>Justificación del nivel</span>${e(a.motivo_nivel)}</p>
            ${!activa ? `<p class="alerta-nota">Desactivada el ${fechaCorta(a.desactivada_en)}${a.desactivada_por_sistema ? ' por el sistema' : ''}: ${e(a.motivo_desactivacion || '')}</p>` : ''}
            <div class="alerta-acciones">${botones}</div>
            ${d.recomendaciones.length ? `<div class="alerta-recomendaciones"><span>Recomendado</span><ul>${d.recomendaciones.map(r => `<li>${e(r)}</li>`).join('')}</ul></div>` : ''}
            <h3>Se reconoce por</h3><ul class="alerta-lista-datos">${datos || '<li>Sin datos vigentes</li>'}</ul>
            ${retirados ? `<details class="alerta-historial"><summary>Datos retirados</summary><ul class="alerta-bitacora">${retirados}</ul></details>` : ''}
            <h3>Antecedentes</h3><ul class="alerta-incidentes">${incidentes || '<li>Sin incidentes registrados.</li>'}</ul>
            ${confirmaciones ? `<h3>Decisiones del personal</h3><ul class="alerta-bitacora">${confirmaciones}</ul>` : ''}
            ${solicitudes ? `<h3>Solicitudes del titular</h3><ul class="alerta-bitacora">${solicitudes}</ul>` : ''}
            <details class="alerta-historial"><summary>Historial de cambios</summary><ul class="alerta-bitacora">${bitacora}</ul></details>
        </div>`;
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Volver a la lista';
    btnOk.onclick = () => abrirListaAlertas();
}

const volverA = id => () => abrirDetalleAlerta(id);

export function abrirNuevoIncidente(alertaId) {
    abrirFormulario({
        titulo: 'Registrar incidente', textoOk: 'Guardar incidente', campos: camposIncidenteHTML(), volver: volverA(alertaId),
        intro: '<p class="alerta-intro">Un incidente no se puede borrar: solo corregir, y la corrección queda registrada.</p>',
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/incidentes`, { method: 'POST', body: JSON.stringify(incidenteDesdeFormulario(form)) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export function abrirCorreccionIncidente(v) {
    abrirFormulario({
        titulo: 'Corregir incidente', textoOk: 'Guardar corrección', volver: volverA(v.alerta_id),
        intro: '<p class="alerta-intro">El registro original se conserva. Se crea una versión nueva con tu corrección y su motivo. Los abonos ya registrados no se pierden.</p>',
        campos: camposIncidenteHTML({ categoria: v.categoria, descripcion: v.descripcion, fecha: v.fecha_incidente,
                                      acordado: v.monto_acordado || '', recibido: v.monto_recibido ?? '' })
            + campo('Motivo de la corrección', '<input name="motivo_correccion" required minlength="5" maxlength="300" placeholder="Ej. El monto acordado real era 100">', { ancho: true })
            + `<label class="alerta-dato campo-ancho"><input type="checkbox" name="anular"><span>Anular este incidente (se registró por error)</span></label>`,
        enviar: async form => {
            const nuevo = incidenteDesdeFormulario(form);
            const cambios = {};
            if (nuevo.categoria !== v.categoria) cambios.categoria = nuevo.categoria;
            if (nuevo.descripcion !== v.descripcion) cambios.descripcion = nuevo.descripcion;
            if (nuevo.fecha_incidente !== v.fecha_incidente) cambios.fecha_incidente = nuevo.fecha_incidente;
            if ((nuevo.monto_acordado || 0) !== Number(v.monto_acordado || 0)) cambios.monto_acordado = nuevo.monto_acordado || 0;
            if (nuevo.monto_acordado && (nuevo.monto_recibido || 0) !== Number(v.monto_recibido || 0)) cambios.monto_recibido = nuevo.monto_recibido || 0;
            await pedir(`/alertas/incidentes/${v.id}/correccion`, { method: 'POST', body: JSON.stringify({
                ...cambios, motivo_correccion: valor(form, 'motivo_correccion'), anular: marcado(form, 'anular') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(v.alerta_id);
        }
    });
}

export function abrirMovimientoDeuda({ origen, alerta, estado, saldo }) {
    // Solo los movimientos que tienen sentido en el estado actual (la base igual valida)
    const permitidos = {
        abono: estado !== 'condonado' && saldo > 0, disputa: estado !== 'disputado' && saldo > 0,
        fin_disputa: estado === 'disputado', condonacion: estado !== 'condonado' && saldo > 0, reapertura: estado === 'condonado'
    };
    const tipos = Object.fromEntries(Object.entries(MOVIMIENTOS).filter(([k]) => permitidos[k]));
    abrirFormulario({
        titulo: 'Movimiento de la deuda', textoOk: 'Registrar', ancho: false, volver: volverA(alerta),
        intro: `<p class="alerta-intro">${estado === 'disputado' ? 'Monto en disputa' : 'Saldo'}: <b class="num">${dinero(saldo)}</b>. El incidente original no se modifica.</p>`,
        campos: campo('Tipo', `<select name="tipo" required>${opciones(tipos)}</select>`)
            + campo('Monto del abono', `<input type="number" name="monto" min="0.01" max="${e(String(saldo || 100000))}" step="0.01" inputmode="decimal">`, { ayuda: '(solo abonos)' })
            + campo('Nota', '<input name="nota" maxlength="300" placeholder="Obligatoria en disputa, condonación y reapertura">', { ancho: true }),
        enviar: async form => {
            const tipo = valor(form, 'tipo');
            const r = await pedir(`/alertas/deudas/${origen}/movimientos`, { method: 'POST', body: JSON.stringify({
                tipo, monto: tipo === 'abono' ? numeroOpcional(form, 'monto') : null, nota: valor(form, 'nota') }) });
            refrescarVistaActual();
            if (r.estado === 'saldado') mostrarNotificacion('Deuda saldada. La alerta sigue activa: un supervisor decide si desactivarla.', 'info');
            abrirDetalleAlerta(alerta);
        }
    });
}

export function abrirAgregarDato(alertaId) {
    abrirFormulario({
        titulo: 'Agregar dato del cliente', textoOk: 'Agregar', ancho: false, volver: volverA(alertaId),
        campos: campo('Tipo', `<select name="tipo" required>${opciones(TIPOS_DATO)}</select>`)
            + campo('Valor', '<input name="valor" required minlength="2" maxlength="120" autocomplete="off">'),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/identificadores`, { method: 'POST',
                body: JSON.stringify({ identificadores: [{ tipo: valor(form, 'tipo'), valor: valor(form, 'valor') }] }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export function abrirRetiroDato({ id, alerta, tipo }) {
    abrirFormulario({
        titulo: `Retirar ${TIPOS_DATO[tipo].toLowerCase()}`, textoOk: 'Retirar', ancho: false, volver: volverA(alerta),
        intro: '<p class="alerta-intro">Deja de usarse para reconocer al cliente. Queda en el historial con la causa y la fecha.</p>',
        campos: campo('Causa', `<select name="causa" required><option value="">Selecciona...</option>${opciones(CAUSAS_RETIRO)}</select>`)
            + campo('Motivo', '<input name="motivo" required minlength="5" maxlength="300" placeholder="Ej. El número ahora es de otra persona">', { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/identificadores/${id}/retirar`, { method: 'POST',
                body: JSON.stringify({ causa: valor(form, 'causa'), motivo: valor(form, 'motivo') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alerta);
        }
    });
}

export function abrirTelefonoCompartido({ id, alerta, compartido }) {
    abrirFormulario({
        titulo: compartido ? 'Marcar teléfono como compartido' : 'Quitar la marca de compartido', ancho: false,
        textoOk: compartido ? 'Marcar compartido' : 'Quitar marca', volver: volverA(alerta),
        intro: `<p class="alerta-intro">${compartido
            ? 'Sigue en la alerta, pero ya no reconoce al cliente por sí solo: solo pedirá verificar la identidad.'
            : 'El teléfono volverá a reconocer al cliente si nadie más lo usa.'}</p>`,
        campos: campo('Motivo', `<input name="motivo" required minlength="5" maxlength="300" placeholder="${compartido ? 'Ej. Lo usa toda la familia' : 'Ej. Ahora es de uso personal'}">`, { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/identificadores/${id}/compartido`, { method: 'POST',
                body: JSON.stringify({ compartido, motivo: valor(form, 'motivo') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alerta);
        }
    });
}

export function abrirNivelAlerta({ id, nivel, motivo_nivel, motivo }) {
    abrirFormulario({
        titulo: 'Nivel y motivo de la alerta', textoOk: 'Guardar', ancho: false, volver: volverA(id),
        intro: '<p class="alerta-intro">El sistema nunca asigna el nivel: lo decide un supervisor con una justificación escrita.</p>',
        campos: camposNivelHTML(nivel, motivo_nivel)
            + campo('Motivo general', `<input name="motivo_general" required minlength="3" maxlength="300" value="${e(motivo)}">`, { ancho: true }),
        enviar: async form => {
            const nuevoNivel = valor(form, 'nivel');
            const justificacion = valor(form, 'motivo_nivel');
            await pedir(`/alertas/${id}`, { method: 'PATCH', body: JSON.stringify({
                nivel: nuevoNivel, motivo_nivel: nuevoNivel !== nivel || justificacion !== motivo_nivel ? justificacion : null,
                motivo_general: valor(form, 'motivo_general') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(id);
        }
    });
}

export function abrirRevisionAlerta(alertaId) {
    abrirFormulario({
        titulo: 'Revisión anual', textoOk: 'Confirmar vigencia', ancho: false, volver: volverA(alertaId),
        intro: '<p class="alerta-intro">Confirma que la alerta sigue siendo necesaria. Si ya no lo es, desactívala en lugar de revisarla.</p>',
        campos: campo('Nota', '<input name="nota" required minlength="5" maxlength="300" placeholder="Ej. Mantiene el saldo pendiente">', { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/revision`, { method: 'POST', body: JSON.stringify({ nota: valor(form, 'nota') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

export function abrirEstadoAlerta(alertaId, estado) {
    const desactivar = estado === 'inactiva';
    abrirFormulario({
        titulo: desactivar ? 'Desactivar alerta' : 'Reactivar alerta', ancho: false, volver: volverA(alertaId),
        textoOk: desactivar ? 'Desactivar' : 'Reactivar',
        intro: `<p class="alerta-intro">${desactivar
            ? 'El personal dejará de ver el aviso. Los antecedentes <b>no se borran</b> y la alerta se puede reactivar.'
            : 'El personal volverá a ver el aviso cuando este cliente regrese.'}</p>`,
        campos: campo('Motivo', `<input name="motivo" required minlength="3" maxlength="300"
            placeholder="${desactivar ? 'Ej. Saldó la deuda' : 'Ej. Volvió a incumplir un acuerdo'}">`, { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/${alertaId}/estado`, { method: 'POST', body: JSON.stringify({ estado, motivo: valor(form, 'motivo') }) });
            refrescarVistaActual();
            abrirDetalleAlerta(alertaId);
        }
    });
}

// --- Lista de alertas del taller (supervisor) ---------------------------------------
export async function abrirListaAlertas(estado = 'activa') {
    mostrarModal({ cargando: true, titulo: 'Cargando alertas...' });
    let data, abiertas = [];
    try {
        [data, abiertas] = await Promise.all([
            pedir(`/alertas?estado=${encodeURIComponent(estado)}`),
            pedir('/alertas/solicitudes?abiertas=true').then(r => r.solicitudes).catch(() => [])
        ]);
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
    const vencidas = data.alertas.filter(a => a.revision_vencida).length;
    const porVencer = abiertas.filter(s => s.aviso_plazo).length;
    const filas = data.alertas.map(a => `
        <button type="button" class="alerta-fila" onclick='abrirDetalleAlerta(${valorEnAtributo(a.id)})'>
            <span class="alerta-fila-datos"><b>${e(a.nombre_referencia)}</b>
                <span class="separados">${a.identificadores.slice(0, 3).map(i => `<span>${e(i.valor)}</span>`).join('')}</span>
                <span class="alerta-fila-motivo">${e(a.motivo_general)}</span></span>
            <span class="alerta-fila-lado">
                <span class="badge-estado ${a.estado === 'activa' ? 'estado-alerta' : 'estado-sin-cobro'}">${a.estado === 'activa' ? 'Activa' : 'Inactiva'}</span>
                ${a.revision_vencida ? '<span class="badge-estado estado-alerta debil">Revisión vencida</span>' : ''}
                <span>${a.nivel === 'autorizacion_supervisor' ? 'Nivel 2' : 'Nivel 1'} · ${a.incidentes} ${a.incidentes === 1 ? 'incidente' : 'incidentes'}</span>
            </span>
        </button>`).join('');
    document.getElementById('modal-mensaje').innerHTML = `
        <div class="alerta-lista-cabecera">
            <div class="alerta-chips" role="group" aria-label="Filtrar alertas">${chip('activa', 'Activas')}${chip('inactiva', 'Inactivas')}${chip('', 'Todas')}</div>
            <div class="alerta-acciones">
                <button type="button" class="btn-chico" onclick="abrirSolicitudesTitular()">Solicitudes del titular${abiertas.length ? ` (${abiertas.length})` : ''}</button>
                <button type="button" class="btn-chico principal" onclick="abrirNuevaAlerta()">${icono('<path d="M12 5v14M5 12h14"/>')}Nueva alerta</button>
            </div>
        </div>
        ${vencidas ? `<p class="alerta-nota">${vencidas} ${vencidas === 1 ? 'alerta tiene' : 'alertas tienen'} la revisión anual vencida. Si no se revisan, el sistema las desactiva 30 días después.</p>` : ''}
        ${porVencer ? `<p class="alerta-nota">${porVencer} ${porVencer === 1 ? 'solicitud del titular está' : 'solicitudes del titular están'} cerca del plazo legal de 15 días.</p>` : ''}
        <div class="alerta-lista">${filas || `<p class="vacio-vehiculos">${estado === 'activa' ? 'No hay clientes con alerta activa.' : 'No hay alertas en este filtro.'}</p>`}</div>
        <p class="alerta-pie">Información interna del taller. Nunca aparece en documentos del cliente.</p>`;
}

// ------------------------------------------------------------------------------
// Solicitudes del titular (acceso, rectificación, eliminación, oposición)
// ------------------------------------------------------------------------------
export async function abrirSolicitudesTitular() {
    mostrarModal({ cargando: true, titulo: 'Cargando solicitudes...' });
    let data;
    try {
        data = await pedir('/alertas/solicitudes');
    } catch (err) {
        document.getElementById('modal-aviso').dataset.bloqueado = '';
        mostrarModal({ tipo: 'error', titulo: 'No se pudieron cargar las solicitudes', mensaje: e(err.message) });
        return;
    }
    document.getElementById('modal-aviso').dataset.bloqueado = '';
    mostrarModal({ tipo: 'info', titulo: 'Solicitudes del titular' });
    document.getElementById('modal-aviso').querySelector('.modal-caja').classList.add('ancho');
    const filas = data.solicitudes.map(s => {
        const abierta = ['recibida', 'en_curso', 'aprobada'].includes(s.estado);
        const plazo = !abierta ? '' : s.vencida ? '<span class="badge-estado estado-alerta">Plazo vencido</span>'
            : s.aviso_plazo ? `<span class="badge-estado estado-alerta debil">Vence en ${s.dias_restantes} ${s.dias_restantes === 1 ? 'día' : 'días'}</span>`
            : `<span>Vence ${fechaCorta(s.vence_en)}</span>`;
        return `<li class="alerta-incidente">
            <div class="ai-cabecera"><b>${e(TIPOS_SOLICITUD[s.tipo])}</b><span class="badge-estado estado-info">${e(ESTADOS_SOLICITUD[s.estado])}</span>${plazo}</div>
            <p>${e(s.referencia)}</p>
            <div class="ai-meta separados"><span>Recibida ${fechaCorta(s.recibida_en)}</span>${s.alerta_id ? `<span>Alerta N° ${e(String(s.alerta_id))}</span>` : s.estado === 'atendida' && ['eliminacion', 'oposicion'].includes(s.tipo) ? '<span>Alerta eliminada</span>' : ''}
                ${s.resolucion ? `<span>${e(s.resolucion)}</span>` : ''}</div>
            ${abierta && s.estado !== 'aprobada' ? `<div class="alerta-acciones">
                ${s.tipo === 'acceso' && s.alerta_id ? `<button type="button" class="btn-chico" onclick='generarReporteAcceso(${valorEnAtributo(s)})'>Generar reporte de acceso</button>` : ''}
                <button type="button" class="btn-chico" onclick='abrirResolverSolicitud(${valorEnAtributo(s)})'>Resolver</button></div>`
              : s.estado === 'aprobada' ? '<p class="alerta-nota">Aprobada: la plataforma ejecutará la eliminación sin ver su contenido.</p>' : ''}
        </li>`;
    }).join('');
    document.getElementById('modal-mensaje').innerHTML = `
        <div class="alerta-lista-cabecera">
            <p class="alerta-intro">La ley da 15 días para responder. Verifica en persona la identidad del solicitante con su cédula; aquí no se guarda copia del documento.</p>
            <div class="alerta-acciones">
                <button type="button" class="btn-chico" onclick="abrirBuscarTitular()">Buscar alertas de una persona</button>
                <button type="button" class="btn-chico principal" onclick="abrirNuevaSolicitud()">Registrar solicitud</button>
            </div>
        </div>
        <div class="alerta-detalle"><ul class="alerta-incidentes">${filas || '<li class="vacio-vehiculos">No hay solicitudes registradas.</li>'}</ul></div>`;
    const btnOk = document.getElementById('modal-btn-ok');
    btnOk.textContent = 'Volver a alertas';
    btnOk.onclick = () => abrirListaAlertas();
}

export function abrirBuscarTitular() {
    abrirFormulario({
        titulo: 'Buscar alertas de una persona', textoOk: 'Buscar', ancho: false, volver: abrirSolicitudesTitular,
        intro: '<p class="alerta-intro">Incluye alertas inactivas y datos retirados. No se guarda la búsqueda.</p>',
        campos: campo('Cédula', '<input name="cedula" inputmode="numeric" maxlength="13" autocomplete="off">')
            + campo('Teléfono', '<input name="telefono" inputmode="tel" maxlength="20" autocomplete="off">'),
        enviar: async form => {
            const q = new URLSearchParams({ cedula: valor(form, 'cedula'), telefono: valor(form, 'telefono') });
            const r = await pedir(`/alertas/titular?${q}`);
            mostrarModal({ tipo: 'info', titulo: 'Alertas de esa persona',
                mensaje: r.alertas.length ? `<ul class="alerta-bitacora">${r.alertas.map(a => `<li><span>N° ${e(String(a.id))}: ${e(a.nombre_referencia)}</span>
                    <span>${a.estado === 'activa' ? 'Activa' : 'Inactiva'}</span></li>`).join('')}</ul>
                    <p class="alerta-pie">Anota el número de la alerta al registrar o resolver la solicitud.</p>`
                    : 'No hay alertas de este taller con esos datos.' });
            const btnOk = document.getElementById('modal-btn-ok');
            btnOk.textContent = 'Volver a solicitudes';
            btnOk.onclick = () => abrirSolicitudesTitular();
        }
    });
}

export function abrirNuevaSolicitud() {
    abrirFormulario({
        titulo: 'Registrar solicitud del titular', textoOk: 'Registrar', ancho: false, volver: abrirSolicitudesTitular,
        campos: campo('Tipo', `<select name="tipo" required><option value="">Selecciona...</option>${opciones(TIPOS_SOLICITUD)}</select>`)
            + campo('Recibida el', `<input type="date" name="recibida_en" required max="${isoLocal(new Date())}" value="${isoLocal(new Date())}">`)
            + campo('N° de alerta', '<input type="number" name="alerta_id" min="1" step="1" inputmode="numeric">', { ayuda: '(si ya la identificaste)' })
            + campo('Referencia', '<input name="referencia" required minlength="3" maxlength="200" placeholder="Ej. Presencial en el taller, identidad verificada">', { ancho: true, ayuda: '(sin números de cédula ni teléfono)' }),
        enviar: async form => {
            await pedir('/alertas/solicitudes', { method: 'POST', body: JSON.stringify({
                tipo: valor(form, 'tipo'), recibida_en: valor(form, 'recibida_en'), referencia: valor(form, 'referencia'),
                alerta_id: numeroOpcional(form, 'alerta_id') }) });
            refrescarVistaActual();
            abrirSolicitudesTitular();
        }
    });
}

export function abrirResolverSolicitud(s) {
    // Solo una eliminación u oposición se "aprueba" (queda lista para que la plataforma la ejecute)
    const estados = { en_curso: 'En curso', atendida: 'Atendida', rechazada: 'Rechazada (con respuesta motivada)' };
    if (['eliminacion', 'oposicion'].includes(s.tipo)) estados.aprobada = 'Aprobada: eliminar la alerta';
    if (s.estado === 'en_curso') delete estados.en_curso;
    abrirFormulario({
        titulo: `Solicitud de ${TIPOS_SOLICITUD[s.tipo].toLowerCase()}`, textoOk: 'Guardar', ancho: false, volver: abrirSolicitudesTitular,
        intro: s.tipo === 'oposicion' ? '<p class="alerta-intro">Si la oposición procede, desactiva la alerta de inmediato y aprueba su eliminación.</p>' : '',
        campos: campo('Nuevo estado', `<select name="estado" required>${opciones(estados)}</select>`)
            + (s.alerta_id ? '' : campo('N° de alerta', '<input type="number" name="alerta_id" min="1" step="1" inputmode="numeric">', { ayuda: '(obligatorio para aprobar)' }))
            + campo('Resolución', '<textarea name="resolucion" minlength="10" maxlength="1000" rows="3" placeholder="Qué se decidió y por qué (obligatoria al cerrar o aprobar)"></textarea>', { ancho: true }),
        enviar: async form => {
            await pedir(`/alertas/solicitudes/${s.id}/estado`, { method: 'POST', body: JSON.stringify({
                estado: valor(form, 'estado'), resolucion: valor(form, 'resolucion') || null,
                alerta_id: s.alerta_id ? null : numeroOpcional(form, 'alerta_id') }) });
            refrescarVistaActual();
            abrirSolicitudesTitular();
        }
    });
}

// Reporte de acceso: se abre para imprimir o guardar como PDF. No se guarda copia.
export async function generarReporteAcceso(s) {
    let r;
    try {
        r = await pedir(`/alertas/solicitudes/${s.id}/reporte`, { method: 'POST', body: JSON.stringify({ alerta_ids: [s.alerta_id] }) });
    } catch (err) {
        mostrarModal({ tipo: 'error', titulo: 'No se pudo generar el reporte', mensaje: e(err.message) });
        return;
    }
    const filas = (lista, columnas) => `<table><tbody>${lista.map(x => `<tr>${columnas.map(c => `<td>${e(String(x[c] ?? ''))}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    const cuerpo = r.reporte.map(item => `
        <h2>${e(item.alerta.nombre_referencia)}</h2>
        <p>Estado: ${e(item.alerta.estado)}. Registrada el ${e(fechaCorta(item.alerta.activada_en))}. Motivo: ${e(item.alerta.motivo_general)}</p>
        <h3>Datos con los que se le reconoce</h3>${filas(item.identificadores, ['tipo', 'valor'])}
        <h3>Antecedentes vigentes</h3>${filas(item.incidentes, ['fecha', 'categoria', 'descripcion', 'monto_acordado', 'monto_recibido'])}
        <h3>Deudas</h3>${filas(item.deudas, ['estado', 'saldo'])}
        <p>Conservación: revisión cada ${e(String(item.politica.revision_dias))} días; eliminación propuesta ${e(String(item.politica.eliminacion_meses_tras_desactivar))} meses después de desactivarla${item.politica.validada_legalmente ? '' : ' (plazo pendiente de validación legal)'}.</p>`).join('');
    const html = `<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Reporte de acceso</title>
        <style>body{font:14px/1.5 system-ui,sans-serif;color:#111;max-width:760px;margin:24px auto;padding:0 16px}
        table{width:100%;border-collapse:collapse;margin:6px 0 12px}td{border:1px solid #bbb;padding:4px 6px;vertical-align:top}h2{margin-top:24px}</style></head>
        <body><h1>Reporte de acceso a datos personales</h1><p>Fecha de entrega: ${e(fechaCorta(new Date().toISOString()))}</p>
        <p>Finalidad: ${e(r.finalidad)}</p>${cuerpo}</body></html>`;
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    window.open(url, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    mostrarNotificacion('Reporte generado y entrega registrada. No se guardó copia.', 'success');
    abrirSolicitudesTitular();
}
