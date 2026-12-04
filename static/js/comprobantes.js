// ==============================================================================
// comprobantes.js
// Plantilla de la orden de trabajo y generación de imágenes/comprobantes PNG.
// Módulo de la app principal (index.html): importa lo que usa de otros
// archivos y exporta solo lo que otros necesitan.
// ==============================================================================

import { escaparHTML } from './modal-aviso.js';
import { SIN_CEDULA } from './utilidades.js';

/// ==============================================================================
// FUNCIÓN MAESTRA PARA LLENAR LA PLANTILLA (Evita código duplicado)
// ==============================================================================
function llenarPlantillaOrden(datos) {
    // 1. Taller y Número de Orden
    const nombreTaller = localStorage.getItem("nombre_taller_actual") || "Orden de Servicio";
    const elTitulo = document.getElementById('orden-nombre-taller');
    if (elTitulo) elTitulo.innerText = nombreTaller;
    document.getElementById('orden-id').innerText = datos.id || '---';

    // 2. Vehículo y Cliente
    document.getElementById('orden-placa').innerText = datos.vehiculo || '---';
    const modelo = datos.modelo || 'S/M';
    const color = datos.color || 'S/C';
    const anio = datos.anio || 'S/A';
    const cilindraje = datos.cilindraje ? datos.cilindraje + 'L' : 'S/C';
    document.getElementById('orden-detalles-vehiculo').innerText = `${modelo} | ${color} | ${anio} | ${cilindraje}`;
    
    document.getElementById('orden-cliente').innerText = datos.cliente || '---';
    
    // CORRECCIÓN CÉDULA: Conversión segura a String para evitar errores con trim()
    const rawCedula = datos.cedula || datos.cedula_cliente || datos.identificacion || '';
    const cedulaLimpia = String(rawCedula).trim();
    document.getElementById('orden-cedula').innerText = cedulaLimpia === SIN_CEDULA ? 'No proporcionada'
        : (cedulaLimpia !== '' && cedulaLimpia !== 'null' && cedulaLimpia !== 'undefined') ? cedulaLimpia : 'No registrada';
    
    document.getElementById('orden-telefono').innerText = datos.telefono || 'No registrado';
    const elKm = document.getElementById('orden-kilometraje');
    if (elKm) elKm.innerText = datos.kilometraje ? `${Number(datos.kilometraje).toLocaleString('es-EC')} km` : 'No registrado';

    // 3. Fechas y Equipo
    let fechaLimpia = datos.fecha_hora ? new Date(datos.fecha_hora).toLocaleDateString() : '---';
    document.getElementById('orden-fecha').innerText = fechaLimpia;
    document.getElementById('orden-tecnico').innerText = datos.oficial || 'No asignado';

    // 4. Trabajo Realizado
    document.getElementById('orden-motivo').innerText = datos.motivo || 'No especificado';
    // Trabajos realizados: lista con precio si la orden la tiene; si no, el texto
    const elTrabajo = document.getElementById('orden-trabajo');
    const trabajosPNG = Array.isArray(datos.trabajos) ? datos.trabajos.filter(t => t && t.descripcion) : [];
    if (trabajosPNG.length) {
        elTrabajo.innerHTML = trabajosPNG.map(t => `<div style="display:flex; justify-content:space-between; gap:12px;">
            <span>• ${escaparHTML(t.descripcion)}</span><span>${Number(t.precio) > 0 ? '$' + Number(t.precio).toFixed(2) : ''}</span></div>`).join('');
    } else {
        elTrabajo.innerText = datos.trabajo_realizado || 'No especificado';
    }

    // 5. Tabla de Repuestos
    const tbody = document.getElementById('orden-repuestos-body');
    tbody.innerHTML = '';
    let totalRepuestos = 0;

    if (datos.reparacion_detalles && datos.reparacion_detalles.length > 0) {
        datos.reparacion_detalles.forEach(detalle => {
            const subtotal = detalle.cantidad * (detalle.precio_unitario || 0);
            totalRepuestos += subtotal;
            
            tbody.innerHTML += `
                <tr>
                    <td style="border: 1px solid #ddd; padding: 8px;">${detalle.inventario?.codigo || 'N/A'}</td>
                    <td style="border: 1px solid #ddd; padding: 8px;">${detalle.inventario?.nombre || 'Genérico'}</td>
                    <td style="border: 1px solid #ddd; padding: 8px; text-align: center;">${detalle.cantidad}</td>
                    <td style="border: 1px solid #ddd; padding: 8px; text-align: right;">${detalle.incluido ? 'Incluido' : '$' + (detalle.precio_unitario || 0).toFixed(2)}</td>
                    <td style="border: 1px solid #ddd; padding: 8px; text-align: right;">${detalle.incluido ? '—' : '$' + subtotal.toFixed(2)}</td>
                </tr>
            `;
        });
    } else {
        tbody.innerHTML = `<tr><td colspan="5" style="border: 1px solid #ddd; padding: 8px; text-align: center;">No se registraron repuestos (Solo mano de obra)</td></tr>`;
    }

    // 6. Lógica de Cobros y Total
    const estado = datos.estado || 'Pendiente';
    document.getElementById('orden-estado-texto').innerText = estado;
    
    const etiquetaTotal = document.getElementById('orden-etiqueta-total');
    if (etiquetaTotal) {
        etiquetaTotal.innerText = estado === 'Terminado' ? 'Valor Cancelado:' : 'Valor a Pagar:';
    }

    // El "cobro" registrado YA incluye los repuestos (así se calcula el cuadre y
    // la comisión: mano de obra = cobro - repuestos). Antes aquí se sumaban los
    // repuestos otra vez y el total salía inflado.
    const cobro = parseFloat(datos.cobro || 0);
    const totalFinal = cobro > 0 ? cobro : totalRepuestos;
    document.getElementById('orden-total').innerText = totalFinal.toFixed(2);

    // Subtotal y descuento: si el detalle suma más de lo cobrado (precio rebajado
    // al cliente), el documento lo explica en vez de mostrar cifras que no cuadran
    const sumaTrabajos = trabajosPNG.reduce((s, t) => s + (Number(t.precio) || 0), 0);
    const sumaRepuestos = (datos.reparacion_detalles || []).filter(d => !d.incluido)
        .reduce((s, d) => s + (Number(d.cantidad) || 0) * (Number(d.precio_unitario) || 0), 0);
    const subtotal = Math.round((sumaTrabajos + sumaRepuestos) * 100) / 100;
    const elDescuento = document.getElementById('orden-descuento');
    if (elDescuento) {
        const descuento = Math.round((subtotal - totalFinal) * 100) / 100;
        const mostrar = cobro > 0 && descuento > 0.009;
        elDescuento.hidden = !mostrar;
        elDescuento.innerHTML = mostrar
            ? `Subtotal: $${subtotal.toFixed(2)}<br>Descuento: -$${descuento.toFixed(2)}` : '';
    }

    // Garantía entregada con este trabajo
    const cajaGarantia = document.getElementById('orden-garantia');
    if (cajaGarantia) {
        if (estado === 'Terminado' && datos.garantia_vence) {
            const vence = new Date(datos.garantia_vence + 'T12:00:00').toLocaleDateString('es-EC');
            const km = datos.garantia_km ? ` o ${Number(datos.garantia_km).toLocaleString('es-EC')} km` : '';
            const kmLimite = datos.garantia_km_limite ? ` o hasta los ${Number(datos.garantia_km_limite).toLocaleString('es-EC')} km` : '';
            cajaGarantia.innerHTML = `<strong>Garantía: ${datos.garantia_dias} días${km}</strong> — válida hasta el ${vence}${kmLimite}, lo que ocurra primero.
                <br><span style="font-size: 11px;">Cubre el trabajo realizado en esta orden. No cubre mal uso, golpes ni manipulación por terceros. Presente esta orden para hacerla válida.</span>`;
            cajaGarantia.style.display = 'block';
        } else if (estado === 'Terminado' && datos.garantia_dias === 0) {
            cajaGarantia.innerHTML = '<strong>Este trabajo no incluye garantía.</strong>';
            cajaGarantia.style.display = 'block';
        } else {
            cajaGarantia.style.display = 'none';
            cajaGarantia.innerHTML = '';
        }
    }

    // 7. CORRECCIÓN BANCO Y MÉTODO DE PAGO
    const metodo = String(datos.metodo_pago || '').trim();
    const banco = String(datos.banco || '').trim();
    let textoMetodoPago = "Pendiente de pago";

    if (metodo !== '' && metodo !== 'null') {
        textoMetodoPago = metodo;
        if (banco !== '' && banco !== 'null' && !metodo.toLowerCase().includes(banco.toLowerCase())) {
            textoMetodoPago += ` (${banco})`;
        }
    } else if (banco !== '' && banco !== 'null') {
        textoMetodoPago = `Transferencia (${banco})`;
    } else if (estado === 'Terminado') {
        textoMetodoPago = "Efectivo";
    }

    document.getElementById('orden-metodo-pago').innerText = textoMetodoPago;
}

