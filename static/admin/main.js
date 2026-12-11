// ==============================================================================
// main.js
// Punto de entrada. Expone en window SOLO las funciones que el HTML llama
// desde sus botones (onclick, oninput...) y registra los eventos de cada
// módulo en el mismo orden de siempre. Todo lo demás queda privado en su módulo.
// ==============================================================================

import { mostrarAviso, iniciar as iniciar_modal } from './modal.js';
import { alternarTema } from './tema.js';
import { cambiarSeccion, toggleMenu } from './navegacion.js';
import { alternarVerClave, cerrarSesionAdmin, loginAdmin } from './sesion.js';
import { abrirMenuTaller, cerrarMenuTaller, elegirPeriodoIngresos, irARegistrarTaller, iniciar as iniciar_resumen } from './resumen.js';
import { actualizarFormularioPago, modalRegistrarPago } from './pagos.js';
import { abrirFicha360, abrirMonitorIA, cerrarVista360, filtrarTalleres, modalAgregarUsuario, modalNuevoTaller, pintarListaTalleres, reactivar, suspender } from './talleres.js';
import { cargarColaIA, filtrarCola, reprocesarMensaje } from './monitor-ia.js';
import { ejecutarEliminacionAlerta, modalAlertasPlataforma, modalCambiarRol, modalPoliticaAlertas, modalUsuariosTaller } from './usuarios-alertas.js';
import { esc } from './planes-datos.js';
import { ajustarFilaModulo, modalModulos, refrescarEtiquetasPlan } from './modulos-taller.js';
import { ajustarDependencias, cambioEnPlan, descartarPlan, guardarPlan } from './planes.js';
import { iniciar as iniciar_inicio } from './inicio.js';

// Funciones que usan los atributos onclick/oninput/onchange del HTML
Object.assign(window, {
    mostrarAviso,
    alternarTema,
    cambiarSeccion, toggleMenu,
    alternarVerClave, cerrarSesionAdmin, loginAdmin,
    abrirMenuTaller, cerrarMenuTaller, elegirPeriodoIngresos, irARegistrarTaller,
    actualizarFormularioPago, modalRegistrarPago,
    abrirFicha360, abrirMonitorIA, cerrarVista360, filtrarTalleres, modalAgregarUsuario, modalNuevoTaller, pintarListaTalleres, reactivar, suspender,
    cargarColaIA, filtrarCola, reprocesarMensaje,
    ejecutarEliminacionAlerta, modalAlertasPlataforma, modalCambiarRol, modalPoliticaAlertas, modalUsuariosTaller,
    esc,
    ajustarFilaModulo, modalModulos, refrescarEtiquetasPlan,
    ajustarDependencias, cambioEnPlan, descartarPlan, guardarPlan,
});

// Eventos de cada módulo, en el orden original
iniciar_modal();
iniciar_resumen();
iniciar_inicio();
