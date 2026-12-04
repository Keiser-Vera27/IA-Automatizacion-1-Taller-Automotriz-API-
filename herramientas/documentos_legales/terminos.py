from plantilla import *

resumen = f'''<p><strong>En pocas palabras:</strong> Oficial de Registros es un sistema en línea para que tu taller registre vehículos, órdenes, gastos e inventario escribiéndole a Geor IA. Pagas un plan mensual, trimestral o anual y puedes cancelar cuando quieras. Los datos de tu taller y de tus clientes son tuyos: nosotros solo los tratamos para darte el servicio.</p>
<p>Este resumen no reemplaza el texto completo, que es el que rige.</p>'''

s = []
s.append(('quienes', 'Quiénes somos', f'''
<p>Oficial de Registros (en adelante, "el servicio") es ofrecido por <strong>{TITULAR}</strong>, persona natural con RUC {RUC}, con domicilio en {DIRECCION}, Ecuador (en adelante, "el proveedor", "nosotros").</p>
<p>Contacto: {CORREO} · WhatsApp {WHATSAPP}.</p>
<p>"El taller" es la persona natural o empresa que contrata el servicio. "Usuario" es cada persona a quien el proveedor le crea un acceso a nombre del taller (por ejemplo, el dueño y sus supervisores).</p>'''))

s.append(('servicio', 'Qué es el servicio', '''
<p>Es una aplicación web que permite al taller:</p>
<ul>
<li>Registrar ingresos de vehículos, órdenes de trabajo, cierres y cobros escribiendo en lenguaje natural a un asistente de inteligencia artificial ("Geor IA").</li>
<li>Llevar gastos, inventario de repuestos, catálogo de servicios, garantías y cotizaciones para sus clientes.</li>
<li>Ver el cuadre de caja del día, reportes y el rendimiento por técnico.</li>
</ul>
<p>Las funciones disponibles dependen del plan contratado. El servicio se usa desde el navegador; no requiere instalación.</p>'''))

s.append(('aceptacion', 'Aceptación de estos términos', '''
<p>Antes de usar el servicio por primera vez, y cada vez que publiquemos una nueva versión importante de estos términos o de la Política de privacidad, cada usuario verá una pantalla con dos casillas separadas y sin marcar: una para estos Términos y condiciones y otra para la Política de privacidad. Solo al marcar ambas y pulsar "Aceptar y continuar" se puede entrar.</p>
<p>Guardamos constancia de cada aceptación: usuario, taller, documento, versión, texto exacto de la casilla, fecha y hora, dirección IP y navegador. Esta constancia tiene valor como mensaje de datos según la Ley de Comercio Electrónico, Firmas Electrónicas y Mensajes de Datos.</p>
<p>Quien acepta en nombre del taller declara que tiene facultad para obligarlo. Si no estás de acuerdo con estos términos, pulsa "Salir" y no uses el servicio.</p>'''))

s.append(('cuentas', 'Cuentas y acceso', '''
<ul>
<li>El proveedor crea las cuentas de usuario del taller con el correo que el taller indique. No hay registro abierto al público.</li>
<li>Cada usuario debe mantener su contraseña en reserva y no compartir su cuenta. El taller responde por lo que hagan sus usuarios con sus accesos.</li>
<li>Si sospechas que alguien usó tu cuenta sin permiso, avísanos de inmediato para bloquearla y cambiar la contraseña.</li>
<li>Cada taller ve únicamente sus propios datos: el sistema separa la información de cada taller en el servidor y en la base de datos.</li>
</ul>'''))

