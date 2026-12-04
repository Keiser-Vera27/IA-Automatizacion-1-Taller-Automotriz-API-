// =============================================================================
// Aceptación de Términos y condiciones y Política de privacidad
// -----------------------------------------------------------------------------
// Antes de cargar la app, se pregunta al backend si el usuario ya aceptó la
// versión vigente de ambos documentos. Si falta, se muestra una pantalla con
// DOS casillas separadas y sin marcar; el botón solo se activa con ambas.
// El backend registra quién, cuándo, qué versión, el texto exacto, IP y navegador.
// =============================================================================

import { escaparHTML as e } from './modal-aviso.js';

const encabezados = token => ({ 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` });

// Devuelve true si el usuario puede entrar (ya aceptó o acaba de aceptar)
// y false si eligió salir. Si el servidor no responde, deja pasar: el backend
// igual bloquea los datos hasta que acepte.
export async function asegurarAceptacionLegal(token) {
    let estado;
    try {
        const res = await fetch('/legal/estado', { headers: encabezados(token) });
        if (!res.ok) return true;
        estado = await res.json();
    } catch (err) {
        return true;
    }
    if (!estado?.pendientes?.length) return true;
    return mostrarPantalla(token, estado.documentos || []);
}

function mostrarPantalla(token, documentos) {
    return new Promise(resolver => {
        const nombres = { terminos: 'Términos y condiciones', privacidad: 'Política de privacidad' };
        const capa = document.createElement('div');
        capa.className = 'pantalla-legal';
        capa.setAttribute('role', 'dialog');
        capa.setAttribute('aria-modal', 'true');
        capa.setAttribute('aria-labelledby', 'titulo-legal');
        capa.innerHTML = `
            <form class="tarjeta-legal" novalidate>
                <img class="logo-legal oscuro" src="brand/horizontal-dark.svg" alt="Oficial de Registros">
                <img class="logo-legal claro" src="brand/horizontal.svg" alt="Oficial de Registros">
                <h2 id="titulo-legal">Antes de continuar</h2>
                <p class="bajada-legal">Lee y acepta estos documentos para usar Oficial de Registros.
                   Explican qué hacemos con tus datos y con los de los clientes de tu taller.</p>
                <div class="casillas-legal">
                    ${documentos.map(d => `
                        <label class="casilla-legal">
                            <input type="checkbox" name="${e(d.documento)}" data-version="${e(d.version)}">
                            <span>${e(d.texto)}
                                <a href="${e(d.enlace)}" target="_blank" rel="noopener">Leer ${e(nombres[d.documento] || d.documento)}</a>
                            </span>
                        </label>`).join('')}
                </div>
                <p class="otros-legal">También puedes revisar la
                    <a href="legal/cookies.html" target="_blank" rel="noopener">Política de cookies</a> y la
                    <a href="legal/reembolsos.html" target="_blank" rel="noopener">Política de reembolso</a>.</p>
                <p class="error-legal" role="alert" hidden></p>
                <div class="acciones-legal">
                    <button type="button" class="btn-secundario salir-legal">Salir</button>
                    <button type="submit" class="btn-primario aceptar-legal" disabled>Aceptar y continuar</button>
                </div>
            </form>`;
        document.body.appendChild(capa);
        document.body.classList.add('con-pantalla-legal');

        const form = capa.querySelector('form');
        const casillas = [...form.querySelectorAll('input[type="checkbox"]')];
        const boton = form.querySelector('.aceptar-legal');
        const error = form.querySelector('.error-legal');
        casillas.forEach(c => c.addEventListener('change', () => {
            boton.disabled = !casillas.every(x => x.checked);
        }));
        casillas[0]?.focus();

        const cerrar = valor => {
            capa.remove();
            document.body.classList.remove('con-pantalla-legal');
            resolver(valor);
        };
        form.querySelector('.salir-legal').addEventListener('click', () => cerrar(false));

        form.addEventListener('submit', async ev => {
            ev.preventDefault();
            if (!casillas.every(x => x.checked)) return;
            boton.disabled = true;
            boton.textContent = 'Guardando...';
            error.hidden = true;
            const aceptados = Object.fromEntries(casillas.map(c => [c.name, c.dataset.version]));
            try {
                const res = await fetch('/legal/aceptar', {
                    method: 'POST', headers: encabezados(token), body: JSON.stringify({ aceptados })
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) throw new Error(data.detail || 'No se pudo guardar tu aceptación.');
                cerrar(true);
            } catch (err) {
                error.textContent = err.message || 'Error de conexión. Intenta de nuevo.';
                error.hidden = false;
                boton.disabled = false;
                boton.textContent = 'Aceptar y continuar';
            }
        });
    });
}
