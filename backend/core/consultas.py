"""
Utilidades genéricas para consultar Supabase (paginación de más de 1000 filas).
"""

def _paginar(armar_consulta, tam: int = 1000, maximo: int = 60000) -> list[dict]:
    """Supabase devuelve como máximo 1000 filas por consulta: se piden por páginas.
    'armar_consulta' crea la consulta de nuevo en cada página (son de un solo uso)."""
    filas, inicio = [], 0
    while True:
        lote = armar_consulta().range(inicio, inicio + tam - 1).execute().data or []
        filas.extend(lote)
        if len(lote) < tam or len(filas) >= maximo:
            return filas
        inicio += tam
