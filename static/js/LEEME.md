# Lógica de la app principal (static/js)

Antes todo estaba en un solo `script.js` de 4.686 líneas. Ahora cada archivo
tiene una sola responsabilidad:

| Archivo | Responsabilidad |
|---|---|
| `tema-y-movimiento.js` | Modo claro/oscuro y utilidades de animación |
| `sesion-y-modulos.js` | Iniciar/cerrar sesión, datos del taller, módulos del plan, refresco al volver a la pestaña |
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

## Reglas

- Son scripts clásicos que comparten el ámbito global (los botones del HTML
  llaman a las funciones por su nombre, por ejemplo `onclick="toggleMenu()"`).
- Se cargan en el orden de `index.html`. Al cargar, un archivo solo declara
  funciones y variables y registra eventos: nunca llama en ese momento a una
  función de otro archivo. Lo que se ejecuta dentro de funciones o eventos
  corre después, cuando ya cargaron todos.
- Al cambiar un archivo, sube el número `?v=` de su etiqueta en `index.html`
  para que el navegador no use la versión en caché.
