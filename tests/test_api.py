from concurrent.futures import ThreadPoolExecutor
import hashlib
from filelock import FileLock
from fastapi.testclient import TestClient
from app import main
from app.repositories.document_repo import DocumentRepository


def _payload(name: str, text: str, seed: bytes) -> dict:
    return {
        "filename": name,
        "text": text,
        "checksum": hashlib.sha256(seed).hexdigest(),
        "size": len(seed),
    }


def test_crud_duplicate_and_persistence(tmp_path, monkeypatch):
    path = str(tmp_path / "documents.json")
    monkeypatch.setattr(main, "repo", DocumentRepository(path))
    data = _payload("a.pdf", "Texto original", b"a")
    with TestClient(main.app) as client:
        response = client.post("/internal/documents", json=data)
        assert response.status_code == 201
        original = response.json()
        assert client.post("/internal/documents", json=data).status_code == 409
        assert len(client.get("/documents/").json()) == 1
        updated = client.put("/internal/documents/" + original["id"], json={**data, "text": "Nuevo"})
        assert updated.status_code == 200
        assert updated.json()["created_at"] == original["created_at"]
        assert updated.json()["updated_at"]
        assert DocumentRepository(path).get_by_id(original["id"])["text"] == "Nuevo"
        assert client.delete("/documents/" + original["id"]).status_code == 204
        assert client.get("/documents/" + original["id"]).status_code == 404


def test_invalid_checksum_rejected():
    with TestClient(main.app) as client:
        assert client.post("/internal/documents", json={"filename": "x", "text": "", "checksum": "bad", "size": 1}).status_code == 422


def test_update_duplicate_preserves_original_and_missing_returns_404(tmp_path, monkeypatch):
    path = str(tmp_path / "documents.json")
    monkeypatch.setattr(main, "repo", DocumentRepository(path))
    d1 = _payload("uno.pdf", "Primero", b"1")
    d2 = _payload("dos.pdf", "Segundo", b"2")
    with TestClient(main.app) as client:
        r1 = client.post("/internal/documents", json=d1).json()
        r2 = client.post("/internal/documents", json=d2).json()

        # Intentar reemplazar r2 con el checksum de r1 debe dar 409 y conservar "Segundo"
        conflict = client.put(f"/internal/documents/{r2['id']}", json=d1)
        assert conflict.status_code == 409
        still_r2 = client.get(f"/documents/{r2['id']}").json()
        assert still_r2["text"] == "Segundo"
        assert still_r2["checksum"] == d2["checksum"]

        # Documentos inexistentes devuelven 404 en GET, PUT y DELETE
        assert client.get("/documents/inexistente").status_code == 404
        assert client.put("/internal/documents/inexistente", json=_payload("x.pdf", "X", b"x")).status_code == 404
        assert client.delete("/documents/inexistente").status_code == 404


def test_search_and_pagination_preserve_v1_contract(tmp_path, monkeypatch):
    path = str(tmp_path / "documents.json")
    monkeypatch.setattr(main, "repo", DocumentRepository(path))
    with TestClient(main.app) as client:
        client.post("/internal/documents", json=_payload("arquitectura.pdf", "Patrones SAGA y Traefik", b"s1"))
        client.post("/internal/documents", json=_payload("resiliencia.pdf", "Circuit Breaker y Retry", b"s2"))
        client.post("/internal/documents", json=_payload("seguridad.pdf", "Cloudflare y Consul", b"s3"))

        all_docs = client.get("/documents/").json()
        assert len(all_docs) == 3

        filtered = client.get("/documents/", params={"q": "traefik"}).json()
        assert len(filtered) == 1
        assert filtered[0]["filename"] == "arquitectura.pdf"

        page = client.get("/documents/", params={"offset": 1, "limit": 1}).json()
        assert len(page) == 1
        assert page[0]["filename"] == "resiliencia.pdf"


def test_concurrent_instances_and_lock_timeout_503(tmp_path, monkeypatch):
    path = str(tmp_path / "documents.json")
    repo = DocumentRepository(path, lock_timeout=0.15)
    monkeypatch.setattr(main, "repo", repo)
    payload = _payload("concurrent.pdf", "Unico", b"same-content")

    # Múltiples instancias concurrentes intentando insertar el mismo checksum: sólo 1 éxito
    def try_insert(_):
        inst = DocumentRepository(path, lock_timeout=2.0)
        try:
            return inst.create_if_checksum_absent(dict(payload))
        finally:
            inst.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(try_insert, range(6)))
    created = [r for r in results if r is not None]
    assert len(created) == 1

    # Si el lock de archivo está tomado por otro proceso, la API devuelve 503 + Retry-After
    external_lock = FileLock(f"{path}.lock")
    external_lock.acquire()
    try:
        with TestClient(main.app) as client:
            res = client.get("/documents/")
            assert res.status_code == 503
            assert res.headers.get("Retry-After") == "1"
    finally:
        external_lock.release()
