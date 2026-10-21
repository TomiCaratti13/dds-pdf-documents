import hashlib
from fastapi.testclient import TestClient
from app import main
from app.repositories.document_repo import DocumentRepository

def test_crud_duplicate_and_persistence(tmp_path, monkeypatch):
    path = str(tmp_path / "documents.json")
    monkeypatch.setattr(main, "repo", DocumentRepository(path))
    data = {"filename": "a.pdf", "text": "Texto original", "checksum": hashlib.sha256(b"a").hexdigest(), "size": 1}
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
        assert client.post("/internal/documents", json={"filename":"x", "text":"", "checksum":"bad", "size":1}).status_code == 422
