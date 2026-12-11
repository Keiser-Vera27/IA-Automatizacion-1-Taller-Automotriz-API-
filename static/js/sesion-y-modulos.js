// ==============================================================================
// sesion-y-modulos.js
// Sesión (iniciar/cerrar), datos del taller, módulos del plan y refresco al volver a la pestaña.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { actualizarSaludo, iniciarConversacion, mostrarNotificacion, quitarContextoPlaca } from './chat-geor.js';
import { enviarReporte } from './cierre-ordenes.js';
import { cargarRankingAnual } from './comisiones.js';
import { revisarAvisosCotizacion } from './cotizaciones.js';
import { cargarCuadreCaja, detenerActualizacionCuadre, iniciarActualizacionCuadre, reiniciarHistorialCaja } from './cuadre-caja.js';
import { cargarVehiculosPendientes, filtroEstadoActual, ponerTexto, reiniciarPanelVehiculos } from './panel-vehiculos.js';
import { actualizarIconoTema } from './tema-y-movimiento.js';
import { reiniciarBusquedaVehiculos } from './vehiculos-clientes.js';

// ==========================================================================
// MÓDULOS DEL PLAN: la página oculta lo que el plan del taller no incluye.
// (El backend igual lo bloquea; esto es para no mostrar botones que no sirven.)
// Todo elemento con data-modulo="clave" se muestra solo si ese módulo está activo.
// ==========================================================================
let modulosTaller = null;      // null = aún no se sabe -> no se oculta nada
// Rol del usuario en su taller y su capacidad ('personal' | 'supervisor'; las
// cuentas 'jefe' tienen capacidad de supervisor). Solo decide qué botones se
// muestran: el backend y la base verifican la capacidad en cada acción.
let rolTaller = null;
let capacidadTaller = null;
export const rolUsuario = () => rolTaller;
export const esSupervisor = () => capacidadTaller === 'supervisor';
let promesaModulos = null;     // se resuelve cuando ya se conocen los módulos

export function moduloActivo(clave) {
    return !modulosTaller || modulosTaller.includes(clave);
}

export function aplicarModulos() {
    document.querySelectorAll('[data-modulo]').forEach(el =>
        el.classList.toggle('modulo-oculto', !moduloActivo(el.dataset.modulo)));
    // Botones de gestión que solo usa un supervisor (el backend igual lo exige)
    document.querySelectorAll('[data-solo-supervisor]').forEach(el =>
        el.classList.toggle('modulo-oculto', capacidadTaller !== null && !esSupervisor()));
    const texto = document.getElementById('texto_reporte');
    if (texto) {
        texto.placeholder = moduloActivo('consultas_ia')
            ? "Escribe un ingreso, un trabajo, un gasto o una pregunta…"
            : "Escribe un ingreso, un trabajo o un gasto…";
    }
    // Mientras no se conocen los módulos, lo marcado con data-modulo no se ve
    // (evita que aparezca y desaparezca un botón al cargar)
    document.body.classList.add('modulos-listos');
}

// Las funciones de un módulo esperan a saber si está activo antes de pedir datos
export async function esperarModulos() {
    try { await promesaModulos; } catch (e) { /* sin datos: se muestra todo */ }
}

// Bienvenida personalizada con el nombre del taller (definido por el admin)
function cargarBienvenidaTaller() {
    promesaModulos = cargarDatosTaller().finally(aplicarModulos);
    return promesaModulos;
}

