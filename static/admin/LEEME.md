# Lógica del panel de administración (static/admin)

Antes todo estaba en `admin_script.js` (1.502 líneas). Ahora:

| Archivo | Responsabilidad |
|---|---|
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

Mismas reglas que `static/js/`: scripts clásicos con ámbito global, cargados en
el orden de `admin.html`; al cargar solo se declaran funciones y eventos, y lo
que arranca la página va en `inicio.js`. Al cambiar un archivo, sube su `?v=`.
