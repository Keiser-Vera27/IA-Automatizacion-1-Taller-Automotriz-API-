# Lógica de la app principal (static/js)

Antes todo estaba en un solo `script.js` de 4.686 líneas, con 185 funciones
globales. Ahora cada archivo es un módulo con una sola responsabilidad:

| Archivo | Responsabilidad |
|---|---|
| `main.js` | Punto de entrada: expone al HTML sus botones y arranca los eventos |
| `utilidades.js` | Funciones pequeñas compartidas (fechas, valor SIN_CEDULA) |
| `tema-y-movimiento.js` | Modo claro/oscuro y utilidades de animación |
| `sesion-y-modulos.js` | Iniciar/cerrar sesión, datos del taller, módulos del plan, refresco al volver a la pestaña |
| `legal.js` | Pantalla de aceptación de Términos y Privacidad (dos casillas) antes de entrar a la app |
| `cierre-ordenes.js` | Resumen de trabajos, confirmar cierre y reabrir órdenes |
| `modal-aviso.js` | Ventana de aviso reutilizable (`mostrarModal`) |
| `datos-faltantes.js` | Ventana para completar los datos que faltan en una orden |
| `cierre-sin-cobro.js` | Cerrar una orden sin cobro |
| `garantias.js` | Avisos de garantía, vista de garantías y reclamos al proveedor |
| `cuadre-caja.js` | Cuadre de caja del día y tendencia de 7 días |
| `panel-vehiculos.js` | Tarjetas de vehículos en el taller e imágenes de los modelos |
| `chat-geor.js` | Conversación con Geor IA |
| `comprobantes.js` | Plantilla de la orden de trabajo y comprobantes PNG |
| `comisiones.js` | Liquidación de técnicos y ranking anual |
| `navegacion.js` | Navegación entre vistas y menú |
| `dashboard.js` | Dashboard analítico |
| `vehiculos-clientes.js` | Búsqueda y ficha de vehículos |
| `ordenes-del-dia.js` | Órdenes cerradas de un día pasado |
| `cotizaciones.js` | Cotizaciones y avisos de respuesta del cliente |
| `catalogo-servicios.js` | Catálogo de servicios, kits de materiales y garantías del taller |

## Reglas (módulos de JavaScript)

- Cada archivo es un **módulo ES**: importa explícitamente lo que usa de otros
  archivos y exporta solo lo que otros necesitan. Nada es global por accidente.
- `main.js` es el único punto de entrada (`<script type="module">` en `index.html`):
  - expone en `window` **solo** las funciones que el HTML llama desde sus
    atributos (`onclick`, `oninput`, `onchange`...);
  - llama a `iniciar()` de los módulos que registran eventos, en un orden fijo.
- Un módulo nunca cambia una variable de otro módulo: le pide el cambio con una
  función del dueño (por ejemplo `reiniciarPanelVehiculos()` o `fijarUltimoResumen()`).
- Al cargar, un módulo solo declara funciones y valores; lo que se ejecuta
  (eventos, arranque) va dentro de `iniciar()`.
- Al cambiar un archivo, sube el número `?v=` de `main.js` en `index.html`.