async function cargarDatosTaller() {
    const token = localStorage.getItem("taller_token");
    const banner = document.getElementById('banner-bienvenida');
    if (!token || !banner) return;

    try {
        const res = await fetch('/mi-taller', {
            headers: { 'Authorization': `Bearer ${token}` }
        });
        
        // ¡NUEVA VALIDACIÓN! Si el servidor responde 401 (No autorizado/Caducado)
        if (res.status === 401) {
            cerrarSesion();
            mostrarNotificacion("Tu sesión ha caducado por seguridad. Por favor, inicia sesión nuevamente.", "warning");
            return;
        }

        if (!res.ok) return;

        const data = await res.json();
        
        // ¡NUEVA LÍNEA! Guardamos el nombre para usarlo en la factura
        localStorage.setItem("nombre_taller_actual", data.nombre_taller); 
        // Módulos que incluye el plan del taller
        modulosTaller = Array.isArray(data.modulos) ? data.modulos : null;
        rolTaller = data.rol || null;
        capacidadTaller = data.capacidad || 'personal';
        
        // Nombre del taller en la barra superior (como texto: nunca como HTML)
        banner.textContent = data.nombre_taller || '';
        banner.title = data.nombre_taller || '';
        ponerTexto('saludo-taller', data.nombre_taller || '');
        // Iniciales del taller para el distintivo de la barra ("Lubricadora El Pana" -> "LP")
        const iniciales = String(data.nombre_taller || '').split(/\s+/).filter(p => p.length > 2).slice(0, 2).map(p => p[0]).join('').toUpperCase();
        ponerTexto('inicial-taller', iniciales);
        iniciarConversacion();
    } catch (e) {
        console.error("No se pudo cargar el nombre del taller:", e);
    }
}

// Mostrar u ocultar la contraseña en el inicio de sesión
export function alternarVerClave(forzarOculta = false) {
    const input = document.getElementById('password_login');
    const boton = document.getElementById('ver-clave');
    if (!input || !boton) return;
    const mostrar = forzarOculta ? false : input.type === 'password';
    input.type = mostrar ? 'text' : 'password';
    boton.setAttribute('aria-pressed', String(mostrar));
    boton.setAttribute('aria-label', mostrar ? 'Ocultar contraseña' : 'Mostrar contraseña');
}

// Función de Login
export async function iniciarSesion() {
    const email = document.getElementById("email_login").value;
    const password = document.getElementById("password_login").value;
    const msgError = document.getElementById("login_error");
    msgError.style.display = "none";

    if (!email || !password) {
        msgError.innerText = "Por favor completa ambos campos.";
        msgError.style.display = "block";
        return;
    }

    // Mientras se envía: botón desactivado con "Ingresando..." (evita envíos dobles)
    const boton = document.querySelector('#login-container .btn-login');
    if (boton?.classList.contains('enviando')) return;
    const ponerEnviando = activo => {
        if (!boton) return;
        boton.classList.toggle('enviando', activo);
        boton.disabled = activo;
        boton.setAttribute('aria-busy', String(activo));
        boton.textContent = activo ? 'Ingresando...' : 'Ingresar';
    };
    ponerEnviando(true);

    try {
        const response = await fetch("/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email: email, password: password })
        });

        const data = await response.json();

        if (data.status === "success") {
            localStorage.setItem("taller_token", data.token);
            document.getElementById("login-container").style.display = "none";
            document.getElementById("app-container").style.display = "block";
            actualizarSaludo();
            cargarVehiculosPendientes();
            cargarBienvenidaTaller();
            iniciarActualizacionCuadre();   // cuadre de caja siempre visible y en vivo
            cargarRankingAnual();           // espera a saber si el plan lo incluye
        } else {
            msgError.innerText = data.mensaje;
            msgError.style.display = "block";
        }
    } catch (error) {
        msgError.innerText = "Error de conexión con el servidor.";
        msgError.style.display = "block";
    } finally {
        ponerEnviando(false);
    }
}

