from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol


@dataclass(frozen=True)
class StoredMedia:
    storage_key: str
    sha256: str
    size_bytes: int


class MediaStore(Protocol):
    def put(self, source_path: Path) -> StoredMedia: ...

    def open(self, storage_key: str) -> BinaryIO: ...

    def delete(self, storage_key: str) -> None: ...
