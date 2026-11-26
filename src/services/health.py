from threading import Lock

from src.jobs.service import sanitize_error


class RuntimeHealth:
    def __init__(self):
        self._states: dict[str, dict] = {}
        self._lock = Lock()

    def start(self, name: str) -> None:
        with self._lock:
            self._states[name] = {"running": True, "last_error": None}

    def record_error(self, name: str, error: BaseException) -> None:
        with self._lock:
            state = self._states.setdefault(name, {"running": True, "last_error": None})
            state["last_error"] = sanitize_error(error)

    def stop(self, name: str) -> None:
        with self._lock:
            state = self._states.setdefault(name, {"running": False, "last_error": None})
            state["running"] = False

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {name: dict(state) for name, state in self._states.items()}
