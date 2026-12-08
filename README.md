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
  servicios/            Reglas del negocio (órdenes, garantías, caja, acceso, ...)
  repositorios/         Único lugar que consulta Supabase (una tabla o grupo por archivo)
  ia/proveedores.py     Único lugar que habla con Groq y DeepSeek
  modelos/              Esquemas de entrada (Pydantic)
  core/                 Configuración, fechas y normalización
```

| Capa | Responsabilidad | Puede importar de |
|---|---|---|
| `api` | Recibir la petición, validar el acceso y devolver la respuesta | todas las de abajo |
| `trabajadores` | Procesar la cola de mensajes con la IA | ia, servicios, modelos, core |
| `ia` (prompts, analista) | Qué se le pregunta a la IA y cómo se interpreta | servicios, proveedores, core |
| `servicios` | Reglas del negocio y acceso multi-taller | repositorios, proveedores, modelos, core |
| `repositorios` | Leer y guardar en Supabase (tablas, funciones RPC y usuarios) | core |
| `ia/proveedores` | Llamar a la IA con respaldo y límite de espera | core |
| `modelos` | Forma de los datos que entran | core |
| `core` | Configuración, fechas, limpieza de datos | nada del proyecto |

Reglas que se verifican en `tests/test_arquitectura.py`:

1. Ninguna capa importa de una capa superior.
2. Un router de `api/` nunca importa otro router.
3. Solo `backend/ia/proveedores.py` conoce a Groq y DeepSeek.
4. Solo `backend/core/config.py` lee variables de entorno.
5. Solo `backend/repositorios/` consulta Supabase.
6. Ninguna ruta pasa de 40 líneas: valida el acceso y llama a un servicio.

### Frontend

La app (`static/index.html`) y el panel (`static/admin.html`) cargan su lógica
como **módulos de JavaScript** desde `static/js/` y `static/admin/`, un archivo
por área (cuadre de caja, chat con Geor IA, vehículos, cotizaciones...). Cada
módulo importa lo que usa y exporta solo lo necesario; `main.js` expone al HTML
únicamente las funciones de sus botones. Cada carpeta tiene un `LEEME.md`.

### Dónde va cada cosa nueva

- Una ruta nueva: en el archivo de `backend/api/` de su área (o uno nuevo, registrado en `main.py`).
- Una regla del negocio: en `backend/servicios/`, nunca dentro de la ruta.
- Una consulta nueva: como función con nombre claro en el repositorio de su tabla
  (`backend/repositorios/`), nunca escrita dentro de una ruta o un servicio.
- Un prompt: en `backend/ia/prompts.py`.
- Un proveedor de IA nuevo: solo en `backend/ia/proveedores.py`.
- Una función nueva de la app: en el módulo de `static/js/` de su área, con
  `export` si otro módulo la usa; si la llama un botón del HTML, agrégala en
  `main.js`.

## Seguridad

- **Aislamiento por taller:** el taller de cada usuario sale solo de su token
  (`app_metadata.taller_id`, que únicamente asigna el administrador). Toda
  consulta filtra por `taller_id`; las tablas tienen RLS en Supabase.
- **Acceso:** todas las rutas exigen sesión, salvo `/login` y la cotización
  pública (protegida por un token aleatorio). El panel `/admin` exige el rol
  `superadmin`. Lo comprueba `tests/test_seguridad.py`.
- **Navegador:** CORS cerrado (solo `ORIGENES_PERMITIDOS`), encabezados de
  seguridad en todas las respuestas, HTML de Geor IA saneado y datos escapados.
- **Archivos:** el Excel subido tiene un límite de 5 MB y los Excel generados
  no permiten fórmulas inyectadas en los textos.
- **Dependencias:** versiones fijas; `pip-audit -r requirements.txt` las revisa.
- **Secretos:** ninguna clave vive en el código; todas se leen de variables de
  entorno. Gitleaks revisa cada PR (`.github/workflows/escaneo-secretos.yml`) y,
  en local, cada commit (`.pre-commit-config.yaml`). Ver "Configuración del
  entorno" más abajo.

## Configuración del entorno

### Variables

| Variable | Obligatoria | Uso |
|---|---|---|
| `SUPABASE_URL` | Sí | URL del proyecto de Supabase |
| `SUPABASE_SERVICE_ROLE_KEY` | Sí | Llave maestra del backend. **Solo servidor**: nunca en el frontend, en chats ni en capturas |
| `SUPABASE_ANON_KEY` | Sí | Llave pública para iniciar sesión y crear clientes con permisos del usuario |
| `GROQ_API_KEY` | Sí | Proveedor principal de IA (Geor IA) |
| `DEEPSEEK_API_KEY` | No | Proveedor de IA de respaldo |
| `URL_PUBLICA` | No | Dirección fija para los links de cotización |
| `WHATSAPP_DEMO` | No | WhatsApp de ventas de la landing (dígitos con código de país; vacío = sin botón) |
| `ORIGENES_PERMITIDOS` | No | Dominios extra permitidos por CORS, separados por comas |
| `PORT` | No | Puerto local (8000 por defecto). En Render lo define la plataforma |

### Entorno local

1. `cp .env.example .env` y completa los valores. `.env` está en `.gitignore`:
   nunca lo fuerces con `git add -f`.
2. Activa la revisión de secretos antes de cada commit (una vez por clon):
   `pip install pre-commit && pre-commit install`.

### Despliegue en Render

Las mismas variables se configuran en Render → servicio → **Environment**
(nunca en archivos del repositorio). Al cambiar una clave, actualízala allí y
vuelve a desplegar.

### Si una clave se filtra

Borrarla del repositorio **no la invalida**. Primero revócala o rótala en el
servicio que la emitió (Supabase → Project Settings → API keys; Groq y DeepSeek →
consola de API keys), actualiza Render y solo después limpia el repositorio.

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