s.append(('planes', 'Planes, precios y pagos', f'''
<ul>
<li>El servicio se contrata por períodos <strong>mensuales, trimestrales o anuales</strong>, según el plan elegido. El precio vigente de cada plan se informa antes de contratar y consta en la factura.</li>
<li>El pago es por adelantado, por transferencia, depósito u otro medio acordado. Emitimos la factura correspondiente.</li>
<li><strong>Aviso de renovación:</strong> te avisaremos al menos <strong>15 días antes</strong> del fin de cada período, al correo o WhatsApp registrado, con el valor de la renovación (art. 41 de la Ley Orgánica de Defensa del Consumidor).</li>
<li>Si un período vence sin pago, el acceso se suspende. Tus datos se conservan durante 60 días desde la suspensión; si pagas dentro de ese plazo, todo vuelve a estar disponible. Pasado ese plazo se aplica la sección "Fin del servicio".</li>
<li>Si cambiamos los precios, el cambio se aplica desde el siguiente período y te lo avisamos con al menos 15 días de anticipación. Nunca cambia el precio de un período ya pagado.</li>
</ul>'''))

s.append(('cancelacion', 'Cancelación', '''
<ul>
<li>Puedes cancelar <strong>en cualquier momento</strong>, sin multas ni cargos por terminación, por el mismo canal por el que contrataste (correo o WhatsApp). No te pediremos ir en persona ni usar otro canal.</li>
<li>Si cancelas, conservas el acceso hasta el final del período ya pagado, salvo que ejerzas tu derecho de devolución, en cuyo caso el servicio termina de inmediato.</li>
<li>Los reembolsos se rigen por la <a href="reembolsos.html">Política de reembolso</a>.</li>
<li>Podemos terminar el servicio a un taller que incumpla gravemente estos términos (por ejemplo, uso ilícito o intento de acceder a datos de otros talleres), con aviso previo salvo urgencia, y devolveremos la parte proporcional no usada del período pagado.</li>
</ul>'''))

s.append(('uso', 'Uso aceptable', '''
<p>El taller y sus usuarios se comprometen a no:</p>
<ul>
<li>Usar el servicio para actividades ilícitas o para registrar datos obtenidos de forma ilícita.</li>
<li>Intentar acceder a datos de otros talleres, vulnerar la seguridad, hacer ingeniería inversa o sobrecargar el sistema de forma deliberada.</li>
<li>Registrar datos personales que no necesita para su trabajo, en especial datos sensibles (salud, religión, etc.) de sus clientes o técnicos.</li>
<li>Revender o ceder el acceso a terceros ajenos al taller.</li>
</ul>'''))

s.append(('ia', 'Geor IA y la exactitud de los registros', '''
<ul>
<li>Geor IA interpreta los mensajes con modelos de inteligencia artificial. Puede equivocarse al extraer un nombre, una placa, un monto o un repuesto. Por eso el sistema pide confirmar los datos que faltan o no son válidos, y el taller debe revisar los registros, en especial los cobros y el cuadre de caja.</li>
<li>Geor IA no toma decisiones sobre personas: solo convierte texto en registros que el taller controla y puede corregir.</li>
<li>Los reportes, comprobantes y cifras del sistema son herramientas de gestión. <strong>No son facturas electrónicas autorizadas por el SRI</strong> ni reemplazan la contabilidad o la asesoría tributaria del taller.</li>
</ul>'''))

