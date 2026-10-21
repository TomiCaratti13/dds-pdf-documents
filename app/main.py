"""Persistencia documental; recibe JSON y nunca recibe archivos PDF."""
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Response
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
def listing():
    return repo.get_all()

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
