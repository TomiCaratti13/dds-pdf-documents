from datetime import datetime, timezone
import re
from typing import Any
import uuid

from pymongo import ASCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.config import settings


class DuplicateChecksumError(Exception):
    pass


class RepositoryBusyError(Exception):
    pass


class DocumentRepository:
    """Repositorio documental sobre MongoDB con índices únicos nativos en id y checksum."""

    def __init__(
        self,
        mongo_uri: str | None = None,
        db_name: str | None = None,
        collection_name: str | None = None,
        *,
        client: Any | None = None,
        timeout_ms: int | None = None,
    ):
        self._owns_client = client is None
        self._client = client or MongoClient(
            mongo_uri or settings.MONGO_URI,
            serverSelectionTimeoutMS=timeout_ms or settings.MONGO_TIMEOUT_MS,
            connectTimeoutMS=timeout_ms or settings.MONGO_TIMEOUT_MS,
            socketTimeoutMS=timeout_ms or settings.MONGO_TIMEOUT_MS,
        )
        self._db = self._client[db_name or settings.MONGO_DB]
        self._collection = self._db[collection_name or settings.MONGO_COLLECTION]
        self._indexes_ready = False

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        try:
            self._collection.create_index([("id", ASCENDING)], unique=True, name="idx_unique_id")
            self._collection.create_index([("checksum", ASCENDING)], unique=True, name="idx_unique_checksum")
            self._indexes_ready = True
        except PyMongoError as exc:
            raise RepositoryBusyError("No se pudieron inicializar los índices en MongoDB.") from exc

    def _clean(self, doc: dict | None) -> dict | None:
        if doc is None:
            return None
        doc.pop("_id", None)
        return doc

    def get_by_checksum(self, checksum: str) -> dict | None:
        try:
            self._ensure_indexes()
            return self._clean(self._collection.find_one({"checksum": checksum}, {"_id": 0}))
        except PyMongoError as exc:
            raise RepositoryBusyError("Error consultando MongoDB.") from exc

    def create_if_checksum_absent(self, data: dict) -> dict | None:
        try:
            self._ensure_indexes()
            record = {
                **data,
                "id": str(uuid.uuid4()),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._collection.insert_one(dict(record))
            return record
        except DuplicateKeyError:
            return None
        except PyMongoError as exc:
            raise RepositoryBusyError("MongoDB no disponible para escritura.") from exc

    def create(self, data: dict) -> dict:
        record = self.create_if_checksum_absent(data)
        if record is None:
            raise DuplicateChecksumError
        return record

    def update_if_checksum_absent(self, doc_id: str, data: dict) -> dict | None:
        try:
            self._ensure_indexes()
            current = self._clean(self._collection.find_one({"id": doc_id}, {"_id": 0}))
            if current is None:
                return None
            updated = {
                **current,
                **data,
                "id": current["id"],
                "created_at": current["created_at"],
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            self._collection.replace_one({"id": doc_id}, dict(updated))
            return updated
        except DuplicateKeyError as exc:
            raise DuplicateChecksumError from exc
        except PyMongoError as exc:
            raise RepositoryBusyError("MongoDB no disponible para actualización.") from exc

    def get_all(
        self,
        *,
        q: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> list[dict]:
        try:
            self._ensure_indexes()
            query: dict[str, Any] = {}
            if q and q.strip():
                pattern = re.escape(q.strip())
                query = {
                    "$or": [
                        {"filename": {"$regex": pattern, "$options": "i"}},
                        {"text": {"$regex": pattern, "$options": "i"}},
                    ]
                }
            cursor = self._collection.find(query, {"_id": 0}).sort("created_at", ASCENDING)
            if offset:
                cursor = cursor.skip(offset)
            if limit is not None:
                cursor = cursor.limit(limit)
            return list(cursor)
        except PyMongoError as exc:
            raise RepositoryBusyError("MongoDB no disponible para lectura.") from exc

    def get_by_id(self, doc_id: str) -> dict | None:
        try:
            self._ensure_indexes()
            return self._clean(self._collection.find_one({"id": doc_id}, {"_id": 0}))
        except PyMongoError as exc:
            raise RepositoryBusyError("MongoDB no disponible para lectura.") from exc

    def delete(self, doc_id: str) -> bool:
        try:
            self._ensure_indexes()
            result = self._collection.delete_one({"id": doc_id})
            return result.deleted_count > 0
        except PyMongoError as exc:
            raise RepositoryBusyError("MongoDB no disponible para eliminación.") from exc

    def ping(self) -> bool:
        try:
            self._client.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
