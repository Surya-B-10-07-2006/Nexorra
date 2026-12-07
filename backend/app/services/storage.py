from pathlib import Path
from urllib.parse import unquote


class Storage:
    def put(self, key: str, data: bytes) -> str:
        raise NotImplementedError

    def get(self, key: str) -> bytes | None:
        raise NotImplementedError


class LocalStorage(Storage):
    def __init__(self, root: str = "storage"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not key or "\x00" in key:
            raise ValueError("invalid storage key")
        decoded = unquote(key)
        if "\x00" in decoded or key.startswith(("/", "\\")) or decoded.startswith(("/", "\\")) or ":" in decoded:
            raise ValueError("invalid storage key")
        clean = decoded.replace("\\", "/")
        if ".." in clean.split("/"):
            raise ValueError("invalid storage key")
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
