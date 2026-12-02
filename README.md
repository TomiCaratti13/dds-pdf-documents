# dds-pdf-documents

TP Desarrollo de Software · UTN San Rafael · 2026.
Equipo: Tomás Caratti y Felipe Mora.

Microservicio de persistencia documental sobre **MongoDB** (`pymongo`) con índices únicos nativos sobre `id` y `checksum` SHA-256, búsqueda (`?q=`) y paginación (`?offset=&limit=`). Recibe únicamente JSON (nunca procesa archivos PDF).
[Inicio, contratos, ejecución y reparto de tareas](https://github.com/TomiCaratti13/dds-pdf-platform).
[Issues](https://github.com/TomiCaratti13/dds-pdf-documents/issues).

La etapa 1 original (monolito con TinyDB) se conserva en
[proyecto-software](https://github.com/felipemorarodrigo11-web/proyecto-software).

[Tablero del equipo](https://github.com/users/TomiCaratti13/projects/3) · [Reparto y dependencias](https://github.com/TomiCaratti13/dds-pdf-platform/blob/main/docs/team-plan.md)

## Desarrollo local

`uv sync --locked` y `uv run --frozen python -m pytest -q` (usa `mongomock` para tests unitarios aislados).
Copiar `.env.example` a `.env` y configurar `MONGO_URI` (por defecto `mongodb://mongo:27017` en Docker Compose).
Iniciar con `uv run --frozen python -m uvicorn app.main:app --port 8002`. Swagger en `/docs`.
