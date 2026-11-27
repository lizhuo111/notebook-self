from threading import Lock

from src.db.base import utcnow
from src.core.sanitize import sanitize_error

RECOVERY_SUCCESS_THRESHOLD = 3


class RuntimeHealth:
    def __init__(self, *, recovery_threshold: int = RECOVERY_SUCCESS_THRESHOLD):
        self._states: dict[str, dict] = {}
        self._success_streaks: dict[str, int] = {}
        self._recovery_threshold = max(1, recovery_threshold)
        self._lock = Lock()

    def start(self, name: str) -> None:
        with self._lock:
            self._success_streaks[name] = 0
            self._states[name] = {
                "running": True,
                "healthy": True,
                "last_error": None,
                "consecutive_failures": 0,
                "last_ok_at": utcnow().isoformat(),
                "last_error_at": None,
            }

    def record_success(self, name: str, *, clear_last_error: bool = False) -> None:
        with self._lock:
            state = self._states.setdefault(
                name,
                {
                    "running": True,
                    "healthy": True,
                    "last_error": None,
                    "consecutive_failures": 0,
                    "last_ok_at": None,
                    "last_error_at": None,
                },
            )
            streak = self._success_streaks.get(name, 0) + 1
            self._success_streaks[name] = streak
            state["consecutive_failures"] = 0
            state["healthy"] = True
            state["last_ok_at"] = utcnow().isoformat()
            if clear_last_error or streak >= self._recovery_threshold:
                state["last_error"] = None

    def record_error(self, name: str, error: BaseException) -> None:
        with self._lock:
            state = self._states.setdefault(
                name,
                {
                    "running": True,
                    "healthy": False,
                    "last_error": None,
                    "consecutive_failures": 0,
                    "last_ok_at": None,
                    "last_error_at": None,
                },
            )
            self._success_streaks[name] = 0
            state["healthy"] = False
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            state["last_error"] = sanitize_error(error)
            state["last_error_at"] = utcnow().isoformat()

    def stop(self, name: str) -> None:
        with self._lock:
            state = self._states.setdefault(
                name,
                {
                    "running": False,
                    "healthy": False,
                    "last_error": None,
                    "consecutive_failures": 0,
                    "last_ok_at": None,
                    "last_error_at": None,
                },
            )
            state["running"] = False

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {name: dict(state) for name, state in self._states.items()}