s.append(('encargo', 'Datos de los clientes del taller: encargo del tratamiento', f'''
<p>Cuando el taller registra a sus clientes (nombre, cédula o RUC, teléfono, placa y datos del vehículo, trabajos, cobros y garantías) y a sus técnicos, el <strong>taller es el responsable del tratamiento</strong> de esos datos y el <strong>proveedor actúa como encargado del tratamiento</strong>, en los términos del artículo 34 de la Ley Orgánica de Protección de Datos Personales (LOPDP). Esta sección es el contrato de encargo entre ambos.</p>
<h3>Objeto, duración y finalidad</h3>
<p>El proveedor trata esos datos solo para prestar el servicio descrito en la sección 2 y mientras el contrato esté vigente, más los plazos de devolución y eliminación indicados abajo.</p>
<h3>Lo que el proveedor se compromete a hacer</h3>
<ul>
<li>Tratar los datos <strong>solo según las instrucciones del taller</strong>, que son las que da al usar las funciones del sistema.</li>
<li><strong>No usarlos para fines propios</strong> ni distintos de los de este contrato: no los vende, no los usa para publicidad, no los comparte con otros talleres ni los usa para entrenar modelos de inteligencia artificial.</li>
<li>No comunicarlos a terceros, ni siquiera para conservarlos, salvo a los proveedores de infraestructura listados abajo (subencargados), que los tratan solo para hacer funcionar el servicio, o cuando lo ordene una autoridad competente.</li>
<li>Mantener la confidencialidad de los datos y exigirla a cualquier persona que tenga acceso a ellos.</li>
<li>Aplicar medidas de seguridad técnicas y organizativas: conexión cifrada (HTTPS), contraseñas almacenadas de forma cifrada, separación de datos por taller en el servidor y en la base de datos, acceso administrativo restringido al proveedor y copias de seguridad.</li>
<li>Avisar al taller sin demora, y a más tardar en <strong>2 días</strong>, si conoce una vulneración de seguridad que afecte sus datos, con la información disponible para que el taller cumpla sus propias obligaciones de notificación (arts. 43 y 46 LOPDP).</li>
<li>Ayudar al taller a atender las solicitudes de sus clientes (acceso, rectificación, eliminación, oposición, portabilidad), en particular corrigiendo o eliminando registros cuando el taller lo pida.</li>
<li>Poner a disposición del taller la información necesaria para demostrar que cumple estas obligaciones.</li>
</ul>
<h3>Subencargados</h3>
<p>El taller autoriza al proveedor a usar estos proveedores de infraestructura, que pueden estar fuera del Ecuador (ver la <a href="privacidad.html#transferencias">Política de privacidad</a>):</p>
<div class="tabla"><table>
<tr><th>Proveedor</th><th>Para qué</th><th>Ubicación</th></tr>
<tr><td>Supabase</td><td>Base de datos y cuentas de usuario</td><td>Canadá (región ca-central-1)</td></tr>
<tr><td>Render</td><td>Servidor donde funciona la aplicación</td><td>Estados Unidos {P('confirmar región en Render')}</td></tr>
<tr><td>Groq</td><td>Procesar con IA el texto de los mensajes enviados a Geor IA</td><td>Estados Unidos</td></tr>
<tr><td>DeepSeek</td><td>Respaldo de IA, solo si Groq falla y si el respaldo está activado</td><td>China</td></tr>
</table></div>
<p>Si agregamos o cambiamos un subencargado, lo avisaremos al taller con al menos 15 días de anticipación; el taller podrá oponerse y, si no hay acuerdo, cancelar con reembolso de la parte no usada.</p>
<h3>Obligaciones del taller como responsable</h3>
<ul>
<li>Tener una base legal para tratar los datos de sus clientes y técnicos (por ejemplo, la ejecución del servicio de reparación que el cliente contrata) e informarles cómo los usa, incluido que usa un sistema en línea con proveedores en el exterior.</li>
<li>Registrar solo los datos que necesita y mantenerlos exactos.</li>
<li>Atender las solicitudes de sus clientes sobre sus datos, con la ayuda del proveedor.</li>
</ul>
<h3>Fin del servicio: devolución y eliminación</h3>
<p>Al terminar el contrato, el taller tiene <strong>30 días</strong> para pedirnos una exportación de sus datos (por ejemplo, en Excel). Pasado ese plazo, o antes si el taller lo pide por escrito, eliminamos sus datos de la base en un máximo de 30 días más. Las copias de seguridad se sobrescriben solas en su ciclo normal. Solo conservamos lo que una ley nos obligue a guardar (por ejemplo, nuestras facturas) y la constancia de las aceptaciones legales.</p>'''))

