"""
Protege el principio de alta cohesión y bajo acoplamiento: si alguien agrega
una importación que rompe las capas, esta prueba falla.

Capas (cada una solo puede importar de las que están más abajo):
    api -> trabajadores -> ia (prompts, analista) -> servicios
        -> repositorios / ia.proveedores -> modelos -> core
"""
import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent / "backend"

NIVEL = {
    "core": 0,
    "modelos": 1,
    "repositorios": 2,
    "ia.proveedores": 2,
    "servicios": 3,
    "ia": 4,
    "trabajadores": 5,
    "api": 6,
}


def capa(modulo: str) -> str:
    """'backend.ia.proveedores' -> 'ia.proveedores'; 'backend.servicios.caja' -> 'servicios'."""
    partes = modulo.split(".")[1:]
    if partes[:2] == ["ia", "proveedores"]:
        return "ia.proveedores"
    return partes[0]


def importaciones_internas():
    """Devuelve (modulo_que_importa, modulo_importado) para cada import de backend."""
    for archivo in RAIZ.rglob("*.py"):
        nombre = "backend." + ".".join(archivo.relative_to(RAIZ).with_suffix("").parts)
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.module.startswith("backend."):
                yield nombre, nodo.module


def test_ninguna_capa_importa_de_una_capa_superior():
    violaciones = [
        f"{origen} -> {destino}"
        for origen, destino in importaciones_internas()
        if not origen.endswith("__init__") and NIVEL[capa(destino)] > NIVEL[capa(origen)]
    ]
    assert not violaciones, "Importaciones que rompen las capas:\n" + "\n".join(violaciones)


def test_las_rutas_no_dependen_entre_si():
    cruzadas = [
        f"{o} -> {d}" for o, d in importaciones_internas()
        if capa(o) == "api" and capa(d) == "api"
    ]
    assert not cruzadas, "Un router no debe importar otro router:\n" + "\n".join(cruzadas)


def test_solo_proveedores_conoce_a_groq_y_deepseek():
    prohibidos = {"groq_client", "deepseek_client", "MODELO_GROQ", "MODELO_DEEPSEEK"}
    fuera = []
    for archivo in RAIZ.rglob("*.py"):
        if archivo.name == "proveedores.py":
            continue
        nombres = {n.id for n in ast.walk(ast.parse(archivo.read_text(encoding="utf-8")))
                   if isinstance(n, ast.Name)}
        if nombres & prohibidos:
            fuera.append(f"{archivo.relative_to(RAIZ)}: {sorted(nombres & prohibidos)}")
    assert not fuera, "Uso directo de un proveedor de IA:\n" + "\n".join(fuera)


def test_la_app_arranca_con_todas_las_rutas():
    import main

    rutas = []
    pendientes = list(main.app.router.routes)
    while pendientes:
        r = pendientes.pop(0)
        if hasattr(r, "original_router"):
            pendientes = list(r.original_router.routes) + pendientes
        else:
            rutas.append(r)
    endpoints = [r for r in rutas if getattr(r, "methods", None)]
    assert len(endpoints) >= 53


def test_solo_config_lee_variables_de_entorno():
    lectores = []
    for archivo in RAIZ.rglob("*.py"):
        if archivo.name == "config.py":
            continue
        texto = archivo.read_text(encoding="utf-8")
        if "os.getenv" in texto or "os.environ" in texto:
            lectores.append(str(archivo.relative_to(RAIZ)))
    assert not lectores, "Leen variables de entorno fuera de core/config.py: " + ", ".join(lectores)


def test_solo_los_repositorios_consultan_supabase():
    """Acceso a datos en un solo lugar: si cambia una tabla, solo se toca su repositorio."""
    import re
    patron = re.compile(r"\.table\(|\.rpc\(|\.auth\.|create_client\(|import supabase\b|config import [^\n]*\bsupabase\b")
    fuera = []
    for archivo in RAIZ.rglob("*.py"):
        relativo = archivo.relative_to(RAIZ)
        if relativo.parts[0] == "repositorios" or relativo == pathlib.Path("core/config.py"):
            continue
        for n, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), 1):
            if patron.search(linea):
                fuera.append(f"{relativo}:{n}: {linea.strip()}")
    assert not fuera, "Consultas a Supabase fuera de backend/repositorios/:\n" + "\n".join(fuera)


def test_las_rutas_son_delgadas():
    """Una ruta solo valida el acceso y llama a un servicio: si crece, su lógica va a servicios/."""
    largas = []
    for archivo in (RAIZ / "api").glob("*.py"):
        for nodo in ast.parse(archivo.read_text(encoding="utf-8")).body:
            es_ruta = isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                isinstance(d, ast.Call) and getattr(d.func, "value", None) is not None
                and getattr(d.func.value, "id", "") == "router" for d in nodo.decorator_list)
            if es_ruta and nodo.end_lineno - nodo.lineno + 1 > 40:
                largas.append(f"{archivo.name}:{nodo.name} ({nodo.end_lineno - nodo.lineno + 1} líneas)")
    assert not largas, "Rutas con lógica de negocio adentro:\n" + "\n".join(largas)
