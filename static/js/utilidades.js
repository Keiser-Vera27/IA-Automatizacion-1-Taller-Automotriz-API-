// ==============================================================================
// utilidades.js
// Funciones pequeñas que usan varios archivos de la app.
// ==============================================================================

// Valor que se guarda cuando el cliente no quiso dar su cédula (casilla del cierre
// de orden). Es el mismo SIN_CEDULA del backend (core/normalizacion.py).
export const SIN_CEDULA = '0000000000';

// Fecha local en formato AAAA-MM-DD (sin pasar por UTC)
export function isoLocal(d) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

// Quita de un HTML todo lo que pueda ejecutar código: etiquetas peligrosas,
// atributos on... (onclick, onerror...) y enlaces javascript:. Se usa para lo
// que escribe Geor IA, que puede incluir datos escritos por otras personas o
// texto generado por la IA. Conserva el formato (negritas, listas, tablas).
const ETIQUETAS_PROHIBIDAS = 'script,iframe,object,embed,style,link,meta,base,form,input,button,textarea,select,svg,math';

export function sanearHTML(html) {
    const plantilla = document.createElement('template');
    plantilla.innerHTML = String(html ?? '');
    plantilla.content.querySelectorAll(ETIQUETAS_PROHIBIDAS).forEach(el => el.remove());
    plantilla.content.querySelectorAll('*').forEach(el => {
        for (const atributo of [...el.attributes]) {
            const nombre = atributo.name.toLowerCase();
            const valor = atributo.value.replace(/[\s\u0000-\u001f]/g, '').toLowerCase();
            if (nombre.startsWith('on') || (['href', 'src', 'xlink:href', 'action', 'formaction'].includes(nombre)
                && (valor.startsWith('javascript:') || valor.startsWith('vbscript:') || valor.startsWith('data:text')))) {
                el.removeAttribute(atributo.name);
            }
        }
        if (el.tagName === 'A') { el.setAttribute('rel', 'noopener noreferrer'); el.setAttribute('target', '_blank'); }
    });
    return plantilla.innerHTML;
}
