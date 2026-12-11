// ==============================================================================
// main.js
// Punto de entrada. Expone en window SOLO las funciones que el HTML llama
// desde sus botones (onclick, oninput...) y registra los eventos de cada
// módulo en el mismo orden de siempre. Todo lo demás queda privado en su módulo.
// ==============================================================================

import { alternarTema } from './tema-y-movimiento.js';
import { abrirAgregarDato, abrirBuscarTitular, abrirCorreccionIncidente, abrirDetalleAlerta, abrirEstadoAlerta, abrirListaAlertas, abrirMovimientoDeuda, abrirNivelAlerta, abrirNuevaAlerta, abrirNuevaSolicitud, abrirNuevoIncidente, abrirResolverSolicitud, abrirRetiroDato, abrirRevisionAlerta, abrirSolicitudesTitular, abrirTelefonoCompartido, decidirIdentidadFicha, generarReporteAcceso } from './alertas-clientes.js';
import { alternarVerClave, cerrarSesion, iniciarSesion, iniciar as iniciar_sesion_y_modulos } from './sesion-y-modulos.js';
import { abrirReabrirOrden, abrirSelectorInventario, cancelarConfirmacionCierre, descargarInventario, descargarPlantillaInventario, enviarReporte } from './cierre-ordenes.js';
import { cerrarModal, iniciar as iniciar_modal_aviso } from './modal-aviso.js';
import { alternarCampoBanco } from './datos-faltantes.js';
import { abrirCerrarOrden, ajustarDetalleCierre } from './cierre-sin-cobro.js';
import { ajustarProveedorGarantia, cargarReporteGarantias, elegirPeriodoGarantias, irAReclamosProveedor, resolverReclamoProveedor, subirInventarioExcel } from './garantias.js';
import { descargarCuadreCaja, mostrarPestanaCuadre } from './cuadre-caja.js';
import { cargarVehiculosPendientes, destacarVehiculo, imagenVehiculoFallo, mencionarVehiculo } from './panel-vehiculos.js';
import { nuevaConversacion, quitarContextoPlaca, usarSugerencia, verPlacaEnTaller, iniciar as iniciar_chat_geor } from './chat-geor.js';
import { generarComprobantePNG } from './comprobantes.js';
import { cargarLiquidacionFechas, cargarRankingAnual } from './comisiones.js';
import { cambiarVista, toggleMenu, iniciar as iniciar_navegacion } from './navegacion.js';
import { alternarTablaTendencia, cargarDatosDashboard, mostrarAyudaKpi, seleccionarRangoDashboard } from './dashboard.js';
import { abrirFichaVehiculo, buscarDesdeBarra, buscarVehiculosDiferido, descargarOrdenFicha, filtrarVehiculos, mostrarBusquedaVehiculos, nuevaOrdenVehiculo, registrarVehiculoDesdeVista, verHistorialVehiculo } from './vehiculos-clientes.js';
import { descargarCierreDelDia, descargarOrdenDelDia } from './ordenes-del-dia.js';
import { abrirCotizador, agregarLineaCotizacion, anularCotizacion, cambiarNumeroCot, copiarTexto, elegirRepuestoCot, elegirServicioCot, lineasCotizacion, quitarLineaCotizacion, reenviarCotizacion, verCotizacionesOrden } from './cotizaciones.js';
import { abrirMaterialesServicio, cambiarMaterialesIncluidos, cerrarHojaServicio, editarGarantiaServicio, editarGarantiaTaller, eliminarServicio, enfocarNuevoServicio, guardarServicio, pintarServicios, quitarMaterialServicio, iniciar as iniciar_catalogo_servicios } from './catalogo-servicios.js';

// Funciones que usan los atributos onclick/oninput/onchange del HTML
Object.assign(window, {
    alternarTema,
    abrirAgregarDato, abrirBuscarTitular, abrirCorreccionIncidente, abrirDetalleAlerta, abrirEstadoAlerta, abrirListaAlertas, abrirMovimientoDeuda, abrirNivelAlerta, abrirNuevaAlerta, abrirNuevaSolicitud, abrirNuevoIncidente, abrirResolverSolicitud, abrirRetiroDato, abrirRevisionAlerta, abrirSolicitudesTitular, abrirTelefonoCompartido, decidirIdentidadFicha, generarReporteAcceso,
    alternarVerClave, cerrarSesion, iniciarSesion,
    abrirReabrirOrden, abrirSelectorInventario, cancelarConfirmacionCierre, descargarInventario, descargarPlantillaInventario, enviarReporte,
    cerrarModal,
    alternarCampoBanco,
    abrirCerrarOrden, ajustarDetalleCierre,
    ajustarProveedorGarantia, cargarReporteGarantias, elegirPeriodoGarantias, irAReclamosProveedor, resolverReclamoProveedor, subirInventarioExcel,
    descargarCuadreCaja, mostrarPestanaCuadre,
    cargarVehiculosPendientes, destacarVehiculo, imagenVehiculoFallo, mencionarVehiculo,
    nuevaConversacion, quitarContextoPlaca, usarSugerencia, verPlacaEnTaller,
    generarComprobantePNG,
    cargarLiquidacionFechas, cargarRankingAnual,
    cambiarVista, toggleMenu,
    alternarTablaTendencia, cargarDatosDashboard, mostrarAyudaKpi, seleccionarRangoDashboard,
    abrirFichaVehiculo, buscarDesdeBarra, buscarVehiculosDiferido, descargarOrdenFicha, filtrarVehiculos, mostrarBusquedaVehiculos, nuevaOrdenVehiculo, registrarVehiculoDesdeVista, verHistorialVehiculo,
    descargarCierreDelDia, descargarOrdenDelDia,
    abrirCotizador, agregarLineaCotizacion, anularCotizacion, cambiarNumeroCot, copiarTexto, elegirRepuestoCot, elegirServicioCot, lineasCotizacion, quitarLineaCotizacion, reenviarCotizacion, verCotizacionesOrden,
    abrirMaterialesServicio, cambiarMaterialesIncluidos, cerrarHojaServicio, editarGarantiaServicio, editarGarantiaTaller, eliminarServicio, enfocarNuevoServicio, guardarServicio, pintarServicios, quitarMaterialServicio,
});

// Eventos de cada módulo, en el orden original
iniciar_sesion_y_modulos();
iniciar_modal_aviso();
iniciar_chat_geor();
iniciar_navegacion();
iniciar_catalogo_servicios();
