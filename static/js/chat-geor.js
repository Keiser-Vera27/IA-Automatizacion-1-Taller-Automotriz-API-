// ==============================================================================
// chat-geor.js
// Conversación con Geor IA: envío de mensajes y respuestas en el chat.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { sanearHTML } from './utilidades.js';
import { enviarReporte } from './cierre-ordenes.js';
import { escaparHTML } from './modal-aviso.js';
import { cargarVehiculosPendientes, fijarVehiculoDestacado, filtroEstadoActual, ponerTexto, ultimosVehiculos } from './panel-vehiculos.js';
import { moduloActivo } from './sesion-y-modulos.js';

// ==========================================================================
// CONVERSACIÓN CON GEOR IA
// Las respuestas que antes se mostraban en un solo recuadro ahora se agregan
// como mensajes. La conversación es de esta sesión: se reinicia al recargar.
// ==========================================================================
const SIMBOLO_GEOR = '<svg aria-hidden="true"><use href="#simbolo-geor"/></svg>';
const ICONO_OK = '<svg class="icono" viewBox="0 0 24 24" style="width:15px;height:15px"><path d="m5 12 5 5 9-10"/></svg>';
// Placas ecuatorianas en el texto (ABC123, ABC-1234, AB123C de moto)
const PATRON_PLACA = /\b([A-Z]{3})-?(\d{3,4})\b/gi;
// "código cac003", "cod. ABC123", "ref ABC-123": eso es el código de un repuesto, no una placa
const ANTES_DE_UN_CODIGO = /\b(c[oó]d(igo)?|ref(erencia)?|sku|serie|n[uú]mero de parte|parte)\s*[:#.\-]?\s*$/i;
// Mensajes de inventario: ahí una "placa" casi siempre es un código de repuesto
const ES_DE_INVENTARIO = /\b(inventario|stock|bodega|existencias?|unidades|precio de venta|costo)\b/i;

// Placa mencionada en el mensaje del usuario, para el botón "Ver en el taller".
// Descarta lo que tiene forma de placa pero es un código de repuesto: lo que va
// después de "código"/"ref", y en mensajes de inventario cualquier "placa" que no
// sea un vehículo que esté hoy en el taller.
function placaMencionada(texto) {
    const enTaller = new Set(ultimosVehiculos.map(v => String(v.vehiculo || '').toUpperCase().replace(/[^A-Z0-9]/g, '')));
    const deInventario = ES_DE_INVENTARIO.test(texto);
    for (const m of String(texto || '').matchAll(PATRON_PLACA)) {
        const limpia = m[0].toUpperCase().replace(/[^A-Z0-9]/g, '');
        if (ANTES_DE_UN_CODIGO.test(texto.slice(Math.max(0, m.index - 25), m.index))) continue;
        if (deInventario && !enTaller.has(limpia)) continue;
        return m[0];
    }
    return null;
}

function horaCorta(d = new Date()) {
    return d.toLocaleTimeString('es-EC', { hour: '2-digit', minute: '2-digit', hour12: false });
}

function conversacionGeor() {
    return document.getElementById('conversacion-geor');
}

function bajarConversacion() {
    const c = conversacionGeor();
    if (!c) return;
    // En escritorio la conversación tiene su propio scroll; en el celular, la página
    c.scrollTop = c.scrollHeight;
    const ultimo = c.lastElementChild;
    if (ultimo && window.matchMedia('(max-width: 1100px)').matches) ultimo.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// Saludo inicial de Geor (también al pulsar "Nueva conversación")
function saludoGeorHTML() {
    const consultas = moduloActivo('consultas_ia');
    return `<span class="dia-conversacion">Hoy</span>
        <div class="msg-geor"><div class="mini-geor">${SIMBOLO_GEOR}</div>
            <div class="cuerpo"><p>Hola. Escríbeme lo que pasa en el taller como se lo dirías a la secretaria${consultas ? ', o pregúntame por tus números' : ''}.</p>
            <p style="color:var(--tinta-2);font-size:var(--t-s)">Por ejemplo: “Entró Toyota PXY9876 de Juan Pérez por falla de frenos”.</p></div></div>`;
}

export function iniciarConversacion() {
    const c = conversacionGeor();
    if (c && !c.children.length) c.innerHTML = saludoGeorHTML();
}

export function nuevaConversacion() {
    const c = conversacionGeor();
    if (c) c.innerHTML = saludoGeorHTML();
    quitarContextoPlaca();
}

// Mensaje del usuario (siempre como texto, nunca como HTML)
export function agregarMensajeUsuario(texto) {
    const c = conversacionGeor();
    if (!c) return;
    const div = document.createElement('div');
    div.className = 'msg-usuario';
    div.textContent = texto;
    const hora = document.createElement('span');
    hora.className = 'hora';
    hora.textContent = horaCorta();
    div.appendChild(hora);
    c.appendChild(div);
    bajarConversacion();
}

// Indicador "procesando": las celdas del símbolo se encienden en secuencia
function mostrarGeorTrabajando() {
    const c = conversacionGeor();
    if (!c) return;
    quitarGeorTrabajando();
    c.insertAdjacentHTML('beforeend', `<div class="trabajando" id="geor-trabajando">
        <div class="mini-geor pensando">${SIMBOLO_GEOR}</div>
        <div><div class="texto">Geor IA está procesando tu mensaje…</div><div class="sub">Normalmente tarda unos segundos.</div></div></div>`);
    document.getElementById('marca-geor')?.classList.add('pensando');
    bajarConversacion();
}

function quitarGeorTrabajando() {
    document.getElementById('geor-trabajando')?.remove();
    document.getElementById('marca-geor')?.classList.remove('pensando');
}

// Estado de conexión en la cabecera de Geor
export function estadoConexionGeor(enLinea) {
    const est = document.getElementById('estado-geor');
    if (!est) return;
    est.classList.toggle('sin-conexion', !enLinea);
    ponerTexto('estado-geor-texto', enLinea ? 'En línea' : 'Sin conexión con el servidor');
}

// Mensaje de Geor. "mensaje" puede traer HTML propio de la app (negritas, saltos);
// las consultas analíticas llegan en Markdown y se convierten con marked.
function agregarMensajeGeor(mensaje, tipo, { markdown = false } = {}) {
    const c = conversacionGeor();
    if (!c) return;
    quitarGeorTrabajando();
    if (tipo === 'info' && /procesando|analizando|generando/i.test(mensaje)) {
        // Avisos de "estoy trabajando" se muestran con el indicador, no como mensaje
        mostrarGeorTrabajando();
        return;
    }
    // Se sanea ANTES de agregar los botones propios de la app (pie): lo que viene
    // del servidor o de la IA nunca puede traer scripts ni eventos onclick.
    let cuerpo = sanearHTML(markdown && typeof marked !== 'undefined' ? marked.parse(mensaje) : mensaje);
    if (tipo === 'success') {
        cuerpo = `<span class="resultado">${ICONO_OK}Listo</span><div style="margin-top:4px">${cuerpo}</div>`;
    }
    // Enlace al vehículo del que se habló, si aparece en el taller
    const placa = placaMencionada(ultimoMensajeUsuario);
    let pie = '';
    if (tipo === 'success' && placa) {
        const limpia = placa.toUpperCase().replace(/[^A-Z0-9]/g, '');
        const v = ultimosVehiculos.find(x => String(x.vehiculo || '').toUpperCase().replace(/[^A-Z0-9]/g, '') === limpia);
        const texto = escaparHTML(v ? v.vehiculo : placa.toUpperCase());
        pie = `<div class="respuesta-pie"><button type="button" class="btn-chico enlace-veh"
                  onclick="verPlacaEnTaller(${JSON.stringify(limpia).replace(/"/g, '&quot;')})"><span class="placa chica">${texto}</span>Ver en el taller</button></div>`;
    }
    c.insertAdjacentHTML('beforeend', `<div class="msg-geor tipo-${tipo || 'info'}">
        <div class="mini-geor">${SIMBOLO_GEOR}</div>
        <div class="cuerpo">${cuerpo}${pie}</div></div>`);
    bajarConversacion();
}

let ultimoMensajeUsuario = '';

// Lleva al vehículo en la columna "En el taller"
export function verPlacaEnTaller(placaLimpia) {
    const v = ultimosVehiculos.find(x => String(x.vehiculo || '').toUpperCase().replace(/[^A-Z0-9]/g, '') === placaLimpia);
    if (v) {
        fijarVehiculoDestacado(v.id);
        cargarVehiculosPendientes(v.estado === 'Pendiente' ? 'Pendiente' : 'Terminado').then(() => {
            document.querySelector('#panel-vehiculos-pendientes-container .tv.destacada')?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' });
        });
    } else {
        cargarVehiculosPendientes(filtroEstadoActual);
    }
}

// Sugerencias rápidas del compositor
export function usarSugerencia(texto, enviar = false) {
    const input = document.getElementById('texto_reporte');
    if (!input) return;
    input.value = texto;
    input.focus();
    if (enviar) enviarReporte();
}

// --------------------------------------------------------------------------
// Vehículo como contexto de la conversación.
// Igual que antes, la placa se escribe al inicio del mensaje (Geor la necesita
// en el texto); además se muestra arriba del campo para que se vea de qué se habla.
// --------------------------------------------------------------------------
export function usarPlaca(placa, vehiculo = null) {
    const inputTexto = document.getElementById('texto_reporte');
    if (!inputTexto || !placa) return;
    const v = vehiculo || ultimosVehiculos.find(x => x.vehiculo === placa);
    const actual = inputTexto.value.trim();
    if (!actual.toUpperCase().includes(String(placa).toUpperCase())) {
        inputTexto.value = placa + " " + actual;
    }
    const ctx = document.getElementById('contexto-placa');
    if (ctx) {
        const e = escaparHTML;
        const detalle = v ? [v.modelo, v.cliente ? `de ${v.cliente}` : ''].filter(Boolean).join(' ') : '';
        ctx.innerHTML = `<span class="placa chica">${e(placa)}</span><span>${detalle ? `Hablando de ${e(detalle)}` : 'Hablando de este vehículo'}</span>
            <button type="button" onclick="quitarContextoPlaca(true)">Quitar</button>`;
        ctx.dataset.placa = placa;
        ctx.hidden = false;
    }
    inputTexto.focus();
    inputTexto.setSelectionRange(inputTexto.value.length, inputTexto.value.length);
}

export function quitarContextoPlaca(borrarDelTexto = false) {
    const ctx = document.getElementById('contexto-placa');
    if (!ctx) return;
    const placa = ctx.dataset.placa;
    const input = document.getElementById('texto_reporte');
    if (borrarDelTexto && input && placa && input.value.startsWith(placa + " ")) {
        input.value = input.value.slice(placa.length + 1);
    }
    ctx.hidden = true;
    ctx.innerHTML = '';
    delete ctx.dataset.placa;
}

// Reemplaza al recuadro único de notificaciones: cada aviso es un mensaje de Geor
export function mostrarNotificacion(mensaje, tipo) {
    const esConsulta = tipo === 'info' && mensaje.includes("Respuesta del Gerente IA");
    if (esConsulta) {
        // Se quita la etiqueta interna; el resto llega en Markdown
        const texto = mensaje.replace(/<b>Respuesta del Gerente IA:<\/b><br>/, '');
        agregarMensajeGeor(texto, 'info', { markdown: true });
        return;
    }
    agregarMensajeGeor(mensaje, tipo);
}

// --------------------------------------------------------------------------
// Saludo del panel: momento del día, fecha y nombre del taller
// --------------------------------------------------------------------------
export function actualizarSaludo() {
    const ahora = new Date();
    const h = ahora.getHours();
    ponerTexto('saludo-hora', h < 12 ? 'Buenos días' : (h < 19 ? 'Buenas tardes' : 'Buenas noches'));
    const fecha = ahora.toLocaleDateString('es-EC', { weekday: 'long', day: 'numeric', month: 'long' });
    ponerTexto('saludo-fecha', `${fecha.charAt(0).toUpperCase()}${fecha.slice(1)}. Geor IA está listo para registrar lo que pase hoy.`);
}

// Último texto enviado por el usuario (para reintentar o completar datos)
export function recordarMensajeUsuario(texto) {
    ultimoMensajeUsuario = texto;
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
// Altura del campo de Geor en el celular: crece con el texto (CSS "field-sizing")
// y, donde el navegador no lo soporta, se ajusta aquí. Solo cambia el alto visual.
function iniciarAlturaCompositor() {
    if (window.CSS && CSS.supports && CSS.supports('field-sizing', 'content')) return;
    const campo = document.getElementById('texto_reporte');
    if (!campo) return;
    const movil = window.matchMedia('(max-width: 767px)');
    const ajustar = () => {
        if (!movil.matches) { campo.style.height = ''; return; }
        campo.style.height = 'auto';                        // se encoge antes de medir
        campo.style.height = Math.min(campo.scrollHeight + 2, 132) + 'px';
    };
    campo.addEventListener('input', ajustar);
    campo.addEventListener('focus', ajustar);
    movil.addEventListener?.('change', ajustar);
    // Al enviar, el texto se borra por código (sin evento "input"): cada mensaje nuevo
    // en la conversación es la señal para volver al alto de una línea
    const conv = conversacionGeor();
    if (conv) new MutationObserver(() => requestAnimationFrame(ajustar)).observe(conv, { childList: true });
}

export function iniciar() {
    iniciarAlturaCompositor();
    // Tecla "/" para ir al buscador de placa
    document.addEventListener('keydown', e => {
        const enCampo = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
        if (e.key === '/' && !enCampo && document.getElementById('app-container')?.style.display !== 'none') {
            e.preventDefault();
            const enVehiculos = document.getElementById('vista-vehiculos')?.style.display !== 'none';
            document.getElementById(enVehiculos ? 'buscar-vehiculo' : 'buscar-barra')?.focus();
        }
    });
}