// Función Logout
export function cerrarSesion() {
    localStorage.removeItem("taller_token");
    // El próximo usuario puede ser de otro taller con otro plan
    modulosTaller = null;
    rolTaller = null;
    capacidadTaller = null;
    promesaModulos = null;
    document.body.classList.remove('modulos-listos');
    document.getElementById("app-container").style.display = "none";
    document.getElementById("login-container").style.display = "block";
    document.getElementById("password_login").value = "";
    alternarVerClave(true);   // la contraseña vuelve a quedar oculta

    // Conversación, vehículos y cifras del día no deben verse en la próxima sesión
    const conversacion = document.getElementById('conversacion-geor');
    if (conversacion) conversacion.innerHTML = "";
    quitarContextoPlaca();
    const panelPendientes = document.getElementById('panel-vehiculos-pendientes-container');
    if (panelPendientes) panelPendientes.innerHTML = "";
    reiniciarPanelVehiculos();
    reiniciarHistorialCaja();
    reiniciarBusquedaVehiculos();
    const fichaVeh = document.getElementById('ficha-vehiculo');
    if (fichaVeh) fichaVeh.innerHTML = '';
    try { sessionStorage.removeItem('historial_caja'); } catch (e) {}
    ['cifra-taller', 'cifra-entregados', 'cifra-cobrado'].forEach(id => ponerTexto(id, '–'));
    ['saludo-taller', 'inicial-taller', 'conteo-taller'].forEach(id => ponerTexto(id, ''));

    detenerActualizacionCuadre();   // no seguir consultando sin sesión
    const panelCaja = document.getElementById('panel-cuadre-caja');
    if (panelCaja) {
        panelCaja.innerHTML = "";
    }

    const banner = document.getElementById('banner-bienvenida');
    if (banner) {
        banner.innerHTML = "";
    }

    document.getElementById("texto_reporte").value = "";
}


// Eventos de este archivo: se registran cuando main.js llama a iniciar(),
// en el mismo orden que antes.
export function iniciar() {
    // Validar sesión activa al cargar
    window.onload = function() {
        actualizarIconoTema(document.documentElement.getAttribute("data-theme") || "dark");

        const token = localStorage.getItem("taller_token");
        if (token) {
            document.getElementById("login-container").style.display = "none";
            document.getElementById("app-container").style.display = "block";
        
            // Al ejecutarse estas funciones, si el token expiró, la app se cerrará sola
            actualizarSaludo();
            cargarVehiculosPendientes();
            cargarBienvenidaTaller();
            iniciarActualizacionCuadre();   // cuadre de caja siempre visible y en vivo
        
            // Carga segura del ranking para móviles
            setTimeout(() => {
                cargarRankingAnual();
            }, 300);
        }

        const emailInput = document.getElementById("email_login");
        const passwordInput = document.getElementById("password_login");

        emailInput.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                iniciarSesion();
            }
        });

        passwordInput.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                iniciarSesion();
            }
        });

        const textoReporte = document.getElementById("texto_reporte");
        textoReporte.addEventListener("keydown", function (e) {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                enviarReporte();
            }
        });
    };

    // Al volver a la pestaña (o salir de la caché del navegador) se refrescan los datos en vivo
    document.addEventListener("visibilitychange", function() {
        // Si el usuario vuelve a poner la pestaña en primer plano (estado visible)
        if (document.visibilityState === "visible") {
            const token = localStorage.getItem("taller_token");
        
            // Si hay una sesión activa, refrescamos los datos críticos automáticamente
            if (token) {
                console.log("Pestaña reactivada: actualizando datos en vivo...");
            
                // Avisos de cotizaciones respondidas mientras la pestaña estaba oculta
                if (typeof revisarAvisosCotizacion === "function") revisarAvisosCotizacion();

                // 1. Refrescar vehículos pendientes/terminados
                if (typeof cargarVehiculosPendientes === "function") {
                    cargarVehiculosPendientes(typeof filtroEstadoActual !== 'undefined' ? filtroEstadoActual : 'Pendiente');
                }
            
                // 2. Refrescar el ranking anual en vivo
                if (typeof cargarRankingAnual === "function") {
                    cargarRankingAnual();
                }

                // 3. Refrescar el cuadre de caja
                cargarCuadreCaja(true);
            }
        }
    });

    // Respaldo adicional para dispositivos móviles (iOS/Android) al salir de la caché de navegación
    window.addEventListener("pageshow", function(event) {
        if (event.persisted) {
            const token = localStorage.getItem("taller_token");
            if (token) {
                cargarVehiculosPendientes();
                if (typeof cargarRankingAnual === "function") cargarRankingAnual();
                cargarCuadreCaja(true);
            }
        }
    });
}
