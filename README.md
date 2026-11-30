# Oficial de Registros

Plataforma SaaS multi-taller para talleres automotrices de Ecuador. El personal
registra órdenes de trabajo, gastos e inventario escribiendo en lenguaje natural;
la IA (Geor IA) convierte cada mensaje en registros estructurados y responde
consultas sobre los datos del taller.

## Tecnologías

- **Backend:** Python, FastAPI, Uvicorn (desplegado en Render)
- **Base de datos:** Supabase (PostgreSQL) con aislamiento por `taller_id`
- **IA:** Groq (principal) y DeepSeek (respaldo), ambos con el SDK compatible con OpenAI
- **Frontend:** HTML, CSS y JavaScript sin frameworks (`static/`)
- **Reportes:** Pandas y Openpyxl para los archivos Excel

## Arquitectura: alta cohesión y bajo acoplamiento

Cada módulo tiene una sola responsabilidad y solo depende de las capas que
están debajo de él. Así, cambiar una parte no obliga a tocar las demás.

```
main.py                 Punto de arranque: arma la app, middleware y rutas
backend/
  api/                  Rutas HTTP, un archivo por área del negocio
  trabajadores/         Procesos en segundo plano (cola de mensajes)
  ia/                   Prompts y gerente analítico
  servicios/            Reglas del negocio (órdenes, garantías, caja, ...)
  ia/proveedores.py     Único lugar que habla con Groq y DeepSeek
  modelos/              Esquemas de entrada (Pydantic)
  core/                 Configuración, seguridad, fechas y normalización
```

| Capa | Responsabilidad | Puede importar de |
|---|---|---|
| `api` | Recibir la petición, validar el acceso y devolver la respuesta | todas las de abajo |
| `trabajadores` | Procesar la cola de mensajes con la IA | ia, servicios, modelos, core |
| `ia` (prompts, analista) | Qué se le pregunta a la IA y cómo se interpreta | servicios, proveedores, core |
| `servicios` | Reglas del negocio | proveedores, modelos, core |
| `ia/proveedores` | Llamar a la IA con respaldo y límite de espera | core |
| `modelos` | Forma de los datos que entran | core |
| `core` | Configuración, seguridad multi-taller, fechas, limpieza de datos | nada del proyecto |

Reglas que se verifican en `tests/test_arquitectura.py`:

1. Ninguna capa importa de una capa superior.
2. Un router de `api/` nunca importa otro router.
3. Solo `backend/ia/proveedores.py` conoce a Groq y DeepSeek.
4. Solo `backend/core/config.py` lee variables de entorno.

### Dónde va cada cosa nueva

- Una ruta nueva: en el archivo de `backend/api/` de su área (o uno nuevo, registrado en `main.py`).
- Una regla del negocio: en `backend/servicios/`, nunca dentro de la ruta.
- Un prompt: en `backend/ia/prompts.py`.
- Un proveedor de IA nuevo: solo en `backend/ia/proveedores.py`.

## Ejecución local

```bash
pip install -r requirements.txt
cp .env.example .env   # SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_ANON_KEY,
                       # GROQ_API_KEY y opcionalmente DEEPSEEK_API_KEY
uvicorn main:app --reload
```

La app queda en `http://localhost:8000/web/`.

## Pruebas

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```
