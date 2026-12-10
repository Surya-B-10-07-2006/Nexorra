from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping
from urllib.parse import unquote

import httpx


def _validate_key(key: str) -> str:
    if not key or "\x00" in key:
        raise ValueError("invalid storage key")
    decoded = unquote(key)
    if "\x00" in decoded or key.startswith(("/", "\\")) or decoded.startswith(("/", "\\")) or ":" in decoded:
        raise ValueError("invalid storage key")
    clean = decoded.replace("\\", "/")
    if ".." in clean.split("/"):
        raise ValueError("invalid storage key")
    return clean


class Storage:
    def put(self, key: str, data: bytes) -> str:
        raise NotImplementedError

    def get(self, key: str) -> bytes | None:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError


_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_STORAGE_ROOT = _REPO_ROOT / "backend" / "storage"


class LocalStorage(Storage):
    def __init__(self, root: str | Path | None = None):
        if root is None or str(root).strip() == "":
            self.root = _DEFAULT_STORAGE_ROOT
        else:
            p = Path(root)
            self.root = p if p.is_absolute() else (_REPO_ROOT / p).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        clean = _validate_key(key)
        base = self.root.resolve()
        target = (base / clean).resolve()
        if not target.is_relative_to(base):
            raise ValueError("invalid storage key")
        return target

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()


class SupabaseStorage(Storage):
    """Private Supabase Storage backend using the service role key (backend only)."""

    PHOTOS_BUCKET = "photos"
    OUTPUTS_BUCKET = "outputs"

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        client: httpx.Client | None = None,
    ):
        url = supabase_url.strip().rstrip("/")
        key = service_role_key.strip()
        if not url:
            raise RuntimeError("SUPABASE_URL must be set when STORAGE_BACKEND=supabase")
        if not key:
            raise RuntimeError("SUPABASE_SERVICE_ROLE_KEY must be set when STORAGE_BACKEND=supabase")
        self.base_url = f"{url}/storage/v1"
        self.headers = {
            "Authorization": f"Bearer {key}",
            "apikey": key,
        }
        self._client = client or httpx.Client(timeout=60.0)

    def _bucket_and_path(self, key: str) -> tuple[str, str]:
        clean = _validate_key(key)
        if clean.endswith("/input") or clean.startswith("inputs/"):
            return self.PHOTOS_BUCKET, clean
        return self.OUTPUTS_BUCKET, clean

    def ensure_buckets(self) -> None:
        for bucket in (self.PHOTOS_BUCKET, self.OUTPUTS_BUCKET):
            resp = self._client.post(
                f"{self.base_url}/bucket",
                headers={**self.headers, "Content-Type": "application/json"},
                json={"id": bucket, "name": bucket, "public": False},
            )
            if resp.status_code in (200, 201, 409):
                continue
            if resp.status_code == 400 and ("BucketAlreadyExists" in resp.text or "already exists" in resp.text.lower()):
                continue
            resp.raise_for_status()

    def put(self, key: str, data: bytes) -> str:
        bucket, obj_path = self._bucket_and_path(key)
        resp = self._client.post(
            f"{self.base_url}/object/{bucket}/{obj_path}",
            headers={
                **self.headers,
                "x-upsert": "true",
                "Content-Type": "application/octet-stream",
            },
            content=data,
        )
        resp.raise_for_status()
        return key

    def get(self, key: str) -> bytes | None:
        bucket, obj_path = self._bucket_and_path(key)
        resp = self._client.get(
            f"{self.base_url}/object/{bucket}/{obj_path}",
            headers=self.headers,
        )
        if resp.status_code in (400, 404):
            return None
        resp.raise_for_status()
        return resp.content

    def delete(self, key: str) -> None:
        bucket, obj_path = self._bucket_and_path(key)
        resp = self._client.delete(
            f"{self.base_url}/object/{bucket}/{obj_path}",
            headers=self.headers,
        )
        if resp.status_code in (400, 404):
            return
        resp.raise_for_status()


def select_storage(env: Mapping[str, str] | None = None) -> Storage:
    source = os.environ if env is None else env
    backend = source.get("STORAGE_BACKEND", "local").strip().lower()
    if backend == "supabase":
        return SupabaseStorage(
            supabase_url=source.get("SUPABASE_URL", ""),
            service_role_key=source.get("SUPABASE_SERVICE_ROLE_KEY", ""),
        )
    raw_root = source.get("STORAGE_ROOT", "").strip()
    return LocalStorage(raw_root or None)
