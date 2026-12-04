from plantilla import *

resumen = f'''<p><strong>En pocas palabras:</strong> pedimos solo los datos necesarios para darte acceso y cobrarte el servicio. No usamos cookies de seguimiento ni publicidad, no vendemos datos y no los usamos para entrenar inteligencia artificial. Algunos proveedores técnicos están fuera del Ecuador; aquí te decimos cuáles y para qué.</p>
<p>Si eres <strong>cliente de un taller</strong> que usa Oficial de Registros, el responsable de tus datos es ese taller: mira la sección 3.</p>'''

s = []
s.append(('responsable', 'Quién es el responsable de tus datos', f'''
<p><strong>{TITULAR}</strong>, persona natural con RUC {RUC}, domicilio en {DIRECCION}, Ecuador, titular de Oficial de Registros.</p>
<p>Contacto para todo lo relacionado con tus datos: {CORREO}.</p>
<p><strong>Delegado de protección de datos:</strong> por el tamaño y tipo de tratamiento no estamos obligados a designarlo (art. 48 LOPDP). Si lo designamos, publicaremos aquí sus datos de contacto.</p>
<p>Esta política cumple el deber de información del artículo 12 de la Ley Orgánica de Protección de Datos Personales (LOPDP) y su Reglamento.</p>'''))

s.append(('datos', 'Qué datos tratamos, para qué y con qué base legal', '''
<div class="tabla"><table>
<tr><th>De quién</th><th>Qué datos</th><th>Para qué</th><th>Base legal (art. 7 LOPDP)</th></tr>
<tr><td>Usuarios del taller (dueño, supervisores)</td><td>Correo, contraseña (guardada cifrada, nadie puede leerla), taller al que pertenece y rol</td><td>Crear la cuenta, iniciar sesión y separar los datos de cada taller</td><td>Ejecución del contrato</td></tr>
<tr><td>Usuarios del taller</td><td>Aceptaciones de estos documentos: fecha y hora, versión, texto de la casilla, IP y navegador</td><td>Probar que aceptaste los términos y esta política</td><td>Cumplimiento de obligación legal (art. 8: el consentimiento debe poder demostrarse) e interés legítimo</td></tr>
<tr><td>Usuarios del taller</td><td>Registros técnicos del servidor: IP, fecha, hora y dirección consultada</td><td>Seguridad, detectar accesos indebidos y resolver errores</td><td>Interés legítimo</td></tr>
<tr><td>El taller como cliente nuestro</td><td>Nombre del taller, correo, teléfono de contacto, plan, pagos (monto, fecha, medio) y datos de facturación</td><td>Cobrar, facturar, avisarte renovaciones y cambios del servicio, y darte soporte</td><td>Ejecución del contrato y cumplimiento de obligaciones legales (tributarias y de defensa del consumidor)</td></tr>
<tr><td>Personas que piden una demostración por WhatsApp</td><td>Nombre, número y lo que nos escriban</td><td>Responder y, si lo piden, preparar la contratación</td><td>Medidas precontractuales a pedido del interesado</td></tr>
<tr><td>Visitantes de la página</td><td>Solo los registros técnicos del servidor (IP, fecha, página)</td><td>Seguridad y funcionamiento</td><td>Interés legítimo</td></tr>
</table></div>
<p>No pedimos ni tratamos datos sensibles (salud, religión, opiniones políticas, etc.), y no usamos los datos para publicidad, perfiles comerciales ni para entrenar modelos de inteligencia artificial.</p>
<p><strong>Tipos de tratamiento:</strong> recogida, registro, almacenamiento, consulta, procesamiento automático del texto de los mensajes, comunicación a los proveedores indicados en la sección 5 y eliminación.</p>'''))