s.append(('propiedad', 'Propiedad intelectual', '''
<ul>
<li>El software, el diseño, la marca "Oficial de Registros", "Geor IA" y sus logotipos pertenecen al proveedor. El plan contratado te da una licencia de uso no exclusiva e intransferible mientras esté vigente.</li>
<li><strong>Los datos que registras son tuyos.</strong> Nos das solo el permiso necesario para guardarlos y procesarlos para prestarte el servicio.</li>
<li>Las imágenes de vehículos que muestra el sistema son ilustraciones genéricas creadas con herramientas de inteligencia artificial para identificar el tipo de vehículo. No son fotografías oficiales, no muestran emblemas de fabricantes y no implican relación con ninguna marca. Los nombres de marcas y modelos de vehículos pertenecen a sus respectivos titulares y se usan solo para identificar el vehículo.</li>
<li>El sistema usa software de terceros con licencias libres (por ejemplo, Chart.js, marked y html2canvas bajo licencia MIT, y las fuentes Inter y Plus Jakarta Sans bajo licencia SIL Open Font License).</li>
</ul>'''))

s.append(('disponibilidad', 'Disponibilidad y soporte', '''
<ul>
<li>Trabajamos para que el servicio esté disponible todos los días, pero no podemos garantizar que funcione sin interrupciones: puede haber mantenimientos, fallas de los proveedores de infraestructura o de internet.</li>
<li>Avisaremos con anticipación los mantenimientos programados que afecten el horario de trabajo del taller.</li>
<li>Si una falla atribuible a nosotros deja el servicio sin funcionar más de 24 horas seguidas, te compensaremos con los días afectados al final de tu período o con su devolución, a tu elección.</li>
<li>El soporte se atiende por correo o WhatsApp en horario laborable de Ecuador.</li>
</ul>'''))

s.append(('responsabilidad', 'Responsabilidad', '''
<ul>
<li>Respondemos por los daños que causemos por no cumplir estos términos, por culpa o dolo, y por las obligaciones de la LOPDP como encargado del tratamiento.</li>
<li>No respondemos por decisiones del taller basadas en registros que no revisó, por datos ingresados de forma incorrecta, por el uso indebido de cuentas causado por no proteger las contraseñas, ni por fallas de internet o de equipos del taller.</li>
<li>Fuera de los casos de dolo o culpa grave, y de lo que la ley no permita limitar, nuestra responsabilidad total frente al taller se limita al valor pagado por el servicio en los 3 meses anteriores al hecho que la origine.</li>
<li>Nada de lo anterior limita los derechos irrenunciables que la Ley Orgánica de Defensa del Consumidor reconozca al taller cuando actúe como consumidor.</li>
</ul>'''))

s.append(('cambios', 'Cambios a estos términos', '''
<p>Podemos actualizar estos términos para reflejar cambios en el servicio o en la ley. Si el cambio es importante, te lo avisaremos con al menos 15 días de anticipación y te pediremos aceptar la nueva versión al ingresar. Si no estás de acuerdo, puedes cancelar antes de que entre en vigor, con reembolso de la parte no usada del período pagado.</p>'''))

s.append(('ley', 'Ley aplicable y reclamos', f'''
<ul>
<li>Estos términos se rigen por las leyes de la República del Ecuador.</li>
<li>Antes de cualquier acción, escríbenos a {CORREO}: responderemos en un máximo de 15 días.</li>
<li>Si no llegamos a un acuerdo, las partes podrán acudir a mediación o a los jueces competentes del domicilio del proveedor, sin perjuicio del derecho del consumidor a reclamar ante la Defensoría del Pueblo, el Ministerio de Producción o los jueces de su domicilio cuando la ley se lo permita.</li>
<li>En materia de datos personales, también puedes acudir a la Superintendencia de Protección de Datos Personales.</li>
</ul>'''))

pagina('terminos', 'Términos y condiciones', resumen, s)
print('terminos ok')
