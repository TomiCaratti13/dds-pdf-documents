"""Persistencia documental; recibe JSON y nunca recibe archivos PDF."""
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.repositories.document_repo import DocumentRepository, DuplicateChecksumError, RepositoryBusyError
from app.schemas.document import DocumentResponse

repo = DocumentRepository()


@asynccontextmanager
async def lifespan(app):
    yield
    repo.close()


app = FastAPI(title="PDF Documents", lifespan=lifespan)


@app.middleware("http")
async def security_and_correlation_headers(request: Request, call_next):
    corr_id = request.headers.get("X-Correlation-ID")
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if corr_id:
        response.headers.setdefault("X-Correlation-ID", corr_id)
    return response


class DocumentInput(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    text: str
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0)


@app.exception_handler(RepositoryBusyError)
async def busy(request, error):
    return JSONResponse(status_code=503, content={"detail": "Base ocupada"}, headers={"Retry-After": "1"})


@app.get("/health")
def health():
    return {"status": "ok", "service": "documents"}


@app.get("/documents/", response_model=list[DocumentResponse])
def listing(
    q: str | None = Query(default=None, description="Búsqueda opcional por nombre o contenido"),
    offset: int = Query(default=0, ge=0, description="Desplazamiento para paginación"),
    limit: int | None = Query(default=None, ge=1, le=500, description="Límite opcional de resultados"),
):
    docs = repo.get_all()
    if q:
        needle = q.strip().lower()
        docs = [
            d
            for d in docs
            if needle in d.get("filename", "").lower() or needle in d.get("text", "").lower()
        ]
    if offset:
        docs = docs[offset:]
    if limit is not None:
        docs = docs[:limit]
    return docs


@app.get("/documents/{doc_id}", response_model=DocumentResponse)
def detail(doc_id: str):
    doc = repo.get_by_id(doc_id)
    if doc is None:
        raise HTTPException(404, "Documento no encontrado")
    return doc


@app.delete("/documents/{doc_id}", status_code=204)
def delete(doc_id: str):
    if not repo.delete(doc_id):
        raise HTTPException(404, "Documento no encontrado")
    return Response(status_code=204)


@app.post("/internal/documents", status_code=201, response_model=DocumentResponse)
def create(data: DocumentInput):
    doc = repo.create_if_checksum_absent(data.model_dump())
    if doc is None:
        raise HTTPException(409, "El archivo ya existe")
    return doc


@app.put("/internal/documents/{doc_id}", response_model=DocumentResponse)
def replace(doc_id: str, data: DocumentInput):
    try:
        doc = repo.update_if_checksum_absent(doc_id, data.model_dump())
    except DuplicateChecksumError:
        raise HTTPException(409, "El archivo ya existe")
    if doc is None:
        raise HTTPException(404, "Documento no encontrado")
    return doc
