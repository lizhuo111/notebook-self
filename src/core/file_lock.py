from __future__ import annotations

import os
import time
from pathlib import Path
from threading import Lock
from typing import ClassVar


class FileLock:
    _registry_guard: ClassVar[Lock] = Lock()
    _thread_locks: ClassVar[dict[str, Lock]] = {}

    def __init__(self, path: Path):
        self.path = Path(path)
        key = str(self.path.resolve())
        with self._registry_guard:
            self._thread_lock = self._thread_locks.setdefault(key, Lock())
        self._handle = None

    def __enter__(self) -> FileLock:
        self._thread_lock.acquire()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = self.path.open("a+b")
            self._handle.seek(0, os.SEEK_END)
            if self._handle.tell() == 0:
                self._handle.write(b"\0")
                self._handle.flush()
            self._handle.seek(0)
            if os.name == "nt":
                import msvcrt

                while True:
                    try:
                        msvcrt.locking(self._handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
            else:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX)
            return self
        except Exception:
            if self._handle is not None:
                self._handle.close()
                self._handle = None
            self._thread_lock.release()
            raise

    def __exit__(self, *args) -> None:
        try:
            self._handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._handle.close()
            self._handle = None
            self._thread_lock.release()
