from concurrent.futures import ThreadPoolExecutor
import hashlib
import mongomock
from pymongo.errors import ConnectionFailure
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


def _mock_repo(client=None) -> DocumentRepository:
    return DocumentRepository(client=client or mongomock.MongoClient(), db_name="pdflab_test")


def test_crud_duplicate_and_persistence(monkeypatch):
    shared_client = mongomock.MongoClient()
    monkeypatch.setattr(main, "repo", _mock_repo(shared_client))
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
        # Verificar persistencia desde otra instancia de DocumentRepository conectada al mismo Mongo
        assert _mock_repo(shared_client).get_by_id(original["id"])["text"] == "Nuevo"
        assert client.delete("/documents/" + original["id"]).status_code == 204
        assert client.get("/documents/" + original["id"]).status_code == 404


def test_invalid_checksum_rejected(monkeypatch):
    monkeypatch.setattr(main, "repo", _mock_repo())
    with TestClient(main.app) as client:
        assert client.post("/internal/documents", json={"filename": "x", "text": "", "checksum": "bad", "size": 1}).status_code == 422


def test_update_duplicate_preserves_original_and_missing_returns_404(monkeypatch):
    monkeypatch.setattr(main, "repo", _mock_repo())
    d1 = _payload("uno.pdf", "Primero", b"1")
    d2 = _payload("dos.pdf", "Segundo", b"2")
    with TestClient(main.app) as client:
        client.post("/internal/documents", json=d1)
        r2 = client.post("/internal/documents", json=d2).json()

        conflict = client.put(f"/internal/documents/{r2['id']}", json=d1)
        assert conflict.status_code == 409
        still_r2 = client.get(f"/documents/{r2['id']}").json()
        assert still_r2["text"] == "Segundo"
        assert still_r2["checksum"] == d2["checksum"]

        assert client.get("/documents/inexistente").status_code == 404
        assert client.put("/internal/documents/inexistente", json=_payload("x.pdf", "X", b"x")).status_code == 404
        assert client.delete("/documents/inexistente").status_code == 404


def test_search_and_pagination_preserve_v1_contract(monkeypatch):
    monkeypatch.setattr(main, "repo", _mock_repo())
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


def test_concurrent_unique_index_and_unavailable_db_503(monkeypatch):
    shared_client = mongomock.MongoClient()
    payload = _payload("concurrent.pdf", "Unico", b"same-content")

    # Múltiples instancias concurrentes intentando insertar el mismo checksum: índice único garantiza sólo 1 éxito
    def try_insert(_):
        inst = _mock_repo(shared_client)
        return inst.create_if_checksum_absent(dict(payload))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(try_insert, range(6)))
    created = [r for r in results if r is not None]
    assert len(created) == 1

    # Si MongoDB falla/no responde, la API devuelve 503 + Retry-After: 1
    failing_repo = _mock_repo()

    def raise_conn_error(*args, **kwargs):
        raise ConnectionFailure("MongoDB no alcanzable")

    monkeypatch.setattr(failing_repo._collection, "find", raise_conn_error)
    failing_repo._indexes_ready = True
    monkeypatch.setattr(main, "repo", failing_repo)
    with TestClient(main.app) as client:
        res = client.get("/documents/")
        assert res.status_code == 503
        assert res.headers.get("Retry-After") == "1"
