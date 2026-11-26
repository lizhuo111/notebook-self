from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from src.adapters.storage.base import MediaStore, StoredMedia


class LocalMediaStore(MediaStore):
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, storage_key: str) -> Path:
        path = Path(storage_key)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("媒体存储键不能指向存储目录之外")
        resolved = (self.root / path).resolve()
        if not resolved.is_relative_to(self.root.resolve()):
            raise ValueError("媒体存储键不能指向存储目录之外")
        return resolved

    def put(self, source_path: Path) -> StoredMedia:
        digest = hashlib.sha256()
        size = 0
        with NamedTemporaryFile(dir=self.root, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            with source_path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
                    temporary.write(chunk)
        try:
            if size == 0:
                raise ValueError("媒体文件为空")
            storage_key = f"{digest.hexdigest()[:2]}/{digest.hexdigest()}{source_path.suffix.lower()}"
            destination = self._resolve(storage_key)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                temporary_path.replace(destination)
            return StoredMedia(storage_key=storage_key, sha256=digest.hexdigest(), size_bytes=size)
        finally:
            temporary_path.unlink(missing_ok=True)

    def open(self, storage_key: str) -> BinaryIO:
        return self._resolve(storage_key).open("rb")

    def delete(self, storage_key: str) -> None:
        path = self._resolve(storage_key)
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass
