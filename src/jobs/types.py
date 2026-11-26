from collections.abc import Callable

from src.db.models import Job


JobHandler = Callable[[Job], None]


class JobLeaseError(RuntimeError):
    pass


class UnknownJobKindError(RuntimeError):
    pass
