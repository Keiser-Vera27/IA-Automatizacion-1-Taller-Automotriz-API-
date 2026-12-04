# Lógica del panel de administración (static/admin)

Antes todo estaba en `admin_script.js` (1.502 líneas). Ahora:

| Archivo | Responsabilidad |
|---|---|
| `main.js` | Punto de entrada: expone al HTML sus botones y arranca los eventos |
| `modal.js` | Modal único: avisos, confirmaciones y formularios |
| `tema.js` | Tema claro/oscuro |
| `navegacion.js` | Navegación entre secciones y menú |
| `sesion.js` | Inicio y cierre de sesión del superadministrador |
| `resumen.js` | Ingresos por mes y plan, próximos cobros, salud de talleres, alertas |
| `pagos.js` | Registrar pagos de la suscripción |
| `talleres.js` | Lista, alta, edición y ficha 360 de talleres |
| `monitor-ia.js` | Cola de Geor IA: filtros y reprocesar |
| `planes-datos.js` | Datos compartidos de planes y módulos |
| `modulos-taller.js` | Ventana de módulos de un taller |
| `planes.js` | Sección de planes: precios y módulos |
| `inicio.js` | Arranque: entra solo si hay sesión guardada (se carga al final) |

## Reglas (módulos de JavaScript)

- Cada archivo es un **módulo ES**: importa lo que usa y exporta solo lo que
  otros necesitan.
- `main.js` es el único punto de entrada (`<script type="module">` en `admin.html`):
  expone en `window` solo las funciones que llaman los botones del HTML y llama
  a `iniciar()` de los módulos con eventos (`inicio.js` arranca el panel al final).
- Un módulo nunca cambia una variable de otro: usa una función del dueño
  (`fijarUltimoResumen()`, `fijarPlanesCache()`, `tomarFichaPendiente()`...).
- Al cambiar un archivo, sube el número `?v=` de `main.js` en `admin.html`.
