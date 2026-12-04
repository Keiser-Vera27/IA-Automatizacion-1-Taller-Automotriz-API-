from plantilla import *

# ---------------------------------------------------------------- COOKIES
resumen = '''<p><strong>En pocas palabras:</strong> Oficial de Registros <strong>no usa cookies</strong>. Solo guarda en tu navegador lo indispensable para mantener tu sesión abierta y recordar el tema claro u oscuro. No hay analítica, publicidad ni servicios de terceros. Por eso no te mostramos un aviso de "aceptar cookies": no hay nada opcional que aceptar.</p>'''
s = []
s.append(('que-son', 'Qué son las cookies y tecnologías parecidas', '''
<p>Las cookies son pequeños archivos que un sitio guarda en tu navegador. Hay tecnologías parecidas, como el almacenamiento local (<code>localStorage</code>) y el de sesión (<code>sessionStorage</code>), que también guardan información en tu equipo. Esta política cubre todas.</p>'''))
s.append(('que-usamos', 'Qué guardamos en tu navegador', '''
<p>Todo lo que guardamos es <strong>propio</strong> (nadie más lo lee) y <strong>necesario</strong> para que el servicio funcione o para recordar una preferencia que tú eliges:</p>
<div class="tabla"><table>
<tr><th>Nombre</th><th>Tipo</th><th>Para qué</th><th>Duración</th></tr>
<tr><td><code>taller_token</code></td><td>Almacenamiento local, necesario</td><td>Mantener abierta tu sesión en la app del taller</td><td>Hasta que cierres sesión o la sesión caduque</td></tr>
<tr><td><code>nombre_taller_actual</code></td><td>Almacenamiento local, necesario</td><td>Mostrar el nombre del taller en los comprobantes que descargas</td><td>Hasta que cierres sesión o borres los datos del navegador</td></tr>
<tr><td><code>as_tema</code></td><td>Almacenamiento local, preferencia</td><td>Recordar si elegiste el modo claro u oscuro</td><td>Hasta que borres los datos del navegador</td></tr>
<tr><td><code>historial_caja</code></td><td>Almacenamiento de sesión, necesario</td><td>Recordar la vista del cuadre de caja mientras la pestaña está abierta</td><td>Se borra al cerrar la pestaña</td></tr>
<tr><td><code>admin_token</code>, <code>admin_email</code>, <code>adm_seccion</code></td><td>Local y de sesión, necesarios</td><td>Solo en el panel del administrador del servicio</td><td>Hasta cerrar sesión o la pestaña</td></tr>
</table></div>
<p>La página de presentación y la página pública de cotizaciones no guardan nada en tu navegador.</p>'''))
s.append(('terceros', 'Sin terceros', '''
<p>No usamos Google Analytics, píxeles de redes sociales, publicidad, mapas, videos incrustados ni otros servicios que pongan cookies o rastreen tu navegación. Las fuentes tipográficas y las librerías se sirven desde nuestro propio servidor, así que tu navegador no se conecta a terceros al usar el servicio.</p>
<p>El botón para pedir una demostración abre WhatsApp, que es un servicio de Meta con sus propias políticas. Solo se activa si lo pulsas.</p>'''))
s.append(('consentimiento', '¿Necesitamos tu consentimiento?', '''
<p>No para lo que usamos hoy. Lo que guardamos es indispensable para darte el servicio que pediste (mantener tu sesión) o es una preferencia que tú activas (el tema), y no se usa para identificarte ante terceros ni para seguir tu navegación. Por eso no se aplica un aviso de consentimiento de cookies.</p>
<p>Si algún día agregamos analítica o cualquier tecnología no necesaria, te pediremos permiso <strong>antes</strong> de activarla, con un aviso que permita aceptar o rechazar con la misma facilidad, y actualizaremos esta política.</p>'''))
s.append(('control', 'Cómo borrar estos datos', '''
<p>Al cerrar sesión se borra la sesión guardada. También puedes borrar todo desde la configuración de tu navegador ("Borrar datos de navegación" o "Datos de sitios web"). Si lo haces, tendrás que iniciar sesión de nuevo y el tema volverá al predeterminado.</p>'''))
s.append(('mas', 'Más información', '''
<p>Para saber cómo tratamos tus datos personales, lee la <a href="privacidad.html">Política de privacidad</a>.</p>'''))
pagina('cookies', 'Política de cookies', resumen, s)

# ---------------------------------------------------------------- REEMBOLSOS
resumen = '''<p><strong>En pocas palabras:</strong> si no estás conforme, puedes pedir la <strong>devolución completa</strong> de lo que pagaste dentro de los <strong>15 días</strong> siguientes al pago. Después de ese plazo puedes cancelar cuando quieras, sin multas, y usas el sistema hasta el final del período pagado.</p>'''
s = []
s.append(('devolucion', 'Devolución completa en los primeros 15 días', f'''
<ul>
<li>Puedes pedir la devolución del <strong>100 % del valor pagado</strong> dentro de los <strong>15 días</strong> siguientes a cualquier pago (el primero o una renovación), sin dar explicaciones.</li>
<li>Aplica a planes mensuales, trimestrales y anuales.</li>
<li>Al pedir la devolución, el servicio de ese período termina de inmediato y el acceso se cierra. Tus datos se manejan como indica la sección 9 de los <a href="terminos.html#encargo">Términos y condiciones</a> (puedes pedir su exportación).</li>
<li>Esta política respeta el derecho de devolución del artículo 45 de la Ley Orgánica de Defensa del Consumidor.</li>
</ul>'''))
s.append(('despues', 'Después de los 15 días', '''
<ul>
<li>Puedes cancelar en cualquier momento, sin multas ni cargos por terminación.</li>
<li>No se devuelve el valor del período en curso: conservas el acceso hasta que termine y no se renueva.</li>
<li><strong>Excepciones con devolución proporcional:</strong> si nosotros terminamos el servicio sin culpa tuya, si cambiamos estos términos o un proveedor y no lo aceptas, o si una falla nuestra deja el servicio sin funcionar más de 24 horas seguidas, te devolvemos la parte no usada (o los días afectados, a tu elección).</li>
</ul>'''))
s.append(('como', 'Cómo pedir la devolución', f'''
<ol>
<li>Escríbenos por el mismo medio por el que contrataste: {CORREO} o WhatsApp {WHATSAPP}.</li>
<li>Indica el nombre del taller, la fecha del pago y la cuenta bancaria donde quieres recibir el dinero.</li>
<li>Confirmamos la solicitud en un máximo de 3 días laborables.</li>
</ol>'''))
s.append(('pago', 'Cómo y cuándo te devolvemos el dinero', '''
<ul>
<li>Devolvemos el dinero por transferencia bancaria (o por el mismo medio en que pagaste), en un máximo de <strong>15 días</strong> desde tu solicitud.</li>
<li>Devolvemos <strong>dinero</strong>: no te obligaremos a aceptar notas de crédito, días extra ni otros servicios a cambio.</li>
<li>Si ya emitimos factura, emitiremos la nota de crédito tributaria que corresponda para anularla; esto es un trámite contable y no reemplaza la devolución del dinero.</li>
</ul>'''))
s.append(('renovacion', 'Aviso antes de cada renovación', '''
<p>Te avisamos al menos <strong>15 días antes</strong> del fin de cada período, al correo o WhatsApp registrado, con el valor de la renovación, para que decidas a tiempo si continúas.</p>'''))
pagina('reembolsos', 'Política de reembolso', resumen, s)
print('cookies y reembolsos ok')
