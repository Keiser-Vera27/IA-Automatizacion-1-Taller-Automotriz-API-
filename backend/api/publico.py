"""
Página pública (landing) y archivos para buscadores.

La raíz del dominio muestra la página de presentación (static/landing/). Sus
botones "Iniciar sesión" y "Entrar al sistema" llevan a la app en /web/.
El servidor completa en el HTML:
  {{URL_PUBLICA}}          dirección pública (variable URL_PUBLICA o la de Render)
  {{WHATSAPP_DEMO_URL}}    WhatsApp de ventas para pedir una demo. Por defecto el
                           número de Keiser; se cambia con la variable WHATSAPP_DEMO
                           (ver backend/core/config.py). Si queda vacío, el botón se oculta.
  {{VERIFICACION_GOOGLE}}  etiqueta de Google Search Console (variable GOOGLE_SITE_VERIFICATION).
"""

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from html import escape

from backend.core.config import GOOGLE_SITE_VERIFICATION, WHATSAPP_DEMO
from backend.servicios.cotizaciones import url_publica

router = APIRouter()

LANDING_HTML = Path(__file__).resolve().parents[2] / "static" / "landing" / "index.html"
MENSAJE_DEMO = "Hola, quiero conocer Oficial de Registros para mi taller"


@router.get("/", include_in_schema=False)
def pagina_publica(request: Request):
    """Landing de Oficial de Registros, con la dirección pública y el WhatsApp de ventas."""
    html = LANDING_HTML.read_text(encoding="utf-8")
    numero = WHATSAPP_DEMO
    html = html.replace("{{URL_PUBLICA}}", url_publica(request))
    html = html.replace("{{WHATSAPP_DEMO_URL}}", f"https://wa.me/{numero}?text={quote(MENSAJE_DEMO)}" if numero else "#cta-final")
    html = html.replace("{{WHATSAPP_DEMO_OCULTO}}", "" if numero else "hidden")
    # Verificación de Google Search Console (variable GOOGLE_SITE_VERIFICATION)
    etiqueta = (f'<meta name="google-site-verification" content="{escape(GOOGLE_SITE_VERIFICATION, quote=True)}" />'
                if GOOGLE_SITE_VERIFICATION else "")
    html = html.replace("{{VERIFICACION_GOOGLE}}", etiqueta)
    return HTMLResponse(html)


@router.get("/robots.txt", include_in_schema=False)
def robots_txt(request: Request):
    """Los buscadores indexan solo la landing: la app, el panel y las cotizaciones son privados."""
    base = url_publica(request)
    return PlainTextResponse(f"User-agent: *\nAllow: /$\nAllow: /landing/\nDisallow: /web/\nDisallow: /docs\n\nSitemap: {base}/sitemap.xml\n")


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(request: Request):
    """Mapa del sitio: por ahora la única página pública es la landing."""
    base = url_publica(request)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           f'  <url><loc>{base}/</loc><changefreq>monthly</changefreq><priority>1.0</priority></url>\n'
           '</urlset>\n')
    return Response(xml, media_type="application/xml")