s.append(('clientes-taller', 'Si eres cliente de un taller', '''
<p>Cuando un taller registra tu nombre, cédula o RUC, teléfono, placa y datos de tu vehículo, los trabajos y los pagos, <strong>el responsable de esos datos es el taller</strong>. Nosotros solo somos su proveedor de sistema (encargado del tratamiento): guardamos y procesamos esos datos siguiendo sus instrucciones, no los usamos para nada propio y no los compartimos con otros talleres.</p>
<p>Para ejercer tus derechos sobre esos datos, dirígete al taller. Si nos escribes a nosotros, enviaremos tu solicitud al taller y le ayudaremos a responderla.</p>
<p>Si el taller te envió una cotización por un enlace, en esa página solo registramos tu respuesta (aprobar o rechazar trabajos y, si quieres, un comentario) para el taller.</p>'''))

s.append(('origen', 'De dónde obtenemos los datos', '''
<p>Los datos de los usuarios y del taller nos los da el propio taller al contratar. Los registros técnicos los genera el servidor al usar el servicio. Los datos de los clientes de cada taller los ingresa ese taller.</p>'''))

s.append(('transferencias', 'Proveedores y envíos fuera del Ecuador', '''
<p>Para funcionar, el servicio usa estos proveedores. Algunos están fuera del Ecuador, por lo que hay una transferencia internacional de datos:</p>
<div class="tabla"><table>
<tr><th>Proveedor</th><th>Qué recibe</th><th>Para qué</th><th>País</th></tr>
<tr><td>Supabase</td><td>Toda la base de datos y las cuentas de usuario</td><td>Almacenamiento y autenticación</td><td>Canadá</td></tr>
<tr><td>Render</td><td>Las peticiones a la aplicación y los registros técnicos</td><td>Servidor de la aplicación</td><td>Estados Unidos</td></tr>
<tr><td>Groq</td><td>El texto de cada mensaje enviado a Geor IA</td><td>Extraer los datos del mensaje (vehículo, trabajo, monto...) y responder consultas</td><td>Estados Unidos</td></tr>
<tr><td>DeepSeek</td><td>El texto del mensaje, solo si Groq falla y el respaldo está activado</td><td>Lo mismo que Groq, como respaldo</td><td>China</td></tr>
</table></div>
<p>Los mensajes a Geor IA pueden contener nombres, teléfonos o cédulas que el taller escriba. Por eso recomendamos escribir solo lo necesario para el registro.</p>
<p><strong>Garantías:</strong> estos envíos se hacen con las condiciones contractuales y de seguridad de cada proveedor, y con tu autorización expresa al aceptar esta política. Además, estamos adecuando estas transferencias a la Norma General de Transferencias de la Superintendencia de Protección de Datos Personales (Resolución SPDP-SPD-2026-0004-R), incluidas las cláusulas contractuales tipo y el registro que esa norma exige. {pend}</p>
<p>No vendemos ni cedemos datos a nadie más. Solo los entregaríamos a una autoridad que los pida con base legal.</p>'''.replace('{pend}', P('actualizar cuando estén firmadas las cláusulas y hecho el registro'))))

s.append(('conservacion', 'Cuánto tiempo guardamos los datos', '''
<div class="tabla"><table>
<tr><th>Datos</th><th>Plazo</th></tr>
<tr><td>Cuenta del usuario</td><td>Mientras el taller tenga el servicio. Al terminar, se elimina en un máximo de 60 días.</td></tr>
<tr><td>Datos del taller y de sus clientes</td><td>Mientras dure el contrato; luego 30 días para que el taller pida su exportación y hasta 30 días más para eliminarlos (ver Términos, sección 9).</td></tr>
<tr><td>Pagos y facturas</td><td>El plazo que exija la normativa tributaria del Ecuador.</td></tr>
<tr><td>Constancia de aceptaciones</td><td>Mientras exista la cuenta y 5 años después, para poder demostrar el consentimiento ante un reclamo.</td></tr>
<tr><td>Registros técnicos del servidor</td><td>El tiempo de retención de los registros de Render, normalmente unos pocos días.</td></tr>
<tr><td>Conversaciones de WhatsApp para demostraciones</td><td>Hasta 12 meses si no se contrata el servicio.</td></tr>
</table></div>'''))