// ==========================================================================
// GENERADOR DE IMÁGENES (Chat IA)
// ==========================================================================
export async function generarImagenFactura(orden) {
    llenarPlantillaOrden(orden); // <-- Llama a la función maestra

    const plantilla = document.getElementById('plantilla-orden');
    plantilla.style.display = 'block'; 
    plantilla.style.position = 'absolute';
    plantilla.style.top = '-9999px';
    plantilla.style.left = '-9999px';

    try {
        const canvas = await html2canvas(plantilla, { scale: 2, backgroundColor: "#ffffff" });
        const imgData = canvas.toDataURL('image/png');
        
        const enlaceDescarga = document.createElement('a');
        enlaceDescarga.href = imgData;
        enlaceDescarga.download = `Orden_Trabajo_${orden.vehiculo}.png`;
        enlaceDescarga.click();
        
    } catch (error) {
        console.error("Error al generar la imagen:", error);
        alert("Hubo un error al crear la imagen");
    } finally {
        plantilla.style.display = 'none';
    }
}

// ==============================================================================
// GENERADOR DE COMPROBANTES PNG (Botón en la Tarjeta)
// ==============================================================================
export async function generarComprobantePNG(vehiculoJson) {
    try {
        const reparacion = typeof vehiculoJson === 'string' ? JSON.parse(vehiculoJson) : vehiculoJson;
        
        llenarPlantillaOrden(reparacion); // <-- Llama a la misma función maestra

        const plantilla = document.getElementById('plantilla-orden');
        plantilla.style.display = 'block';
        plantilla.style.position = 'absolute';
        plantilla.style.top = '-9999px'; 
        plantilla.style.left = '-9999px';

        const canvas = await html2canvas(plantilla, { scale: 2, backgroundColor: "#ffffff" });
        const imgData = canvas.toDataURL('image/png');

        const enlace = document.createElement('a');
        enlace.href = imgData;
        enlace.download = `Orden_Trabajo_${reparacion.vehiculo}.png`;
        document.body.appendChild(enlace);
        enlace.click();
        document.body.removeChild(enlace);

    } catch (error) {
        console.error("Error generando la orden:", error);
        alert("Hubo un error al generar la imagen del comprobante.");
    } finally {
        document.getElementById('plantilla-orden').style.display = 'none';
    }
}
