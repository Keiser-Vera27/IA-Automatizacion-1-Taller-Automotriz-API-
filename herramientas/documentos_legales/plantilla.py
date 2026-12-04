"""Genera las páginas de static/legal/. Para cambiar un documento: edita su script,
ejecútalo, sube VERSION aquí y la versión en backend/core/legal.py (si cambian
Términos o Privacidad, cada usuario deberá aceptarlos de nuevo)."""
import re, pathlib
# Las páginas se escriben en static/legal/ (ejecutar desde esta carpeta: python terminos.py)
DEST = pathlib.Path(__file__).resolve().parents[2] / 'static' / 'legal'
VERSION = '4 de diciembre de 2026'
P = lambda t: f'<mark class="pendiente">[{t}]</mark>'   # dato que Keiser debe completar
TITULAR = 'Keiser Rodolfo Vera Mosquera'
RUC = P('RUC: completar')
DIRECCION = P('dirección: completar')
CORREO = P('correo de contacto: completar')
WHATSAPP = P('WhatsApp de soporte: confirmar')
PAGINAS = [('terminos', 'Términos y condiciones'), ('privacidad', 'Política de privacidad'),
           ('cookies', 'Política de cookies'), ('reembolsos', 'Política de reembolso')]

def pagina(archivo, titulo, resumen, secciones):
    """secciones: lista de (id, título, html)."""
    indice = '\n'.join(f'<li><a href="#{i}">{t}</a></li>' for i, t, _ in secciones)
    cuerpo = '\n'.join(f'<section id="{i}">\n<h2>{n}. {t}</h2>\n{h}\n</section>'
                       for n, (i, t, h) in enumerate(secciones, 1))
    pie = '\n'.join(f'<a href="{a}.html"{" aria-current=\"page\"" if a == archivo else ""}>{t}</a>' for a, t in PAGINAS)
    html = f'''<!DOCTYPE html>
<html lang="es-EC">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titulo} | Oficial de Registros</title>
<meta name="description" content="{titulo} de Oficial de Registros, sistema de gestión para talleres automotrices en Ecuador.">
<link rel="icon" href="../brand/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="legal.css">
</head>
<body>
<header class="barra">
  <a href="/" aria-label="Oficial de Registros, página principal"><img src="../brand/horizontal.svg" alt="Oficial de Registros"></a>
  <a class="volver" href="/web/">Entrar al sistema</a>
</header>
<main>
<h1>{titulo}</h1>
<p class="meta">Versión del {VERSION}. Vigente desde esa fecha.</p>
<div class="resumen">{resumen}</div>
<nav class="indice" aria-label="Contenido"><b>Contenido</b><ol>
{indice}
</ol></nav>
{cuerpo}
</main>
<footer>
<nav aria-label="Documentos legales">
{pie}
</nav>
<p>Oficial de Registros es un servicio de {TITULAR}, persona natural con RUC {RUC}, Ecuador.</p>
</footer>
</body>
</html>
'''
    (DEST / f'{archivo}.html').write_text(html, encoding='utf-8')