s.append(('derechos', 'Tus derechos y cómo ejercerlos', f'''
<p>Tienes derecho a:</p>
<ul>
<li><strong>Acceso:</strong> saber qué datos tuyos tenemos y obtener una copia (gratis).</li>
<li><strong>Rectificación y actualización:</strong> corregir datos inexactos o incompletos.</li>
<li><strong>Eliminación:</strong> pedir que borremos tus datos cuando ya no sean necesarios o el tratamiento no sea lícito.</li>
<li><strong>Oposición:</strong> oponerte a un tratamiento basado en interés legítimo.</li>
<li><strong>Portabilidad:</strong> recibir tus datos en un formato estructurado de uso común (por ejemplo, Excel o CSV).</li>
<li><strong>Suspensión del tratamiento:</strong> pedir que limitemos el uso de tus datos mientras se resuelve un reclamo.</li>
<li><strong>No ser objeto de decisiones automatizadas:</strong> ver la sección 9.</li>
<li><strong>Revocar tu consentimiento</strong> en cualquier momento, sin explicar por qué y de forma tan sencilla como lo diste (escribiéndonos). La revocación no afecta lo hecho antes. Si revocas la autorización para tratamientos necesarios para el servicio, no podremos seguir prestándolo.</li>
</ul>
<p><strong>Cómo:</strong> escribe a {CORREO} desde el correo de tu cuenta, o adjunta una copia de tu documento de identidad para verificar que eres tú. Responderemos en un máximo de <strong>15 días</strong>.</p>
<p><strong>Reclamos:</strong> si no estás conforme con nuestra respuesta, puedes presentar un reclamo ante la <strong>Superintendencia de Protección de Datos Personales</strong> del Ecuador.</p>'''))

s.append(('consecuencias', 'Si no nos das tus datos o están mal', '''
<p>El correo y la contraseña son indispensables para crear tu cuenta: sin ellos no podemos darte acceso. Si los datos de facturación o de contacto son inexactos, podemos no lograr facturarte ni avisarte de renovaciones o problemas de seguridad. Si el taller registra datos erróneos de sus clientes, los comprobantes y reportes saldrán con esos errores.</p>'''))

s.append(('automatizadas', 'Decisiones automatizadas e inteligencia artificial', '''
<p>Geor IA usa inteligencia artificial para leer los mensajes del taller y convertirlos en registros (por ejemplo, "entró el Spark GBA-1234" se convierte en una orden de trabajo). <strong>No toma decisiones con efectos jurídicos sobre ninguna persona ni elabora perfiles</strong>: el taller revisa y controla cada registro y puede corregirlo.</p>'''))

s.append(('seguridad', 'Cómo protegemos los datos', '''
<ul>
<li>Toda la comunicación viaja cifrada (HTTPS).</li>
<li>Las contraseñas se guardan cifradas con un algoritmo que no permite recuperarlas.</li>
<li>Cada taller solo puede ver sus datos: el servidor filtra cada consulta por taller y la base de datos tiene reglas de acceso por taller.</li>
<li>El acceso de administración está restringido al titular del servicio.</li>
<li>El navegador no contacta servicios de terceros: las fuentes y librerías se sirven desde nuestro propio servidor.</li>
<li>Si ocurre una vulneración de seguridad que ponga en riesgo tus derechos, la notificaremos a la autoridad en un máximo de 5 días y a ti en un máximo de 3 días desde que la conozcamos (arts. 43 y 46 LOPDP).</li>
</ul>'''))

s.append(('menores', 'Menores de edad', '''
<p>El servicio es para talleres y sus responsables. No creamos cuentas para menores de 18 años.</p>'''))

s.append(('cookies', 'Cookies', '''
<p>No usamos cookies de seguimiento, analítica ni publicidad. Los detalles están en la <a href="cookies.html">Política de cookies</a>.</p>'''))

s.append(('cambios', 'Cambios a esta política', '''
<p>Si cambiamos esta política de forma importante, te lo avisaremos y te pediremos aceptarla de nuevo al ingresar. La versión y fecha vigentes aparecen al inicio de esta página.</p>'''))

pagina('privacidad', 'Política de privacidad', resumen, s)
print('privacidad ok')
